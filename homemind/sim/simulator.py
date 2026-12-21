"""Symulator HomeMind: świat projektu na MQTT zgodnie z contracts/api.md ([F2]).

- publikuje czujniki, kontekst czasu i pogody, stany aktuatorów,
- przyjmuje i WALIDUJE polecenia /cmd (odrzucenia z "accepted": false i powodem),
- wstrzykuje zakłócenia z konfiguracji i z tematu sim/faults,
- prowadzi zegar symulacji (nie systemowy) i opcjonalny tryb lockstep z agentami,
- zapisuje ground truth do runs/<run_id>/ground_truth.jsonl (niewidoczne dla agentów).
"""
from __future__ import annotations

import copy
import hashlib
import heapq
import json
import logging
import os
import queue
import signal
import time
from datetime import timedelta

import yaml

from ..catalog import ACTUATORS, INDOOR_ZONES, SENSORS
from ..common import (IdGen, actuator_topic, connect_retry, dumps, envelope, iso, make_client, parse_iso, prefix,
                      sensor_topic)
from ..validation import validate_cmd
from .faults import FaultEngine, FaultError, make_fault
from .gtlog import GroundTruthLog
from .world import TZ, World, hhmm_to_offset, period_of

log = logging.getLogger("sim")

CONTROL_COMMANDS = {"load", "start", "pause", "resume", "stop", "set_speed"}


