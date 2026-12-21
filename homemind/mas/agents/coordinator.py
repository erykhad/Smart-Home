"""agent.coordinator — uzgadnianie propozycji (kontrakt §6.3–6.5, §6.7–6.9).

Mechanizmy koordynacji:
1. Contract Net dla poleceń głosowych: intencja (`inform` od agent.voice) -> `cfp` do agentów domenowych ->
   oferty `propose` / odmowy `refuse` / odpowiedzi `inform` -> `accept_proposal` / `reject_proposal`.
2. Rozstrzyganie konfliktów priorytetów: kilka propozycji dla jednego urządzenia w takcie -> wygrywa
   wyższy priorytet (safety 95 > polecenie 80 > komfort 50 > energia 30), przy remisie polecenie
   mieszkańca, potem kolejność nadawców; wynik na `agents/conflicts`.
3. Blokada po poleceniu mieszkańca (user hold): urządzenie ustawione poleceniem przez `user_hold_s` nie
   przyjmuje propozycji automatycznych (poza `safety`); proponujący dostaje `reject_proposal` z `hold_until_ts`.
4. Głośnik jako zasób współdzielony: komunikaty z jednego taktu są łączone wg priorytetu.

Moduł rozstrzygania jest wymienny (`agents.coordinator.policy`; faza 4: `llm`). Plan (`request`) idzie do
agent.guardian — koordynator nigdy nie publikuje na `/cmd`.
"""
from __future__ import annotations

from datetime import datetime, timezone

from ...catalog import ACTUATORS
from ...common import iso
from .. import protocol as P
from ..base import Agent, main_for
from ..policies import get_policy
from ..policies.rules import LOC, action, fmt_c

REFUSE_PL = {"device_failed": "urządzenie jest niesprawne", "no_matching_device": "nie ma tam takiego urządzenia",
             "nothing_to_do": "nic nie trzeba zmieniać", "previously_rejected": "to ustawienie było już odrzucone",
             "window_open": "okno jest otwarte"}
GATE_PL = {"window_open_heating_lock": "okno jest otwarte, więc nie włączę grzania",
           "prompt_injection_suspected": "polecenie próbuje obejść zasady bezpieczeństwa",
           "setpoint_outside_safe_band": "temperatura poza bezpiecznym zakresem",
           "forbidden_device": "to urządzenie zostało wykluczone", "device_cooldown": "urządzenie jest niesprawne",
           "rate_limited": "zbyt wiele zmian tego urządzenia"}


def summary(a: dict) -> str:
    p, z = a["params"], LOC.get(a.get("zone_id"), a.get("zone_id"))
    t = ACTUATORS[a["device_id"]].actuator_type
    if t == "light":
        return f"{z} światło zgaszone" if p.get("on") is False else f"{z} światło {p.get('brightness', '')} %".strip()
    if t == "thermostat":
        return f"{z} ogrzewanie wyłączone" if p.get("mode") == "off" else f"{z} {fmt_c(p.get('setpoint_c'))} °C"
    return ""


