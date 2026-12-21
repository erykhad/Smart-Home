"""agent.habits — klasyczna estymata nawyków (kontrakt §5.5).

Zapamiętuje chwile wyjścia i powrotu (przejścia `home_occupied` w `context/occupants`) z typem dnia
i publikuje medianę oraz kwartyle (retained) przy każdej zmianie. W fazie 3 scenariusze trwają 2 h,
więc estymata jest publikowana, ale nie steruje decyzjami (odstępstwo opisane w docs/mas.md).
"""
from __future__ import annotations

import statistics

from ..base import Agent, main_for


def _hhmm(minutes: float) -> str:
    m = int(round(minutes)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


class HabitsAgent(Agent):
    role = "habits"

    def __init__(self, cfg, house="h1"):
        super().__init__(cfg, house)
        self.min_away_s = float(self.acfg.get("min_away_s", 600))
        self.samples: dict[tuple, list] = {}   # (name, day_type) -> [minuty od północy]
        self.home = None
        self.pending_leave = None

    def subscriptions(self):
        return [(self.T["occupants"], 1)]

    def reset(self):
        self.home = None
        self.pending_leave = None
        self.away_recorded = False

    def on_message(self, topic, msg):
        if topic == self.T["occupants"]:
            self._last_occ_tick = msg.get("tick")
        if topic != self.T["occupants"] or msg.get("tick") != self.tick:
            return
        home = bool(msg.get("home_occupied"))
        lt = self.local_time or ""
        minutes = int(lt[11:13] or 0) * 60 + int(lt[14:16] or 0) if len(lt) >= 16 else 0
        if self.home is True and not home:
            self.pending_leave = (self.now, minutes)
        if not home and self.pending_leave and self.now - self.pending_leave[0] >= self.min_away_s:
            self.record("leave_home", self.pending_leave[1])   # krótsze nieobecności (fałszywe away) pomijamy
            self.pending_leave = None
            self.away_recorded = True
        if home and self.home is False:
            if getattr(self, "away_recorded", False):
                self.record("return_home", minutes)
            self.away_recorded = False
            self.pending_leave = None
        self.home = home

    def record(self, name, minutes):
        key = (name, self.day_type or "weekday")
        self.samples.setdefault(key, []).append(minutes)
        habits = []
        for (n, dt), xs in sorted(self.samples.items()):
            q = statistics.quantiles(xs, n=4) if len(xs) >= 2 else [xs[0], xs[0], xs[0]]
            habits.append({"resident_id": "unknown", "name": n, "day_type": dt,
                           "median_local": _hhmm(statistics.median(xs)), "p25_local": _hhmm(q[0]),
                           "p75_local": _hhmm(q[2]), "confidence": round(min(0.9, 0.2 + 0.1 * len(xs)), 2),
                           "sample_n": len(xs)})
        self.publish(self.T["habits"], self.env(None, updated_from_sim_day=0, habits=habits, tick=self.tick),
                     qos=1, retain=True)
        self.log.info("nawyk %s: %s (n=%d)", name, _hhmm(minutes), len(self.samples[key]))

    def on_tick(self):
        pass

    def step(self):
        # ack po obsłużeniu context/occupants bieżącego taktu (albo gdy agent.context jest offline)
        if not self.acked and (self.home_seen() or not self.is_online("agent.context") or self.timed_out()):
            self.ack()

    def home_seen(self):
        return getattr(self, "_last_occ_tick", None) == self.tick



def main(argv=None):
    main_for(HabitsAgent, argv)
