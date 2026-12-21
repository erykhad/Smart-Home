# Architecture Decision Records (ADR)

Krótkie zapisy decyzji architektonicznych: kontekst → decyzja → konsekwencje. Nowa decyzja = nowy plik `NNNN-tytul.md` (numeracja rosnąca). ADR 0001–0003 to decyzje z fazy 1 (spisane retrospektywnie w fazie 2), ADR 0004–0008 — decyzje fazy 2, ADR 0009–0011 — fazy 3. Decyzji się nie edytuje; zmianę zapisuje się nowym ADR ze statusem „zastępuje NNNN”.

| ADR | Decyzja | Faza | Status |
|---|---|---|---|
| [0001](0001-mqtt-i-wspolny-kontrakt.md) | MQTT + JSON i jeden kontrakt dla wszystkich komponentów | 1 | przyjęta |
| [0002](0002-identyczne-io-obu-wariantow.md) | Identyczne wejścia i wyjścia obu wariantów MAS | 1 | przyjęta |
| [0003](0003-guardian-bez-llm.md) | Guardian zawsze deterministyczny, LLM nie publikuje na `/cmd` | 1 | przyjęta |
| [0004](0004-zegar-symulacji.md) | Zegar symulacji i osobne strumienie RNG z seeda | 2 | przyjęta |
| [0005](0005-lockstep.md) | Tryb lockstep: takt decyzji + potwierdzenie agenta | 2 | przyjęta |
| [0006](0006-izolacja-ground-truth.md) | Izolacja ground truth: plik w katalogu symulatora + ACL brokera | 2 | przyjęta |
| [0007](0007-walidacja-w-symulatorze.md) | Symulator waliduje każde `/cmd` niezależnie od guardiana | 2 | przyjęta |
| [0008](0008-stos-technologiczny.md) | Python + paho-mqtt + Mosquitto, wizualizator bez frameworka | 2 | przyjęta |
| [0009](0009-protokol-agentow-contract-net.md) | Protokół agentów (performatywy) i Contract Net dla poleceń głosowych, rozstrzyganie priorytetów | 3 | przyjęta |
| [0010](0010-runda-decyzyjna.md) | Runda decyzyjna 7 agentów w jednym takcie lockstep (kolejność, powtarzalność) | 3 | przyjęta |
| [0011](0011-guardian-jedyny-nadawca-cmd.md) | Guardian jedynym nadawcą `/cmd`; `stale_command`, pole `field`, kolejność walidacji | 3 | przyjęta |
