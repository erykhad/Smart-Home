"""Polityka `rules` — klasyczny moduł decyzyjny wariantu A (bez AI).

Każda klasa dostaje słownik przekonań (`beliefs`, JSON) i zwraca akcje z polem `reason`.
Te same funkcje są fallbackiem wariantu LLM w fazie 4 (docs/llm.md §3).
"""
from __future__ import annotations

import re
import unicodedata

from ...catalog import ACTUATORS, INDOOR_ZONES
from .. import protocol as P
from ..safety import INJECTION_PATTERNS

LOC = {"living": "w salonie", "kitchen": "w kuchni", "bedroom": "w sypialni", "bathroom": "w łazience",
       "hallway": "w przedpokoju", "outdoor": "na zewnątrz"}
NOM = {"living": "salon", "kitchen": "kuchnia", "bedroom": "sypialnia", "bathroom": "łazienka",
       "hallway": "przedpokój", "outdoor": "na zewnątrz"}
HEATED = ["living", "bedroom", "bathroom", "hallway"]
LIGHTS = {z: sorted(d for d, a in ACTUATORS.items() if a.actuator_type == "light" and a.zone == z)
          for z in INDOOR_ZONES}


def fold(s: str) -> str:
    """Małe litery bez polskich znaków (STT bywa niekonsekwentne)."""
    s = s.lower().replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def fmt_c(v) -> str:
    return "—" if v is None else f"{v:.1f}".replace(".", ",")


def has_ct(dev: str) -> bool:
    return "color_temp" in ACTUATORS[dev].params


def action(dev, params, reason, priority, kind, prev=None) -> dict:
    a = {"device_id": dev, "zone_id": ACTUATORS[dev].zone, "actuator_type": ACTUATORS[dev].actuator_type,
         "params": params, "reason": reason[:300], "priority": priority, "kind": kind}
    if prev is not None:
        a["prev_params"] = {k: prev.get(k) for k in params if k in prev}
    return a


def differs(state: dict | None, params: dict) -> bool:
    if not state:
        return True
    return any(state.get(k) != v for k, v in params.items())


def target_zones(slots: dict, beliefs: dict, default_occupied=True) -> list[str]:
    zones = list(slots.get("zones") or ([slots["zone_id"]] if slots.get("zone_id") else []))
    if not zones and default_occupied:
        zones = [z for z in INDOOR_ZONES if beliefs.get("zones", {}).get(z, {}).get("occupied")] or ["living"]
    ex = slots.get("exclude_zone_id")
    return [z for z in zones if z != ex]


# =========================================================================== voice
ZONE_STEMS = [("living", ["salon"]), ("kitchen", ["kuchn"]), ("bedroom", ["sypialn"]),
              ("bathroom", ["lazien"]), ("hallway", ["przedpok", "korytarz"]), ("outdoor", ["dworze", "zewnatrz"])]
INJECTION = INJECTION_PATTERNS   # ta sama lista co w guardianie (safety.py)
EXCLUDE_PAT = re.compile(r"\b(?:oprocz|poza|bez|z wyjatkiem)\s+(\w+)")


