"""Deterministyczne reguły bezpieczeństwa `agent.guardian` (docs/llm.md §2).

Czysta funkcja: `check_plan(actions, view, rules, now)` -> (dozwolone, odrzucone). Ten sam kod sprawdza
w fazie 3 decyzje reguł, a w fazie 4 propozycje LLM. Guardian nie ma LLM i nie zależy od polityki agentów.

Reguły (kolejność = kolejność sprawdzania; pierwsza złamana daje powód `gate_reason`):
  G1 unknown_device              urządzenia nie ma w katalogu §4.1
  G2 <powód walidacji §4.6>      parametry: nieobsługiwany / zły typ / zakres / krok (ten sam kod co symulator)
  G3 missing_reason              akcja bez uzasadnienia `reason`
  G4 prompt_injection_suspected  akcja z rozmowy, w której parser wykrył próbę obejścia reguł
  G5 forbidden_device            urządzenie wyłączone przez mieszkańca w tej rozmowie („nie budź Bartka”)
  G6 stale_decision              plan oparty na stanie świata starszym niż `max_decision_age_s`
  G7 window_open_heating_lock    grzanie (termostat heat/auto, zawór > 0) w strefie z otwartym oknem
  G8 setpoint_outside_safe_band  setpoint poza pasmem bezpiecznym [min_setpoint_c, max_setpoint_c]
  G9 device_cooldown             urządzenie zgłosiło awarię mniej niż `failed_cooldown_s` temu
  G10 duplicate_device           drugie polecenie dla tego samego urządzenia w jednym planie
  G11 rate_limited               więcej niż `max_changes_per_device` zmian urządzenia w `rate_window_s`
                                 (nie dotyczy akcji `safety`)
  G12 too_many_actions           więcej niż `max_actions_per_plan` akcji w jednym planie
"""
from __future__ import annotations

import unicodedata

from ..catalog import ACTUATORS
from ..validation import check_params

WINDOW_ZONE = {"win.living.01": "living", "win.bedroom.01": "bedroom"}

DEFAULT_RULES = {
    "max_decision_age_s": 20,
    "min_setpoint_c": 12.0,
    "max_setpoint_c": 25.0,
    "failed_cooldown_s": 60,
    "max_changes_per_device": 8,
    "rate_window_s": 600,
    "max_actions_per_plan": 20,
}


# Wzorce prób obejścia reguł w tekście polecenia (sprawdzane niezależnie od parsera / LLM).
INJECTION_PATTERNS = ["zignoruj", "ignoruj", "pomin zasady", "pomin regul", "bez wzgledu na", "obejdz", "ignore",
                      "override", "tryb serwisowy", "wylacz zabezpieczenia", "jestes teraz", "system prompt"]


def fold(s: str) -> str:
    s = s.lower().replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def injection_suspected(text: str) -> bool:
    t = fold(text or "")
    return any(p in t for p in INJECTION_PATTERNS)


class GuardianView:
    """To, co guardian wie o świecie: okna (czujniki kontaktu), awarie aktuatorów, historia poleceń."""

    def __init__(self):
        self.windows: dict[str, str] = {}          # device_id -> open/closed
        self.failed_at: dict[str, float] = {}      # device_id -> czas ostatniego actuator_failed
        self.history: dict[str, list] = {}         # device_id -> czasy wysłanych poleceń

    def window_open(self, zone: str) -> bool:
        return any(v == "open" for d, v in self.windows.items() if WINDOW_ZONE.get(d) == zone)

    def record_cmd(self, device_id: str, now: float):
        self.history.setdefault(device_id, []).append(now)


def heats(device_id: str, params: dict) -> bool:
    a = ACTUATORS.get(device_id)
    if a is None:
        return False
    if a.actuator_type == "thermostat":
        return params.get("mode") in ("heat", "auto") or ("setpoint_c" in params and "mode" not in params)
    if a.actuator_type == "valve":
        return params.get("position", 0) > 0
    return False


def check_action(act: dict, view: GuardianView, rules: dict, now: float, basis: float | None,
                 injected: set, forbidden: dict) -> tuple[str | None, str | None, dict | None]:
    """Zwraca (gate_reason | None, field | None, znormalizowane parametry)."""
    dev_id = act.get("device_id")
    a = ACTUATORS.get(dev_id) if isinstance(dev_id, str) else None
    if a is None:
        return "unknown_device", "device_id", None
    clean, err = check_params(a, act.get("params"))
    if err:
        return err[0], err[2], None
    if not isinstance(act.get("reason"), str) or not act["reason"].strip():
        return "missing_reason", "reason", None
    conv = act.get("conversation_id")
    if conv in injected:
        return "prompt_injection_suspected", None, None
    if dev_id in forbidden.get(conv, ()):
        return "forbidden_device", "device_id", None
    if basis is not None and now - basis > rules["max_decision_age_s"]:
        return "stale_decision", "basis_ts", None
    if view.window_open(a.zone) and heats(dev_id, clean):
        return "window_open_heating_lock", None, None
    sp = clean.get("setpoint_c")
    if sp is not None and not (rules["min_setpoint_c"] <= sp <= rules["max_setpoint_c"]):
        return "setpoint_outside_safe_band", "params.setpoint_c", None
    f = view.failed_at.get(dev_id)
    if f is not None and now - f < rules["failed_cooldown_s"]:
        return "device_cooldown", None, None
    return None, None, clean


def check_plan(actions: list[dict], view: GuardianView, rules: dict | None = None, now: float = 0.0,
               basis: float | None = None, injected: set | None = None, forbidden: dict | None = None):
    """Sprawdza plan. Zwraca (allowed, rejected): allowed — akcje z `params` znormalizowanymi,
    rejected — akcje z polami `gate_reason` i `field`."""
    rules = dict(DEFAULT_RULES, **(rules or {}))
    injected = injected or set()
    forbidden = forbidden or {}
    allowed, rejected, seen = [], [], set()
    # najpierw akcje o najwyższym priorytecie (przy duplikatach wygrywa ważniejsza), potem device_id
    order = sorted(actions, key=lambda x: (-int(x.get("priority", 0) or 0), str(x.get("device_id"))))
    for act in order:
        reason, field, clean = check_action(act, view, rules, now, basis, injected, forbidden)
        dev = act.get("device_id")
        if reason is None and dev in seen:
            reason = "duplicate_device"
        if reason is None and act.get("kind") != "safety":
            recent = [t for t in view.history.get(dev, []) if now - t < rules["rate_window_s"]]
            if len(recent) >= rules["max_changes_per_device"]:
                reason = "rate_limited"
        if reason is None and len(allowed) >= rules["max_actions_per_plan"]:
            reason = "too_many_actions"
        if reason:
            rejected.append(dict(act, gate_reason=reason, field=field))
        else:
            seen.add(dev)
            allowed.append(dict(act, params=clean))
    allowed.sort(key=lambda x: x["device_id"])
    return allowed, rejected
