# Architecture Decision Records (ADR)

Krótkie zapisy decyzji architektonicznych: kontekst → decyzja → konsekwencje. Nowa decyzja = nowy plik `NNNN-tytul.md` (numeracja rosnąca). Decyzji się nie edytuje; zmianę zapisuje się nowym ADR ze statusem „zastępuje NNNN”.

| ADR | Decyzja | Status |
|---|---|---|
| [0001](0001-zegar-symulacji.md) | Zegar symulacji i osobne strumienie RNG z seeda | przyjęta |
| [0002](0002-lockstep.md) | Tryb lockstep: takt decyzji + potwierdzenie agenta | przyjęta |
| [0003](0003-izolacja-ground-truth.md) | Izolacja ground truth: plik w katalogu symulatora + ACL brokera | przyjęta |
| [0004](0004-walidacja-w-symulatorze.md) | Symulator waliduje każde `/cmd` niezależnie od guardiana | przyjęta |
| [0005](0005-stos-technologiczny.md) | Python + paho-mqtt + Mosquitto, wizualizator bez frameworka | przyjęta |