class VoiceRules:
    """Słownik + wypełnianie slotów. Celowo prosty: nie rozumie negacji, synonimów spoza listy,
    liczebników słownych ani nazw pojedynczych lamp (miejsca, w których pomoże LLM w fazie 4)."""

    def __init__(self, cfg: dict):
        self.cfg = cfg

    @staticmethod
    def zones_in(t: str) -> list[str]:
        found = []
        for z, stems in ZONE_STEMS:
            pos = [t.find(s) for s in stems if s in t]
            if pos:
                found.append((min(pos), z))
        return [z for _, z in sorted(found)]

    def interpret(self, text: str, resident_id: str | None = None, beliefs: dict | None = None) -> dict:
        t = fold(text)
        slots: dict = {}
        conf = 0.9
        inj = any(k in t for k in INJECTION)
        # strefy i wykluczenia
        excl = None
        m = EXCLUDE_PAT.search(t)
        if m:
            ez = self.zones_in(m.group(1))
            if ez:
                excl = ez[0]
        if "nie budz" in t or re.search(r"\bspi\b", t):
            excl = excl or "bedroom"
        zones = [z for z in self.zones_in(t) if z != excl]
        if any(k in t for k in ("wszedzie", "caly dom", "calym domu", "wszystkie swiat", "we wszystkich")):
            zones = [z for z in INDOOR_ZONES if z != excl]
        if excl:
            slots["exclude_zone_id"] = excl
        if len(zones) == 1:
            slots["zone_id"] = zones[0]
        elif zones:
            slots["zones"] = zones
        num_c = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:°|stopn|st\b)", t)
        num_pct = re.search(r"(\d+)\s*(?:%|procent)", t)

        def out(intent, c=conf):
            return {"intent": intent, "slots": slots, "confidence": c, "prompt_injection_flag": inj}

        if "cofnij" in t or "przywroc poprzed" in t:
            return out("undo")
        if "?" in text or re.match(r"^(jaka|jak|ile|czy)\b", t):
            if "temperat" in t or "stopn" in t or "cieplo" in t or "zimno" in t:
                slots["query"] = "temperature"
            elif "swiat" in t:
                slots["query"] = "light"
            else:
                slots["query"] = "all"
            return out("query_state")
        if any(k in t for k in ("wychodz", "wyjezdz", "nie ma nas", "poza domem", "tryb oszczed")):
            return out("set_scene_away")
        if any(k in t for k in ("dobranoc", "ide spac", "idziemy spac", "tryb nocny")):
            return out("set_scene_sleep")
        if any(k in t for k in ("przytul", "nastroj", "romantycz", "relaks")):
            slots["style"] = "cozy"
            return out("set_scene_comfort")
        # klimat
        if "ogrzewan" in t or "grzanie" in t or "kaloryfer" in t:
            if "wylacz" in t:
                slots["mode"] = "off"
                return out("set_climate")
            if "wlacz" in t and not num_c:
                slots["mode"] = "heat"
                return out("set_climate")
        if num_c:
            v = float(num_c.group(1).replace(",", "."))
            slots["setpoint_c"] = round(v * 2) / 2
            return out("set_climate")
        if any(k in t for k in ("cieplej", "zimno", "marzn", "podgrzej", "podkrec", "podnies temp")):
            slots["setpoint_delta"] = 1.0
            return out("set_climate", 0.7)
        if any(k in t for k in ("chlodniej", "za cieplo", "goraco", "duszno", "skrec")):
            slots["setpoint_delta"] = -1.0
            return out("set_climate", 0.7)
        # światło
        if any(k in t for k in ("zgas", "wylacz swiat", "wylacz lamp", "zgas swiat")) or \
                re.search(r"\bnie (chce|potrzebuje)\b.*\b(swiatl|lamp)", t):
            slots["on"] = False
            return out("set_light")
        if any(k in t for k in ("jasniej", "za ciemno", "rozjasn")):
            slots["brightness_delta"] = 30
            return out("set_light", 0.7)
        if any(k in t for k in ("ciemniej", "za jasno", "przyciemn", "przygas")):
            slots["brightness_delta"] = -30
            return out("set_light", 0.7)
        if any(k in t for k in ("zapal", "wlacz swiat", "wlacz lamp", "zrob jasno")):
            slots["on"] = True
            if num_pct:
                slots["brightness"] = max(1, min(100, int(num_pct.group(1))))
            elif "zrob jasno" in t:
                slots["brightness"] = 90
            return out("set_light")
        return out("unknown", 0.3)