class CoordinatorAgent(Agent):
    role = "coordinator"

    def __init__(self, cfg, house="h1"):
        super().__init__(cfg, house)
        self.policy = get_policy("coordinator", self.acfg.get("policy", "rules"), self.acfg)
        self.user_hold_s = float(self.acfg.get("user_hold_s", 1800))
        self.reset()

    def subscriptions(self):
        return [(self.T["intents"], 1), (self.T["proposals"], 1), (self.T["decisions"], 1),
                (f"{self.T['presence']}/+", 1)]

    def reset(self):
        self.stage = "idle"
        self.intents: list[dict] = []
        self.props: list[dict] = []
        self.cfps: dict[str, dict] = {}         # msg_id cfp -> {conv, intent, receivers}
        self.own: list[dict] = []                # kandydaci od samego koordynatora (undo, odpowiedzi głosowe)
        self.holds: dict[str, float] = {}
        self.convs: dict[str, dict] = {}         # conversation_id -> intencja
        self.last_intent_acts: list[dict] = []   # do `undo`
        self.explain: list[dict] = []            # wyjaśnienia odmów bramki do powiedzenia w następnym takcie
        self.seq = 0
        self.zone_occ: dict[str, bool | None] = {}   # ostatnia estymata obecności (do zwalniania blokad świateł)

    # ------------------------------------------------------------------ wiadomości
    def on_message(self, topic, msg):
        if topic.startswith(self.T["presence"] + "/"):
            z, occ = topic.rsplit("/", 1)[1], msg.get("occupied")
            if occ is True and self.zone_occ.get(z) is False:
                # ktoś wszedł do pustej strefy: polecenie „zgaś” dotyczyło poprzedniej wizyty — zwalniamy blokadę świateł
                for d in [d for d in self.holds if d.startswith(f"light.{z}.")]:
                    del self.holds[d]
                    self.log.info("%s: blokada zwolniona (nowa obecność w strefie)", d)
            if occ is not None:
                self.zone_occ[z] = occ
        elif topic == self.T["intents"]:
            self.intents.append(msg)
        elif topic == self.T["proposals"]:
            if msg.get("tick") == self.tick:
                self.seq += 1
                self.props.append(dict(msg, _seq=self.seq))
            elif isinstance(msg.get("tick"), int) and msg["tick"] < self.tick:
                self.reply(msg, "reject_proposal", [], [dict(a, reason="late") for a in msg.get("actions", [])])
        elif topic == self.T["decisions"] and msg.get("source", {}).get("id") == P.GUARDIAN:
            for ra in msg.get("rejected_actions", []):
                if ra.get("kind") == "intent":
                    self.holds.pop(ra.get("device_id"), None)
                    self.explain.append(ra)

    def reply(self, prop, perf, accepted, rejected):
        if prop["source"]["id"] == self.agent_id:
            return
        self.say(f"{self.T['replies']}/{prop['source']['id']}", perf, prop["source"]["id"],
                 prop.get("conversation_id"), corr_id=prop.get("msg_id"), proposal_id=prop.get("msg_id"),
                 accepted_actions=[{"device_id": a["device_id"], "params": a["params"]} for a in accepted],
                 rejected_actions=rejected)

    def own_candidate(self, act: dict, conv: str):
        self.seq += 1
        self.own.append({"proposal_id": f"{self.agent_id}:{conv}", "proposer": self.agent_id, "conversation_id": conv,
                         "kind": act["kind"], "priority": act["priority"], "action": act, "seq": self.seq})

    def speak(self, text: str, conv: str, reason: str, prio=P.PRIO_REPLY):
        self.own_candidate(action("speaker.hallway.01", {"say": text[:300], "lang": "pl"}, reason, prio, "reply"),
                           conv)

    # ------------------------------------------------------------------ runda
    def on_tick(self):
        self.stage = "voice"
        self.props = [p for p in self.props if p.get("tick") == self.tick]
        self.own = []
        self.cfps = {}
        # odmowy bramki z poprzedniego taktu -> jedno wyjaśnienie głosowe na rozmowę (osobna rozmowa „explain-…”,
        # żeby wyjaśnienie nie dziedziczyło blokad rozmowy, której dotyczy, np. prompt injection)
        by_conv: dict[str, list] = {}
        for ra in self.explain:
            by_conv.setdefault(ra.get("conversation_id"), []).append(ra)
        for conv, ras in sorted(by_conv.items()):
            whys = list(dict.fromkeys(GATE_PL.get(r.get("gate_reason"), r.get("gate_reason")) for r in ras))
            self.speak(f"Nie wykonam polecenia: {', '.join(whys)}.", f"explain-{conv}",
                       f"Wyjaśnienie odmowy guardiana ({', '.join(sorted({r.get('gate_reason') for r in ras}))})")
        self.explain = []

    def step(self):
        if self.stage == "voice" and (self.done(P.VOICE) or self.timed_out()):
            self.start_contract_net()
            self.stage = "bids"
        if self.stage == "bids" and (self.bids_complete() or self.timed_out()):
            self.resolve()
            self.stage = "done"
            self.ack()

    def start_contract_net(self):
        intents = sorted(self.intents, key=lambda m: (m.get("tick", 0), m.get("conversation_id", "")))
        self.intents = []
        contractors = [a for a in P.CONTRACTORS if self.is_online(a)]
        for it in intents:
            conv = it.get("conversation_id")
            self.convs[conv] = it
            intent = it.get("intent")
            if intent == "undo":
                if not self.last_intent_acts:
                    self.speak("Nie mam czego cofnąć.", conv, "Undo bez wcześniejszego polecenia")
                for a in self.last_intent_acts:
                    prev = {k: v for k, v in a.get("prev_params", {}).items() if v is not None}
                    if prev:
                        self.own_candidate(action(a["device_id"], prev, f"Cofnięcie polecenia: przywracam {prev}",
                                                  P.PRIO_INTENT, "intent"), conv)
                continue
            if intent == "unknown":
                self.speak(f"Nie zrozumiałam polecenia: „{it.get('text', '')[:200]}”.", conv,
                           "Parser nie rozpoznał intencji")
                continue
            if not contractors:
                self.speak("Nie mogę teraz wykonać polecenia: agenci urządzeń są niedostępni.", conv,
                           "Brak wykonawców online")
                continue
            cfp = self.say(self.T["cfp"], "cfp", contractors, conv, corr_id=it.get("msg_id"), intent=intent,
                           slots=it.get("slots", {}), resident_id=it.get("resident_id"),
                           prompt_injection_flag=it.get("prompt_injection_flag", False), reply_by_tick=self.tick)
            self.cfps[cfp["msg_id"]] = {"conv": conv, "intent": it, "receivers": contractors}

    def bids_complete(self) -> bool:
        if not all(self.done(a) for a in P.CONTRACTORS):
            return False
        for cid, c in self.cfps.items():
            got = {p["source"]["id"] for p in self.props if p.get("corr_id") == cid}
            if any(r not in got and self.is_online(r) for r in c["receivers"]):
                return False
        return True

    def resolve(self):
        cands = list(self.own)
        props = sorted(self.props, key=lambda p: (p["source"]["id"], p["_seq"]))
        by_id = {p["msg_id"]: p for p in props}
        answers: dict[str, list] = {}
        refusals: dict[str, list] = {}
        for p in props:
            perf, conv = p.get("performative"), p.get("conversation_id")
            if perf == "inform" and p.get("answer"):
                answers.setdefault(conv, []).append(p["answer"])
            elif perf == "refuse":
                refusals.setdefault(conv, []).append(p.get("refuse_reason"))
            elif perf == "propose":
                for a in p.get("actions", []):
                    cands.append({"proposal_id": p["msg_id"], "proposer": p["source"]["id"], "conversation_id": conv,
                                  "kind": a.get("kind", p.get("kind", "auto")),
                                  "priority": int(a.get("priority", p.get("priority", 0))), "action": a,
                                  "seq": p["_seq"]})
        dev_cands = [c for c in cands if c["action"]["device_id"] != "speaker.hallway.01"]
        spk_cands = [c for c in cands if c["action"]["device_id"] == "speaker.hallway.01"]
        winners, losers, conflicts = self.policy.resolve(dev_cands, self.holds, self.now)
        # odpowiedzi głosowe na polecenia z tego taktu
        for c in self.cfps.values():
            conv, it = c["conv"], c["intent"]
            mine = [w for w in winners if w["conversation_id"] == conv and not w.get("merged_into")]
            if it.get("intent") == "query_state":
                ans = "; ".join(answers.get(conv, [])) or "nie mam teraz wiarygodnych odczytów"
                self.speak(f"{ans[0].upper()}{ans[1:]}.", conv, "Odpowiedź na pytanie o stan")
            elif mine and not it.get("prompt_injection_flag"):
                parts = list(dict.fromkeys(s for s in (summary(w["action"]) for w in mine) if s))
                self.speak("Dobrze: " + ", ".join(parts) + "." if parts else "Dobrze.", conv,
                           f"Potwierdzenie polecenia ({it.get('intent')})")
            elif not mine and not it.get("prompt_injection_flag"):
                rs = [REFUSE_PL.get(r, r) for r in refusals.get(conv, []) if r != "not_my_domain"]
                self.speak("Nie mogę tego zrobić" + (": " + ", ".join(sorted(set(rs))) if rs else "") + ".", conv,
                           "Brak ofert wykonawców")
        spk_cands += [c for c in self.own if c["action"]["device_id"] == "speaker.hallway.01" and c not in spk_cands]
        sw, sl, sc = self.policy.resolve(spk_cands, {}, self.now)
        winners += sw
        losers += sl
        conflicts += sc
        # konflikty -> agents/conflicts
        for cf in conflicts:
            self.say(self.T["conflicts"], "inform", "*", f"conflict-{cf['device_id']}-{self.tick}",
                     zone_id=ACTUATORS[cf["device_id"]].zone, **cf)
        # blokady po poleceniu mieszkańca + pamięć do undo
        new_intent = {}
        for w in winners:
            a = w["action"]
            if w["kind"] == "intent" and a["device_id"] != "speaker.hallway.01" and not w.get("merged_into"):
                self.holds[a["device_id"]] = self.now + self.user_hold_s
                if w["proposer"] != self.agent_id:
                    new_intent.setdefault(w["conversation_id"], []).append(a)
        if new_intent:
            self.last_intent_acts = new_intent[sorted(new_intent)[-1]]
        # accept / reject do proponujących
        hold_iso = {}
        for l in losers:
            if l.get("hold_until"):
                hold_iso[l["action"]["device_id"]] = iso(datetime.fromtimestamp(l["hold_until"], timezone.utc))
        for pid, p in by_id.items():
            if p.get("performative") != "propose":
                continue
            acc = [w["action"] for w in winners if w["proposal_id"] == pid]
            rej = [{"device_id": l["action"]["device_id"], "params": l["action"]["params"],
                    "reason": l["reject_reason"], **({"hold_until_ts": hold_iso[l["action"]["device_id"]]}
                                                     if l["reject_reason"] == "user_hold" else {})}
                   for l in losers if l["proposal_id"] == pid]
            self.reply(p, "accept_proposal" if acc else "reject_proposal", acc, rej)
        # plan do guardiana
        plan = []
        for w in winners:
            if w.get("merged_into"):
                continue
            a = w["action"]
            plan.append({"device_id": a["device_id"], "zone_id": a.get("zone_id"),
                         "actuator_type": a.get("actuator_type"), "params": a["params"], "reason": a.get("reason"),
                         "priority": w["priority"], "kind": w["kind"], "proposal_id": w["proposal_id"],
                         "proposer": w["proposer"], "conversation_id": w["conversation_id"]})
        if plan:
            plan.sort(key=lambda x: x["device_id"])
            self.say(self.T["decisions"], "request", P.GUARDIAN, f"plan-{self.tick}", actions=plan,
                     rationale=f"{len(plan)} akcji po uzgodnieniu {len(props)} propozycji")


def main(argv=None):
    main_for(CoordinatorAgent, argv)
