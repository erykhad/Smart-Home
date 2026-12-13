# ADR 0004: Zegar symulacji i osobne strumienie RNG z seeda

- **Status:** przyjęta (2026-12-11, faza 2)

## Kontekst
Faza 2 wymaga, żeby ten sam seed i ta sama konfiguracja dawały identyczny log prawdziwego stanu. Zegar systemowy, kolejność wątków i liczba wiadomości zależą od maszyny.

## Decyzja
- Świat (`homemind/sim/world.py`) liczy czas wyłącznie w sekundach symulacji od `run.start_local`; krok fizyki `tick_s` = 1 s. `speed` decyduje tylko o tym, jak często budzi się pętla, nie o wyniku.
- Losowość pochodzi z osobnych generatorów `random.Random(f"{seed}:{nazwa}")` dla: pogody, ludzi, czujników, zakłóceń, skryptu, identyfikatorów. Dodanie zakłócenia na żywo nie zmienia np. pogody.
- Ruch mieszkańców losuje zawsze dwie liczby na osobę na minutę (także gdy osoba śpi), żeby liczba losowań nie zależała od stanu.
- Log GT ma pole `wall_ts` jako jedyny element zależny od czasu rzeczywistego.

## Konsekwencje
- Powtarzalność sprawdzana automatycznie (`eval/check_repro.py`); ten sam wynik na Pythonie 3.12 (Docker) i 3.13.
- Zakłócenia włączane na żywo z wizualizatora są zapisywane w GT z czasem symulacji, ale sam moment kliknięcia nie jest powtarzalny. Do powtarzalnych eksperymentów zakłócenia wpisuje się do konfiguracji (`faults` z `from` / `until`).