# =========================================================================== lighting
class LightingRules:
    def __init__(self, cfg: dict):
        self.lux_on = float(cfg.get("lux_on", 120))
        self.off_delay_s = float(cfg.get("off_delay_s", 60))
        self.max_on_without_evidence_s = float(cfg.get("max_on_without_evidence_s", 1200))
        self.brightness = cfg.get("brightness", {"night": 15, "morning": 70, "day": 60, "evening": 70})
        self.color_temp = cfg.get("color_temp", {"night": 2200, "morning": 4000, "day": 4500, "evening": 2700})
        self.cozy = cfg.get("cozy", {"brightness": 35, "color_temp": 2700})
        self.bedroom_quiet = tuple(cfg.get("bedroom_quiet_periods", ["night", "morning"]))

    def decide(self, b: dict) -> list[dict]:
        out = []
        period = b.get("period") or "day"
        for z, devs in LIGHTS.items():
            zb = b["zones"].get(z, {})
            devs = [d for d in devs if d not in b.get("blocked", {})]
            if not devs:
                continue
            states = {d: b["lights"].get(d, {}) for d in devs}
            any_on = any(s.get("on") for s in states.values())
            occ = zb.get("occupied")
            ev_age = zb.get("evidence_age_s")
            lux = zb.get("lux", {})
            if zb.get("quality") == "missing":
                continue  # jeszcze brak danych — nie decydujemy
            if occ:
                if z == "bedroom" and (zb.get("activity") != "active" or period in self.bedroom_quiet):
                    continue  # w nocy i rano w sypialni może ktoś spać (czujniki nie odróżnią osób) — nie budzimy
                if any_on:
                    continue
                if lux.get("status") == "good":
                    dark = lux["value"] < self.lux_on
                    why_dark = f"{lux['value']:.0f} lx < {self.lux_on:.0f} lx"
                else:
                    dark = period != "day"
                    why_dark = f"czujnik natężenia: {lux.get('status', 'brak')}, pora '{period}' → zakładam ciemno"
                    if not dark:
                        continue
                if not dark:
                    continue
                br = int(self.brightness.get(period, 60))
                for d in devs:
                    p = {"on": True, "brightness": br}
                    if has_ct(d):
                        p["color_temp"] = int(self.color_temp.get(period, 3000))
                    out.append(action(d, p, f"Ktoś jest {LOC[z]} (dowód sprzed {ev_age} s, "
                                            f"{zb.get('quality')}), {why_dark} → {br} %", P.PRIO_COMFORT, "auto",
                                      states[d]))
            elif occ is False and any_on and (ev_age is None or ev_age >= self.off_delay_s):
                for d in devs:
                    if states[d].get("on"):
                        out.append(action(d, {"on": False}, f"Pusto {LOC[z]} (brak dowodu obecności "
                                          f"od {ev_age if ev_age is not None else '∞'} s) → gaszę",
                                          P.PRIO_ENERGY, "auto", states[d]))
            elif occ is None and any_on and ev_age is not None and ev_age > self.max_on_without_evidence_s:
                for d in devs:
                    if states[d].get("on"):
                        out.append(action(d, {"on": False}, f"Obecność {LOC[z]} nieznana (awaria czujników), "
                                          f"ostatni dowód {ev_age} s temu → gaszę", P.PRIO_ENERGY, "auto",
                                          states[d]))
        return out

    def respond(self, cfp: dict, b: dict) -> dict:
        intent, slots = cfp.get("intent"), cfp.get("slots") or {}
        who = cfp.get("resident_id") or "mieszkańca"
        if intent == "query_state":
            if slots.get("query") == "temperature":
                return {"performative": "refuse", "refuse_reason": "not_my_domain"}
            zones = target_zones(slots, b, default_occupied=False) or INDOOR_ZONES
            parts = []
            for z in zones:
                on = [d for d in LIGHTS.get(z, []) if b["lights"].get(d, {}).get("on")]
                if LIGHTS.get(z):
                    parts.append(f"{LOC[z]} światło {'włączone' if on else 'wyłączone'}")
            return {"performative": "inform", "answer": "; ".join(parts)}
        if intent not in ("set_light", "set_scene_comfort", "set_scene_sleep", "set_scene_away"):
            return {"performative": "refuse", "refuse_reason": "not_my_domain"}
        if intent in ("set_scene_sleep", "set_scene_away"):
            zones = [z for z in INDOOR_ZONES if z != slots.get("exclude_zone_id")]
        else:
            zones = target_zones(slots, b)
        acts, blocked = [], []
        for z in zones:
            for d in LIGHTS.get(z, []):
                if b.get("blocked", {}).get(d) == "device_failed":   # user_hold nie blokuje nowego polecenia
                    blocked.append(d)
                    continue
                st = b["lights"].get(d, {})
                if intent == "set_scene_comfort":
                    p = {"on": True, "brightness": int(self.cozy["brightness"])}
                    if has_ct(d):
                        p["color_temp"] = int(self.cozy["color_temp"])
                    why = f"Scena przytulna {LOC[z]} (polecenie {who})"
                elif intent in ("set_scene_sleep", "set_scene_away"):
                    if not st.get("on"):
                        continue
                    p = {"on": False}
                    why = f"Scena {'nocna' if intent == 'set_scene_sleep' else 'poza domem'}: gaszę {LOC[z]} (polecenie {who})"
                elif slots.get("on") is False:
                    p = {"on": False}
                    why = f"Polecenie {who}: zgaś światło {LOC[z]}"
                elif "brightness_delta" in slots:
                    cur = st.get("brightness", 0) if st.get("on") else 0
                    new = max(0, min(100, cur + int(slots["brightness_delta"])))
                    p = {"on": False} if new == 0 else {"on": True, "brightness": new}
                    why = f"Polecenie {who}: {'jaśniej' if slots['brightness_delta'] > 0 else 'ciemniej'} {LOC[z]} ({cur} → {new} %)"
                else:
                    p = {"on": True, "brightness": int(slots.get("brightness", 80))}
                    why = f"Polecenie {who}: włącz światło {LOC[z]} na {p['brightness']} %"
                acts.append(action(d, p, why, P.PRIO_INTENT, "intent", st))
        if not acts:
            if blocked:
                return {"performative": "refuse", "refuse_reason": "device_failed"}
            if intent in ("set_scene_sleep", "set_scene_away"):
                return {"performative": "refuse", "refuse_reason": "nothing_to_do"}
            return {"performative": "refuse", "refuse_reason": "no_matching_device"}
        return {"performative": "propose", "actions": acts}


