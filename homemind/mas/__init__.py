"""Wariant A (faza 3): klasyczny system wieloagentowy HomeMind.

Każdy agent to osobny proces i osobny klient MQTT (`python -m homemind.mas.run --role <rola>`),
który zna świat wyłącznie z wiadomości (`sensors/*`, `context/*`, `/state`, `agents/*`).
Uruchomienie wszystkich naraz: `python -m homemind.mas` (osobne podprocesy).

Moduły:
- base.py      — wspólna pętla agenta: MQTT, heartbeat + LWT, takt `context/time`, ack, protokół §1.5
- beliefs.py   — przekonania z czujników: wiek odczytu, filtr szumu, wykrywanie awarii
- protocol.py  — tematy i performatywy (kontrakt §1.5, §6)
- safety.py    — deterministyczne reguły guardiana (docs/llm.md §2)
- policies/    — wymienne moduły decyzyjne `decide(beliefs) -> akcje` (policy: rules; w fazie 4: llm)
- agents/      — role: context, voice, lighting, climate, habits, coordinator, guardian
"""
