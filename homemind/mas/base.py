"""Wspólna pętla agenta wariantu A.

- osobny klient MQTT (konto `agent`, guardian: konto `guardian`), heartbeat retained + LWT `online:false`;
- wiadomości z wątku paho trafiają do kolejki i są obsługiwane po kolei w wątku głównym
  (agent nie musi się martwić o współbieżność);
- takt decyzji = `context/time` (kadencja `run.decision_period_s` z konfiguracji scenariusza);
- runda decyzyjna (kontrakt §6.9): agent czeka na potwierdzenia (`agents/ack`) poprzedników,
  którzy są online; zabezpieczenie `round_timeout_ms` czasu ściennego;
- identyfikatory wiadomości z generatora zależnego od czasu startu przebiegu -> powtarzalność.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import random
import signal
import time

from ..common import IdGen, broker_from_env, dumps, envelope, make_client, parse_iso, prefix
from . import protocol as P


def epoch(ts: str) -> float:
    return parse_iso(ts).timestamp()


class Agent:
    role = "base"
    mqtt_account = "agent"
    # agenci, na których potwierdzenie taktu czekamy przed własnym krokiem (§6.9)
    upstream: list[str] = []

    def __init__(self, cfg: dict, house: str = "h1"):
        self.cfg = cfg
        self.house = house
        self.pfx = prefix(house)
        self.T = P.topics(self.pfx)
        self.agent_id = f"agent.{self.role}"
        common = cfg.get("common", {}) or {}
        self.acfg = dict(common, **(cfg.get("agents", {}).get(self.role, {}) or {}))
        self.round_timeout = float(self.acfg.get("round_timeout_ms", 2500)) / 1000.0
        self.keepalive = int(self.acfg.get("keepalive_s", 5))
        self.variant = cfg.get("variant", "classic")
        self.log = logging.getLogger(self.agent_id)
        self.inbox: queue.Queue = queue.Queue()
        self.ids = IdGen(f"{self.agent_id}:init")
        self.now_iso: str | None = None
        self.now = 0.0           # czas symulacji (epoch s) bieżącego taktu
        self.t0 = None
        self.tick = -1
        self.tick_started_wall = 0.0
        self.online: dict[str, bool] = {}
        self.acks: dict[str, int] = {}
        self.acked = True        # czy wysłaliśmy już ack bieżącego taktu
        self.started = time.monotonic()
        self.c = make_client(f"{self.agent_id}-{os.getpid()}-{random.randrange(1 << 30)}", self.mqtt_account)
        self.c.will_set(f"{self.T['heartbeat']}/{self.agent_id}", dumps(self.heartbeat(False)), qos=0, retain=True)
        self.c.on_connect = self._on_connect
        self.c.on_message = lambda c, u, m: self.inbox.put((m.topic, m.payload))

    # ------------------------------------------------------------------ do nadpisania
    def subscriptions(self) -> list[tuple[str, int]]:
        return []

    def reset(self):
        """Nowy przebieg (takt 0): zapominamy poprzedni świat."""

    def on_message(self, topic: str, msg: dict):
        """Wiadomość inna niż czas / heartbeat / ack."""

    def on_tick(self):
        """Początek taktu decyzji."""

    def step(self):
        """Sprawdzenie warunków rundy (wołane po każdej wiadomości i co ~20 ms)."""

    # ------------------------------------------------------------------ MQTT
    def heartbeat(self, online: bool) -> dict:
        return envelope(ts=self.now_iso or "1970-01-01T00:00:00.000Z", source_kind="agent", source_id=self.agent_id,
                        zone_id=None, house_id=self.house, msg_id=IdGen()(), corr_id=None, online=online,
                        variant=self.variant, uptime_s=int(time.monotonic() - self.started) if online else 0,
                        role=self.role, policy=self.acfg.get("policy"))

    def _on_connect(self, c, u, flags, rc, props=None):
        subs = [(self.T["time"], 1), (f"{self.T['heartbeat']}/+", 0), (f"{self.T['ack']}/+", 1)]
        subs += self.subscriptions()
        c.subscribe(subs)
        c.publish(f"{self.T['heartbeat']}/{self.agent_id}", dumps(self.heartbeat(True)), qos=0, retain=True)
        self.log.info("online (polityka: %s)", self.acfg.get("policy", "—"))

    def publish(self, topic: str, msg: dict, qos: int = 1, retain: bool = False):
        self.c.publish(topic, dumps(msg), qos=qos, retain=retain)

    def env(self, zone_id=None, corr_id=None, **fields) -> dict:
        return envelope(ts=self.now_iso or "1970-01-01T00:00:00.000Z", source_kind="agent",
                        source_id=self.agent_id, zone_id=zone_id, house_id=self.house, msg_id=self.ids(),
                        corr_id=corr_id, **fields)

    def say(self, topic: str, performative: str, receiver, conversation_id: str, zone_id=None, corr_id=None,
            **content) -> dict:
        """Wiadomość protokołu §1.5 (performatyw, odbiorca, rozmowa, takt) + treść."""
        assert performative in P.PERFORMATIVES, performative
        msg = self.env(zone_id, corr_id, performative=performative, receiver=receiver,
                       conversation_id=conversation_id, tick=self.tick, **content)
        msg.setdefault("basis_ts", self.now_iso)
        self.publish(topic, msg, qos=1)
        return msg

    def ack(self, cmds: int = 0):
        if self.acked:
            return
        self.acked = True
        self.publish(f"{self.T['ack']}/{self.agent_id}", self.env(None, tick=self.tick, cmds=cmds), qos=1)

    # ------------------------------------------------------------------ runda
    def is_online(self, aid: str) -> bool:
        return self.online.get(aid, False)

    def done(self, aid: str) -> bool:
        """Poprzednik skończył bieżący takt albo jest offline (nie czekamy na niego)."""
        return self.acks.get(aid) == self.tick or not self.is_online(aid)

    def upstream_done(self, agents=None) -> bool:
        return all(self.done(a) for a in (self.upstream if agents is None else agents))

    def timed_out(self) -> bool:
        if time.monotonic() - self.tick_started_wall > self.round_timeout:
            return True
        return False

    def age(self, ts_epoch: float | None) -> float | None:
        return None if ts_epoch is None else self.now - ts_epoch

    # ------------------------------------------------------------------ pętla
    def _dispatch(self, topic: str, payload: bytes):
        try:
            msg = json.loads(payload)
        except Exception:
            return
        if not isinstance(msg, dict):
            return
        if topic == self.T["time"]:
            tick = int(msg.get("tick", 0))
            if tick == self.tick:
                return  # retained duplikat
            self.now_iso = msg["sim_time"]
            self.now = epoch(self.now_iso)
            self.period = msg.get("period")
            self.day_type = msg.get("day_type")
            self.local_time = msg.get("local_time")
            if tick == 0 or self.t0 is None or tick < self.tick:
                self.t0 = self.now - tick
                self.ids = IdGen(f"{self.agent_id}:{msg['sim_time']}:{tick}")  # powtarzalne msg_id
                if tick == 0 or tick < self.tick:
                    self.acks.clear()
                    self.reset()
            self.tick = tick
            self.tick_started_wall = time.monotonic()
            self.acked = False
            self.on_tick()
        elif topic.startswith(self.T["heartbeat"] + "/"):
            aid = topic.rsplit("/", 1)[-1]
            self.online[aid] = bool(msg.get("online"))
        elif topic.startswith(self.T["ack"] + "/"):
            try:
                self.acks[msg["source"]["id"]] = int(msg["tick"])
            except (KeyError, TypeError, ValueError):
                pass
        else:
            self.on_message(topic, msg)

    def run(self, host: str, port: int):
        for i in range(60):
            try:
                self.c.connect(host, port, keepalive=self.keepalive)
                break
            except OSError as e:
                self.log.warning("broker %s:%s niedostępny (%s), ponawiam…", host, port, e)
                time.sleep(1.0)
        else:
            raise ConnectionError(f"brak połączenia z brokerem {host}:{port}")
        stop = {"v": False}
        signal.signal(signal.SIGTERM, lambda *a: stop.update(v=True))
        self.c.loop_start()
        try:
            while not stop["v"]:
                try:
                    topic, payload = self.inbox.get(timeout=0.02)
                    self._dispatch(topic, payload)
                except queue.Empty:
                    pass
                if self.tick >= 0:
                    self.step()
        except KeyboardInterrupt:
            pass
        self.c.publish(f"{self.T['heartbeat']}/{self.agent_id}", dumps(self.heartbeat(False)), qos=0, retain=True)
        time.sleep(0.3)
        self.c.loop_stop()
        self.c.disconnect()
        self.log.info("zatrzymany")


def main_for(agent_cls, argv=None):
    import argparse
    import yaml
    ap = argparse.ArgumentParser(description=f"HomeMind wariant A: {agent_cls.role}")
    ap.add_argument("--config", default="config/mas.yaml")
    ap.add_argument("--house")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    with open(a.config, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    house = a.house or os.environ.get("HM_HOUSE") or cfg.get("house_id", "h1")
    host, port = broker_from_env(a.host, a.port)
    agent_cls(cfg, house).run(host, port)
