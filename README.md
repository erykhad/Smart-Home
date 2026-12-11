# HomeMind

Inteligentny dom świadomy kontekstu — projekt z przedmiotu Obliczenia rozpowszechnione, AGH. Dwa warianty na identycznych czujnikach i aktuatorach: klasyczny MAS oraz MAS z LLM.

Zespół: Eryk Hadała (symulator), Tomasz Kurcoń (klasyczny MAS), Mateusz Świątek (wizualizator i ewaluacja), Kacper Drożdż (MAS z LLM).

## Faza 2 — symulator i wstępny wizualizator

**Działa w fazie 2** (oznaczenia **[F2]** w [`contracts/api.md`](contracts/api.md), §0): czujniki `temperature`, `illuminance`, `motion`, `occupancy`, `contact`, `voice_text`; aktuatory `light`, `thermostat`, `valve`, `speaker` (z walidacją i odrzuceniami); `context/time`, `context/weather`; `agents/heartbeat`, `agents/ack`; `sim/control`, `sim/faults`, `sim/clock`, `sim/events`, `sim/ground_truth/{occupancy,thermal}`. Pozostałe tematy (wilgotność, moc, CO₂, HVAC, `context/presence|occupants|habits`, `agents/intents|proposals|decisions|conflicts`, `llm/*`, `metrics/*`) są oznaczone [F3].

| Wymaganie | Gdzie |
|---|---|
| Symulator zgodny z kontraktem, walidacja i odrzucenia | [`homemind/sim/`](homemind/sim), [`homemind/validation.py`](homemind/validation.py), kontrakt §4.6 |
| Zakłócenia z konfiguracji (5 rodzajów) | [`config/demo.yaml`](config/demo.yaml) → `faults`, [`homemind/sim/faults.py`](homemind/sim/faults.py) |
| Powtarzalność (seed + zegar symulacji) | [ADR 0004](docs/adr/0004-zegar-symulacji.md), [ADR 0005](docs/adr/0005-lockstep.md), [`eval/check_repro.py`](eval/check_repro.py), [`runs/faza-2/repro_check.txt`](runs/faza-2/repro_check.txt) |
| Log ground truth oddzielony od agentów | `runs/<run_id>/ground_truth.jsonl` (kontrakt §8.7), ACL [`mosquitto/acl`](mosquitto/acl), [`eval/check_isolation.py`](eval/check_isolation.py) |
| Wizualizator na żywo | [`homemind/viz/`](homemind/viz) → http://localhost:8080 |
| Prosty agent + 3 przebiegi + podsumowanie | [`homemind/agent/simple.py`](homemind/agent/simple.py), [`eval/run_batch.py`](eval/run_batch.py), [`eval/summarize.py`](eval/summarize.py), [`runs/faza-2/`](runs/faza-2) |
| CHANGELOG kontraktu od `faza-1` | [`CHANGELOG.md`](CHANGELOG.md) |
| Rola LLM w fazie 4 | [`docs/llm.md`](docs/llm.md) |
| Decyzje architektoniczne | [`docs/adr/`](docs/adr) |

## Uruchomienie od zera

### Wariant A: Docker (jedna komenda)

Wymagania: Docker z Compose v2.

```bash
git clone https://github.com/erykhad/Smart-Home.git
cd Smart-Home
docker compose up --build
```

Startują: broker Mosquitto (konta + ACL), symulator, prosty agent i wizualizator. Otwórz **http://localhost:8080**. Zatrzymanie: `Ctrl+C`, sprzątanie: `docker compose down`.

### Wariant B: bez Dockera (Linux / macOS)

Wymagania: Python 3.11+ z modułem `venv` i Mosquitto (Ubuntu/Debian: `sudo apt install python3-venv mosquitto`, macOS: `brew install mosquitto`).

```bash
git clone https://github.com/erykhad/Smart-Home.git
cd Smart-Home
scripts/demo.sh            # tworzy .venv, startuje broker, agenta, wizualizator i symulator
```

Wizualizator: **http://localhost:8080**. `Ctrl+C` zatrzymuje wszystkie procesy.

