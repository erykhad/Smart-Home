"""Wymienne moduły decyzyjne (punkt wymiany na fazę 4).

Agent wybiera politykę w konfiguracji (`config/mas.yaml`: `agents.<rola>.policy`). W fazie 3 jest
tylko `rules`; w fazie 4 dochodzi `llm` z tym samym interfejsem, bez zmiany reszty agenta:

  voice:       interpret(text, resident_id, beliefs) -> {intent, slots, confidence, prompt_injection_flag}
  lighting:    decide(beliefs) -> [akcja];   respond(cfp, beliefs) -> odpowiedź na cfp
  climate:     decide(beliefs) -> [akcja];   respond(cfp, beliefs) -> odpowiedź na cfp
  coordinator: resolve(candidates, holds, now) -> (zwycięzcy, przegrani, konflikty)

`beliefs` to zwykły słownik (JSON) — w fazie 4 trafi wprost do promptu. Akcja:
  {"device_id", "params", "reason", "priority", "kind"}  (+ opcjonalnie "prev_params")
Odpowiedź na cfp: {"performative": "propose"|"refuse"|"inform", "actions", "refuse_reason", "answer"}.
"""
from __future__ import annotations

from . import rules

POLICIES = {
    "voice": {"rules": rules.VoiceRules},
    "lighting": {"rules": rules.LightingRules},
    "climate": {"rules": rules.ClimateRules},
    "coordinator": {"rules": rules.CoordinatorRules},
}


def get_policy(role: str, name: str, cfg: dict):
    try:
        cls = POLICIES[role][name]
    except KeyError:
        raise SystemExit(f"nieznana polityka '{name}' dla roli {role}; dostępne: {sorted(POLICIES.get(role, {}))}")
    return cls(cfg)
