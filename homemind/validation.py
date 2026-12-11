"""Walidacja poleceń aktuatorów po stronie symulatora.

Symulator nie ufa agentom: każde /cmd jest sprawdzane tutaj, zanim zmieni stan świata.
Zwracany powód (`reason`) trafia do odpowiedzi na /state z "accepted": false.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime

from . import SCHEMA
from .catalog import ACTUATORS, Param
from .common import parse_iso

ALLOWED_SOURCE_KINDS = {"agent", "user", "eval"}

# Zamknięta lista powodów odrzucenia (kontrakt §4.6, [F2]).
REASONS = [
    "invalid_json",        # ładunek nie jest poprawnym obiektem JSON
    "schema_violation",    # brak pola koperty / zły typ / schema != homemind.v1
    "house_mismatch",      # house_id w ładunku != segment tematu
    "topic_mismatch",      # device_id / zone_id / actuator_type niezgodne z tematem
    "unauthorized_source", # source.kind spoza {agent, user, eval}
    "unknown_device",      # urządzenie spoza katalogu §4.1 [F2]
    "unsupported_param",   # parametr nieobsługiwany przez dany typ urządzenia
    "invalid_value",       # zły typ wartości albo wartość spoza listy (enum)
    "range_violation",     # wartość poza zakresem
    "step_violation",      # wartość niezgodna z krokiem (np. 0,5 °C, 50 K)
    "deadline_expired",    # deadline_ts już minął (czas symulowany)
    "actuator_failed",     # aktuator w awarii (zakłócenie actuator_fail)
]

ENVELOPE = {
    "schema": str,
    "msg_id": str,
    "ts": str,
    "corr_id": (str, type(None)),
    "source": dict,
    "zone_id": (str, type(None)),
    "house_id": str,
}


@dataclass
class CmdCheck:
    ok: bool
    reason: str | None
    detail: str | None
    device_id: str | None        # z tematu
    msg: dict | None             # sparsowany ładunek (jeśli JSON poprawny)
    params: dict | None = None   # znormalizowane parametry (jeśli ok)

    @property
    def msg_id(self):
        return self.msg.get("msg_id") if isinstance(self.msg, dict) else None


def parse_cmd_topic(topic: str):
    """homemind/v1/{house}/actuators/{zone}/{type}/{device}/cmd -> (house, zone, type, device)."""
    p = topic.split("/")
    if len(p) != 8 or p[0] != "homemind" or p[1] != "v1" or p[3] != "actuators" or p[7] != "cmd":
        return None
    return p[2], p[4], p[5], p[6]


def _check_param(name: str, spec: Param, v):
    if spec.kind == "bool":
        if not isinstance(v, bool):
            return "invalid_value", f"{name} musi być bool"
        return None
    if spec.kind == "enum":
        if v not in spec.choices:
            return "invalid_value", f"{name} ∉ {list(spec.choices)}"
        return None
    if spec.kind == "text":
        if not isinstance(v, str):
            return "invalid_value", f"{name} musi być tekstem"
        if not (spec.lo <= len(v) <= spec.hi):
            return "range_violation", f"{name}: długość {len(v)} poza {int(spec.lo)}…{int(spec.hi)}"
        return None
    # liczby
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)):
        return "invalid_value", f"{name} musi być liczbą"
    if spec.kind == "int" and not (isinstance(v, int) or float(v).is_integer()):
        return "invalid_value", f"{name} musi być liczbą całkowitą"
    if v < spec.lo or v > spec.hi:
        return "range_violation", f"{name}={v} poza zakresem {spec.lo}…{spec.hi}"
    if spec.step:
        k = (v - spec.lo) / spec.step
        if abs(k - round(k)) > 1e-9:
            return "step_violation", f"{name}={v} niezgodne z krokiem {spec.step}"
    return None


def validate_cmd(topic: str, payload: bytes, house_id: str, sim_now: datetime) -> CmdCheck:
    parsed = parse_cmd_topic(topic)
    t_house, t_zone, t_type, t_dev = parsed if parsed else (None, None, None, None)

    def fail(reason, detail, msg=None):
        return CmdCheck(False, reason, detail, t_dev, msg)

    # 1. JSON
    try:
        msg = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return fail("invalid_json", f"niepoprawny JSON: {e.__class__.__name__}")
    if not isinstance(msg, dict):
        return fail("invalid_json", "ładunek nie jest obiektem JSON")

    # 2. temat i urządzenie
    if parsed is None or t_house != house_id:
        return fail("house_mismatch", "temat spoza prefiksu domu", msg)
    dev = ACTUATORS.get(t_dev)
    if dev is None:
        return fail("unknown_device", f"brak urządzenia {t_dev} w katalogu [F2]", msg)

    # 3. koperta
    for k, typ in ENVELOPE.items():
        if k not in msg:
            return fail("schema_violation", f"brak pola {k}", msg)
        if not isinstance(msg[k], typ):
            return fail("schema_violation", f"zły typ pola {k}", msg)
    if msg["schema"] != SCHEMA:
        return fail("schema_violation", f"schema != {SCHEMA}", msg)
    src = msg["source"]
    if not isinstance(src.get("kind"), str) or not isinstance(src.get("id"), str):
        return fail("schema_violation", "source.kind/source.id", msg)
    try:
        parse_iso(msg["ts"])
    except ValueError:
        return fail("schema_violation", "ts nie jest ISO-8601", msg)
    if msg["house_id"] != house_id:
        return fail("house_mismatch", f"house_id={msg['house_id']}", msg)
    if src["kind"] not in ALLOWED_SOURCE_KINDS:
        return fail("unauthorized_source", f"source.kind={src['kind']}", msg)

    # 4. zgodność ładunku z tematem
    if t_zone != dev.zone or t_type != dev.actuator_type:
        return fail("topic_mismatch", "strefa/typ w temacie niezgodne z katalogiem", msg)
    if msg.get("device_id") != dev.device_id:
        return fail("topic_mismatch", "device_id w ładunku != temat", msg)
    if msg.get("actuator_type") != dev.actuator_type:
        return fail("topic_mismatch", "actuator_type w ładunku != temat", msg)
    if msg["zone_id"] != dev.zone:
        return fail("topic_mismatch", "zone_id w ładunku != temat", msg)

    # 5. termin
    if "deadline_ts" in msg and msg["deadline_ts"] is not None:
        try:
            if parse_iso(msg["deadline_ts"]) < sim_now:
                return fail("deadline_expired", "deadline_ts < czas symulacji", msg)
        except (ValueError, TypeError, AttributeError):
            return fail("schema_violation", "deadline_ts nie jest ISO-8601", msg)

    # 6. parametry
    params = msg.get("params")
    if not isinstance(params, dict) or not params:
        return fail("schema_violation", "params musi być niepustym obiektem", msg)
    clean = {}
    for name, v in params.items():
        spec = dev.params.get(name)
        if spec is None:
            return fail("unsupported_param", f"{dev.actuator_type} nie obsługuje '{name}'", msg)
        err = _check_param(name, spec, v)
        if err:
            return fail(err[0], err[1], msg)
        clean[name] = int(v) if spec.kind == "int" else (float(v) if spec.kind == "number" else v)
    if dev.actuator_type == "speaker" and "say" not in clean:
        return fail("schema_violation", "speaker wymaga 'say'", msg)
    return CmdCheck(True, None, None, t_dev, msg, clean)
