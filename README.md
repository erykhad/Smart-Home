# HomeMind

Inteligentny dom świadomy kontekstu — projekt z przedmiotu Obliczenia rozpowszechnione, AGH. Dwa warianty na identycznych czujnikach i aktuatorach: klasyczny MAS oraz MAS z LLM.

Zespół: Eryk Hadała (symulator), Tomasz Kurcoń (klasyczny MAS), Mateusz Świątek (wizualizator i ewaluacja), Kacper Drożdż (MAS z LLM).

## Faza 3 — wariant A: klasyczny MAS

Siedmiu agentów (`agent.context`, `agent.voice`, `agent.lighting`, `agent.climate`, `agent.habits`, `agent.coordinator`, `agent.guardian`) działa jako **osobne procesy i osobni klienci MQTT** i zna świat tylko z wiadomości. Rozmawiają protokołem z performatywami (kontrakt §1.5), polecenia głosowe obsługuje **Contract Net**, konflikty rozstrzyga koordynator wg priorytetów, a każdą akcję sprawdza deterministyczny **guardian** (reguły G1–G12) — jedyny, który może pisać na `/cmd`. Opis agentów, protokołu, koordynacji i odstępstw: [`docs/mas.md`](docs/mas.md). Podsumowanie fazy wg wymagań: [`docs/faza-3/README.md`](docs/faza-3/README.md). Prezentacja: [`docs/faza-3/prezentacja.pdf`](docs/faza-3/prezentacja.pdf).

| Co | Gdzie |
|---|---|
| uruchomienie wariantu A | `docker compose up --build` albo `scripts/demo.sh` (szczegóły niżej) |
| ewaluacja jedną komendą | `python eval/faza3.py` (albo `docker compose run --rm eval3`) |
| wyniki, konfiguracja, seedy | [`eval/results/faza3/`](eval/results/faza3) — [`summary.md`](eval/results/faza3/summary.md), komentarz: [`README.md`](eval/results/faza3/README.md) |
| kod agentów / reguły guardiana | [`homemind/mas/`](homemind/mas), [`homemind/mas/safety.py`](homemind/mas/safety.py), [`docs/llm.md`](docs/llm.md) §2 |
| konfiguracja MAS (polityka, progi) | [`config/mas.yaml`](config/mas.yaml) |
| scenariusze S1, S2, S4, S5 | [`config/scenarios/`](config/scenarios) (wspólna baza: [`config/base.yaml`](config/base.yaml)) |

**Wyniki (5 seedów, średnia ± odchylenie; wariant A vs prosty agent fazy 2):** ISR poleceń głosowych w S2 **0,84 ± 0,04** vs 0,32 ± 0,06; światło w pustej strefie w S1 **36 ± 9** vs 86 ± 27 strefo-min; 0 naruszeń bezpieczeństwa i 0 timeoutów rundy w 40 przebiegach; w trudnym S5 mniej powtórzonych odrzuceń (3,8 vs 8), ale **+32 % energii** (3,12 vs 2,36 kWh — komfort przy nieznanej obecności i blokada po poleceniu). Pełne tabele i komentarz, gdzie wariant A radzi sobie źle: [`eval/results/faza3/`](eval/results/faza3).

## Faza 2 — symulator i wstępny wizualizator

**Działa w fazie 2** (oznaczenia **[F2]** w [`contracts/api.md`](contracts/api.md), §0): czujniki `temperature`, `illuminance`, `motion`, `occupancy`, `contact`, `voice_text`; aktuatory `light`, `thermostat`, `valve`, `speaker` (z walidacją i odrzuceniami); `context/time`, `context/weather`; `agents/heartbeat`, `agents/ack`; `sim/control`, `sim/faults`, `sim/clock`, `sim/events`, `sim/ground_truth/{occupancy,thermal}`. Pozostałe tematy (wilgotność, moc, CO₂, HVAC, `context/presence|occupants|habits`, `agents/intents|proposals|decisions|conflicts`, `llm/*`, `metrics/*`) są oznaczone [F3].

