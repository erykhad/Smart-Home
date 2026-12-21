"""agent.voice — interpretacja transkrypcji `voice_text` -> intencja (kontrakt §6.2).

Transkrypcje zbiera między taktami, a w takcie publikuje intencje (`inform` do koordynatora) i ack.
Moduł interpretacji jest wymienny: `agents.voice.policy` (faza 3: `rules` — słownik i sloty; faza 4: `llm`).
Niska pewność rozpoznania mówiącego (`resident_confidence < 0,6`) => intencja bez założenia tożsamości.
"""
from __future__ import annotations

from .. import protocol as P
from ..base import Agent, main_for
from ..policies import get_policy


class VoiceAgent(Agent):
    role = "voice"

    def __init__(self, cfg, house="h1"):
        super().__init__(cfg, house)
        self.policy = get_policy("voice", self.acfg.get("policy", "rules"), self.acfg)
        self.buffer = []

    def subscriptions(self):
        return [(f"{self.pfx}/sensors/+/voice_text/+", 1)]

    def reset(self):
        self.buffer = []

    def on_message(self, topic, msg):
        if "/voice_text/" in topic and isinstance(msg.get("text"), str):
            self.buffer.append(msg)

    def on_tick(self):
        for i, m in enumerate(self.buffer):
            rid = m.get("resident_id")
            if rid in (None, "unknown") or float(m.get("resident_confidence") or 0) < 0.6:
                rid = None   # tożsamość niepewna (kontrakt §5.4)
            res = self.policy.interpret(m["text"], rid)
            conv = f"cv-{self.tick}-{i}"
            self.say(self.T["intents"], "inform", P.COORDINATOR, conv, zone_id=m.get("zone_id"),
                     corr_id=m.get("msg_id"), intent=res["intent"], slots=res["slots"], resident_id=rid,
                     confidence=round(res["confidence"] * float(m.get("stt_confidence") or 1.0), 2),
                     parser=self.acfg.get("policy", "rules") if self.acfg.get("policy") != "rules" else "classic",
                     text=m["text"], prompt_injection_flag=bool(res.get("prompt_injection_flag")))
            self.log.info("„%s” -> %s %s%s", m["text"], res["intent"], res["slots"],
                          " [PROMPT INJECTION]" if res.get("prompt_injection_flag") else "")
        self.buffer = []
        self.ack()


def main(argv=None):
    main_for(VoiceAgent, argv)
