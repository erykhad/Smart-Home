# ADR 0002: Tryb lockstep — takt decyzji i potwierdzenie agenta

- **Status:** przyjęta (2026-12-11, faza 2)

## Kontekst
Agent jest w pętli: jego polecenia zmieniają świat. Bez synchronizacji polecenie wysłane „po odczycie z 07:14:30” trafi do symulatora po różnym czasie zależnie od obciążenia, a przy `speed = 120` lub w trybie wsadowym nawet kilka taktów później. Log GT przestaje być powtarzalny. Dodatkowo po fazie 1 wymagana jest ta sama kadencja decyzji dla obu wariantów MAS.

## Decyzja
- Symulator publikuje `context/time` co `decision_period_s` (10 s symulacji). Każda taka wiadomość to moment decyzji dla wszystkich agentów decyzyjnych.
- Agent po decyzji wysyła swoje `/cmd`, a potem `agents/ack/{agent_id}` z `tick` i liczbą poleceń (`cmds`).
- Symulator nie przesuwa czasu, dopóki nie ma potwierdzeń od agentów z `lockstep.agents`, którzy są online (heartbeat), i nie odebrał zapowiedzianej liczby poleceń. Polecenia wykonuje w stałej kolejności (`source.id`, kolejność nadania).
- Timeout (`lockstep.timeout_ms`) chroni przed zawieszeniem; przekroczenie jest zapisywane w GT jako `lockstep_timeout`.

## Konsekwencje
- Identyczny log GT dla tego samego seeda, także w trybie wsadowym (2 h symulacji ≈ 8 s).
- Wolny agent (LLM w fazie 4) spowalnia symulację, ale nie dostaje mniej decyzji — porównanie jest uczciwe. Latencję mierzymy osobno.
- Nowy temat `agents/ack/+` i pola w `context/time` — wpis w `CHANGELOG.md`.
- Tryb można wyłączyć (`lockstep.enabled: false` / `--no-lockstep`), np. do ręcznych testów bez agenta.
