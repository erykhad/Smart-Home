"""agent.climate — propozycje ogrzewania (kontrakt §6, polityka `agents.climate.policy`).

Przekonania: temperatura strefy (mediana z okna, odrzucanie skoków, wiek, wykrywanie zawieszenia
i wartości nierealnych), okna (kontakt), obecność, tryb „dom pusty” z `context/occupants`, stany
termostatów i zaworów. Otwarte okno => propozycja `safety` (priorytet 95) i jednorazowe ostrzeżenie głosowe.
Awaria zaworu (odrzucenie `actuator_failed`) => zawór wykluczony, grzanie wyłącza sam termostat.
"""
from __future__ import annotations

from ...catalog import ACTUATORS, INDOOR_ZONES
from .. import protocol as P
from ..base import main_for
from ..beliefs import NumericBelief
from ..policies.rules import LOC, action
from .domain import DomainAgent

WINDOW_ZONE = {"win.living.01": "living", "win.bedroom.01": "bedroom"}


class ClimateAgent(DomainAgent):
    role = "climate"
    actuator_types = ("thermostat", "valve")

    def subscriptions(self):
        p = self.pfx
        return super().subscriptions() + [(f"{p}/sensors/+/temperature/+", 0), (f"{p}/sensors/+/contact/+", 1)]

    def reset_domain(self):
        bc = self.cfg.get("beliefs", {}).get("temperature", {})
        mk = lambda lo, hi, age: NumericBelief(window=int(bc.get("window", 5)), max_age_s=age,
                                               jump=float(bc.get("jump_c", 3.0)), stuck_n=int(bc.get("stuck_n", 40)),
                                               lo=lo, hi=hi)
        self.temp = {z: mk(float(bc.get("min_c", 5)), float(bc.get("max_c", 35)), float(bc.get("max_age_s", 60)))
                     for z in INDOOR_ZONES}
        self.outdoor = mk(-30, 50, float(bc.get("max_age_outdoor_s", 120)))
        self.windows: dict[str, tuple] = {}     # device -> (value, ts)
        self.warned: dict[str, bool] = {}

    def on_sensor(self, st, z, ts, msg):
        if st == "temperature":
            belief = self.outdoor if z == "outdoor" else self.temp.get(z)
            if belief is not None:
                belief.add(ts, msg.get("value"), msg.get("quality"))
        elif st == "contact":
            dev = msg.get("source", {}).get("id")
            if dev in WINDOW_ZONE and msg.get("value") in ("open", "closed"):
                self.windows[dev] = (msg["value"], ts)

    def beliefs(self) -> dict:
        b = self.base_beliefs()
        zones = {}
        for z in INDOOR_ZONES:
            zb = dict(self.zone_presence(z), temp=self.temp[z].describe(self.now))
            ws = [v for d, v in self.windows.items() if WINDOW_ZONE[d] == z]
            zb["window_open"] = any(v[0] == "open" for v in ws) if ws else (False if z in WINDOW_ZONE.values() else None)
            zones[z] = zb
        b["zones"] = zones
        b["outdoor"] = self.outdoor.describe(self.now)
        occ = self.occupants if self.occupants.get("tick") == self.tick else {}
        b["away_for_s"] = occ.get("away_for_s")
        b["devices"] = {d: self.states.get(d, {}) for d, a in ACTUATORS.items()
                        if a.actuator_type in ("thermostat", "valve")}
        return b

    def after_decide(self, beliefs: dict):
        self.window_warnings()

    def window_warnings(self):
        """Jednorazowe ostrzeżenie głosowe przy otwarciu okna w zajętej strefie (zasób współdzielony: głośnik)."""
        for dev, (val, _) in sorted(self.windows.items()):
            z = WINDOW_ZONE[dev]
            if val != "open":
                self.warned[dev] = False
                continue
            if self.warned.get(dev):
                continue
            self.warned[dev] = True
            a = action("speaker.hallway.01", {"say": f"Okno {LOC[z]} jest otwarte. Wyłączam tam ogrzewanie.",
                                              "lang": "pl"},
                       f"Ostrzeżenie: otwarte okno {LOC[z]}", P.PRIO_WARNING, "auto")
            self.say(self.T["proposals"], "propose", P.COORDINATOR, f"warn-{dev}-{self.tick}",
                     priority=P.PRIO_WARNING, kind="auto", actions=[a], rationale="Ostrzeżenie dla mieszkańców")


def main(argv=None):
    main_for(ClimateAgent, argv)