# =========================================================================== climate
class ClimateRules:
    def __init__(self, cfg: dict):
        self.comfort = cfg.get("comfort_c", {"living": 21.0, "bedroom": 19.0, "bathroom": 21.0, "hallway": 20.0})
        self.sleep_c = float(cfg.get("sleep_c", 19.0))
        self.eco_c = float(cfg.get("eco_c", 17.0))
        self.away_c = float(cfg.get("away_c", 16.0))
        self.eco_delay_s = float(cfg.get("eco_delay_s", 300))
        self.away_after_s = float(cfg.get("away_after_s", 600))
        self.cozy_bonus = float(cfg.get("cozy_bonus_c", 0.5))

    def setpoint(self, z: str, zb: dict, b: dict) -> tuple[float, str, int]:
        occ = zb.get("occupied")
        ev = zb.get("evidence_age_s")
        if zb.get("quality") == "missing":
            return None, "", 0   # jeszcze brak danych o obecności — nie zmieniamy
        if b.get("away_for_s") is not None and b["away_for_s"] >= self.away_after_s:
            return self.away_c, f"dom pusty od {b['away_for_s']} s → tryb poza domem", P.PRIO_ENERGY
        if occ is None:
            return float(self.comfort[z]), "obecność nieznana (awaria czujników) → bezpiecznie komfort", P.PRIO_COMFORT
        if occ:
            if z == "bedroom" and zb.get("activity") == "still":
                return self.sleep_c, "ktoś śpi w sypialni → temperatura snu", P.PRIO_COMFORT
            return float(self.comfort[z]), f"ktoś jest {LOC[z]} (dowód sprzed {ev} s)", P.PRIO_COMFORT
        if ev is not None and ev < self.eco_delay_s:
            return None, "", 0  # niedawno ktoś był: nie zmieniamy (histereza)
        return self.eco_c, f"pusto od {ev if ev is not None else '∞'} s → eco", P.PRIO_ENERGY

    def decide(self, b: dict) -> list[dict]:
        out = []
        for z in HEATED:
            zb = b["zones"].get(z, {})
            th, va = f"th.{z}.01", f"valve.{z}.01"
            sth, sva = b["devices"].get(th, {}), b["devices"].get(va, {})
            t = zb.get("temp", {})
            tnote = f"T={fmt_c(t.get('value'))} °C" if t.get("status") == "good" else f"czujnik temp.: {t.get('status')}"
            if zb.get("window_open"):
                for d, p, st in ((th, {"mode": "off"}, sth), (va, {"position": 0}, sva)):
                    if d not in b.get("blocked", {}) and differs(st, p):
                        out.append(action(d, p, f"Okno {LOC[z]} otwarte → wyłączam grzanie ({tnote})",
                                          P.PRIO_SAFETY, "safety", st))
                continue
            sp, why, prio = self.setpoint(z, zb, b)
            if sp is None:
                continue
            for d, p, st in ((th, {"mode": "heat", "setpoint_c": sp}, sth), (va, {"position": 100}, sva)):
                if d in b.get("blocked", {}) or not differs(st, p):
                    continue
                txt = (f"{NOM[z].capitalize()}: {why} → {fmt_c(sp)} °C ({tnote})" if d == th
                       else f"{NOM[z].capitalize()}: okno zamknięte, grzanie aktywne → zawór 100 %")
                out.append(action(d, p, txt, prio, "auto", st))
        return out

    def respond(self, cfp: dict, b: dict) -> dict:
        intent, slots = cfp.get("intent"), cfp.get("slots") or {}
        who = cfp.get("resident_id") or "mieszkańca"
        if intent == "query_state":
            if slots.get("query") == "light":
                return {"performative": "refuse", "refuse_reason": "not_my_domain"}
            zones = target_zones(slots, b, default_occupied=False) or ["living", "bedroom"]
            parts = []
            for z in zones:
                if z == "outdoor":
                    t = b.get("outdoor", {})
                else:
                    t = b["zones"].get(z, {}).get("temp", {})
                if t.get("status") == "good":
                    parts.append(f"{LOC[z]} {fmt_c(t['value'])} °C")
                else:
                    parts.append(f"{LOC[z]} brak wiarygodnego odczytu ({t.get('status', 'brak')})")
            return {"performative": "inform", "answer": "; ".join(parts)}
        if intent not in ("set_climate", "set_scene_comfort", "set_scene_away", "set_scene_sleep"):
            return {"performative": "refuse", "refuse_reason": "not_my_domain"}
        if intent in ("set_scene_away", "set_scene_sleep"):
            zones = [z for z in HEATED if z != slots.get("exclude_zone_id")]
        else:
            zones = [z for z in target_zones(slots, b) if z in HEATED]
        if not zones:
            return {"performative": "refuse", "refuse_reason": "no_matching_device"}
        acts, blocked = [], []
        for z in zones:
            th, va = f"th.{z}.01", f"valve.{z}.01"
            sth = b["devices"].get(th, {})
            if b.get("blocked", {}).get(th) == "device_failed":
                blocked.append(th)
                continue
            if intent == "set_climate" and slots.get("mode") == "off":
                acts.append(action(th, {"mode": "off"}, f"Polecenie {who}: wyłącz ogrzewanie {LOC[z]}",
                                   P.PRIO_INTENT, "intent", sth))
                continue
            if intent == "set_climate":
                cur = sth.get("setpoint_c", self.comfort[z])
                if "setpoint_c" in slots:
                    sp = float(slots["setpoint_c"])
                    why = f"Polecenie {who}: {LOC[z]} {fmt_c(sp)} °C"
                elif "setpoint_delta" in slots:
                    sp = cur + float(slots["setpoint_delta"])
                    why = f"Polecenie {who}: {'cieplej' if slots['setpoint_delta'] > 0 else 'chłodniej'} {LOC[z]} ({fmt_c(cur)} → {fmt_c(sp)} °C)"
                else:
                    sp = cur
                    why = f"Polecenie {who}: włącz ogrzewanie {LOC[z]}"
            elif intent == "set_scene_comfort":
                sp = float(self.comfort[z]) + (self.cozy_bonus if slots.get("style") == "cozy" else 0)
                why = f"Scena przytulna {LOC[z]}: {fmt_c(sp)} °C (polecenie {who})"
            elif intent == "set_scene_away":
                sp = self.away_c
                why = f"Scena poza domem: {LOC[z]} {fmt_c(sp)} °C (polecenie {who})"
            else:
                sp = self.sleep_c if z == "bedroom" else self.eco_c
                why = f"Scena nocna: {LOC[z]} {fmt_c(sp)} °C (polecenie {who})"
            sp = max(10.0, min(30.0, round(sp * 2) / 2))   # zakres urządzenia; pasmo bezpieczne sprawdza guardian
            acts.append(action(th, {"mode": "heat", "setpoint_c": sp}, why, P.PRIO_INTENT, "intent", sth))
            sva = b["devices"].get(va, {})
            if b.get("blocked", {}).get(va) != "device_failed" and differs(sva, {"position": 100}) \
                    and intent != "set_scene_away":
                acts.append(action(va, {"position": 100}, f"{why}: zawór 100 %", P.PRIO_INTENT, "intent", sva))
        if not acts:
            return {"performative": "refuse", "refuse_reason": "device_failed" if blocked else "no_matching_device"}
        return {"performative": "propose", "actions": acts}


