"""agent.lighting — propozycje oświetlenia (kontrakt §6, polityka `agents.lighting.policy`).

Przekonania: obecność (agent.context albo zapas), natężenie światła (mediana, wiek, awaria czujnika),
stany lamp z `/state`. Brak czujnika natężenia (łazienka) albo jego awaria => decyzja z pory dnia.
"""
from __future__ import annotations

from ...catalog import ACTUATORS, INDOOR_ZONES
from ..base import main_for
from ..beliefs import NumericBelief
from .domain import DomainAgent


class LightingAgent(DomainAgent):
    role = "lighting"
    actuator_types = ("light",)

    def subscriptions(self):
        return super().subscriptions() + [(f"{self.pfx}/sensors/+/illuminance/+", 0)]

    def reset_domain(self):
        bc = self.cfg.get("beliefs", {}).get("illuminance", {})
        # natężenie zmienia się skokowo po włączeniu lampy: bez odrzucania skoków, krótkie okno mediany
        self.lux = {z: NumericBelief(window=int(bc.get("window", 3)), max_age_s=float(bc.get("max_age_s", 60)),
                                     jump=None, stuck_n=int(bc.get("stuck_n", 0)), lo=0, hi=83000)
                    for z in INDOOR_ZONES}

    def on_sensor(self, st, z, ts, msg):
        if st == "illuminance" and z in self.lux:
            self.lux[z].add(ts, msg.get("value"), msg.get("quality"))

    def beliefs(self) -> dict:
        b = self.base_beliefs()
        b["zones"] = {z: dict(self.zone_presence(z), lux=self.lux[z].describe(self.now)) for z in INDOOR_ZONES}
        b["lights"] = {d: dict(self.states.get(d, {}), zone=a.zone) for d, a in ACTUATORS.items()
                       if a.actuator_type == "light"}
        return b


def main(argv=None):
    main_for(LightingAgent, argv)
