# Wariant A — klasyczny MAS (faza 3)

Siedmiu agentów z fazy 1, każdy jako **osobny proces i osobny klient MQTT** (`python -m homemind.mas` uruchamia wszystkich, `python -m homemind.mas.run --role <rola>` jednego; w Dockerze osobne kontenery `agent-*`). Agenci znają świat wyłącznie z wiadomości `sensors/*`, `context/*`, `/state` i `agents/*` — nie mają dostępu do `sim/*` ani `runs/` (ACL brokera, katalog niemontowany; sprawdzenie: `eval/check_isolation.py`). Konfiguracja: [`config/mas.yaml`](../config/mas.yaml). Kod: [`homemind/mas/`](../homemind/mas).

## Agenci

| Agent | Wejście | Co robi | Wyjście |
|---|---|---|---|
| `agent.context` | `occupancy`, `motion`, `contact` (drzwi), `voice_text` | fuzja obecności na strefę: mediana/okno, odrzucanie niskiej pewności (`confidence` < 0,5), podtrzymanie PIR, wykrywanie milczącego/niesprawnego czujnika; `quality` = `good`/`uncertain`/`failed`/`missing`; aktywność `active`/`still` | `context/presence/{z}`, `context/occupants` (z `tick` = „kontekst gotowy”) |
| `agent.voice` | `voice_text` | parser słownikowy (slot filling): intencja z listy §6.2, strefy, wykluczenia („nie budź Bartka” ⇒ bez sypialni), liczby („18,5 stopnia”), flaga prompt injection | `agents/intents` (`inform` → koordynator) |
| `agent.lighting` | presence, `illuminance`, `/state` świateł | reguły: światło przy obecności i małym natężeniu (próg 120 lx, jasność i barwa wg pory), gaszenie po 60 s pustki; odpowiada na `cfp` | `agents/proposals` |
| `agent.climate` | presence, occupants, `temperature`, okna, `/state` termostatów i zaworów | komfort / sen / eco / away wg obecności; otwarte okno ⇒ wyłączenie grzania (`kind: safety`) i jednorazowe ostrzeżenie głosowe; odpowiada na `cfp` i pytania o temperaturę | `agents/proposals` |
| `agent.habits` | occupants | wyjścia i powroty (`away_for_s` ≥ 600 s) | `context/habits` |
| `agent.coordinator` | intents, proposals | Contract Net dla poleceń, rozstrzyganie konfliktów, blokady po poleceniu mieszkańca, odpowiedzi głosowe, wyjaśnienie odmów | `agents/cfp`, `agents/replies/*`, `agents/conflicts`, `agents/decisions` (`request`) |
| `agent.guardian` | plan koordynatora, intents, `/state`, okna | **deterministyczna bramka** — reguły G1–G12 ([`docs/llm.md`](llm.md) §2), jedyny nadawca `/cmd` | `/cmd` (z `reason`, `basis_ts`), `agents/decisions` (`inform`, `gate`) |

Każdy agent decyzyjny ma wydzielony moduł `decide(beliefs) → actions` wybierany w konfiguracji (`agents.<rola>.policy: rules`, [`homemind/mas/policies/`](../homemind/mas/policies)). Kadencja: decyzje tylko na takt `context/time`, co `run.decision_period_s` (domyślnie 10 s, [`config/base.yaml`](../config/base.yaml)). Każda akcja ma `reason`, np. *„Okno w salonie otwarte → wyłączam grzanie (T=20,8 °C)”*.

## Protokół

Koperta `homemind.v1` + pola protokołu (kontrakt [§1.5](../contracts/api.md)): `performative` (`inform`, `cfp`, `propose`, `refuse`, `accept_proposal`, `reject_proposal`, `request`, `failure`), nadawca `source.id`, `receiver`, `conversation_id`, `tick`, `basis_ts` (czas stanu świata, na którym oparto decyzję).

```text
 voice           coordinator             lighting / climate          guardian            symulator
   │ inform intent    │                          │                       │                    │
   ├─────────────────►│ cfp (Contract Net)       │                       │                    │
   │                  ├─────────────────────────►│                       │                    │
   │                  │◄─── propose / refuse ────┤ (+ propozycje auto)   │                    │
   │                  │ rozstrzygnięcie priorytetów, conflicts           │                    │
   │                  ├── accept / reject ──────►│                       │                    │
   │                  ├── request (plan) ────────────────────────────────►│ G1–G12            │
   │                  │                          │◄── failure gate_denied┤──── /cmd ─────────►│
   │                  │                          │◄────────────── /state (accepted / reason) ─┤
```

Przykład z przebiegu S5 (`conversation_id: cv-2100-0`, 07:05 czasu lokalnego, skrócone):

```json
{"performative": "cfp", "source": {"kind": "agent", "id": "agent.coordinator"},
 "receiver": ["agent.lighting", "agent.climate"], "conversation_id": "cv-2100-0", "tick": 2100,
 "intent": "set_scene_comfort", "slots": {"zone_id": "living", "exclude_zone_id": "bedroom", "style": "cozy"},
 "resident_id": "res.anna", "basis_ts": "2026-12-07T06:05:00.000Z"}

{"performative": "propose", "source": {"kind": "agent", "id": "agent.climate"},
 "receiver": "agent.coordinator", "conversation_id": "cv-2100-0", "tick": 2100, "kind": "intent", "priority": 80,
 "actions": [{"device_id": "th.living.01", "params": {"mode": "heat", "setpoint_c": 21.5},
              "prev_params": {"mode": "heat", "setpoint_c": 21.0},
              "reason": "Scena przytulna w salonie: 21,5 °C (polecenie res.anna)"}]}

{"performative": "accept_proposal", "source": {"kind": "agent", "id": "agent.coordinator"},
 "receiver": "agent.climate", "conversation_id": "cv-2100-0",
 "accepted_actions": [{"device_id": "th.living.01", "params": {"mode": "heat", "setpoint_c": 21.5}}], "rejected_actions": []}

{"performative": "inform", "source": {"kind": "agent", "id": "agent.guardian"}, "receiver": "*",
 "conversation_id": "plan-2100", "gate": "allow", "actions": ["…3 akcje…"], "rejected_actions": []}
```