Pojedyncze komponenty (np. do debugowania): `scripts/mosquitto_local.sh`, `python -m homemind.agent`, `python -m homemind.sim --config config/demo.yaml`, `python -m homemind.viz`.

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
| s4-classic-seed1 | 1 | 120 | 2.683 | 0.455 | 74 | 97 | 49 | 48 | actuator_failed: 9, invalid_json: 4, invalid_value: 8, range_violation: 3, step_violation: 7, unknown_device: 6, unsupported_param: 11 | 1591 | 3840 | 0 |
| s4-classic-seed2 | 2 | 120 | 2.516 | 0.446 | 66 | 93 | 49 | 44 | actuator_failed: 9, invalid_json: 12, invalid_value: 5, range_violation: 5, step_violation: 6, unknown_device: 6, unsupported_param: 1 | 1574 | 3840 | 0 |
| s4-classic-seed3 | 3 | 120 | 3.266 | 0.395 | 133 | 125 | 85 | 40 | actuator_failed: 9, invalid_json: 5, invalid_value: 4, range_violation: 7, step_violation: 5, unknown_device: 5, unsupported_param: 5 | 1550 | 3840 | 0 |

**Średnia ± odchylenie (N = 3):**

- `energy_heat_kwh`: 2.822 ± 0.394
- `comfort_violation_ratio`: 0.432 ± 0.032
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

Symulator zapisuje prawdziwy stan świata (temperatury, obecność, stany urządzeń, energia, zdarzenia, zakłócenia, każda akcja z wynikiem walidacji) do `runs/<run_id>/ground_truth.jsonl` (format: kontrakt §8.7). Agenci tego nie widzą: katalog `runs/` jest montowany tylko do symulatora, a broker ma ACL, w którym konto `agent` nie dostaje żadnej wiadomości z `sim/*`. Sprawdzenie przy działającym symulatorze:

```bash
python eval/check_isolation.py
# SUBACK (sim/#, sensors/#): [...]
# konto 'agent' odebrało: sim/* = 0, sensors/* = 302
# OK: agent nie widzi ground truth
```

## Testy

```bash
python -m unittest discover -s tests     # walidacja /cmd: zły JSON, nieznane urządzenie, zakres, krok, typy, koperta
```

## CI (GitHub Actions)

Każdy PR uruchamia [`.github/workflows/ci.yml`](.github/workflows/ci.yml): `unit` (testy jednostkowe, kompilacja modułów, poprawność `docker-compose.yml`) i `e2e` (Mosquitto z ACL, przebieg symulator + agent, test powtarzalności, zgodność z wynikami w `runs/faza-2/`, izolacja ground truth). Merge do `main` jest możliwy dopiero, gdy oba checki są zielone. Jeśli zmiana symulatora celowo zmienia wyniki, trzeba odświeżyć `runs/faza-2/` (`python eval/run_batch.py --repro`) w tym samym PR.

## Struktura repozytorium

```text
contracts/api.md        kontrakt MQTT/JSON (homemind.v1, zakres [F2]/[F3])
CHANGELOG.md            zmiany kontraktu od tagu faza-1
config/                 konfiguracja symulatora: demo.yaml (na żywo), batch.yaml (wsadowo)
homemind/sim/           symulator: świat (termika RC, pogoda, obecność), zakłócenia, MQTT, ground truth
homemind/validation.py  walidacja poleceń aktuatorów
homemind/agent/         prosty agent fazy 2
homemind/viz/           wizualizator (serwer SSE + strona HTML)
eval/                   przebiegi wsadowe, podsumowanie, sprawdzenie powtarzalności i izolacji
mosquitto/              konfiguracja brokera, konta demonstracyjne, ACL
runs/faza-2/            wyniki 3 przebiegów (logi GT + podsumowanie)
docs/llm.md             rola LLM w fazie 4
docs/adr/               decyzje architektoniczne
docs/faza-1/            faza 1: podsumowanie (README.md), prezentacja, szkic wizualizatora
```

## Deklaracja użycia narzędzi AI

| Narzędzie | Kto | Do czego |
|---|---|---|
| Claude Code (model Claude Opus 5.5, Anthropic) | Eryk Hadała (zlecający i weryfikujący) | Faza 2: analiza repozytorium i kontraktu z fazy 1, wygenerowanie kodu symulatora (`homemind/sim/`), walidacji `/cmd`, prostego agenta, wizualizatora, skryptów `eval/`, konfiguracji Dockera i Mosquitto, testów jednostkowych; zmiany w `contracts/api.md` i wpisy w `CHANGELOG.md`; szkic `docs/llm.md`, ADR, `CLAUDE.md` i tego README. Weryfikacja wygenerowanego kodu: testy jednostkowe, 3 przebiegi, test powtarzalności i izolacji ground truth, uruchomienie w Dockerze. |

_Do uzupełnienia przez zespół przed tagiem `faza-2`: pozostałe osoby i narzędzia (np. kto korzystał z czego w fazie 1 i przy przeglądzie kodu fazy 2)._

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
