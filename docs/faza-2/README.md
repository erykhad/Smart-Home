# Faza 2 — symulator i wstępny wizualizator (podsumowanie)

Termin: 12.12.2026, 23:59 · demo: 14.12.2026 · oceniany stan: tag `faza-2`. Instrukcje uruchomienia są w głównym [README](../../README.md); tu jest przegląd tego, co powstało, w odniesieniu do wymagań i rubryki.

Prezentacja na demo (11 slajdów): [`prezentacja.pdf`](prezentacja.pdf) (źródło: [`prezentacja.tex`](prezentacja.tex), kompilacja: `xelatex prezentacja.tex` dwa razy, jak w fazie 1).

![Wizualizator: czujniki vs. prawda symulatora, aktywne zakłócenia, odrzucone akcje agenta](wizualizator.png)

_Na zrzucie: zakłócenia z konfiguracji (`drop`, `delay`, `gaussian_noise`) i awaria czujników salonu włączona na żywo (`sensor_fail`, origin `mqtt`). W strumieniu widać akcje agenta: przyjęte (`✓`) i odrzucone przez symulator (`✗ range_violation`, `✗ unsupported_param`)._

## Architektura fazy 2

```text
                 config/demo.yaml (seed, scenariusz, zakłócenia)
                                  │
┌──────────────────────────── symulator (homemind/sim) ─────────────────────────────┐
│ świat: termika RC, pogoda, obecność, okna  ── zakłócenia ──▶ sensors/*, context/*  │
│ walidacja /cmd ──▶ /state (accepted / reason)      ground truth ──▶ runs/<run_id>/  │
└───────────────▲───────────────────────────────────────────────┬──────────────────┘
                │ /cmd, agents/ack            MQTT (Mosquitto + ACL)│ sim/* (tylko viz, eval)
        ┌───────┴────────┐                                 ┌────────▼─────────┐
        │ agent.simple   │ ◀── sensors/*, context/time ──  │ wizualizator     │ ──▶ sim/faults, sim/control
        └────────────────┘     (bez dostępu do sim/*)      └──────────────────┘
```

## Wymagania → gdzie to jest

| Kryterium (punkty) | Wymaganie | Realizacja |
|---|---|---|
| Symulator zgodny z kontraktem (0–4) | czujniki i akcje w formatach z kontraktu; walidacja złego JSON-u, nieznanego urządzenia, zakresu; odrzucenie z `"accepted": false` i powodem | [`homemind/sim/`](../../homemind/sim), [`homemind/validation.py`](../../homemind/validation.py), kontrakt §4.6 (12 powodów odrzucenia), testy [`tests/`](../../tests) |
| | zakres fazy 2 oznaczony w kontrakcie | [`contracts/api.md`](../../contracts/api.md) §0 i oznaczenia **[F2]** / [F3] |
| Zakłócenia i powtarzalność (0–3) | ≥ 2 rodzaje zakłóceń z pliku konfiguracyjnego | 5 rodzajów (`gaussian_noise`, `delay`, `drop`, `sensor_fail`, `actuator_fail`) w [`config/demo.yaml`](../../config/demo.yaml), także na żywo przez `sim/faults` |
| | ten sam seed ⇒ identyczny log GT; zegar symulacji | [ADR 0004](../adr/0004-zegar-symulacji.md), [ADR 0005](../adr/0005-lockstep.md), [`eval/check_repro.py`](../../eval/check_repro.py), wynik: [`runs/faza-2/repro_check.txt`](../../runs/faza-2/repro_check.txt) |
| Log GT oddzielony od agentów (0–2) | prawdziwy stan, zdarzenia, zakłócenia; agenci go nie widzą | `runs/<run_id>/ground_truth.jsonl` (kontrakt §8.7), ACL [`mosquitto/acl`](../../mosquitto/acl), [ADR 0006](../adr/0006-izolacja-ground-truth.md), [`eval/check_isolation.py`](../../eval/check_isolation.py) |
| Wizualizator na żywo (0–2) | widać włączone zakłócenie i skutek akcji agenta | [`homemind/viz/`](../../homemind/viz) → http://localhost:8080 |
| Prosty agent, 3 przebiegi (0–2) | agent czyta czujniki i wysyła akcje; 3 seedy i podsumowanie w repo | [`homemind/agent/simple.py`](../../homemind/agent/simple.py), [`eval/run_batch.py`](../../eval/run_batch.py), [`eval/summarize.py`](../../eval/summarize.py), [`runs/faza-2/summary.md`](../../runs/faza-2/summary.md) |
| Dokumentacja (0–2) | README od zera, seed i zakłócenia, deklaracja AI | [README](../../README.md) |
| | CHANGELOG zmian kontraktu od `faza-1` | [`CHANGELOG.md`](../../CHANGELOG.md) |
| | rola LLM w fazie 4 (format JSON, walidacja, fallback) | [`docs/llm.md`](../llm.md) |
| | uwagi po fazie 1: uczciwe porównanie (ta sama kadencja decyzji) | kontrakt §5.1, [`docs/llm.md`](../llm.md) §4, [ADR 0005](../adr/0005-lockstep.md) |
| | źródła z fazy 1 z odnośnikami | [README → Źródła](../../README.md#źródła) |

## Wyniki

3 przebiegi (seed 1, 2, 3), scenariusz S1 z zakłóceniami S4/S5, 2 h czasu symulacji, prosty agent regułowy z 5 % celowo błędnych poleceń:

- energia grzania **2,82 ± 0,39 kWh**, minuty poza komfortem **43 ± 3 %**, światło w pustej strefie **91 ± 37 min** — linia bazowa dla faz 3–4;
- **40–48 odrzuceń na przebieg**, z czego 9 to `actuator_failed` (zablokowany zawór sypialni), reszta to celowo błędne polecenia; żadne nie zmieniło stanu świata;
- ok. **1570 zgubionych** próbek obecności/ruchu w przedpokoju i **3840 opóźnionych** odczytów temperatury na przebieg;
- **0 timeoutów** synchronizacji; powtórka seeda 1 **identyczna** (271 rekordów).

Pełna tabela: [`runs/faza-2/summary.md`](../../runs/faza-2/summary.md).

## Demo (14.12)

Scenariusz krok po kroku: [README → Demo krok po kroku](../../README.md#demo-krok-po-kroku-10-min). W skrócie: `docker compose up --build` → wizualizator → akcje i odrzucenia w strumieniu → włączenie zakłócenia przyciskiem → restart z tym samym seedem i `eval/check_repro.py`.

## Ograniczenia i plan na fazę 3

- `agent.simple` to narzędzie testowe fazy 2 (wymaganie „dowolny prosty agent”), nie MAS. W fazie 3 zastąpią go agenci z kontraktu §6 (`context`, `lighting`, `climate`, `voice`, `habits`, `coordinator`, `guardian`) — interfejs do symulatora (czujniki, takt `context/time`, `/cmd`, `agents/ack`) jest gotowy.
- `agent.simple` publikuje bezpośrednio na `/cmd` (wyjątek fazy 2, kontrakt §0); od fazy 3 tylko `agent.guardian`.
- Tematy [F3]: wilgotność, moc, CO₂, HVAC kuchni, `context/presence|occupants|habits`, `agents/intents|proposals|decisions|conflicts`, `sim/ground_truth/intent`, `metrics/*`. Metryki H1–H3 (ISR, override) dochodzą razem z wariantami MAS.
- Wizualizator: brak przełącznika wariantu i metryk wobec progów H1–H3 z makiety fazy 1 (faza 3).
