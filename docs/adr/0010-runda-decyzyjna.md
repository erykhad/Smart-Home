# ADR 0010: Runda decyzyjna w jednym takcie lockstep

- **Status:** przyjęta (2026-12-21, faza 3); rozszerza ADR 0005

## Kontekst
W fazie 2 lockstep czekał na jednego agenta. W fazie 3 jest 7 procesów, które zależą od siebie (kontekst → domeny → koordynator → guardian → `/cmd`). Bez ustalonej kolejności wynik zależałby od czasu ściennego i kolejności dostarczenia wiadomości, a przebiegi nie byłyby powtarzalne.

## Decyzja
- Każdy agent potwierdza takt (`agents/ack/{id}`) dopiero, gdy opublikował wszystko, co wynika z tego taktu. Symulator czeka na ack wszystkich agentów z `lockstep.agents`, którzy są online (heartbeat), maksymalnie `timeout_ms`.
- Kolejność w takcie (kontrakt §6.9): `context/time` → `agent.context` publikuje `presence/*` i `occupants` (z `tick` = sygnał „kontekst gotowy”) → `agent.voice` intencje → koordynator `cfp` → wykonawcy propozycje automatyczne, potem odpowiedzi na `cfp` → koordynator rozstrzyga i wysyła plan (`request`) do guardiana → guardian publikuje `/cmd` i `agents/decisions`, potem ack z liczbą poleceń.
- Agent czeka na zależność tylko wtedy, gdy jest online; gdy zależność jest offline albo minie `round_timeout_ms`, decyduje na tym, co ma (z oznaczeniem w `reason`).
- `msg_id` agentów pochodzą z generatora reseedowanego czasem symulacji i numerem taktu, a odpowiedzi symulatora na `/cmd` agenci biorą z `/state` (przychodzą przed następnym `context/time`).

## Konsekwencje
- Ten sam seed i ta sama konfiguracja dają identyczny log GT także z 7 procesami (sprawdzenie: `eval/faza3.py` → `repro_check.txt`, CI).
- Takt trwa dłużej (kilka wymian MQTT); przy `speed` 0 2 h symulacji to ok. 8 s.
- Zatrzymanie agenta nie blokuje symulatora: LWT zmienia heartbeat na offline, symulator przestaje na niego czekać.