Podsumowanie fazy (wymagania → pliki wg rubryki, wyniki, ograniczenia, zrzut wizualizatora): [`docs/faza-2/README.md`](docs/faza-2/README.md). Prezentacja na demo: [`docs/faza-2/prezentacja.pdf`](docs/faza-2/prezentacja.pdf).

## Uruchomienie od zera

### Wariant A: Docker (jedna komenda)

Wymagania: Docker z Compose v2.

```bash
git clone https://github.com/erykhad/Smart-Home.git
cd Smart-Home
docker compose up --build
```

Startują: broker Mosquitto (konta + ACL), symulator (scenariusz S5 — trudny), **siedem kontenerów agentów** wariantu A (`agent-context`, …, `agent-guardian`) i wizualizator. Otwórz **http://localhost:8080** — panel „Rozmowy agentów” pokazuje intencje, `cfp`, propozycje z uzasadnieniem, rozstrzygnięcia konfliktów i wynik bramki guardiana, a strumień — każde `/cmd` z `reason` i odpowiedzią symulatora. Zatrzymanie: `Ctrl+C`, sprzątanie: `docker compose down`.

### Wariant B: bez Dockera (Linux / macOS)

Wymagania: Python 3.11+ z modułem `venv` i Mosquitto (Ubuntu/Debian: `sudo apt install python3-venv mosquitto`, macOS: `brew install mosquitto`).

```bash
git clone https://github.com/erykhad/Smart-Home.git
cd Smart-Home
scripts/demo.sh            # tworzy .venv, startuje broker, 7 agentów (osobne procesy), wizualizator i symulator
```

Wizualizator: **http://localhost:8080**. `Ctrl+C` zatrzymuje wszystkie procesy.

Pojedyncze komponenty (np. do debugowania): `scripts/mosquitto_local.sh`, `python -m homemind.mas` (wszyscy agenci; `--only climate,guardian`), `python -m homemind.mas.run --role climate` (jeden agent), `python -m homemind.sim --config config/demo.yaml`, `python -m homemind.viz`. Punkt odniesienia z fazy 2: `HM_AGENT=baseline scripts/demo.sh config/batch.yaml`.

### Ewaluacja fazy 3 (jedna komenda)

```bash
scripts/mosquitto_local.sh &        # albo: docker compose up -d mosquitto
python eval/faza3.py                # 4 scenariusze × 5 seedów × {MAS, prosty agent} + test powtarzalności (~7 min)
# albo w Dockerze:  docker compose run --rm eval3
```

Wynik: `eval/results/faza3/summary.md` (średnia ± odchylenie, min–max), `summary.json`, `seeds.txt`, `configs/`, logi GT `runs/*/ground_truth.jsonl.gz`, `repro_check.txt`. Podzbiór: `python eval/faza3.py --scenarios s5 --seeds 1 2`.

### Zmiana scenariusza, seeda i kadencji decyzji

- **Scenariusz:** `HM_CONFIG=config/scenarios/s2.yaml docker compose up` albo `scripts/demo.sh config/scenarios/s2.yaml` (`s1`, `s2`, `s4`, `s5`; `config/demo.yaml` = S5 z prędkością 20×).
- **Seed:** `HM_SEED=7 docker compose up`, `HM_SEED=7 scripts/demo.sh`, `--seed 7` symulatora albo przycisk w wizualizatorze.
- **Kadencja decyzji:** `run.decision_period_s` w [`config/base.yaml`](config/base.yaml) (domyślnie 10 s czasu symulacji) albo `python -m homemind.sim … --decision-period 5`. Agenci decydują tylko na takt `context/time`, więc kadencję ustawia jedno miejsce.
- **Polityka i progi agentów:** [`config/mas.yaml`](config/mas.yaml) (`agents.<rola>.policy: rules`, progi przekonań, reguły guardiana). Próg przeterminowania komend w symulatorze: `validation.max_cmd_age_s`.

## Demo krok po kroku (≈10 min)

