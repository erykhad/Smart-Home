"""Protokół rozmów agentów (kontrakt §1.5, §6): performatywy, tematy, priorytety."""
from __future__ import annotations

PERFORMATIVES = ("inform", "request", "cfp", "propose", "refuse", "accept_proposal", "reject_proposal", "failure")

# Identyfikatory agentów wariantu A (kontrakt §6)
CONTEXT = "agent.context"
VOICE = "agent.voice"
LIGHTING = "agent.lighting"
CLIMATE = "agent.climate"
HABITS = "agent.habits"
COORDINATOR = "agent.coordinator"
GUARDIAN = "agent.guardian"
ALL_AGENTS = [CONTEXT, VOICE, LIGHTING, CLIMATE, HABITS, COORDINATOR, GUARDIAN]
CONTRACTORS = [LIGHTING, CLIMATE]          # wykonawcy w Contract Net

# Priorytety propozycji (kontrakt §6.3, faza 3)
PRIO_SAFETY = 95
PRIO_INTENT = 80
PRIO_REPLY = 70          # odpowiedź głosowa na polecenie
PRIO_WARNING = 60        # ostrzeżenie głosowe (np. otwarte okno)
PRIO_COMFORT = 50
PRIO_ENERGY = 30

INTENTS = ["set_light", "set_climate", "set_scene_comfort", "set_scene_away", "set_scene_sleep",
           "query_state", "undo", "unknown"]


def topics(pfx: str) -> dict:
    return {
        "time": f"{pfx}/context/time",
        "presence": f"{pfx}/context/presence",          # + /{zone}
        "occupants": f"{pfx}/context/occupants",
        "habits": f"{pfx}/context/habits",
        "intents": f"{pfx}/agents/intents",
        "cfp": f"{pfx}/agents/cfp",
        "proposals": f"{pfx}/agents/proposals",
        "decisions": f"{pfx}/agents/decisions",
        "conflicts": f"{pfx}/agents/conflicts",
        "replies": f"{pfx}/agents/replies",               # + /{agent_id}
        "heartbeat": f"{pfx}/agents/heartbeat",           # + /{agent_id}
        "ack": f"{pfx}/agents/ack",                       # + /{agent_id}
    }
