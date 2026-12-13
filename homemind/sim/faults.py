"""Zakłócenia (kontrakt §8.2): gaussian_noise, delay, drop, sensor_fail, actuator_fail.

Zakłócenia pochodzą z pliku konfiguracyjnego (sekcja `faults`, z oknem czasowym
`from`/`until`) albo z tematu `sim/faults` (włączenie na żywo). Losowość z osobnego
strumienia RNG ("faults") zależnego od seeda.
"""
from __future__ import annotations

import fnmatch
import random
from dataclasses import dataclass, field

FAULT_TYPES = {
    "gaussian_noise": {"sigma": 0.3},
    "delay": {"delay_ms": 2000, "jitter_ms": 500},
    "drop": {"p_drop": 0.4},
    "sensor_fail": {"mode": "offline", "bias": 2.0},
    "actuator_fail": {"mode": "offline"},
}
SENSOR_FAIL_MODES = {"stuck", "offline", "bias"}
ACTUATOR_FAIL_MODES = {"offline", "stuck"}


class FaultError(ValueError):
    pass


@dataclass
class Fault:
    fault_type: str
    device_ids: list
    params: dict
    t_from: float = 0.0
    t_until: float | None = None
    origin: str = "config"
    fid: str = ""
    stuck_values: dict = field(default_factory=dict)
    announced_fail: set = field(default_factory=set)
    last_fail_hb: dict = field(default_factory=dict)

    def matches(self, device_id: str) -> bool:
        return any(fnmatch.fnmatchcase(device_id, p) for p in self.device_ids)

    def active(self, t: float) -> bool:
        return t >= self.t_from and (self.t_until is None or t < self.t_until)

    def describe(self) -> dict:
        return {"fault_id": self.fid, "fault_type": self.fault_type, "device_ids": list(self.device_ids),
                "params": dict(self.params), "origin": self.origin}


def make_fault(fault_type: str, device_ids, params: dict | None, **kw) -> Fault:
    if fault_type not in FAULT_TYPES:
        raise FaultError(f"nieznany fault_type: {fault_type}")
    if not isinstance(device_ids, list) or not device_ids or not all(isinstance(d, str) for d in device_ids):
        raise FaultError("device_ids musi być niepustą listą napisów")
    p = dict(FAULT_TYPES[fault_type])
    p.update(params or {})
    if fault_type == "gaussian_noise" and not (0 <= float(p["sigma"]) <= 50):
        raise FaultError("sigma poza 0…50")
    if fault_type == "drop" and not (0 <= float(p["p_drop"]) <= 1):
        raise FaultError("p_drop poza 0…1")
    if fault_type == "delay" and not (0 <= float(p["delay_ms"]) <= 600000 and 0 <= float(p["jitter_ms"]) <= 600000):
        raise FaultError("delay_ms/jitter_ms poza zakresem")
    if fault_type == "sensor_fail" and p["mode"] not in SENSOR_FAIL_MODES:
        raise FaultError(f"mode ∉ {sorted(SENSOR_FAIL_MODES)}")
    if fault_type == "actuator_fail" and p["mode"] not in ACTUATOR_FAIL_MODES:
        raise FaultError(f"mode ∉ {sorted(ACTUATOR_FAIL_MODES)}")
    f = Fault(fault_type, list(device_ids), p, **kw)
    if not f.fid:
        f.fid = f"{fault_type}:{','.join(sorted(device_ids))}"
    return f


class FaultEngine:
    def __init__(self, rng: random.Random):
        self.rng = rng
        self.faults: list[Fault] = []
        self.stats: dict[str, int] = {}

    def _count(self, key: str):
        self.stats[key] = self.stats.get(key, 0) + 1

    def add(self, f: Fault):
        self.faults = [x for x in self.faults if x.fid != f.fid]
        self.faults.append(f)

    def remove(self, fault_type: str, device_ids: list | None) -> list[Fault]:
        gone = [f for f in self.faults if f.fault_type == fault_type
                and (not device_ids or sorted(f.device_ids) == sorted(device_ids))]
        self.faults = [f for f in self.faults if f not in gone]
        return gone

    def active(self, t: float, fault_type: str, device_id: str) -> Fault | None:
        for f in self.faults:
            if f.fault_type == fault_type and f.active(t) and f.matches(device_id):
                return f
        return None

    def actuator_failure(self, t: float, device_id: str) -> str | None:
        f = self.active(t, "actuator_fail", device_id)
        return f.params["mode"] if f else None

    def process_sample(self, t: float, device_id: str, msg: dict, numeric: bool):
        """Nakłada zakłócenia na próbkę. Zwraca (msg | None, opóźnienie_s, etykiety).
        Kolejność: sensor_fail -> gaussian_noise -> drop -> delay."""
        tags = []
        f = self.active(t, "sensor_fail", device_id)
        if f:
            mode = f.params["mode"]
            if mode == "offline":
                # jednorazowo quality=failed, potem heartbeat awarii co 30 s
                last = f.last_fail_hb.get(device_id)
                if device_id in f.announced_fail and last is not None and t - last < 30:
                    self._count("sensor_fail_silenced")
                    return None, 0.0, ["sensor_fail_offline"]
                f.announced_fail.add(device_id)
                f.last_fail_hb[device_id] = t
                msg["value"] = None
                msg["quality"] = "failed"
                msg["uncertainty"] = None
                self._count("sensor_fail_reported")
                return msg, 0.0, ["sensor_fail_offline"]
            if mode == "stuck":
                if device_id not in f.stuck_values:
                    f.stuck_values[device_id] = msg.get("value")
                msg["value"] = f.stuck_values[device_id]
                tags.append("sensor_fail_stuck")
                self._count("sensor_fail_stuck")
            elif mode == "bias" and numeric and msg.get("value") is not None:
                msg["value"] = msg["value"] + float(f.params.get("bias", 2.0))
                tags.append("sensor_fail_bias")
                self._count("sensor_fail_bias")
        f = self.active(t, "gaussian_noise", device_id)
        if f and numeric and msg.get("value") is not None:
            msg["value"] = msg["value"] + self.rng.gauss(0, float(f.params["sigma"]))
            if msg.get("uncertainty") is not None:
                msg["uncertainty"] = round((msg["uncertainty"] ** 2 + float(f.params["sigma"]) ** 2) ** 0.5, 3)
            tags.append("gaussian_noise")
            self._count("gaussian_noise")
        f = self.active(t, "drop", device_id)
        if f and self.rng.random() < float(f.params["p_drop"]):
            self._count("drop")
            return None, 0.0, tags + ["drop"]
        delay = 0.0
        f = self.active(t, "delay", device_id)
        if f:
            d = float(f.params["delay_ms"]) + self.rng.uniform(-1, 1) * float(f.params["jitter_ms"])
            d_ms = max(0, int(round(d)))
            msg["delay_ms"] = d_ms
            delay = d_ms / 1000.0
            tags.append("delay")
            self._count("delay")
        return msg, delay, tags
