# ADR 0007: Symulator waliduje każde `/cmd` niezależnie od guardiana

- **Status:** przyjęta (2026-12-11, faza 2)

## Kontekst
W fazie 4 akcje proponuje LLM. Guardian (faza 3) filtruje propozycje, ale błąd w guardianie albo agent publikujący z pominięciem guardiana nie mogą zepsuć świata.

## Decyzja
`homemind/validation.py` sprawdza każde polecenie: JSON, temat, kopertę, zgodność z tematem, `deadline_ts`, typy, zakresy i kroki z katalogu §4.1. Odrzucenie = odpowiedź na `/state` z `"accepted": false`, zamkniętą listą `reason` (§4.6) i `detail`; stan urządzenia bez zmian. Każda akcja (także odrzucona) trafia do GT.

## Konsekwencje
- Prosty agent w fazie 2 może pisać prosto na `/cmd` (wyjątek opisany w §0), bo symulator i tak nie przepuści błędnych wartości. Tryb `--chaos` agenta celowo wysyła błędne polecenia, żeby to pokazać.
- Testy jednostkowe walidacji: `python -m unittest discover -s tests`.
