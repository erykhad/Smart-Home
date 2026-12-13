"""Model świata: termika RC, pogoda, obecność mieszkańców, okna/drzwi, stany aktuatorów.

Cały stan zależy wyłącznie od seeda, konfiguracji i (deterministycznie uszeregowanych)
akcji agentów. Czas jest czasem symulacji (sekundy od startu), nie zegarem systemowym.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..catalog import ACTUATORS, INDOOR_ZONES

TZ = ZoneInfo("Europe/Warsaw")

# Parametry termiczne stref (1R1C): pojemność [J/K], UA na zewnątrz [W/K],
# moc maks. grzejnika [W], efektywna powierzchnia zysków słonecznych [m2].
DEFAULT_ZONES = {
    "living":   {"C": 2.4e6, "UA": 38.0, "P_max": 1800.0, "solar_m2": 1.6, "lux_per_wm2": 3.0},
    "kitchen":  {"C": 1.4e6, "UA": 22.0, "P_max": 0.0,    "solar_m2": 0.8, "lux_per_wm2": 2.2},
    "bedroom":  {"C": 1.8e6, "UA": 30.0, "P_max": 1400.0, "solar_m2": 1.0, "lux_per_wm2": 2.5},
    "bathroom": {"C": 0.9e6, "UA": 14.0, "P_max": 900.0,  "solar_m2": 0.2, "lux_per_wm2": 0.6},
    "hallway":  {"C": 1.2e6, "UA": 18.0, "P_max": 800.0,  "solar_m2": 0.1, "lux_per_wm2": 0.3},
}
COUPLING = {("living", "kitchen"): 35.0, ("living", "hallway"): 15.0, ("kitchen", "hallway"): 12.0,
            ("bedroom", "hallway"): 12.0, ("bathroom", "hallway"): 10.0}
WINDOWS = {"win.living.01": "living", "win.bedroom.01": "bedroom"}
DOOR = "door.hallway.01"
LIGHT_LUX_PER_PCT = 3.0       # lx na 1 % jasności jednej lampy
LIGHT_W_PER_PCT = 0.6         # W na 1 % jasności (zysk ciepła i moc)
PERSON_W = 100.0

MOVE_WEIGHTS = {  # strefy docelowe przy losowym przejściu osoby aktywnej
    "night":   {"bathroom": 0.5, "kitchen": 0.2, "hallway": 0.1, "living": 0.1, "bedroom": 0.1},
    "morning": {"bathroom": 0.30, "kitchen": 0.35, "living": 0.22, "hallway": 0.08, "bedroom": 0.05},
    "day":     {"living": 0.45, "kitchen": 0.30, "bathroom": 0.10, "hallway": 0.05, "bedroom": 0.10},
    "evening": {"living": 0.50, "kitchen": 0.25, "bathroom": 0.15, "hallway": 0.05, "bedroom": 0.05},
}


def period_of(local: datetime) -> str:
    h = local.hour
    if h >= 22 or h < 6:
        return "night"
    if h < 11:
        return "morning"
    if h < 17:
        return "day"
    return "evening"


def hhmm_to_offset(t0_local: datetime, hhmm: str) -> float:
    """'07:35' lub '07:35:20' -> sekundy od startu (ten sam dzień lub następny)."""
    parts = [int(x) for x in str(hhmm).split(":")]
    while len(parts) < 3:
        parts.append(0)
    target = t0_local.replace(hour=parts[0], minute=parts[1], second=parts[2], microsecond=0)
    if target < t0_local:
        target += timedelta(days=1)
    return (target - t0_local).total_seconds()


class World:
    def __init__(self, cfg: dict, seed: int):
        self.cfg = cfg
        self.seed = seed
        self.rng = {k: random.Random(f"{seed}:{k}") for k in ("weather", "people", "sensors", "faults", "script")}
        run = cfg["run"]
        self.t0_local = datetime.fromisoformat(run["start_local"]).replace(tzinfo=TZ)
        self.t0 = self.t0_local.astimezone(timezone.utc)
        self.t = 0.0
        house = cfg.get("house", {})
        self.zp = {z: dict(DEFAULT_ZONES[z], **house.get("zones", {}).get(z, {})) for z in INDOOR_ZONES}
        init = house.get("initial_temp_c", {})
        self.temp = {z: float(init.get(z, 20.5)) for z in INDOOR_ZONES}
        self.power_heat = {z: 0.0 for z in INDOOR_ZONES}
        self.energy_kwh = 0.0
        self.contacts = {d: "closed" for d in list(WINDOWS) + [DOOR]}
        # aktuatory: stan początkowy
        self.act = {}
        init_act = house.get("initial_actuators", {})
        for dev_id, a in ACTUATORS.items():
            if a.actuator_type == "light":
                st = {"on": False, "brightness": 0}
                if "color_temp" in a.params:
                    st["color_temp"] = 2700
            elif a.actuator_type == "thermostat":
                st = {"mode": "heat", "setpoint_c": 21.0 if a.zone != "bedroom" else 19.0}
            elif a.actuator_type == "valve":
                st = {"position": 100}
            else:
                st = {"last_say": None, "lang": "pl"}
            st.update(init_act.get(dev_id, {}))
            st["reachable"] = True
            self.act[dev_id] = st
        # mieszkańcy
        self.res = {}
        for rid, r in cfg.get("residents", {}).items():
            self.res[rid] = {"zone": r.get("start_zone", "living"), "awake": bool(r.get("awake", True)),
                             "pref_temp_c": float(r.get("pref_temp_c", 21.0)), "locked_until": 0.0}
        # pogoda
        w = cfg.get("weather", {})
        self.w_base = float(w.get("base_temp_c", -2.0))
        self.w_amp = float(w.get("daily_amp_c", 2.5))
        self.w_cloud0 = float(w.get("cloud_cover", 0.85))
        self.w_front_sigma = float(w.get("front_sigma_c", 0.3))
        self.front = 0.0
        self.cloud = self.w_cloud0
        self.wind = float(w.get("wind_m_s", 3.0))
        self.weather = {}
        self._update_weather(force=True)
        # skrypt scenariusza -> kolejka (czas, akcja)
        self.pending: list[tuple[float, int, dict]] = []
        self._seq = 0
        for ev in cfg.get("script", []) or []:
            at = hhmm_to_offset(self.t0_local, ev["at"])
            j = float(ev.get("jitter_s", 0) or 0)
            if j:
                at += self.rng["script"].uniform(-j, j)
            self._push(round(at), dict(ev))

    # ------------------------------------------------------------------ pomocnicze
    def _push(self, t: float, ev: dict):
        self._seq += 1
        self.pending.append((t, self._seq, ev))
        self.pending.sort(key=lambda x: (x[0], x[1]))

    def now(self) -> datetime:
        return self.t0 + timedelta(seconds=self.t)

    def local(self) -> datetime:
        return self.now().astimezone(TZ)

    def occupants(self) -> dict:
        z = {k: [] for k in INDOOR_ZONES + ["outdoor"]}
        for rid in sorted(self.res):
            z[self.res[rid]["zone"]].append(rid)
        return z

    # ------------------------------------------------------------------ pogoda
    def _update_weather(self, force=False):
        if not force and int(self.t) % 600 != 0:
            return
        r = self.rng["weather"]
        if not force:
            self.front = 0.9 * self.front + r.gauss(0, self.w_front_sigma)
            self.cloud = min(1.0, max(0.0, 0.8 * self.cloud + 0.2 * self.w_cloud0 + r.gauss(0, 0.04)))
            self.wind = max(0.0, min(40.0, 0.8 * self.wind + 0.6 + r.gauss(0, 0.4)))
        loc = self.local()
        h = loc.hour + loc.minute / 60 + loc.second / 3600
        t_out = self.w_base + self.w_amp * math.sin(2 * math.pi * (h - 8) / 24) + self.front
        sun = max(0.0, math.sin(math.pi * (h - 7.6) / 7.8)) if 7.6 <= h <= 15.4 else 0.0
        irr = 260.0 * sun * (1 - 0.75 * self.cloud)
        self.weather = {"temp_c": round(t_out, 2), "humidity_pct": 86, "cloud_cover": round(self.cloud, 3),
                        "precip_mm_h": 0.0, "wind_m_s": round(self.wind, 2), "irradiance_w_m2": round(irr, 1)}

    # ------------------------------------------------------------------ obecność
    def _move_people(self):
        if int(self.t) % 60 != 0 or self.t == 0:
            return []
        r = self.rng["people"]
        events = []
        per = period_of(self.local())
        for rid in sorted(self.res):
            p = self.res[rid]
            draw = r.random()  # zawsze losujemy -> stała liczba losowań na minutę
            pick = r.random()
            if not p["awake"] or p["zone"] == "outdoor" or self.t < p["locked_until"]:
                continue
            if draw < 0.78:
                continue
            weights = {z: w for z, w in MOVE_WEIGHTS[per].items() if z != p["zone"]}
            tot = sum(weights.values())
            acc = 0.0
            for z in sorted(weights):
                acc += weights[z] / tot
                if pick <= acc:
                    events.append({"event": "resident_move", "resident_id": rid, "from": p["zone"], "to": z})
                    p["zone"] = z
                    break
        return events

    # ------------------------------------------------------------------ zdarzenia
    def _apply_event(self, ev: dict) -> list[dict]:
        kind = ev["event"]
        out = [dict(ev)]
        rid = ev.get("resident_id")
        if kind == "resident_leave":
            p = self.res[rid]
            p["zone"], p["awake"], p["locked_until"] = "hallway", True, self.t + 1e9
            self._push(self.t + 60, {"event": "door_open", "device_id": DOOR, "internal": True})
            self._push(self.t + 65, {"event": "resident_exit", "resident_id": rid, "internal": True})
            self._push(self.t + 75, {"event": "door_close", "device_id": DOOR, "internal": True})
        elif kind == "resident_exit":
            self.res[rid]["zone"] = "outdoor"
        elif kind == "resident_return":
            p = self.res[rid]
            p["zone"], p["awake"], p["locked_until"] = "hallway", True, self.t + 120
            self.contacts[DOOR] = "open"
            self._push(self.t + 10, {"event": "door_close", "device_id": DOOR, "internal": True})
        elif kind == "resident_wake":
            self.res[rid]["awake"] = True
            self.res[rid]["locked_until"] = self.t + 300
        elif kind == "resident_sleep":
            p = self.res[rid]
            p["awake"], p["zone"] = False, ev.get("zone", "bedroom")
        elif kind == "resident_move":
            p = self.res[rid]
            p["zone"], p["locked_until"] = ev["zone"], self.t + float(ev.get("stay_s", 600))
        elif kind in ("window_open", "door_open"):
            self.contacts[ev["device_id"]] = "open"
        elif kind in ("window_close", "door_close"):
            self.contacts[ev["device_id"]] = "closed"
        # voice_command, inne: tylko zapis + publikacja przez symulator
        return out

    # ------------------------------------------------------------------ fizyka
    def _physics(self, dt: float):
        t_out = self.weather["temp_c"]
        irr = self.weather["irradiance_w_m2"]
        occ = self.occupants()
        q = {}
        for z in INDOOR_ZONES:
            zp = self.zp[z]
            ua = zp["UA"]
            for wd, wz in WINDOWS.items():
                if wz == z and self.contacts[wd] == "open":
                    ua *= 6.0
            if z == "hallway" and self.contacts[DOOR] == "open":
                ua *= 4.0
            p_heat = 0.0
            th, va = ACTUATORS.get(f"th.{z}.01"), ACTUATORS.get(f"valve.{z}.01")
            if th and va and zp["P_max"] > 0:
                ts, vs = self.act[th.device_id], self.act[va.device_id]
                if ts["mode"] in ("heat", "auto"):
                    u = min(1.0, max(0.0, (ts["setpoint_c"] + 0.3 - self.temp[z]) / 0.6))
                    p_heat = zp["P_max"] * vs["position"] / 100.0 * u
            self.power_heat[z] = p_heat
            light_w = sum(self.act[d]["brightness"] * LIGHT_W_PER_PCT
                          for d, a in ACTUATORS.items() if a.zone == z and a.actuator_type == "light"
                          and self.act[d]["on"])
            gains = p_heat + light_w + PERSON_W * len(occ[z]) + irr * zp["solar_m2"]
            q[z] = ua * (t_out - self.temp[z]) + gains
        for (a, b), k in COUPLING.items():
            f = k * (self.temp[b] - self.temp[a])
            q[a] += f
            q[b] -= f
        for z in INDOOR_ZONES:
            self.temp[z] += q[z] / self.zp[z]["C"] * dt
        self.energy_kwh += sum(self.power_heat.values()) * dt / 3.6e6

    def true_lux(self, z: str) -> float:
        day = self.weather["irradiance_w_m2"] * self.zp[z]["lux_per_wm2"]
        art = sum(self.act[d]["brightness"] * LIGHT_LUX_PER_PCT
                  for d, a in ACTUATORS.items() if a.zone == z and a.actuator_type == "light" and self.act[d]["on"])
        return day + art

    # ------------------------------------------------------------------ krok
    def step(self, dt: float) -> list[dict]:
        """Przesuwa świat o dt sekund. Zwraca zdarzenia (do logu GT i sim/events)."""
        self.t += dt
        events = []
        while self.pending and self.pending[0][0] <= self.t:
            _, _, ev = self.pending.pop(0)
            events.extend(self._apply_event(ev))
        events.extend(self._move_people())
        self._update_weather()
        self._physics(dt)
        return events

    # ------------------------------------------------------------------ aktuatory
    def apply_params(self, device_id: str, params: dict) -> dict:
        st = self.act[device_id]
        a = ACTUATORS[device_id]
        if a.actuator_type == "light":
            if "brightness" in params:
                st["brightness"] = params["brightness"]
            if "on" in params:
                st["on"] = params["on"]
            elif "brightness" in params:
                st["on"] = params["brightness"] > 0
            if st["on"] and st["brightness"] == 0:
                if "brightness" in params:
                    st["on"] = False          # kontrakt §4.1: brightness 0 ⇒ on=false
                else:
                    st["brightness"] = 100    # samo on=true przy zgaszonej lampie: pełna jasność
            if "color_temp" in params:
                st["color_temp"] = params["color_temp"]
        elif a.actuator_type == "speaker":
            st["last_say"] = params.get("say")
            st["lang"] = params.get("lang", "pl")
        else:
            st.update(params)
        return dict(st)

    def snapshot(self) -> dict:
        return {
            "temp_c": {z: round(self.temp[z], 3) for z in INDOOR_ZONES},
            "power_heat_w": {z: round(self.power_heat[z], 1) for z in INDOOR_ZONES},
            "energy_heat_kwh_cum": round(self.energy_kwh, 5),
            "lux": {z: round(self.true_lux(z), 1) for z in ["living", "kitchen", "bedroom", "hallway"]},
            "occupants": self.occupants(),
            "residents": {rid: {"zone": p["zone"], "awake": p["awake"], "pref_temp_c": p["pref_temp_c"]}
                          for rid, p in sorted(self.res.items())},
            "contacts": dict(sorted(self.contacts.items())),
            "actuators": {d: dict(s) for d, s in sorted(self.act.items())},
            "weather": dict(self.weather),
        }