1. `docker compose up --build`, otwórz http://localhost:8080. W nagłówku: przebieg, seed, czas symulacji (start 06:30, prędkość 20×).
2. Na kartach stref widać odczyty czujników (to, co widzi agent) obok prawdy symulatora (GT). Zakłócenia z konfiguracji są widoczne od startu: pomarańczowe etykiety `drop` / `delay` / `gaussian_noise`, opóźnienie próbki (`+2,0 s`) i rozrzut punktów względem linii GT na wykresie.
3. **Akcja agenta:** gdy Anna wchodzi do strefy, agent włącza światło i podnosi setpoint — karta miga, w strumieniu jest `✓ przyjęte`. Agent co jakiś czas wysyła celowo błędne polecenie (`--chaos`), a symulator odpowiada `✗ ODRZUCONE range_violation` / `invalid_json` / `unknown_device`.
4. **Zakłócenie na żywo:** w panelu „Włącz na żywo” kliknij np. „Awaria czujników salonu (offline)” albo „Szum temperatur σ = 1,5 °C”. Zakłócenie pojawia się w „Zakłócenia aktywne”, w strumieniu (`fault_activated`) i na karcie strefy (`failed`, rozrzut punktów). „wyłącz” je zdejmuje. O 08:00–08:20 działa awaria zaworu sypialni z konfiguracji: przy otwartym oknie agent próbuje zamknąć zawór i dostaje `actuator_failed`.
5. **Powtórzenie z tym samym seedem:** wpisz seed (np. 42) i „Start od nowa z seedem”. Nowy przebieg trafia do osobnego katalogu (`runs/s4-classic-seed42-r2/`). Porównanie: `python eval/check_repro.py runs/s4-classic-seed42/ground_truth.jsonl runs/s4-classic-seed42-r2/ground_truth.jsonl` (identyczność jest gwarantowana dla przebiegów bez ręcznie włączanych zakłóceń — moment kliknięcia nie jest powtarzalny, patrz ADR 0004). Szybciej: `docker compose run --rm batch` (3 seedy + test powtarzalności w ~1 min).

## Zmiana seeda i zakłóceń (bez zmiany kodu)

- **Seed:** `run.seed` w [`config/demo.yaml`](config/demo.yaml), albo `HM_SEED=7 docker compose up`, albo `HM_SEED=7 scripts/demo.sh`, albo `--seed 7`, albo przycisk w wizualizatorze.
- **Zakłócenia:** sekcja `faults` w [`config/demo.yaml`](config/demo.yaml). Każdy wpis: `type` (`gaussian_noise`, `delay`, `drop`, `sensor_fail`, `actuator_fail`), `enabled`, `device_ids` (dozwolone wzorce, np. `temp.*`), `params`, opcjonalnie `from` / `until` (czas lokalny). Przykład:

  ```yaml
  - id: occ-living-offline
    type: sensor_fail
    enabled: true            # było false
    device_ids: [occ.living.01]
    params: {mode: offline}  # stuck | offline | bias
    from: "07:00"
  ```

  W Dockerze katalog `config/` jest montowany do kontenera, więc wystarczy `docker compose restart sim`.
- **Na żywo:** wizualizator albo dowolny klient MQTT z kontem `viz` / `eval` na temat `homemind/v1/h1/sim/faults` (format: kontrakt §8.2).
- Inne parametry: prędkość (`run.speed`, 1–120×, 0 = najszybciej), czas trwania, skrypt zdarzeń (`script`), kadencja decyzji (`run.decision_period_s`), synchronizacja z agentami (`lockstep`).

## Przebiegi end-to-end: 3 seedy

Prosty agent (reguły: światło przy obecności i małym natężeniu, setpoint komfort/eco wg obecności, wyłączenie grzania przy otwartym oknie; 5 % taktów z celowo błędnym poleceniem) w scenariuszu S1 + zakłócenia S4/S5, 2 h czasu symulacji:

```bash
scripts/mosquitto_local.sh &        # albo: docker compose up -d mosquitto
python eval/run_batch.py --repro    # albo: docker compose run --rm batch
```

Wyniki zapisane w repozytorium: [`runs/faza-2/summary.md`](runs/faza-2/summary.md), [`summary.json`](runs/faza-2/summary.json), logi GT w `runs/faza-2/s4-classic-seed{1,2,3}/`.

