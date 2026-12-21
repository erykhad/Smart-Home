"""agent.guardian — deterministyczny walidator bezpieczeństwa (kontrakt §6.4, docs/llm.md §2, ADR 0003).

Jedyny agent z prawem zapisu na `/cmd` (konto brokera `guardian`). W takcie, po ack koordynatora:
  plan (`request` na `agents/decisions`) -> `safety.check_plan` -> `/cmd` dla akcji dozwolonych (z `reason`
  i `basis_ts`), wynik bramki (`inform`, `gate`) na `agents/decisions`, `failure` do proponujących dla akcji
  odrzuconych, ack z liczbą poleceń. Wynik z symulatora (`/state`) odsyła proponującym (`inform`/`failure`).

Guardian nie ufa koordynatorowi (w fazie 4 to LLM): flagę prompt injection i urządzenia wykluczone
(„nie budź Bartka”) bierze z `agents/intents` i sam sprawdza tekst polecenia.
Gdy koordynator jest offline, wykonuje tylko propozycje `safety` (np. wyłączenie grzania przy otwartym oknie).
"""
from __future__ import annotations

from ...catalog import ACTUATORS
from ...common import actuator_topic
from .. import protocol as P
from ..base import Agent, epoch, main_for
from ..safety import DEFAULT_RULES, GuardianView, check_plan, injection_suspected


