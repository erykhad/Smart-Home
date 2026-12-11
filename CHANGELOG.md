# CHANGELOG

Każda zmiana `contracts/api.md` po tagu `faza-1` ma tu wpis: data, co się zmieniło, dlaczego.
Wszystkie zmiany fazy 2 są **addytywne** (nowe pola opcjonalne, nowe tematy, doprecyzowania), więc wersja zostaje `homemind.v1` (por. §11 p. 5 kontraktu).

Format wpisu: `### RRRR-MM-DD — sekcja kontraktu`, potem **Co** i **Dlaczego**.

## Faza 2

### 2026-12-11 — nagłówek i §0 „Zakres fazy 2” (nowa sekcja)
- **Co:** tabela tematów z oznaczeniem **[F2]** (działa w fazie 2) / **[F3]** (dochodzi później); oznaczenia [F2]/[F3] dopisane w katalogach §3.1 i §4.1 oraz w nagłówkach sekcji 3–9. Tytuł bez „(faza 1)”, w statusie odnośnik do tego pliku.
- **Dlaczego:** wymaganie fazy 2 — minimum potrzebne do scenariuszy testowych, wyraźnie oznaczone. Nie implementujemy w fazie 2: wilgotności, mocy, CO₂, HVAC kuchni, tematów agentów MAS i metryk strumieniowych.

### 2026-12-11 — §0 i §4: tymczasowy nadawca `/cmd` w fazie 2
- **Co:** prosty agent `agent.simple` może publikować bezpośrednio na `/cmd` (guardian powstaje w fazie 3). Symulator przyjmuje `/cmd` od `source.kind` ∈ {`agent`, `user`, `eval`}.
- **Dlaczego:** wymaganie „prosty agent end-to-end” w fazie 2, zanim istnieje łańcuch propozycja → koordynator → guardian. Bezpieczeństwo zapewnia walidacja w symulatorze (§4.6).

### 2026-12-11 — §4.6 „Odpowiedź symulatora i odrzucenia” (nowa sekcja)
- **Co:** zamknięta lista powodów `reason` (`invalid_json`, `schema_violation`, `house_mismatch`, `topic_mismatch`, `unauthorized_source`, `unknown_device`, `unsupported_param`, `invalid_value`, `range_violation`, `step_violation`, `deadline_expired`, `actuator_failed`), opcjonalne pole `detail`, odpowiedź dla nieznanego urządzenia na lustrzanym `/state` bez retained, `corr_id: null` przy złym JSON-ie, zachowanie przy powtórzonym `msg_id`.
- **Dlaczego:** faza 1 mówiła tylko „wartość poza zakresem ⇒ `accepted: false`”. Faza 2 wymaga, żeby symulator sam sprawdzał zły JSON, nieznane urządzenie i zakres oraz odpowiadał odrzuceniem z powodem — to ostatnia linia obrony przed błędnymi akcjami LLM w fazie 4.

### 2026-12-11 — §5.1 `context/time`: pola `tick`, `decision_period_s`, `speed: null`
- **Co:** `context/time` jest publikowany co `decision_period_s` sekund symulacji (domyślnie 10 s) i wyznacza moment decyzji agentów; nowe pola `tick` i `decision_period_s`; `speed` może być `null` w trybie wsadowym.
- **Dlaczego:** (1) uczciwe porównanie wariantów — ta sama kadencja decyzji dla klasycznego MAS i MAS z LLM (uwaga po fazie 1); (2) powtarzalność — agent decyduje w znanych chwilach czasu symulacji, a nie zegara systemowego.

### 2026-12-11 — §6.6 `agents/ack/{agent_id}` (nowy temat)
- **Co:** potwierdzenie obsłużenia taktu (`tick`, `cmds`) dla trybu lockstep symulatora.
- **Dlaczego:** wymaganie powtarzalności (ten sam seed ⇒ identyczny log GT) przy agencie w pętli. Bez synchronizacji moment dotarcia polecenia zależałby od obciążenia maszyny. Uzasadnienie: `docs/adr/0002-lockstep.md`.

### 2026-12-11 — §6.1 / §10: symulator subskrybuje heartbeat agentów
- **Co:** symulator słucha `agents/heartbeat/+`, żeby wiedzieć, na których agentów lockstep czeka (agent offline nie blokuje symulacji). Dodany wiersz `agent.simple` w tabeli subskrypcji.
- **Dlaczego:** j.w. — odporność trybu lockstep na awarię agenta.

### 2026-12-11 — §8.5 `sim/clock`, §8.6 zdarzenia symulatora (doprecyzowanie)
- **Co:** schemat `sim/clock` (temat był w liście w fazie 1, ale bez schematu), w tym `active_faults`; lista zdarzeń `sim/events` publikowanych przez symulator (`run_started`, `fault_activated`, `fault_rejected`, …).
- **Dlaczego:** wizualizator musi pokazać, że zakłócenie jest włączone (wymaganie fazy 2), także po odświeżeniu strony — stąd lista aktywnych zakłóceń w retained `sim/clock`.

### 2026-12-11 — §8.7 log ground truth w pliku JSONL (nowa sekcja)
- **Co:** format `runs/<run_id>/ground_truth.jsonl` (rodzaje rekordów), izolacja od agentów (osobny katalog + ACL brokera), definicja powtarzalności (identyczny plik poza `wall_ts`).
- **Dlaczego:** wymaganie fazy 2 — log prawdziwego stanu oddzielony od agentów, z którego w fazie 5 policzymy metryki.

### 2026-12-11 — §11 p. 5: zmiany addytywne vs. bump wersji
- **Co:** bump do `homemind.v2` tylko przy zmianie niekompatybilnej; zmiany addytywne zostają w `v1` i mają wpis w `CHANGELOG.md`.
- **Dlaczego:** faza 1 wymagała bumpa przy każdej zmianie, co dla dopisania pól opcjonalnych oznaczałoby zmianę wszystkich tematów bez korzyści. Zasada „każda zmiana ma wpis w CHANGELOG” pochodzi z uwag po fazie 1.

### 2026-12-11 — §12 historia zmian
- **Co:** wiersz „`homemind.v1` (faza 2)” z odnośnikiem do tego pliku.
- **Dlaczego:** spójność historii w samym kontrakcie.