| przebieg | seed | min | kWh grzania | naruszenia komfortu | światło w pustej strefie [min] | polecenia | przyjęte | odrzucone | powody odrzuceń | zgubione próbki | opóźnione próbki | timeouty lockstep |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| s4-classic-seed1 | 1 | 120 | 2.676 | 0.461 | 74 | 97 | 49 | 48 | actuator_failed: 9, invalid_json: 4, invalid_value: 8, range_violation: 3, step_violation: 7, unknown_device: 6, unsupported_param: 11 | 1591 | 3840 | 0 |
| s4-classic-seed2 | 2 | 120 | 2.51 | 0.446 | 66 | 93 | 49 | 44 | actuator_failed: 9, invalid_json: 12, invalid_value: 5, range_violation: 5, step_violation: 6, unknown_device: 6, unsupported_param: 1 | 1574 | 3840 | 0 |
| s4-classic-seed3 | 3 | 120 | 3.263 | 0.395 | 133 | 125 | 85 | 40 | actuator_failed: 9, invalid_json: 5, invalid_value: 4, range_violation: 7, step_violation: 5, unknown_device: 5, unsupported_param: 5 | 1550 | 3840 | 0 |

**Średnia ± odchylenie (N = 3):**

- `energy_heat_kwh`: 2.816 ± 0.396
- `comfort_violation_ratio`: 0.434 ± 0.035
- `light_on_empty_min`: 91.000 ± 36.592
- `cmd_total`: 105.000 ± 17.436
- `cmd_accepted`: 61.000 ± 20.785
- `cmd_rejected`: 44.000 ± 4.000
- `fault_samples_dropped`: 1571.667 ± 20.599
- `fault_samples_delayed`: 3840.000 ± 0.000
- `lockstep_timeouts`: 0.000 ± 0.000

Definicje metryk: docstring `eval/summarize.py`. Metryki hipotez H1–H3 (ISR, override) dochodzą w fazie 3–5 razem z wariantami MAS.

**Powtarzalność:** ponowny przebieg seeda 1 daje identyczny log GT (271 rekordów, pominięte tylko `wall_ts`) — [`runs/faza-2/repro_check.txt`](runs/faza-2/repro_check.txt). Ten sam wynik daje przebieg w Dockerze (Python 3.12) i lokalnie (Python 3.13).

## Ground truth i izolacja od agentów

Symulator zapisuje prawdziwy stan świata (temperatury, obecność, stany urządzeń, energia, zdarzenia, zakłócenia, każda akcja z wynikiem walidacji) do `runs/<run_id>/ground_truth.jsonl` (format: kontrakt §8.7). Agenci tego nie widzą: katalog `runs/` jest montowany tylko do symulatora, a broker ma ACL, w którym konta `agent`, `guardian` i `baseline` nie dostają żadnej wiadomości z `sim/*`. Sprawdzenie przy działającym symulatorze:

```bash
python eval/check_isolation.py
# SUBACK (sim/#, sensors/#): [...]
# konto 'agent' odebrało: sim/* = 0, sensors/* = 302
# OK: agent nie widzi ground truth
```

## Testy

```bash
python -m unittest discover -s tests     # walidacja /cmd (w tym field, stale_command, kolejność), reguły guardiana G1–G12,
                                         # parser głosu, rozstrzyganie konfliktów, przekonania, polityki
```

## CI (GitHub Actions)

Każdy PR uruchamia [`.github/workflows/ci.yml`](.github/workflows/ci.yml): `unit` (testy jednostkowe, kompilacja modułów, poprawność `docker-compose.yml`) i `e2e` (Mosquitto z ACL, 3 przebiegi symulator + agent z seedami 1–3, test powtarzalności, zgodność logów GT i `summary.json` z `runs/faza-2/`, faza 3: przebieg S5 seed 1 wariantu A i punktu odniesienia z testem powtarzalności i porównaniem z `eval/results/faza3/`, izolacja ground truth). Merge do `main` jest możliwy dopiero, gdy oba checki są zielone. Jeśli zmiana symulatora celowo zmienia wyniki, trzeba odświeżyć `runs/faza-2/` (`python eval/run_batch.py --repro`) w tym samym PR.