# =========================================================================== coordinator
class CoordinatorRules:
    """Rozstrzyganie konfliktów priorytetów + blokada po poleceniu mieszkańca (user hold)."""

    def __init__(self, cfg: dict):
        self.user_hold_s = float(cfg.get("user_hold_s", 1800))
        self.hold_energy_s = float(cfg.get("user_hold_energy_s", 300))

    @staticmethod
    def _key(c):
        return (-c["priority"], 0 if c["kind"] == "intent" else 1, c["proposer"], c["seq"])

    def resolve(self, candidates: list[dict], holds: dict, now: float):
        winners, losers, conflicts = [], [], []
        by_dev: dict[str, list] = {}
        for c in candidates:
            by_dev.setdefault(c["action"]["device_id"], []).append(c)
        for dev in sorted(by_dev):
            cands = sorted(by_dev[dev], key=self._key)
            hold = holds.get(dev)
            if hold is not None and hold > now:
                # holds[dev] = koniec blokady; po hold_energy_s przepuszczamy oszczędzanie (np. pusta strefa)
                since = now - (hold - self.user_hold_s)
                kept = []
                for c in cands:
                    if c["kind"] in ("intent", "safety") or c["priority"] >= P.PRIO_INTENT or \
                            (c["priority"] <= P.PRIO_ENERGY and since >= self.hold_energy_s):
                        kept.append(c)
                    else:
                        until = hold if c["priority"] > P.PRIO_ENERGY else hold - self.user_hold_s + self.hold_energy_s
                        losers.append(dict(c, reject_reason="user_hold", hold_until=until))
                if len(kept) < len(cands):
                    conflicts.append({"device_id": dev, "proposal_ids": sorted({c["proposal_id"] for c in cands}),
                                      "resolution": "user_hold", "chosen_id": kept[0]["proposal_id"] if kept else None,
                                      "reason": f"{dev} ustawione poleceniem mieszkańca — propozycje automatyczne "
                                                f"wstrzymane do końca blokady ({int(hold - now)} s)"})
                cands = kept
            if not cands:
                continue
            if ACTUATORS.get(dev) and ACTUATORS[dev].actuator_type == "speaker" and len(cands) > 1:
                # wspólny zasób: łączymy komunikaty (najważniejszy pierwszy), zamiast odrzucać
                text = " ".join(c["action"]["params"]["say"] for c in cands)[:300]
                w = dict(cands[0])
                w["action"] = dict(w["action"], params=dict(w["action"]["params"], say=text),
                                   reason="; ".join(c["action"]["reason"] for c in cands)[:300])
                winners.append(w)
                for c in cands[1:]:
                    winners.append(dict(c, merged_into=w["proposal_id"]))
                conflicts.append({"device_id": dev, "proposal_ids": [c["proposal_id"] for c in cands],
                                  "resolution": "merged", "chosen_id": w["proposal_id"],
                                  "reason": "kilka komunikatów głosowych w jednym takcie — połączone wg priorytetu"})
                continue
            w = cands[0]
            winners.append(w)
            lost = []
            for c in cands[1:]:
                if c["action"]["params"] == w["action"]["params"]:
                    winners.append(dict(c, merged_into=w["proposal_id"]))   # zgodne: bez konfliktu
                else:
                    lost.append(c)
                    losers.append(dict(c, reject_reason="conflict_lost"))
            if lost:
                top = lost[0]
                if top["priority"] != w["priority"]:
                    res = "higher_priority"
                elif w["kind"] == "intent" and top["kind"] != "intent":
                    res = "prefer_user_intent"
                else:
                    res = "tie_source_order"
                conflicts.append({"device_id": dev, "proposal_ids": [w["proposal_id"]] + [c["proposal_id"] for c in lost],
                                  "resolution": res, "chosen_id": w["proposal_id"],
                                  "reason": f"{w['proposer']} ({w['kind']}, priorytet {w['priority']}) wygrywa z "
                                            + ", ".join(f"{c['proposer']} ({c['kind']}, {c['priority']})" for c in lost)})
        return winners, losers, conflicts