class GuardianAgent(Agent):
    role = "guardian"
    mqtt_account = "guardian"
    upstream = [P.COORDINATOR]

    def __init__(self, cfg, house="h1"):
        super().__init__(cfg, house)
        self.rules = dict(DEFAULT_RULES, **(self.acfg.get("rules", {}) or {}))
        self.reset()

    def subscriptions(self):
        p = self.pfx
        return [(self.T["decisions"], 1), (self.T["intents"], 1), (self.T["proposals"], 1),
                (f"{p}/sensors/+/contact/+", 1), (f"{p}/actuators/+/+/+/state", 1)]

    def reset(self):
        self.view = GuardianView()
        self.requests: list[dict] = []
        self.safety_props: list[dict] = []
        self.injected: set[str] = set()
        self.forbidden: dict[str, list] = {}
        self.sent: dict[str, dict] = {}     # msg_id /cmd -> akcja z planu
        self.stats = {"cmds": 0, "denied": 0}

    def on_message(self, topic, msg):
        parts = topic.split("/")
        if topic == self.T["decisions"]:
            if msg.get("source", {}).get("id") == P.COORDINATOR and msg.get("performative") == "request" \
                    and msg.get("tick") == self.tick:
                self.requests.append(msg)
        elif topic == self.T["intents"]:
            conv = msg.get("conversation_id")
            if msg.get("prompt_injection_flag") or injection_suspected(msg.get("text") or ""):
                self.injected.add(conv)
            ex = (msg.get("slots") or {}).get("exclude_zone_id")
            if ex:
                self.forbidden[conv] = [d for d, a in ACTUATORS.items() if a.zone == ex and a.actuator_type != "speaker"]
        elif topic == self.T["proposals"]:
            if msg.get("tick") == self.tick and any(a.get("kind") == "safety" for a in msg.get("actions", [])):
                self.safety_props.append(msg)
        elif parts[3] == "sensors" and parts[5] == "contact":
            self.view.windows[msg.get("source", {}).get("id")] = msg.get("value")
        elif parts[3] == "actuators" and parts[-1] == "state":
            self.on_state(msg)

    def on_state(self, msg):
        dev = msg.get("device_id")
        if msg.get("reason") == "actuator_failed":
            self.view.failed_at[dev] = self.now
        elif msg.get("accepted") and msg.get("corr_id"):
            self.view.failed_at.pop(dev, None)
        a = self.sent.pop(msg.get("corr_id"), None) if msg.get("corr_id") else None
        if a is None or a["proposer"] == self.agent_id:
            return
        ok = bool(msg.get("accepted"))
        self.say(f"{self.T['replies']}/{a['proposer']}", "inform" if ok else "failure", a["proposer"],
                 a.get("conversation_id"), zone_id=a.get("zone_id"), corr_id=msg.get("corr_id"),
                 proposal_id=a.get("proposal_id"), device_id=dev, params=a["params"],
                 result="accepted" if ok else "rejected", reason=msg.get("reason"), field=msg.get("field"))

    def on_tick(self):
        self.requests = [r for r in self.requests if r.get("tick") == self.tick]
        self.safety_props = [p for p in self.safety_props if p.get("tick") == self.tick]

    def step(self):
        if self.acked:
            return
        # bez koordynatora czekamy bezpośrednio na agentów domenowych (ich propozycje bezpieczeństwa)
        waits = [P.COORDINATOR] if self.is_online(P.COORDINATOR) else list(P.CONTRACTORS)
        if not (self.upstream_done(waits) or self.timed_out()):
            return
        actions, basis, corr = [], None, None
        for r in self.requests:
            for a in r.get("actions", []):
                actions.append(dict(a, _corr=r["msg_id"], _basis=r.get("basis_ts") or r["ts"]))
            b = epoch(r.get("basis_ts") or r["ts"])
            basis = b if basis is None else min(basis, b)
            corr = corr or r["msg_id"]
        if not self.is_online(P.COORDINATOR):
            # tryb awaryjny: bez koordynatora przepuszczamy tylko akcje bezpieczeństwa
            for p in self.safety_props:
                for a in p.get("actions", []):
                    if a.get("kind") == "safety":
                        actions.append(dict(a, proposal_id=p["msg_id"], proposer=p["source"]["id"],
                                            conversation_id=p.get("conversation_id"), _corr=p["msg_id"],
                                            _basis=p.get("basis_ts") or p["ts"]))
                b = epoch(p.get("basis_ts") or p["ts"])
                basis = b if basis is None else min(basis, b)
        n = 0
        if actions:
            allowed, rejected = check_plan(actions, self.view, self.rules, self.now, basis, self.injected,
                                           self.forbidden)
            for a in allowed:
                n += self.send_cmd(a)
            for a in rejected:
                self.stats["denied"] += 1
                if a.get("proposer") and a["proposer"] != self.agent_id:
                    self.say(f"{self.T['replies']}/{a['proposer']}", "failure", a["proposer"],
                             a.get("conversation_id"), zone_id=a.get("zone_id"), corr_id=a.get("_corr"),
                             proposal_id=a.get("proposal_id"), device_id=a.get("device_id"), params=a.get("params"),
                             result="gate_denied", reason=a["gate_reason"], field=a.get("field"))
                self.log.warning("ODMOWA %s %s: %s", a.get("device_id"), a.get("params"), a["gate_reason"])
            gate = "allow" if not rejected else ("deny" if not allowed else "allow_partial")
            strip = lambda a: {k: v for k, v in a.items() if not k.startswith("_")}
            self.say(self.T["decisions"], "inform", "*", f"plan-{self.tick}", corr_id=corr, gate=gate,
                     actions=[strip(a) for a in allowed], rejected_actions=[strip(a) for a in rejected],
                     reasons=sorted({a["gate_reason"] for a in rejected}))
        self.requests, self.safety_props = [], []
        self.ack(cmds=n)

    def send_cmd(self, a: dict) -> int:
        dev = ACTUATORS[a["device_id"]]
        msg = self.env(dev.zone, corr_id=a.get("_corr"), actuator_type=dev.actuator_type, device_id=dev.device_id,
                       params=a["params"], reason=(a.get("reason") or "")[:300],
                       basis_ts=a.get("_basis") or self.now_iso)
        self.publish(actuator_topic(self.house, dev.zone, dev.actuator_type, dev.device_id, "cmd"), msg, qos=1)
        self.sent[msg["msg_id"]] = a
        self.view.record_cmd(dev.device_id, self.now)
        self.stats["cmds"] += 1
        return 1


def main(argv=None):
    main_for(GuardianAgent, argv)
