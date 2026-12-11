# ADR 0001: MQTT + JSON i jeden kontrakt dla wszystkich komponentów

- **Status:** przyjęta (2026-12-05, faza 1; spisana w fazie 2)

## Kontekst
Cztery osoby budują równolegle symulator, dwa warianty MAS i ewaluację. Komponenty muszą się komunikować bez wzajemnych zależności w kodzie, a ewaluacja musi widzieć cały ruch.

## Decyzja
Komunikacja wyłącznie przez broker MQTT (3.1.1), ładunki JSON ze wspólną kopertą `homemind.v1`, prefiks `homemind/v1/{house_id}/`. Wiążący opis tematów, schematów, zakresów i QoS: `contracts/api.md`.

## Konsekwencje
- Każdy komponent można uruchomić, testować i podmienić osobno; dziennik MQTT służy jako audyt.
- Kontrakt jest umową: zmiany po tagu `faza-1` wymagają wpisu w `CHANGELOG.md`, a niekompatybilne — nowej wersji `homemind.v2`.
