"""Wspólna część agentów domenowych (`agent.lighting`, `agent.climate`).

Runda w takcie (kontrakt §6.9): czekamy na `context/occupants` z bieżącym `tick` (albo agent.context jest
offline / minął `round_timeout_ms`), wtedy:
  1) budujemy przekonania (słownik JSON) i wołamy `policy.decide(beliefs)` -> propozycja własna (`propose`),
  2) ack taktu,
  3) odpowiadamy na zebrane `cfp` koordynatora (`policy.respond`) — po decyzji własnej, żeby kolejność
     wiadomości nie wpływała na wynik (powtarzalność).

Reakcja na odrzucenia (`agents/replies/{id}` od koordynatora i guardiana) — nie powtarzamy błędnej komendy:
  actuator_failed / device_cooldown -> wykluczenie urządzenia z wykładniczym odstępem (60, 120, … 600 s)
  błąd wartości (range/step/invalid_value/unsupported_param/schema) -> te parametry dla urządzenia na czarnej liście
  odmowa bramki guardiana (np. window_open_heating_lock) -> te same parametry wstrzymane na `suppress_s`
  stale_command / stale_decision / deadline_expired -> nic: następny takt zdecyduje na świeżych danych
  reject_proposal user_hold -> urządzenie wstrzymane do `hold_until_ts`; conflict_lost -> wstrzymane 1 takt
"""
from __future__ import annotations

import json

from ...catalog import INDOOR_ZONES
from .. import protocol as P
from ..base import Agent, epoch
from ..beliefs import BinaryBelief
from ..policies import get_policy

VALUE_ERRORS = {"range_violation", "step_violation", "invalid_value", "unsupported_param", "schema_violation",
                "unknown_device", "setpoint_outside_safe_band", "missing_reason"}
FRESHNESS_ERRORS = {"stale_command", "stale_decision", "deadline_expired"}


def pkey(dev, params) -> str:
    return dev + json.dumps(params, sort_keys=True)