## Struktura repozytorium

```text
contracts/api.md        kontrakt MQTT/JSON (homemind.v1, zakres [F2]/[F3])
CHANGELOG.md            zmiany kontraktu od tagu faza-1
config/                 base.yaml + scenarios/s{1,2,4,5}.yaml (faza 3), demo.yaml (na żywo, S5), batch.yaml (faza 2), mas.yaml (agenci)
homemind/sim/           symulator: świat (termika RC, pogoda, obecność), zakłócenia, MQTT, ground truth
homemind/validation.py  walidacja poleceń aktuatorów
homemind/mas/           wariant A: 7 agentów (agents/), przekonania, polityki (policies/), reguły guardiana (safety.py)
homemind/agent/         prosty agent fazy 2 (od fazy 3 punkt odniesienia)
homemind/viz/           wizualizator (serwer SSE + strona HTML)
eval/                   przebiegi wsadowe, podsumowanie, sprawdzenie powtarzalności i izolacji
mosquitto/              konfiguracja brokera, konta demonstracyjne, ACL
runs/faza-2/            wyniki 3 przebiegów (logi GT + podsumowanie)
eval/results/faza3/     ewaluacja wariantu A vs punkt odniesienia (4 scenariusze × 5 seedów)
docs/mas.md             wariant A: agenci, protokół, koordynacja, reguły, odstępstwa
docs/llm.md             rola LLM w fazie 4
docs/adr/               decyzje architektoniczne
docs/faza-1/            faza 1: podsumowanie (README.md), prezentacja, szkic wizualizatora
docs/faza-2/            faza 2: podsumowanie wg wymagań i rubryki, prezentacja na demo, zrzut wizualizatora
docs/faza-3/            faza 3: podsumowanie wg wymagań, prezentacja, zrzut wizualizatora
```

## Wkład indywidualny

| Osoba | Rola | Faza 3 |
|---|---|---|
| Eryk Hadała | symulator | *(do uzupełnienia przez osobę)* |
| Tomasz Kurcoń | klasyczny MAS | agenci wariantu A (`homemind/mas/`), protokół i Contract Net, guardian, konfiguracja MAS, scenariusze S1/S2/S4/S5, poprawki po fazie 2 (walidacja: `field`, `stale_command`, kolejność), ewaluacja `eval/faza3.py`, panel agentów w wizualizatorze, `docs/mas.md`, ADR 0009–0011 |
| Mateusz Świątek | wizualizator i ewaluacja | *(do uzupełnienia przez osobę)* |
| Kacper Drożdż | MAS z LLM | *(do uzupełnienia przez osobę)* |

## Deklaracja użycia narzędzi AI

