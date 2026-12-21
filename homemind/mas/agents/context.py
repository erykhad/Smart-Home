"""agent.context — fuzja kontekstu: gdzie ktoś jest (kontrakt §5.3–5.4).

Wejście: `occupancy` (z pewnością), `motion` (PIR), kontakt drzwi, `voice_text` (kto mówił).
Wyjście w każdym takcie: `context/presence/{zone}` i na końcu `context/occupants` (sygnał „kontekst gotowy”).

Niepewność:
- odczyt occupancy z `confidence < 0,5` nie jest dowodem (ani obecności, ani pustki);
- zgubione próbki (drop) nie kasują obecności od razu — trzymamy ją `hold_s` od ostatniego dowodu;
- czujnik z `quality: failed` albo milczący dłużej niż `silence_s` jest niesprawny: estymata z pozostałych
  czujników (dłuższe trzymanie dla samego PIR), a gdy nie ma żadnego — `occupied: null`, `quality: failed`.
"""
from __future__ import annotations

from ...catalog import INDOOR_ZONES
from ..base import Agent, epoch, main_for
from ..beliefs import BinaryBelief


class ContextAgent(Agent):
    role = "context"

    def __init__(self, cfg, house="h1"):
        super().__init__(cfg, house)
        self.hold_s = float(self.acfg.get("hold_s", 60))
        self.occ_fresh_s = float(self.acfg.get("occ_fresh_s", 8))
        self.pir_hold_s = float(self.acfg.get("pir_hold_s", 30))
        self.pir_only_hold_s = float(self.acfg.get("pir_only_hold_s", 300))
        self.silence_s = float(self.acfg.get("silence_s", 30))
        self.active_min_samples = int(self.acfg.get("active_min_samples", 8))
        self.reset()

    def subscriptions(self):
        p = self.pfx
        return [(f"{p}/sensors/+/occupancy/+", 1), (f"{p}/sensors/+/motion/+", 1),
                (f"{p}/sensors/+/contact/+", 1), (f"{p}/sensors/+/voice_text/+", 1)]

    def reset(self):
        self.occ = {z: BinaryBelief(2, self.silence_s) for z in INDOOR_ZONES}
        self.pir = {z: BinaryBelief(2, None) for z in INDOOR_ZONES}
        self.door_open_ts = None
        self.last_voice = None
        self.home_empty_since = None
        self.last_state = {}

    def on_message(self, topic, msg):
        st = topic.split("/")[5] if topic.count("/") >= 6 else None
        z = msg.get("zone_id")
        try:
            ts = epoch(msg["ts"])
        except Exception:
            return
        if st == "occupancy" and z in self.occ:
            self.occ[z].add(ts, msg.get("value"), msg.get("quality"), msg.get("confidence"))
        elif st == "motion" and z in self.pir:
            self.pir[z].add(ts, msg.get("value"), msg.get("quality"))
        elif st == "contact" and msg.get("source", {}).get("id") == "door.hallway.01":
            if msg.get("value") == "open":
                self.door_open_ts = ts
        elif st == "voice_text":
            self.last_voice = (ts, msg.get("resident_id"), msg.get("resident_confidence", 0.5))

    def estimate(self, z):
        now = self.now
        o, p = self.occ[z], self.pir[z]
        o_st, p_st = o.status(now), p.status(now)
        failed = []
        if o_st in ("failed", "stale"):
            failed.append(f"occ.{z}.01")
        if p_st == "failed":
            failed.append(f"pir.{z}.01")
        o_age, p_age = o.true_age(now), p.true_age(now)
        ages = [a for a in (o_age if o_st == "good" else None, p_age if p_st != "failed" else None) if a is not None]
        ev_age = min(ages) if ages else None
        used = []
        if o_st == "good":
            used.append(f"occ.{z}.01")
            if p_st != "failed":
                used.append(f"pir.{z}.01")
            if o_age is not None and o_age <= self.occ_fresh_s:
                occ, conf = True, 0.9
            elif p_age is not None and p_age <= self.pir_hold_s and p_st != "failed":
                occ, conf = True, 0.8
            elif o.value is False and o.false_streak >= 2:
                occ, conf = False, 0.9
            else:  # brak świeżych dowodów (np. zgubione próbki) — trzymamy obecność przez hold_s
                occ = ev_age is not None and ev_age <= self.hold_s
                conf = 0.6
            quality = "good" if not failed else "uncertain"
        elif o_st == "missing" and p_st == "missing":
            occ, conf, quality = None, 0.0, "missing"   # początek przebiegu: jeszcze brak danych — nie zgadujemy
        elif p_st != "failed":
            # occupancy niesprawny: sam PIR (nie widzi bezruchu) -> dłuższe trzymanie obecności
            used.append(f"pir.{z}.01")
            occ = p_age is not None and p_age <= self.pir_only_hold_s
            conf, quality = 0.5, "uncertain"
        else:
            occ, conf, quality = None, 0.0, "failed"
        activity = None
        if occ:
            # śpiący też czasem wyzwala PIR: „aktywny” dopiero przy >= active_min_samples próbkach ruchu w 2 min
            active = p_st != "failed" and p.true_count(now, 120) >= self.active_min_samples
            activity = "active" if active else ("still" if p_st != "failed" else None)
        return {"occupied": occ, "confidence": round(conf, 2), "sources_used": used, "quality": quality,
                "last_evidence_age_s": None if ev_age is None else int(round(ev_age)), "failed_sensors": failed,
                "activity": activity}

    def on_tick(self):
        zones = {}
        for z in INDOOR_ZONES:
            e = self.estimate(z)
            zones[z] = e
            self.publish(f"{self.T['presence']}/{z}", self.env(z, **e, tick=self.tick), qos=1, retain=True)
            prev = self.last_state.get(z)
            if prev is None or prev[0] != e["occupied"] or prev[1] != e["quality"]:
                self.log.info("%s: occupied=%s (%s, dowód %s s temu, niesprawne %s)", z, e["occupied"],
                              e["quality"], e["last_evidence_age_s"], e["failed_sensors"])
            self.last_state[z] = (e["occupied"], e["quality"])
        home = any(v["occupied"] is not False for v in zones.values())
        if home:
            self.home_empty_since = None
        elif self.home_empty_since is None:
            self.home_empty_since = self.now
        away_for = None if self.home_empty_since is None else int(self.now - self.home_empty_since)
        residents = []
        if self.last_voice and self.now - self.last_voice[0] < 1800 and self.last_voice[1] not in (None, "unknown"):
            residents.append({"resident_id": self.last_voice[1], "present": True, "zone_id": None,
                              "confidence": round(min(0.6, float(self.last_voice[2] or 0.5)), 2)})
        q = "good" if all(v["quality"] == "good" for v in zones.values()) else "uncertain"
        self.publish(self.T["occupants"], self.env(None, home_occupied=home, away_for_s=away_for,
                                                   occupied_zones=[z for z, v in zones.items() if v["occupied"]],
                                                   residents=residents, quality=q, tick=self.tick),
                     qos=1, retain=True)
        self.ack()


def main(argv=None):
    main_for(ContextAgent, argv)