class DomainAgent(Agent):
    upstream = [P.CONTEXT]
    actuator_types: tuple = ()

    def __init__(self, cfg, house="h1"):
        super().__init__(cfg, house)
        self.policy = get_policy(self.role, self.acfg.get("policy", "rules"), self.acfg)
        self.suppress_s = float(self.acfg.get("suppress_s", 300))
        self.reset()

    # ------------------------------------------------------------------ subskrypcje i stan
    def subscriptions(self):
        p = self.pfx
        subs = [(f"{self.T['presence']}/+", 1), (self.T["occupants"], 1), (self.T["cfp"], 1),
                (f"{self.T['replies']}/{self.agent_id}", 1),
                # zapas na wypadek awarii agent.context: własna, prostsza estymata obecności
                (f"{p}/sensors/+/occupancy/+", 1), (f"{p}/sensors/+/motion/+", 1)]
        subs += [(f"{p}/actuators/+/{t}/+/state", 1) for t in self.actuator_types]
        return subs

    def reset(self):
        self.presence: dict[str, dict] = {}
        self.last_occ: dict[str, bool] = {}   # ostatnia znana (nie-null) obecność strefy
        self.occupants: dict = {}
        self.occ = {z: BinaryBelief(2, 30) for z in INDOOR_ZONES}
        self.pir = {z: BinaryBelief(2, None) for z in INDOOR_ZONES}
        self.states: dict[str, dict] = {}
        self.cfps: list[dict] = []
        self.decided = False
        self.backoff: dict[str, tuple[float, float]] = {}   # dev -> (do kiedy, długość odstępu)
        self.holds: dict[str, float] = {}                    # dev -> do kiedy (user hold)
        self.bad: set[str] = set()                           # (dev, params) z błędem wartości
        self.suppressed: dict[str, float] = {}               # (dev, params) -> do kiedy
        self.pending: dict[str, tuple] = {}                  # dev -> (params, tick)
        self.reset_domain()

    def reset_domain(self):
        pass

    def on_message(self, topic, msg):
        parts = topic.split("/")
        if topic.startswith(self.T["presence"] + "/"):
            z, occ = parts[-1], msg.get("occupied")
            if occ is True and self.last_occ.get(z) is False:
                # nowa obecność w pustej strefie: blokada świateł po „zgaś” dotyczyła poprzedniej wizyty (jak w koordynatorze)
                for d in [d for d in self.holds if d.startswith(f"light.{z}.")]:
                    del self.holds[d]
            if occ is not None:
                self.last_occ[z] = occ
            self.presence[z] = msg
        elif topic == self.T["occupants"]:
            self.occupants = msg
        elif topic == self.T["cfp"]:
            rec = msg.get("receiver")
            if rec == "*" or rec == self.agent_id or (isinstance(rec, list) and self.agent_id in rec):
                self.cfps.append(msg)
        elif topic.startswith(self.T["replies"] + "/"):
            self.on_reply(msg)
        elif parts[3] == "actuators" and parts[-1] == "state":
            dev = msg.get("device_id")
            if isinstance(msg.get("state"), dict):
                self.states[dev] = msg["state"]
            pend = self.pending.get(dev)
            if msg.get("accepted") is False and msg.get("corr_id") and pend:
                # odrzucenie przez symulator: /state przychodzi przed następnym taktem (ta sama kolejność
                # u każdego przebiegu), więc reagujemy tutaj, a nie na kopię wyniku od guardiana
                self.on_rejected(dev, pend[0], msg.get("reason"), msg.get("field"), "symulator")
            elif pend and isinstance(msg.get("state"), dict) and \
                    all(msg["state"].get(k) == v for k, v in pend[0].items()):
                self.pending.pop(dev, None)
        elif parts[3] == "sensors":
            st, z = parts[5], msg.get("zone_id")
            try:
                ts = epoch(msg["ts"])
            except Exception:
                return
            if st == "occupancy" and z in self.occ:
                self.occ[z].add(ts, msg.get("value"), msg.get("quality"), msg.get("confidence"))
            elif st == "motion" and z in self.pir:
                self.pir[z].add(ts, msg.get("value"), msg.get("quality"))
            else:
                self.on_sensor(st, z, ts, msg)

    def on_sensor(self, sensor_type, zone, ts, msg):
        pass

    # ------------------------------------------------------------------ odrzucenia
    def on_reply(self, msg):
        perf = msg.get("performative")
        if perf in ("accept_proposal", "reject_proposal"):
            for ra in msg.get("rejected_actions", []):
                dev = ra.get("device_id")
                if ra.get("reason") == "user_hold" and ra.get("hold_until_ts"):
                    self.holds[dev] = epoch(ra["hold_until_ts"])
                    self.log.info("%s: wstrzymane do %s (polecenie mieszkańca)", dev, ra["hold_until_ts"][11:19])
                elif ra.get("reason") == "conflict_lost":
                    self.suppressed[pkey(dev, ra.get("params"))] = self.now + 10
                self.pending.pop(dev, None)
            return
        # od guardiana: odmowa bramki (wynik symulatora bierzemy z /state, patrz on_message)
        if perf == "failure" and msg.get("result") == "gate_denied" and msg.get("device_id"):
            self.on_rejected(msg["device_id"], msg.get("params") or {}, msg.get("reason"), msg.get("field"), "guardian")

    def on_rejected(self, dev, params, reason, field, by):
        self.pending.pop(dev, None)
        if reason in ("actuator_failed", "device_cooldown"):
            prev = self.backoff.get(dev, (0, 30))[1]
            dur = min(600.0, prev * 2)
            self.backoff[dev] = (self.now + dur, dur)
            self.log.warning("%s: %s (%s) -> nie wysyłam przez %.0f s", dev, reason, by, dur)
        elif reason in VALUE_ERRORS:
            self.bad.add(pkey(dev, params))
            self.log.warning("%s: %s pole %s (%s) -> te parametry na czarnej liście", dev, reason, field, by)
        elif reason in FRESHNESS_ERRORS:
            self.log.info("%s: %s (%s) -> decyzja w następnym takcie na świeżych danych", dev, reason, by)
        else:
            self.suppressed[pkey(dev, params)] = self.now + self.suppress_s
            self.log.info("%s: odrzucone %s (%s) -> nie ponawiam tych parametrów przez %.0f s", dev, reason, by,
                          self.suppress_s)

    def blocked(self) -> dict:
        out = {}
        for dev, (until, _) in self.backoff.items():
            if until > self.now:
                out[dev] = "device_failed"
        for dev, until in self.holds.items():
            if until > self.now:
                out[dev] = "user_hold"
        return out

    def allowed(self, a: dict, check_pending=True) -> bool:
        dev, params = a["device_id"], a["params"]
        k = pkey(dev, params)
        if k in self.bad or self.suppressed.get(k, -1) > self.now:
            return False
        if check_pending:
            pend = self.pending.get(dev)
            if pend and pend[0] == params and self.tick - pend[1] < 30:
                return False
        return True

    # ------------------------------------------------------------------ przekonania wspólne
    def zone_presence(self, z: str) -> dict:
        """Obecność z agent.context; gdy jego estymata jest stara albo agent jest offline — własna."""
        p = self.presence.get(z)
        if p and self.tick - int(p.get("tick", -10 ** 9)) <= 30 and self.is_online(P.CONTEXT):
            return {"occupied": p.get("occupied"), "quality": p.get("quality"), "activity": p.get("activity"),
                    "evidence_age_s": p.get("last_evidence_age_s"), "source": P.CONTEXT,
                    "failed_sensors": p.get("failed_sensors", [])}
        o, r = self.occ[z], self.pir[z]
        ages = [a for a in (o.true_age(self.now), r.true_age(self.now)) if a is not None]
        ev = min(ages) if ages else None
        if o.status(self.now) == "failed" and r.status(self.now) == "failed":
            occ, q = None, "failed"
        else:
            occ, q = ev is not None and ev <= 120, "uncertain"
        return {"occupied": occ, "quality": q, "activity": None, "evidence_age_s": None if ev is None else int(ev),
                "source": "fallback (agent.context niedostępny)", "failed_sensors": []}

    def base_beliefs(self) -> dict:
        return {"tick": self.tick, "now": self.now_iso, "local_time": self.local_time, "period": self.period,
                "day_type": self.day_type, "blocked": self.blocked()}

    def beliefs(self) -> dict:
        raise NotImplementedError

    def after_decide(self, beliefs: dict):
        pass

    # ------------------------------------------------------------------ runda
    def on_tick(self):
        self.decided = False

    def ready(self) -> bool:
        return (self.occupants.get("tick") == self.tick or not self.is_online(P.CONTEXT)
                or self.timed_out())

    def step(self):
        if not self.decided and self.ready():
            self.decided = True
            b = self.beliefs()
            acts = [a for a in self.policy.decide(b) if self.allowed(a)]
            if acts:
                conv = f"auto-{self.agent_id}-{self.tick}"
                prio = max(a["priority"] for a in acts)
                kind = "safety" if any(a["kind"] == "safety" for a in acts) else "auto"
                self.say(self.T["proposals"], "propose", P.COORDINATOR, conv, priority=prio, kind=kind,
                         actions=acts, rationale=f"{len(acts)} akcji z reguł ({self.role})")
                for a in acts:
                    self.pending[a["device_id"]] = (a["params"], self.tick)
            self.after_decide(b)   # dodatkowe propozycje tej rundy — zawsze przed ack (powtarzalność)
            self.ack()
        if self.decided and self.cfps:
            b = self.beliefs()
            for cfp in self.cfps:
                self.answer_cfp(cfp, b)
            self.cfps = []

    def answer_cfp(self, cfp: dict, b: dict):
        r = self.policy.respond(cfp, b)
        perf = r["performative"]
        acts = [a for a in r.get("actions", []) if self.allowed(a, check_pending=False)]
        if perf == "propose" and not acts:
            perf, r = "refuse", {"refuse_reason": "previously_rejected"}
        content = {"priority": P.PRIO_INTENT, "kind": "intent", "actions": acts}
        if perf == "refuse":
            content["refuse_reason"] = r.get("refuse_reason")
            content["rationale"] = f"Odmowa: {r.get('refuse_reason')}"
        elif perf == "inform":
            content["answer"] = r.get("answer", "")
            content["rationale"] = "Odpowiedź na pytanie o stan"
        else:
            content["rationale"] = f"Oferta {self.role} dla intencji {cfp.get('intent')}"
        self.say(self.T["proposals"], perf, P.COORDINATOR, cfp.get("conversation_id"), corr_id=cfp.get("msg_id"),
                 **content)
        for a in acts:
            self.pending[a["device_id"]] = (a["params"], self.tick)
        self.log.info("cfp %s (%s) -> %s %s", cfp.get("conversation_id"), cfp.get("intent"), perf,
                      [a["device_id"] for a in acts] or r.get("refuse_reason") or "")
