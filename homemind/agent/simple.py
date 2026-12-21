"""Prosty agent end-to-end (faza 2): reguły światła i ogrzewania. Od fazy 3 — punkt odniesienia w ewaluacji.

Zna świat WYŁĄCZNIE z czujników (`sensors/...`), kontekstu czasu i stanów aktuatorów.
Nie subskrybuje `sim/*` (w brokerze z ACL nawet nie może). Decyduje raz na
`context/time` (kadencja decision_period_s), wysyła /cmd i potwierdza takt na
`agents/ack/{agent_id}` (tryb lockstep symulatora).

Opcja --chaos p: z prawdopodobieństwem p na takt wysyła celowo błędne polecenie
(zły JSON, nieznane urządzenie, wartość poza zakresem…), żeby pokazać odrzucenia.
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import signal
import time

from ..catalog import ACTUATORS
from ..common import IdGen, actuator_topic, connect_retry, broker_from_env, dumps, envelope, make_client, parse_iso, prefix

log = logging.getLogger("agent")

HOLD_S = 300                     # tyle sekund po ostatnim wykryciu strefa uchodzi za zajętą
LUX_ON = 120                     # włącz światło, gdy ciemniej
COMFORT = {"living": 21.0, "bedroom": 19.0, "bathroom": 22.0, "hallway": 19.0}
ECO = 17.0
WINDOW_ZONE = {"win.living.01": "living", "win.bedroom.01": "bedroom"}
LIGHTS = {z: [d for d, a in ACTUATORS.items() if a.actuator_type == "light" and a.zone == z]
          for z in ["living", "kitchen", "bedroom", "bathroom", "hallway"]}


class SimpleAgent:
    def __init__(self, house: str, agent_id: str, seed: int, chaos: float):
        self.house = house
        self.pfx = prefix(house)
        self.agent_id = agent_id
        self.seed = seed
        self.chaos = chaos
        self.ids = IdGen(f"agent:{agent_id}:{seed}")
        self.now = None
        self.t = 0
        self.last_seen = {}          # zone -> czas sim [s] ostatniego wykrycia
        self.lux = {}
        self.temp = {}
        self.contacts = {}
        self.state = {}              # device_id -> ostatni znany stan
        self.pending = {}            # device_id -> (params, tick)
        self.stats = {"cmds": 0, "accepted": 0, "rejected": 0, "chaos": 0, "ticks": 0}
        self.reasons = {}
        self.backoff = {}            # device_id -> tick, do kiedy nie ponawiać
        self.started = time.monotonic()
        # faza 3: osobne konto brokera `baseline` (konto `agent` nie może publikować na /cmd)
        self.c = make_client(f"{agent_id}-{seed}-{random.randrange(1 << 30)}", "baseline")
        self.c.will_set(f"{self.pfx}/agents/heartbeat/{agent_id}", dumps(self.hb(False)), qos=0, retain=True)
        self.c.on_connect = self.on_connect
        self.c.on_message = self.on_message

    # ------------------------------------------------------------------ MQTT
    def env(self, zone_id, corr_id=None, **f):
        ts = self.now or "1970-01-01T00:00:00.000Z"
        return envelope(ts=ts, source_kind="agent", source_id=self.agent_id, zone_id=zone_id,
                        house_id=self.house, msg_id=self.ids(), corr_id=corr_id, **f)

    def hb(self, online: bool):
        return envelope(ts=self.now or "1970-01-01T00:00:00.000Z", source_kind="agent", source_id=self.agent_id,
                        zone_id=None, house_id=self.house, msg_id=IdGen()(), corr_id=None, online=online,
                        variant="classic", uptime_s=int(time.monotonic() - self.started) if online else 0)

    def on_connect(self, c, u, flags, rc, props=None):
        p = self.pfx
        c.subscribe([(f"{p}/sensors/+/temperature/+", 0), (f"{p}/sensors/+/illuminance/+", 0),
                     (f"{p}/sensors/+/occupancy/+", 1), (f"{p}/sensors/+/motion/+", 1),
                     (f"{p}/sensors/+/contact/+", 1), (f"{p}/context/time", 1),
                     (f"{p}/actuators/+/+/+/state", 1)])
        c.publish(f"{p}/agents/heartbeat/{self.agent_id}", dumps(self.hb(True)), qos=0, retain=True)
        log.info("agent %s online", self.agent_id)

    def on_message(self, c, u, m):
        try:
            msg = json.loads(m.payload)
        except Exception:
            return
        parts = m.topic.split("/")
        if parts[3] == "sensors":
            self.on_sensor(parts[5], msg)
        elif parts[3] == "actuators":
            self.on_state(msg)
        elif m.topic.endswith("/context/time"):
            self.on_time(msg)

    # ------------------------------------------------------------------ percepcja
    def on_sensor(self, stype, msg):
        z, v = msg.get("zone_id"), msg.get("value")
        if msg.get("quality") == "failed" or v is None:
            return
        t = self._ts(msg)
        if stype == "occupancy" and v is True and msg.get("confidence", 1) >= 0.5:
            self.last_seen[z] = max(self.last_seen.get(z, -1e9), t)
        elif stype == "motion" and v is True:
            self.last_seen[z] = max(self.last_seen.get(z, -1e9), t)
        elif stype == "illuminance":
            self.lux[z] = v
        elif stype == "temperature":
            self.temp[z] = v
        elif stype == "contact":
            self.contacts[msg["source"]["id"]] = v

    def _ts(self, msg):
        try:
            return (parse_iso(msg["ts"]) - self.t0).total_seconds() if hasattr(self, "t0") else 0
        except Exception:
            return self.t

    def on_state(self, msg):
        dev = msg.get("device_id")
        if not isinstance(msg.get("state"), dict):
            if msg.get("accepted") is False:
                self.stats["rejected"] += 1
                self.reasons[msg.get("reason")] = self.reasons.get(msg.get("reason"), 0) + 1
            return
        self.state[dev] = msg["state"]
        if msg.get("corr_id") is None:
            return
        if msg.get("accepted"):
            self.stats["accepted"] += 1
        else:
            self.stats["rejected"] += 1
            self.reasons[msg.get("reason")] = self.reasons.get(msg.get("reason"), 0) + 1
            if msg.get("reason") == "actuator_failed":
                self.backoff[dev] = self.t + 60
        self.pending.pop(dev, None)

    # ------------------------------------------------------------------ decyzja
    def occupied(self, z):
        return self.t - self.last_seen.get(z, -1e9) <= HOLD_S

    def on_time(self, msg):
        self.now = msg["sim_time"]
        if not hasattr(self, "t0") or msg.get("tick", 0) == 0:
            self.t0 = parse_iso(msg["sim_time"])
            if msg.get("tick", 0) == 0:
                self.last_seen.clear()   # nowy przebieg: zapominamy poprzedni świat
                self.lux.clear()
                self.temp.clear()
                self.pending.clear()
                self.backoff.clear()
        self.t = int(msg.get("tick", 0))
        period = msg.get("period")
        self.stats["ticks"] += 1
        sent = 0
        for dev, params in self.decide(period):
            sent += self.send(dev, params)
        if self.chaos > 0:
            rng = random.Random(f"{self.seed}:{self.t}")
            if rng.random() < self.chaos:
                self.send_chaos(rng)
                sent += 1
        ack = self.env(None, corr_id=msg.get("msg_id"), tick=self.t, cmds=sent)
        self.c.publish(f"{self.pfx}/agents/ack/{self.agent_id}", dumps(ack), qos=1)

    def decide(self, period):
        out = []
        # światło
        for z, devs in LIGHTS.items():
            if z == "bedroom" and period in ("night", "morning"):
                continue  # nie budzimy śpiącego
            occ = self.occupied(z)
            for d in devs:
                st = self.state.get(d, {})
                on = st.get("on", False)
                if occ and not on and self.lux.get(z, 0) < LUX_ON:
                    p = {"on": True, "brightness": 70}
                    if "color_temp" in ACTUATORS[d].params:
                        p["color_temp"] = 3000
                    out.append((d, p))
                elif not occ and on:
                    out.append((d, {"on": False}))
        # ogrzewanie
        for z, comfort in COMFORT.items():
            th, va = f"th.{z}.01", f"valve.{z}.01"
            window_open = any(self.contacts.get(w) == "open" for w, wz in WINDOW_ZONE.items() if wz == z)
            if window_open:
                want_th, want_va = {"mode": "off"}, {"position": 0}
            else:
                sp = comfort if (self.occupied(z) or z == "bedroom") else ECO
                want_th, want_va = {"mode": "heat", "setpoint_c": sp}, {"position": 100}
            for d, want in ((th, want_th), (va, want_va)):
                st = self.state.get(d, {})
                if any(st.get(k) != v for k, v in want.items()):
                    out.append((d, want))
        return out

    def send(self, dev, params) -> int:
        if self.backoff.get(dev, -1) > self.t:
            return 0
        pend = self.pending.get(dev)
        if pend and pend[0] == params and self.t - pend[1] < 30:
            return 0
        a = ACTUATORS[dev]
        msg = self.env(a.zone, actuator_type=a.actuator_type, device_id=dev, params=params,
                       deadline_ts=None)
        self.c.publish(actuator_topic(self.house, a.zone, a.actuator_type, dev, "cmd"), dumps(msg), qos=1)
        self.pending[dev] = (params, self.t)
        self.stats["cmds"] += 1
        return 1

    def send_chaos(self, rng):
        """Celowo błędne polecenia — symulator musi je odrzucić."""
        self.stats["chaos"] += 1
        kind = rng.choice(["range", "unknown_device", "bad_json", "unsupported", "step", "type"])
        th = ACTUATORS["th.living.01"]
        topic = actuator_topic(self.house, "living", "thermostat", "th.living.01", "cmd")
        base = self.env("living", actuator_type="thermostat", device_id="th.living.01")
        if kind == "range":
            base["params"] = {"mode": "heat", "setpoint_c": 35.0}
        elif kind == "step":
            base["params"] = {"setpoint_c": 21.3}
        elif kind == "type":
            base["params"] = {"mode": "turbo"}
        elif kind == "unsupported":
            base["params"] = {"fan": 50}
        elif kind == "unknown_device":
            topic = actuator_topic(self.house, "living", "light", "light.living.99", "cmd")
            base.update(actuator_type="light", device_id="light.living.99", params={"on": True})
        if kind == "bad_json":
            payload = '{"schema": "homemind.v1", "params": {"on": tru'
        else:
            payload = dumps(base)
        log.info("chaos: %s", kind)
        self.c.publish(topic, payload, qos=1)
        self.stats["cmds"] += 1

    # ------------------------------------------------------------------
    def run(self, host, port):
        connect_retry(self.c, host, port, log=log)
        stop = {"v": False}
        signal.signal(signal.SIGTERM, lambda *a: stop.update(v=True))
        self.c.loop_start()
        try:
            while not stop["v"]:
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        self.c.publish(f"{self.pfx}/agents/heartbeat/{self.agent_id}", dumps(self.hb(False)), qos=0, retain=True)
        time.sleep(0.3)
        self.c.loop_stop()
        self.c.disconnect()
        log.info("statystyki: %s, odrzucenia: %s", self.stats, self.reasons)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Prosty agent HomeMind (faza 2)")
    ap.add_argument("--house", default="h1")
    ap.add_argument("--agent-id", default="agent.simple")
    ap.add_argument("--seed", type=int, default=0, help="seed generatora msg_id i trybu chaos")
    ap.add_argument("--chaos", type=float, default=0.0, help="prawdopodobieństwo błędnego polecenia na takt")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    host, port = broker_from_env(a.host, a.port)
    SimpleAgent(a.house, a.agent_id, a.seed, a.chaos).run(host, port)


if __name__ == "__main__":
    main()
