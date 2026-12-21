# Faza 3 — wariant A: klasyczny MAS (podsumowanie)

Termin: 19.12.2026, 23:59 · oceniany stan: tag `faza-3`. Uruchomienie: główny [README](../../README.md). Tu: wymagania → gdzie to jest.

Prezentacja (12 slajdów): [`prezentacja.pdf`](prezentacja.pdf) (źródło: [`prezentacja.tex`](prezentacja.tex); kompilacja `xelatex prezentacja.tex` dwa razy albo `tectonic prezentacja.tex`; czcionki Liberation — inny katalog: `\def\hmfontdir{…}` przed `\input`).

![Wizualizator: rozmowy agentów i odmowa guardiana przy prompt injection (S5, 07:57)](wizualizator.png)

**Uruchomienie wariantu A:** `docker compose up --build` (albo `scripts/demo.sh`) → http://localhost:8080
**Ewaluacja:** `python eval/faza3.py` → [`eval/results/faza3/`](../../eval/results/faza3) ([`summary.md`](../../eval/results/faza3/summary.md), komentarz: [`README.md`](../../eval/results/faza3/README.md))

```text
 sensors/*, context/time ─┐
                          ▼
   agent.context ──presence/occupants──► agent.lighting ─┐ proposals      agents/decisions (request)
   agent.voice ──intents──► agent.coordinator ◄──────────┤ (auto + Contract Net)  ──────────► agent.guardian ──/cmd──► symulator
   agent.habits ◄─occupants  │  cfp / accept / reject    │                         G1–G12          ▲   │
                             └──────────────────────────► agent.climate ─┘                   /state ─┘   │ walidacja §4.6
                                                                                                         ▼ ground truth (runs/)
```

## Wymagania → realizacja

| Wymaganie | Realizacja |
|---|---|
| 1. Agenci jako osobne procesy / klienci MQTT, wiedza tylko z wiadomości | 7 procesów: `python -m homemind.mas` (lokalnie) albo 7 kontenerów `agent-*` w [`docker-compose.yml`](../../docker-compose.yml); kod [`homemind/mas/agents/`](../../homemind/mas/agents). ACL: konta `agent`/`guardian` bez dostępu do `sim/*`, `runs/` niemontowany (`eval/check_isolation.py`). Odstępstwa: [`docs/mas.md`](../mas.md) („Odstępstwa”). |
| 2. Protokół (performatyw, nadawca, odbiorca, conversation_id, treść) + koordynacja | kontrakt [§1.5, §6.7–6.9](../../contracts/api.md); **Contract Net** (cfp → propose/refuse → accept/reject) i **rozstrzyganie konfliktów priorytetów** z blokadą po poleceniu mieszkańca — [`coordinator.py`](../../homemind/mas/agents/coordinator.py), [`policies/rules.py`](../../homemind/mas/policies/rules.py) (`CoordinatorRules`); przykład JSON i diagram w [`docs/mas.md`](../mas.md); ADR [0009](../adr/0009-protokol-agentow-contract-net.md), [0010](../adr/0010-runda-decyzyjna.md). |
| 3. Świadomość kontekstu | [`beliefs.py`](../../homemind/mas/beliefs.py): wiek odczytu (`max_age_s`, `stale`), mediana okna i odrzucanie skoków (szum), `failed`/`stuck`/`implausible`/milczenie (awaria czujnika); `occupied: null` = „nie wiadomo” (brak decyzji na pustych danych). Odrzucenia: `actuator_failed` → przerwa 60…600 s, błąd wartości → czarna lista komendy, `stale_*` → nowa decyzja ([`domain.py`](../../homemind/mas/agents/domain.py) `on_rejected`). |
| 4. Walidator reguł, `decide(beliefs)→action`, kadencja w konfiguracji, `reason` | guardian G1–G12: [`safety.py`](../../homemind/mas/safety.py), [`docs/llm.md`](../llm.md) §2; polityka `policy: rules` w [`config/mas.yaml`](../../config/mas.yaml), rejestr [`policies/__init__.py`](../../homemind/mas/policies/__init__.py); kadencja `run.decision_period_s` ([`config/base.yaml`](../../config/base.yaml), `--decision-period`); `reason` w każdej akcji, w `/cmd` i w logu GT (`cmd_reason`). |
| 5. Ewaluacja: ≥3 scenariusze (≥1 trudny) × ≥5 seedów, metryki z GT, punkt odniesienia, powtarzalność | S1, S2, S4, **S5 (trudny)** × seedy 1–5 × {MAS, prosty agent fazy 2}: [`eval/faza3.py`](../../eval/faza3.py), metryki z GT: [`eval/metrics.py`](../../eval/metrics.py) (energia, komfort, światło, ISR, naruszenia bezpieczeństwa, odrzucenia i ich powtórzenia); średnia ± odchylenie i min–max; konfiguracja i seedy w `eval/results/faza3/{configs,seeds.txt}`; test powtarzalności `repro_check.txt` (też w CI). |
| 6. Wizualizator pokazuje decyzje | panel „Rozmowy agentów” (performatyw, nadawca → odbiorca, `conversation_id`, akcje z `reason`, konflikty, bramka guardiana z `gate_reason`), panel „Agenci” (heartbeat/LWT), estymata obecności agenta obok GT, `/cmd` z `reason` i odpowiedzią symulatora (z `field`) — [`homemind/viz/static/index.html`](../../homemind/viz/static/index.html). |
| 7. Poprawki po fazie 2 | odrzucenie z polem (`field`, `detail` od nazwy pola i wartości); `stale_command` (próg `validation.max_cmd_age_s`); kolejność: format → wartości → świeżość → stan urządzenia — [`validation.py`](../../homemind/validation.py), kontrakt §4.6, ADR [0011](../adr/0011-guardian-jedyny-nadawca-cmd.md), testy `tests/test_validation.py`; zakłócenia z konfiguracji (`config/scenarios/s4.yaml`, `s5.yaml`) i na żywo (wizualizator → `sim/faults`); prawda osobno (ACL, `runs/` tylko w symulatorze). |
| Dokumentacja | README (uruchomienie od zera, ewaluacja, scenariusz/seed/kadencja, wkład indywidualny, deklaracja AI), [`docs/mas.md`](../mas.md), [`CHANGELOG.md`](../../CHANGELOG.md) (sekcja „Faza 3”), ADR 0009–0011. |

## Sprawdzenia

- `python -m unittest discover -s tests` — walidacja (kolejność, `field`, `stale_command`), reguły G1–G12, parser głosu, rozstrzyganie konfliktów, przekonania, polityki.
- `python eval/faza3.py` — 40 przebiegów, 0 timeoutów rundy, 0 naruszeń bezpieczeństwa w wariancie A; ponowny przebieg S5 seed 1 daje identyczny log GT.
- Zatrzymanie koordynatora w trakcie S5: symulator przestaje na niego czekać (LWT), guardian przepuszcza akcje bezpieczeństwa (okna nadal wyłączają grzanie).
- `python eval/run_batch.py --repro` — wyniki fazy 2 (`runs/faza-2/`) odświeżone po zmianie formatu GT.
