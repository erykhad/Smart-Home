"""Jeden agent wariantu A jako osobny proces:  python -m homemind.mas.run --role climate [--config config/mas.yaml]"""
from __future__ import annotations

import sys

ROLES = {
    "context": "homemind.mas.agents.context:ContextAgent",
    "voice": "homemind.mas.agents.voice:VoiceAgent",
    "lighting": "homemind.mas.agents.lighting:LightingAgent",
    "climate": "homemind.mas.agents.climate:ClimateAgent",
    "habits": "homemind.mas.agents.habits:HabitsAgent",
    "coordinator": "homemind.mas.agents.coordinator:CoordinatorAgent",
    "guardian": "homemind.mas.agents.guardian:GuardianAgent",
}


def load(role: str):
    import importlib
    mod, cls = ROLES[role].split(":")
    return getattr(importlib.import_module(mod), cls)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--role" not in argv:
        raise SystemExit(f"użycie: python -m homemind.mas.run --role {{{','.join(ROLES)}}} [--config …]")
    i = argv.index("--role")
    role = argv[i + 1]
    del argv[i:i + 2]
    if role not in ROLES:
        raise SystemExit(f"nieznana rola {role}; dostępne: {', '.join(ROLES)}")
    from .base import main_for
    main_for(load(role), argv)


if __name__ == "__main__":
    main()