| Narzędzie | Kto | Do czego |
|---|---|---|
| Claude Code (model Claude Opus 5.5, Anthropic) | Eryk Hadała (zlecający i weryfikujący) | Faza 2: analiza repozytorium i kontraktu z fazy 1, wygenerowanie kodu symulatora (`homemind/sim/`), walidacji `/cmd`, prostego agenta, wizualizatora, skryptów `eval/`, konfiguracji Dockera i Mosquitto, testów jednostkowych; zmiany w `contracts/api.md` i wpisy w `CHANGELOG.md`; szkic `docs/llm.md`, ADR, `CLAUDE.md` i tego README. Niezależny przegląd kodu PR fazy 2 i poprawki znalezionych błędów (takt 0 w lockstep, walidacja `sim/control`, SIGTERM, semantyka `brightness: 0`). Weryfikacja wygenerowanego kodu: testy jednostkowe, 3 przebiegi, test powtarzalności i izolacji ground truth, uruchomienie w Dockerze. |
| Claude Code (model Claude Opus 5.5, Anthropic) | Tomasz Kurcon | Faza 2: przegląd konfiguracji Dockera przed demo (porty brokera i wizualizatora wystawione tylko na `localhost`), sprawdzenie repozytorium względem wymagań fazy 2 i uzupełnienie tej deklaracji. Poprawki wizualizatora po próbnym uruchomieniu: widoczny stan pauzy i wznowienia (symulator publikuje `sim/clock` także po `resume` i `set_speed`), płynny czas symulacji i osobny „takt decyzji” w nagłówku. |
| Claude Code (model Claude Opus 5.5, Anthropic) | Tomasz Kurcoń (zlecający i weryfikujący) | Faza 3: wygenerowanie kodu agentów wariantu A (`homemind/mas/`: przekonania, polityki reguł, Contract Net, koordynator, guardian), zmian walidacji i symulatora (`field`, `stale_command`, `sim/ground_truth/intent`), scenariuszy, `eval/metrics.py` i `eval/faza3.py`, panelu agentów w wizualizatorze, testów `tests/test_mas.py`, zmian w `contracts/api.md`/`CHANGELOG.md`, `docs/mas.md`, ADR 0009–0011, prezentacji fazy 3 (`docs/faza-3/prezentacja.tex`) i tej sekcji README. Weryfikacja: testy jednostkowe, przejrzenie logów agentów i GT z przebiegów S1/S2/S5, ewaluacja na 5 seedach, test powtarzalności. |
| *(do uzupełnienia)* | Eryk Hadała, Mateusz Świątek, Kacper Drożdż | Faza 3: każda osoba dopisuje, czy i do czego używała narzędzi AI. |
| Cursor (tryb agenta, model Claude Opus 5.5) | zespół | Faza 1: przygotowanie kontraktu `contracts/api.md` i prezentacji (commit `b276f47` podpisany jako „Cursor Agent”). |

Zespół korzysta z modelu Claude Opus 5.5: w fazie 1 przez Cursor, w fazach 2–3 przez Claude Code. Commity podpisane jako „Claude” lub „Cursor Agent” zostały wygenerowane przez te narzędzia na polecenie członków zespołu wskazanych w tabeli.

## Źródła

Rozwiązania porównywane w prezentacji fazy 1 (slajd „Istniejące rozwiązania”):

- Home Assistant + Assist: [AI in Home Assistant](https://www.home-assistant.io/docs/ai/), [Exposing entities to Assist](https://www.home-assistant.io/docs/assist/voice_remote_expose_devices), [LLM API (dokumentacja deweloperska)](https://developers.home-assistant.io/docs/core/llm/)
- Google Gemini for Home: [Gemini for Home: Your household’s new, more helpful assistant](https://blog.google/products/google-nest/gemini-for-home/), [The next era of Gemini in Google Home](https://blog.google/products/google-nest/next-era-gemini-google-home-launch/)
- Amazon Alexa+: [Introducing Alexa+](https://www.aboutamazon.com/news/devices/new-alexa-generative-artificial-intelligence) (26.02.2025)
- Apple Home + Siri: [Create scenes and automations with the Home app](https://support.apple.com/102313)
- openHAB 5.2: [openHAB 5.2 Release](https://www.openhab.org/blog/2026-07-05-openhab-5-2-release), [Chat (Main UI)](https://www.openhab.org/docs/mainui/chat), [Google Gemini Binding](https://www.openhab.org/addons/bindings/gemini/)

Biblioteki i narzędzia: [Eclipse Mosquitto](https://mosquitto.org/), [Eclipse Paho MQTT Python](https://eclipse.dev/paho/), [MQTT 3.1.1 (OASIS)](https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/mqtt-v3.1.1.html).

## Faza 1

- Podsumowanie fazy 1 w Markdownie (temat, scenariusze S1–S5, hipotezy H1–H3, model kontekstu i środowiska, architektura, ryzyka, role): [`docs/faza-1/README.md`](docs/faza-1/README.md)
- Kontrakt MQTT/JSON: [`contracts/api.md`](contracts/api.md) (wersja `homemind.v1`)
- Prezentacja (≤12 slajdów): [`docs/faza-1/prezentacja.pdf`](docs/faza-1/prezentacja.pdf) (źródło: `docs/faza-1/prezentacja.tex`)
- Szkic wizualizatora: [`docs/faza-1/visualizer-mockup.png`](docs/faza-1/visualizer-mockup.png)
