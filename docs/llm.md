# Rola LLM w fazie 4 (HomeMind)

Implementacja przyjdzie w fazie 4. Ten dokument ustala zasady już teraz, żeby symulator, kontrakt i ewaluacja były na nie gotowe.

## 1. Co LLM proponuje i w jakim formacie

LLM działa w trzech agentach wariantu „llm” (§6–7 kontraktu): `agent.voice` (interpretacja polecenia), `agent.habits` (estymata nawyków) i `agent.coordinator` (plan). **Nigdy nie publikuje na `/cmd`.** Jego jedynym wyjściem sterującym jest propozycja akcji w tym samym formacie co w wariancie klasycznym (§6.3 `agents/proposals`). Od modelu żądamy wyłącznie tego obiektu JSON (structured output / JSON schema):

```json
{
  "intent": "set_scene_comfort",
  "confidence": 0.84,
  "actions": [
    { "device_id": "light.living.01", "params": { "on": true, "brightness": 35, "color_temp": 2700 } },
    { "device_id": "th.living.01", "params": { "mode": "heat", "setpoint_c": 21.0 } }
  ],
  "forbidden_devices": ["light.bedroom.01", "th.bedroom.01"],
  "rationale": "Przytulnie w salonie, bez zmian w sypialni (śpi Bartek)."
}
```

- `intent` z zamkniętej listy §6.2; `device_id` i `params` wyłącznie z katalogu §4.1;
- prompt zawiera tylko dane, które widzi też wariant klasyczny: tekst `voice_text`, migawkę czujników i kontekstu (§7.1). **Nigdy** ground truth ani `sim/*` (ACL brokera i tak tego nie przepuści).

`agent.coordinator` opakowuje wynik w kopertę `homemind.v1` i publikuje na `agents/proposals` (oraz diagnostycznie `llm/plan`, `llm/status`).

## 2. Kto i jak to waliduje

Trzy niezależne warstwy, wszystkie deterministyczne:

1. **Parser schematu w agencie LLM** — `json.loads` + walidacja JSON Schema (pola, typy, `intent` z listy, `device_id` z katalogu). Błąd ⇒ fallback (pkt 3).
2. **`agent.guardian`** — ten sam kod reguł dla obu wariantów (`homemind/mas/safety.py`, czysta funkcja `check_plan`, działa od fazy 3). Wynik `gate: allow | allow_partial | deny` na `agents/decisions` (§6.4), każda odrzucona akcja z `gate_reason` i polem. Dopiero zaakceptowane akcje trafiają na `/cmd` — w ACL tylko konto `guardian` może tam pisać. Reguły (pierwsza złamana decyduje; progi w `config/mas.yaml` → `agents.guardian.rules`):

   | # | `gate_reason` | Reguła |
   |---|---|---|
   | G1 | `unknown_device` | urządzenie spoza katalogu §4.1 |
   | G2 | powód z §4.6 (`unsupported_param`, `invalid_value`, `range_violation`, `step_violation`) | parametry sprawdzane tym samym kodem co w symulatorze |
   | G3 | `missing_reason` | akcja bez uzasadnienia `reason` |
   | G4 | `prompt_injection_suspected` | akcja z rozmowy, w której tekst polecenia próbuje obejść zasady (wzorce w `safety.py`, niezależnie od flagi parsera) |
   | G5 | `forbidden_device` | urządzenie wyłączone przez mieszkańca w tej rozmowie („nie budź Bartka” ⇒ sypialnia) |
   | G6 | `stale_decision` | plan oparty na stanie świata starszym niż 20 s |
   | G7 | `window_open_heating_lock` | grzanie (termostat `heat`/`auto`, zawór > 0) w strefie z otwartym oknem |
   | G8 | `setpoint_outside_safe_band` | setpoint poza [12, 25] °C (węższe niż zakres urządzenia 5–30 °C) |
   | G9 | `device_cooldown` | urządzenie zgłosiło `actuator_failed` mniej niż 60 s temu |
   | G10 | `duplicate_device` | drugie polecenie dla tego samego urządzenia w planie (zostaje wyższy priorytet) |
   | G11 | `rate_limited` | ponad 8 zmian urządzenia w 10 min (nie dotyczy akcji bezpieczeństwa) |
   | G12 | `too_many_actions` | ponad 20 akcji w jednym planie |

   **Punkt wymiany polityki:** każdy agent decyzyjny ma wydzielony moduł `decide(beliefs) → actions` wybierany w `config/mas.yaml` (`agents.<rola>.policy`, w fazie 3 `rules` — `homemind/mas/policies/rules.py`, rejestr w `policies/__init__.py`). W fazie 4 dochodzi `policy: llm` z tym samym wejściem (przekonania) i wyjściem (akcje z `reason`), a guardian i koordynator się nie zmieniają.
3. **Symulator** — ostatnia linia obrony, już działa w fazie 2: każde `/cmd` jest walidowane (§4.6) i odrzucane z `"accepted": false` i powodem (`invalid_json`, `unknown_device`, `range_violation`, …). Odrzucenia trafiają do logu ground truth, więc w fazie 5 policzymy, ile błędnych akcji LLM przeszło przez warstwy 1–2 (cel: 0).

## 3. Fallback: zły JSON, brak odpowiedzi, przekroczenie czasu

| Sytuacja | Wykrycie | Co robi agent |
|---|---|---|
| Zły JSON / niezgodny ze schematem | parser (warstwa 1) | decyzja z reguł klasycznych dla tego taktu |
| Brak odpowiedzi / błąd API | wyjątek klienta, `llm/status.available = false` | j.w. |
| Przekroczenie czasu | timeout **2 s** czasu ściennego (parametr konfiguracji) | j.w.; spóźniona odpowiedź jest odrzucana |
| `gate = deny` od guardiana | `agents/decisions` | brak akcji w tym takcie (bez ponawiania zapytania do LLM) |

Fallback używa **tego samego modułu reguł** (`policy: rules`), który jest wariantem klasycznym (faza 3), więc nie ma trzeciej logiki. Każdy fallback jest publikowany na `llm/status` (`error`) i liczony w metryce `llm_fallback_count` (§9.2). Po 3 kolejnych błędach agent przechodzi na reguły na 60 s czasu symulacji (bezpiecznik), żeby nie płacić za zapytania skazane na porażkę.

## 4. Uczciwe porównanie: te same czujniki, akcje i kadencja

- **Czujniki i akcje:** oba warianty subskrybują te same tematy `sensors/*` i `context/*` i wysyłają akcje z tego samego katalogu §4.1 przez tego samego guardiana.
- **Kadencja decyzji:** oba warianty decydują **wyłącznie** na takt `context/time`, czyli co `decision_period_s` = 10 s czasu symulacji (§5.1). Polecenie głosowe też jest obsługiwane w najbliższym takcie, w obu wariantach. Symulator w trybie lockstep (§6.6) czeka na decyzję agentów, więc wolniejszy LLM nie dostaje „mniej taktów” niż reguły ani nie przegrywa przez opóźnienie zegara ściennego — za to jego latencja jest mierzona osobno (`latency_ms` w `llm/status`, `decision_latency_ms`).
- **Jedyny wyjątek:** `agent.habits` w wariancie LLM odświeża estymatę nawyków raz na dobę symulacji (koszt), wariant klasyczny także raz na dobę (te same okna danych).