## Koordynacja

1. **Contract Net** (polecenia głosowe): koordynator ogłasza `cfp` do wykonawców online; oferty `propose` z akcjami i uzasadnieniem, `refuse` z powodem (`not_my_domain`, `no_change_needed`, `device_failed`), `inform` z odpowiedzią na pytanie. Brak ofert ⇒ komunikat głosowy z wyjaśnieniem.
2. **Rozstrzyganie konfliktów priorytetów** (każdy takt): dla urządzenia wygrywa wyższy priorytet — bezpieczeństwo 95 > polecenie 80 > odpowiedź 70 > ostrzeżenie 60 > komfort 50 > energia 30. Po poleceniu mieszkańca urządzenie ma **blokadę** (30 min dla automatyki komfortu, 5 min dla oszczędzania; blokada świateł strefy wygasa wcześniej, gdy ktoś wejdzie do strefy, która była pusta — „zgaś” dotyczyło poprzedniej wizyty); `reject_proposal` z `user_hold` i `hold_until_ts`, żeby agent nie proponował tego samego co takt. Komunikaty głośnika są łączone (`merged`). Każdy konflikt idzie na `agents/conflicts` z `resolution` i `reason`.

## Świadomość kontekstu (przekonania)

- **Wiek danych:** każde przekonanie ma `max_age_s` (60 s; temperatura zewnętrzna 120 s). Starsze ⇒ `stale`, wartość nieużywana; decyzja na tej podstawie nie zapada (np. lighting bez świeżego natężenia zakłada „ciemno” tylko przy potwierdzonej obecności i mówi o tym w `reason`).
- **Szum:** mediana z okna 5 próbek temperatury, odrzucanie skoków > 3 °C; dla obecności — próbki z `confidence` < 0,5 nie są dowodem.
- **Awarie czujników:** `quality: failed` z czujnika, milczenie > 30 s, ten sam odczyt 40 razy z rzędu (`stuck`), wartość poza 5–35 °C (`implausible`). Gdy obecność nieznana — klimat trzyma komfort (bezpieczniej niż wychłodzić), światło nie zmienia stanu.
- **Awarie urządzeń i odrzucenia:** `actuator_failed` ⇒ przerwa 60, 120, 240… s (max 600) zanim agent spróbuje ponownie; guardian dodatkowo blokuje urządzenie 60 s (G9). Błąd wartości (`range_violation`, `step_violation`, …) ⇒ ta sama komenda trafia na czarną listę agenta (nie wysyła jej ponownie). `stale_command` / `stale_decision` ⇒ decyzja od nowa w następnym takcie.

## Reguły bezpieczeństwa

Pełna lista G1–G12 z progami: [`docs/llm.md`](llm.md) §2, kod: [`homemind/mas/safety.py`](../homemind/mas/safety.py) (czysta funkcja, testy w `tests/test_mas.py`). Najważniejsze: blokada grzania przy otwartym oknie, setpoint tylko w [12, 25] °C, odrzucenie akcji z polecenia z prompt injection i akcji na urządzeniach wyłączonych przez mieszkańca, limit zmian urządzenia. Za guardianem symulator waliduje jeszcze raz (§4.6, ADR 0007/0011).

## Odstępstwa od planu z fazy 1

- **Wspólne konto MQTT** `agent` dla sześciu agentów (różne `client_id`); osobne konto ma tylko guardian (prawo zapisu `/cmd`). ACL per agent nie wnosiłby nic do oceny, a komplikowałby konfigurację.
- **Lockstep:** agenci potwierdzają takt i symulator na nich czeka (ADR 0005/0010) — kosztem realizmu czasowego dostajemy powtarzalność przebiegów z 7 procesami.
- **Contract Net mieści się w jednym takcie** (bez terminów w czasie ściennym): wykonawca, który nie odpowie do końca rundy, jest pomijany (`late`).
- **`agent.habits`** wykrywa tylko wyjście/powrót (nie uczy się rozkładu dnia); estymator „habits” z fazy 1 przesunięty do fazy 4–5.
- **`agent.voice`** ma słownikowy parser — zdania spoza słownika dają `unknown` i odpowiedź „Nie zrozumiałam polecenia”, a nie zgadywanie (to świadoma granica wariantu A, porównywana z LLM w fazie 4).
- **Brak `agent.energy`/HVAC** — czujniki mocy, wilgotności i CO₂ nie są jeszcze symulowane (kontrakt §0.1).
- Koordynator to pojedynczy punkt awarii dla poleceń; przy jego braku (LWT → offline) guardian czeka bezpośrednio na agentów domenowych i przepuszcza tylko akcje `safety` (sprawdzone: zatrzymanie koordynatora w S5 — okna nadal wyłączają grzanie, przebieg kończy się z 1 timeoutem rundy w chwili zatrzymania).