def _number(v, name: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{name} musi być liczbą")
    return float(v)


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


class Run:
    """Stan jednego przebiegu (od `start` do `stop`/końca czasu)."""

    def __init__(self, sim: "Simulator", seed: int, run_id: str, scenario_id: str, variant: str):
        self.sim = sim
        self.cfg = sim.cfg
        self.seed = int(seed)
        self.run_id = run_id
        self.scenario_id = scenario_id
        self.variant = variant
        self.world = World(self.cfg, self.seed)
        self.faults = FaultEngine(self.world.rng["faults"])
        self.ids = IdGen(f"{self.seed}:sim")
        self.delayed: list = []  # heap (t_release, seq, topic, payload, qos, retain)
        self._dseq = 0
        self.motion = {z: False for z in INDOOR_ZONES}
        self.last_contacts = dict(self.world.contacts)
        self.last_occ = self.world.occupants()
        self.seen_cmds: dict[str, dict] = {}  # msg_id -> odpowiedź (idempotencja)
        self.counters = {"cmd_total": 0, "cmd_accepted": 0, "cmd_rejected": 0, "cmd_duplicate": 0,
                         "lockstep_timeouts": 0, "sensor_msgs": 0}
        self.reject_reasons: dict[str, int] = {}
        for i, fc in enumerate(self.cfg.get("faults", []) or []):
            if not fc.get("enabled", True):
                continue
            t_from = hhmm_to_offset(self.world.t0_local, fc["from"]) if fc.get("from") else 0.0
            t_until = hhmm_to_offset(self.world.t0_local, fc["until"]) if fc.get("until") else None
            f = make_fault(fc["type"], fc["device_ids"], fc.get("params"), t_from=t_from, t_until=t_until,
                           origin="config", fid=fc.get("id") or f"cfg{i}:{fc['type']}")
            self.faults.add(f)
        out_dir = os.path.join(self.cfg.get("output", {}).get("dir", "runs"), run_id)
        self.gt = GroundTruthLog(os.path.join(out_dir, "ground_truth.jsonl"))
        with open(os.path.join(out_dir, "config.effective.yaml"), "w", encoding="utf-8") as fh:
            yaml.safe_dump(self.cfg, fh, allow_unicode=True, sort_keys=False)
        hcfg = copy.deepcopy(self.cfg)
        hcfg["run"]["run_id"] = None
        hcfg["run"]["seed"] = self.seed
        hcfg.pop("output", None)      # katalog wyjściowy i house_id nie wpływają na przebieg świata
        hcfg.pop("house_id", None)
        cfg_hash = hashlib.sha256(json.dumps(hcfg, sort_keys=True).encode()).hexdigest()[:16]
        self.gt.write(self.sim_ts(), "run_start", run_id=run_id, scenario_id=scenario_id, variant=variant,
                      seed=self.seed, config_sha256_16=cfg_hash, start_local=self.cfg["run"]["start_local"],
                      duration_s=self.cfg["run"].get("duration_s"),
                      decision_period_s=sim.decision_period,
                      faults_config=[f.describe() | {"from_s": f.t_from, "until_s": f.t_until}
                                     for f in self.faults.faults])
        self._fault_state = {f.fid: False for f in self.faults.faults}

    def sim_ts(self) -> str:
        return iso(self.world.now())


class Simulator:
    def __init__(self, cfg: dict, host: str, port: int, exit_on_end: bool = False):
        self.cfg = cfg
        self.house = cfg.get("house_id", "h1")
        self.pfx = prefix(self.house)
        r = cfg["run"]
        self.tick_s = float(r.get("tick_s", 1))
        self.decision_period = int(r.get("decision_period_s", 10))
        self.speed = float(r.get("speed", 10))
        self.snapshot_period = int(cfg.get("output", {}).get("snapshot_period_s", 60))
        # [F3] próg świeżości poleceń (stale_command, kontrakt §4.6)
        self.max_cmd_age_s = float((cfg.get("validation", {}) or {}).get("max_cmd_age_s", 30))
        ls = cfg.get("lockstep", {}) or {}
        self.lockstep = bool(ls.get("enabled", False))
        self.lockstep_agents = list(ls.get("agents", []))
        self.lockstep_timeout = float(ls.get("timeout_ms", 3000)) / 1000.0
        self.startup_wait = float(ls.get("startup_wait_s", 30))
        self.exit_on_end = exit_on_end
        self.inbox: queue.Queue = queue.Queue()
        self.online_agents: set[str] = set()
        self.acks: dict[str, dict] = {}       # agent_id -> {tick, cmds}
        self.cmd_buffer: list = []
        self.cmd_arrivals = 0
        self.state = "idle"
        self.run: Run | None = None
        self.host, self.port = host, port
        self.client = make_client(f"sim-core-{os.getpid()}", "sim")
        self.client.on_message = lambda c, u, m: self.inbox.put((m.topic, m.payload))
        self.client.on_connect = self._on_connect
        self.wall_anchor = 0.0
        self.sim_anchor = 0.0
        self._idgen = IdGen()

    # ------------------------------------------------------------------ MQTT
    def _on_connect(self, client, userdata, flags, rc, props=None):
        log.info("połączono z brokerem (rc=%s)", rc)
        p = self.pfx
        client.subscribe([(f"{p}/actuators/+/+/+/cmd", 1), (f"{p}/sim/control", 1), (f"{p}/sim/faults", 1),
                          (f"{p}/agents/heartbeat/+", 0), (f"{p}/agents/ack/+", 1)])

    def pub(self, topic: str, msg: dict, qos: int = 0, retain: bool = False):
        self.client.publish(topic, dumps(msg), qos=qos, retain=retain)

    def env(self, source_kind: str, source_id: str, zone_id, corr_id=None, **fields) -> dict:
        r = self.run
        return envelope(ts=r.sim_ts(), source_kind=source_kind, source_id=source_id, zone_id=zone_id,
                        house_id=self.house, msg_id=r.ids(), corr_id=corr_id, **fields)

    def sim_event(self, event: str, zone_id=None, **fields):
        """Zdarzenie na sim/events (+ GT)."""
        r = self.run
        msg = self.env("sim", "sim.core", zone_id, event=event, **fields)
        self.pub(f"{self.pfx}/sim/events", msg, qos=1)

    # ------------------------------------------------------------------ inbox
    def drain(self, block_s: float = 0.0):
        deadline = time.monotonic() + block_s
        while True:
            timeout = max(0.0, deadline - time.monotonic())
            try:
                topic, payload = self.inbox.get(timeout=timeout) if timeout > 0 else self.inbox.get_nowait()
            except queue.Empty:
                return
            self.dispatch(topic, payload)
            if block_s > 0:
                return

    def dispatch(self, topic: str, payload: bytes):
        p = self.pfx
        if topic.endswith("/cmd"):
            self.cmd_arrivals += 1
            src = None
            try:
                m = json.loads(payload)
                src = m.get("source", {}).get("id") if isinstance(m, dict) and isinstance(m.get("source"), dict) else None
            except Exception:
                pass
            self.cmd_buffer.append((src if isinstance(src, str) else "~", self.cmd_arrivals, topic, payload))
        elif topic == f"{p}/sim/control":
            self.on_control(payload)
        elif topic == f"{p}/sim/faults":
            self.on_fault_msg(payload)
        elif topic.startswith(f"{p}/agents/heartbeat/"):
            aid = topic.rsplit("/", 1)[-1]
            try:
                online = bool(json.loads(payload).get("online"))
            except Exception:
                return
            if online and aid not in self.online_agents:
                self.online_agents.add(aid)
                log.info("agent online: %s", aid)
            elif not online and aid in self.online_agents:
                self.online_agents.discard(aid)
                log.info("agent offline: %s", aid)
        elif topic.startswith(f"{p}/agents/ack/"):
            try:
                m = json.loads(payload)
                self.acks[m["source"]["id"]] = {"tick": int(m["tick"]), "cmds": int(m.get("cmds", 0))}
            except Exception:
                pass

    # ------------------------------------------------------------------ sterowanie
    def on_control(self, payload: bytes):
        r = self.cfg["run"]
        try:
            m = json.loads(payload)
            if not isinstance(m, dict):
                raise ValueError("ładunek nie jest obiektem JSON")
            if m.get("schema") != "homemind.v1" or m.get("house_id") != self.house:
                raise ValueError("zła koperta (schema / house_id)")
            cmd = m.get("command")
            if cmd not in CONTROL_COMMANDS:
                raise ValueError(f"nieznana komenda {cmd}")
            speed = None
            if m.get("speed") is not None:
                speed = _number(m["speed"], "speed")
                if not (1 <= speed <= 120):
                    raise ValueError("speed poza 1…120")
            elif cmd == "set_speed":
                raise ValueError("set_speed wymaga speed")
            seed = m.get("seed", r.get("seed", 42))
            if isinstance(seed, bool) or not isinstance(seed, int):
                if isinstance(seed, float) and seed.is_integer():
                    seed = int(seed)
                else:
                    raise ValueError("seed musi być liczbą całkowitą")
            for k in ("run_id", "scenario_id", "variant"):
                if m.get(k) is not None and not (isinstance(m[k], str) and m[k]):
                    raise ValueError(f"{k} musi być niepustym napisem")
            if m.get("run_id") is not None and ("/" in m["run_id"] or m["run_id"].startswith(".")):
                raise ValueError("run_id nie może zawierać '/' ani zaczynać się od '.'")
        except ValueError as e:
            log.warning("odrzucone sim/control: %s", e)
            if self.run:
                self.sim_event("control_rejected", reason=str(e))
            return
        log.info("sim/control: %s", cmd)
        if cmd in ("start", "load"):
            if speed is not None:
                self.speed = speed
            if self.run and self.state in ("running", "paused"):
                self.end_run("restarted")
            scenario = m.get("scenario_id") or r.get("scenario_id", "S1")
            variant = m.get("variant") or r.get("variant", "classic")
            run_id = m.get("run_id") or self.unique_run_id(f"{scenario.lower()}-{variant}-seed{seed}")
            self.start_run(seed, run_id, scenario, variant, start=(cmd == "start"))
        elif cmd == "pause" and self.state == "running":
            self.state = "paused"
            self.publish_clock()
        elif cmd == "resume" and self.state in ("paused", "loaded"):
            first = self.state == "loaded"
            self.state = "running"
            if first:  # przebieg załadowany przez `load`: domykamy takt 0 jak w start_run
                if self.lockstep:
                    self.wait_acks(0)
                self.apply_commands()
            self.reanchor()
            self.publish_clock()  # §8.5: sim/clock przy każdej zmianie stanu (także wznowienie)
        elif cmd == "stop" and self.run and self.state in ("running", "paused", "loaded"):
            self.end_run("stopped")
        elif cmd == "set_speed":
            sp = speed
            self.speed = sp
            self.reanchor()
            if self.run:
                self.sim_event("speed_changed", speed=sp)
                self.publish_clock()  # wizualizator od razu widzi nową prędkość

    def on_fault_msg(self, payload: bytes):
        r = self.run
        if r is None:
            return
        try:
            m = json.loads(payload)
            if m.get("schema") != "homemind.v1" or m.get("house_id") != self.house:
                raise FaultError("zła koperta")
            ftype = m["fault_type"]
            active = bool(m["active"])
            devs = m.get("device_ids")
            if active:
                f = make_fault(ftype, devs, m.get("params"), t_from=r.world.t, origin="mqtt",
                               fid=f"mqtt:{ftype}:{','.join(sorted(devs))}")
                r.faults.add(f)
                r._fault_state[f.fid] = True
                r.gt.write(r.sim_ts(), "fault", action="activated", **f.describe())
                self.sim_event("fault_activated", **f.describe())
                self.publish_clock()
            else:
                gone = r.faults.remove(ftype, devs)
                for f in gone:
                    r._fault_state.pop(f.fid, None)
                    r.gt.write(r.sim_ts(), "fault", action="deactivated", **f.describe())
                    self.sim_event("fault_deactivated", **f.describe())
                self.publish_clock()
        except (FaultError, KeyError, TypeError, ValueError) as e:
            log.warning("odrzucone sim/faults: %s", e)
            r.gt.write(r.sim_ts(), "fault", action="rejected", reason=str(e))
            self.sim_event("fault_rejected", reason=str(e))

    # ------------------------------------------------------------------ przebieg
    def start_run(self, seed, run_id, scenario_id, variant, start=True):
        if self.lockstep:
            self.wait_for_agents()
        self.run = Run(self, seed, run_id, scenario_id, variant)
        self.cmd_buffer.clear()
        self.acks.clear()  # potwierdzenia z poprzedniego przebiegu nie mogą zamknąć taktu nowego
        log.info("przebieg %s (seed=%s, scenariusz=%s, wariant=%s)", run_id, seed, scenario_id, variant)
        r = self.run
        r.gt.write(r.sim_ts(), "lockstep", enabled=self.lockstep, agents=sorted(self.lockstep_agents))
        # stan początkowy aktuatorów (retained)
        for dev_id, a in ACTUATORS.items():
            self.publish_state(dev_id, corr_id=None, accepted=True, reason=None)
        self.publish_weather()
        self.publish_contacts(force=True)
        self.snapshot()
        self.sim_event("run_started", run_id=run_id, scenario_id=scenario_id, variant=variant, seed=r.seed)
        self.state = "running" if start else "loaded"
        self.publish_time()
        self.publish_clock()
        if start:
            # takt 0 jest momentem decyzji jak każdy inny: czekamy na agentów i wykonujemy ich
            # polecenia przy t=0, zanim ruszy czas (inaczej trafiłyby do losowego taktu)
            if self.lockstep:
                self.wait_acks(0)
            self.apply_commands()
        self.reanchor()

    def unique_run_id(self, base: str) -> str:
        out = self.cfg.get("output", {}).get("dir", "runs")
        rid, n = base, 1
        while os.path.exists(os.path.join(out, rid)):
            n += 1
            rid = f"{base}-r{n}"
        return rid

    def wait_for_agents(self):
        missing = [a for a in self.lockstep_agents if a not in self.online_agents]
        if not missing:
            return
        log.info("lockstep: czekam na agentów %s (max %.0f s)", missing, self.startup_wait)
        deadline = time.monotonic() + self.startup_wait
        while time.monotonic() < deadline:
            self.drain(block_s=0.2)
            if all(a in self.online_agents for a in self.lockstep_agents):
                return
        log.warning("lockstep: brak agentów %s — start bez nich",
                    [a for a in self.lockstep_agents if a not in self.online_agents])

    def end_run(self, reason: str):
        r = self.run
        if r is None:
            return
        self.apply_commands()
        self.snapshot()
        r.gt.write(r.sim_ts(), "run_end", reason=reason, counters=r.counters,
                   reject_reasons=dict(sorted(r.reject_reasons.items())),
                   fault_stats=dict(sorted(r.faults.stats.items())),
                   energy_heat_kwh_cum=round(r.world.energy_kwh, 5))
        r.gt.close()
        self.sim_event("run_finished", run_id=r.run_id, reason=reason)
        self.state = "finished"
        self.publish_clock()
        log.info("koniec przebiegu %s (%s): %s", r.run_id, reason, r.counters)

    def reanchor(self):
        self.wall_anchor = time.monotonic()
        self.sim_anchor = self.run.world.t if self.run else 0.0

    # ------------------------------------------------------------------ publikacje
    def publish_state(self, dev_id: str, corr_id, accepted: bool, reason, detail=None, field=None):
        r = self.run
        a = ACTUATORS[dev_id]
        st = {k: v for k, v in r.world.act[dev_id].items()}
        msg = self.env("actuator", dev_id, a.zone, corr_id=corr_id, actuator_type=a.actuator_type,
                       device_id=dev_id, accepted=accepted, reason=reason, state=st)
        if not accepted:
            msg["field"] = field
        if detail:
            msg["detail"] = detail
        self.pub(actuator_topic(self.house, a.zone, a.actuator_type, dev_id, "state"), msg, qos=1, retain=a.retained)
        return msg

    def publish_time(self):
        r = self.run
        loc = r.world.local()
        msg = self.env("sim", "sim.clock", None, sim_time=r.sim_ts(), local_time=loc.isoformat(timespec="seconds"),
                       tz="Europe/Warsaw", day_type="weekend" if loc.weekday() >= 5 else "weekday",
                       period=period_of(loc), speed=self.speed if self.speed > 0 else None,
                       tick=int(r.world.t), decision_period_s=self.decision_period)
        self.pub(f"{self.pfx}/context/time", msg, qos=1, retain=True)

    def publish_clock(self):
        r = self.run
        if r is None:
            return
        msg = self.env("sim", "sim.clock", None, sim_time=r.sim_ts(), tick=int(r.world.t), state=self.state,
                       speed=self.speed, run_id=r.run_id, scenario_id=r.scenario_id, variant=r.variant,
                       seed=r.seed, duration_s=self.cfg["run"].get("duration_s"),
                       active_faults=[f.describe() for f in r.faults.faults if f.active(r.world.t)])
        self.pub(f"{self.pfx}/sim/clock", msg, qos=0, retain=True)

    def publish_weather(self):
        r = self.run
        msg = self.env("sim", "sim.weather", "outdoor", quality="good", **r.world.weather)
        self.pub(f"{self.pfx}/context/weather", msg, qos=1, retain=True)

    def publish_sensor(self, s, fields: dict, numeric: bool):
        r = self.run
        t = r.world.t
        msg = self.env("sensor", s.device_id, s.zone, sensor_type=s.sensor_type, **fields)
        msg.setdefault("quality", "good")
        msg.setdefault("uncertainty", None)
        msg["delay_ms"] = 0
        msg, delay, _tags = r.faults.process_sample(t, s.device_id, msg, numeric)
        if msg is None:
            return
        if numeric and msg.get("value") is not None:
            v = msg["value"]
            if s.resolution:
                v = round(round(v / s.resolution) * s.resolution, 3)
                if s.resolution >= 1:
                    v = int(v)
            v = max(s.lo, min(s.hi, v))
            msg["value"] = v
        topic = sensor_topic(self.house, s.zone, s.sensor_type, s.device_id)
        if delay > 0:
            r._dseq += 1
            heapq.heappush(r.delayed, (t + delay, r._dseq, topic, dumps(msg), s.qos, s.retained))
        else:
            self.client.publish(topic, dumps(msg), qos=s.qos, retain=s.retained)
        r.counters["sensor_msgs"] += 1

    def release_delayed(self):
        r = self.run
        while r.delayed and r.delayed[0][0] <= r.world.t:
            _, _, topic, payload, qos, retain = heapq.heappop(r.delayed)
            self.client.publish(topic, payload, qos=qos, retain=retain)

    def publish_contacts(self, force=False):
        r = self.run
        w = r.world
        for dev, val in sorted(w.contacts.items()):
            if force or r.last_contacts.get(dev) != val or int(w.t) % 60 == 0:
                self.publish_sensor(SENSORS[dev], {"value": val, "uncertainty": None}, numeric=False)
        r.last_contacts = dict(w.contacts)

    def publish_sensors(self):
        r = self.run
        w = r.world
        t = int(w.t)
        rs = w.rng["sensors"]
        occ = w.occupants()
        for dev_id, s in SENSORS.items():
            if s.sensor_type in ("contact", "voice_text"):
                continue
            if s.sensor_type == "temperature" and t % int(s.period_s) == 0:
                true = w.weather["temp_c"] if s.zone == "outdoor" else w.temp[s.zone]
                self.publish_sensor(s, {"value": true + rs.gauss(0, 0.05), "unit": "Cel", "uncertainty": 0.1}, True)
            elif s.sensor_type == "illuminance" and t % int(s.period_s) == 0:
                true = w.true_lux(s.zone)
                v = max(0.0, true * (1 + rs.gauss(0, 0.03)) + rs.gauss(0, 1.0))
                self.publish_sensor(s, {"value": v, "unit": "lx", "uncertainty": round(0.03 * true + 1, 1)}, True)
            elif s.sensor_type == "occupancy" and t % 2 == 0:
                people = occ[s.zone]
                truth = bool(people)
                asleep = truth and all(not w.res[p]["awake"] for p in people)
                u1, u2 = rs.random(), rs.random()
                detected = (u1 < (0.92 if asleep else 0.97)) if truth else (u1 < 0.01)
                conf = (0.70 + 0.25 * u2) if detected == truth else (0.30 + 0.19 * u2)
                self.publish_sensor(s, {"value": detected, "confidence": round(conf, 2),
                                        "quality": "good" if conf >= 0.5 else "uncertain"}, False)
            elif s.sensor_type == "motion" and t % 2 == 0:
                people = occ[s.zone]
                awake = any(w.res[p]["awake"] for p in people)
                u = rs.random()
                active = (u < 0.6) if awake else ((u < 0.03) if people else False)
                prev = r.motion[s.zone]
                r.motion[s.zone] = active
                if active != prev:
                    self.publish_sensor(s, {"value": active, "edge": "rising" if active else "falling"}, False)
                elif active:
                    self.publish_sensor(s, {"value": True, "edge": "level"}, False)

    # ------------------------------------------------------------------ GT
    def snapshot(self):
        r = self.run
        snap = r.world.snapshot()
        active = sorted(f.fid for f in r.faults.faults if f.active(r.world.t))
        r.gt.write(r.sim_ts(), "snapshot", t_s=int(r.world.t), active_faults=active,
                   fault_stats=dict(sorted(r.faults.stats.items())), **snap)
        r.gt.flush()  # przy twardym zatrzymaniu procesu tracimy najwyżej ostatni okres migawki
        p = self.pfx
        self.pub(f"{p}/sim/ground_truth/thermal",
                 self.env("sim", "sim.thermal", None, temp_c=snap["temp_c"], power_heat_w=snap["power_heat_w"],
                          energy_heat_kwh_cum=snap["energy_heat_kwh_cum"]), qos=0, retain=True)
        self.publish_gt_occupancy()

    def publish_gt_occupancy(self):
        r = self.run
        self.pub(f"{self.pfx}/sim/ground_truth/occupancy",
                 self.env("sim", "sim.core", None, zones=r.world.occupants()), qos=1, retain=True)

    def check_fault_windows(self):
        """Zapis włączenia / wyłączenia zakłóceń z konfiguracji (okna from/until)."""
        r = self.run
        for f in r.faults.faults:
            now = f.active(r.world.t)
            if r._fault_state.get(f.fid) != now:
                r._fault_state[f.fid] = now
                action = "activated" if now else "deactivated"
                r.gt.write(r.sim_ts(), "fault", action=action, **f.describe())
                self.sim_event(f"fault_{action}", **f.describe())
                self.publish_clock()

    # ------------------------------------------------------------------ polecenia
    def apply_commands(self):
        r = self.run
        if not self.cmd_buffer:
            return
        batch = sorted(self.cmd_buffer, key=lambda x: (x[0], x[1]))
        self.cmd_buffer = []
        for _src, _idx, topic, payload in batch:
            self.handle_cmd(topic, payload)

    def handle_cmd(self, topic: str, payload: bytes):
        r = self.run
        w = r.world
        chk = validate_cmd(topic, payload, self.house, w.now(), self.max_cmd_age_s)
        r.counters["cmd_total"] += 1
        msg = chk.msg if isinstance(chk.msg, dict) else {}
        src = msg.get("source", {}).get("id") if isinstance(msg.get("source"), dict) else None
        corr = msg.get("msg_id") if isinstance(msg.get("msg_id"), str) else None
        dev = chk.device_id
        gt = {"device_id": dev, "source_id": src,
              "params": msg.get("params") if isinstance(msg.get("params"), dict) else None}
        if isinstance(msg.get("reason"), str):      # [F3] uzasadnienie decyzji agenta
            gt["cmd_reason"] = msg["reason"][:300]
        if isinstance(msg.get("basis_ts"), str):
            gt["basis_ts"] = msg["basis_ts"]
        # idempotencja: ten sam msg_id nie wykonuje akcji drugi raz
        if chk.ok and corr in r.seen_cmds:
            prev = r.seen_cmds[corr]
            r.counters["cmd_duplicate"] += 1
            self.publish_state(dev, corr, prev["accepted"], prev["reason"], detail="duplicate msg_id: bez ponownego wykonania")
            r.gt.write(r.sim_ts(), "action", **gt, accepted=prev["accepted"], reason=prev["reason"], duplicate=True)
            return
        accepted, reason, detail, field = chk.ok, chk.reason, chk.detail, chk.field
        if chk.ok:
            mode = r.faults.actuator_failure(w.t, dev)
            if mode:
                accepted, reason, detail = False, "actuator_failed", f"zakłócenie actuator_fail ({mode})"
                w.act[dev]["reachable"] = False
            else:
                w.act[dev]["reachable"] = True
                w.apply_params(dev, chk.params)
        if accepted:
            r.counters["cmd_accepted"] += 1
        else:
            r.counters["cmd_rejected"] += 1
            r.reject_reasons[reason] = r.reject_reasons.get(reason, 0) + 1
        if corr and chk.ok:
            r.seen_cmds[corr] = {"accepted": accepted, "reason": reason}
        if dev in ACTUATORS:
            self.publish_state(dev, corr, accepted, reason, detail, field)
        elif dev is not None and topic.startswith(self.pfx + "/actuators/"):
            # nieznane urządzenie: odpowiedź na lustrzanym temacie /state, bez retained
            parts = topic.split("/")
            resp = self.env("sim", "sim.core", parts[4], corr_id=corr, actuator_type=parts[5], device_id=dev,
                            accepted=False, reason=reason, field=field, detail=detail, state=None)
            self.pub(topic[: -len("/cmd")] + "/state", resp, qos=1, retain=False)
        r.gt.write(r.sim_ts(), "action", **gt, accepted=accepted, reason=reason, field=field, detail=detail,
                   state_after=dict(w.act[dev]) if dev in ACTUATORS else None)

    # ------------------------------------------------------------------ lockstep
    def wait_acks(self, tick: int):
        agents = [a for a in self.lockstep_agents if a in self.online_agents]
        if not agents:
            return
        deadline = time.monotonic() + self.lockstep_timeout
        while True:
            self.drain()
            done = all(self.acks.get(a, {}).get("tick") == tick for a in agents)
            expected = sum(self.acks.get(a, {}).get("cmds", 0) for a in agents) if done else None
            if done and len(self.cmd_buffer) >= expected:
                return
            if time.monotonic() > deadline:
                r = self.run
                r.counters["lockstep_timeouts"] += 1
                r.gt.write(r.sim_ts(), "lockstep_timeout", tick=tick,
                           missing=[a for a in agents if self.acks.get(a, {}).get("tick") != tick])
                log.warning("lockstep: timeout na takcie %s", tick)
                return
            self.drain(block_s=0.05)

    # ------------------------------------------------------------------ pętla
    def tick(self):
        r = self.run
        w = r.world
        events = w.step(self.tick_s)
        t = int(w.t)
        for ev in events:
            internal = ev.pop("internal", False)
            r.gt.write(r.sim_ts(), "event", **ev)
            kind = ev["event"]
            if kind == "voice_command":
                if isinstance(ev.get("expect"), dict):
                    # [F3] intencja referencyjna (sędzia ISR, kontrakt §8.4) — tylko dla eval/viz (ACL)
                    exp = ev["expect"]
                    self.pub(f"{self.pfx}/sim/ground_truth/intent",
                             self.env("sim", "sim.script", None, text=ev.get("text"),
                                      expected_intent=exp.get("intent"),
                                      expected_actions=exp.get("actions", []),
                                      forbidden_devices=exp.get("forbidden", [])), qos=1)
                s = SENSORS["voice.hallway.01"]
                self.publish_sensor(s, {"text": ev["text"], "lang": ev.get("lang", "pl"),
                                        "resident_id": ev.get("resident_id", "unknown"),
                                        "resident_confidence": ev.get("resident_confidence", 0.7),
                                        "stt_confidence": ev.get("stt_confidence", 0.9)}, False)
            zone = None
            if ev.get("device_id") in SENSORS:
                zone = SENSORS[ev["device_id"]].zone
            self.sim_event(kind, zone_id=zone, **{k: v for k, v in ev.items() if k != "event"})
        self.check_fault_windows()
        self.publish_contacts()
        self.publish_sensors()
        self.release_delayed()
        if t % 60 == 0:
            self.publish_weather()
        occ = w.occupants()
        if occ != r.last_occ:
            r.last_occ = occ
            r.gt.write(r.sim_ts(), "occupancy", zones=occ)
            self.publish_gt_occupancy()
        if t % self.snapshot_period == 0:
            self.snapshot()
        if t % self.decision_period == 0:
            self.publish_time()
            self.publish_clock()
            if self.lockstep:
                self.wait_acks(t)
        self.apply_commands()

    def pace(self):
        if self.speed <= 0:
            return
        r = self.run
        target = self.wall_anchor + (r.world.t - self.sim_anchor) / self.speed
        while True:
            now = time.monotonic()
            if now >= target:
                return
            self.drain(block_s=min(0.05, target - now))
            if self.state != "running":
                return

    def serve(self):
        # docker compose stop / kill wysyła SIGTERM: kończymy jak przy Ctrl+C (zapis run_end, zamknięcie logu GT).
        # Python jako PID 1 w kontenerze bez własnej obsługi ignorowałby SIGTERM aż do SIGKILL.
        signal.signal(signal.SIGTERM, _raise_interrupt)
        connect_retry(self.client, self.host, self.port, log=log)
        self.client.loop_start()
        time.sleep(0.5)
        self.drain()
        r = self.cfg["run"]
        if r.get("autostart", True):
            seed = int(r.get("seed", 42))
            scen = r.get("scenario_id", "S1")
            var = r.get("variant", "classic")
            self.start_run(seed, r.get("run_id") or f"{scen.lower()}-{var}-seed{seed}", scen, var)
        duration = float(r.get("duration_s") or 0)
        try:
            while True:
                if self.state != "running":
                    if self.state == "finished" and self.exit_on_end:
                        break
                    self.drain(block_s=0.1)
                    continue
                self.drain()
                if self.state != "running":
                    continue
                self.tick()
                if duration and self.run.world.t >= duration:
                    self.end_run("completed")
                    continue
                self.pace()
        except KeyboardInterrupt:
            log.info("przerwano")
            if self.run and self.state in ("running", "paused"):
                self.end_run("interrupted")
        finally:
            time.sleep(0.5)
            self.client.loop_stop()
            self.client.disconnect()
