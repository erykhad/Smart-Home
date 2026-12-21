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
- **Dlaczego:** wymaganie powtarzalności (ten sam seed ⇒ identyczny log GT) przy agencie w pętli. Bez synchronizacji moment dotarcia polecenia zależałby od obciążenia maszyny. Uzasadnienie: `docs/adr/0005-lockstep.md`.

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

## Faza 3

- **2026-12-21** — §5.3: pole `activity` (`active`/`still`/`null`) i `quality: missing` z `occupied: null` („nie wiadomo” ≠ „pusto”). §5.4: pola `away_for_s`, `occupied_zones`. **Dlaczego:** agenci domenowi nie mogą decydować bez danych (początek przebiegu, awaria), a światło w sypialni nie może budzić śpiącego — potrzebna jest aktywność, nie tylko obecność. Pola dopisane — zgodne wstecz.
- **2026-12-21** — §6.4: zamknięta lista `gate_reason` guardiana (reguły G1–G12, `docs/llm.md` §2) i pole `field` w odrzuconych akcjach; §6.5: `resolution: merged` (łączenie komunikatów głośnika), `user_hold_energy_s` i wygasanie blokady świateł przy nowej obecności w strefie. §8.1: `variant: baseline` (prosty agent fazy 2 w ewaluacji). **Dlaczego:** wizualizator i ewaluacja muszą rozróżniać powody odmów; baseline musi być rozróżnialny w logu GT. Konta brokera: `guardian` (jedyny zapis `/cmd` w wariancie A), `baseline` (agent.simple), `agent` bez zapisu `/cmd` (ADR 0011).

Zmiany od tagu `faza-2`. Wszystkie są **addytywne** (nowe pola opcjonalne, nowe tematy, nowy powód odrzucenia, doprecyzowania) — wersja zostaje `homemind.v1`. Kontrakt zmieniono przed implementacją agentów wariantu A.

### 2026-12-21 — nagłówek, §0 i nowa §0.1 „Zakres fazy 3”
- **Co:** tabela tego, co działa w fazie 3 (protokół agentów, `agents/*`, `context/presence|occupants|habits`, `sim/ground_truth/intent`) i co zostaje na fazę 4+ (`llm/*`, `metrics/*`, `commands/user`, wilgotność/moc/CO₂/HVAC). `agent.simple` od fazy 3 tylko jako punkt odniesienia w ewaluacji.
- **Dlaczego:** wymaganie fazy 3 — wariant A (klasyczny MAS) na symulatorze z fazy 2; czytelny zakres dla zespołu i oceny.

### 2026-12-21 — §1.5 „Protokół rozmów agentów” (nowa sekcja)
- **Co:** pola `performative` (`inform`, `request`, `cfp`, `propose`, `refuse`, `accept_proposal`, `reject_proposal`, `failure`), `receiver`, `conversation_id`, `tick`, opcjonalnie `basis_ts` w każdej wiadomości agent → agent; tabela, kto komu wysyła który performatyw.
- **Dlaczego:** wymaganie fazy 3 — agenci rozmawiają według protokołu zapisanego w kontrakcie (performatyw, nadawca, odbiorca, conversation_id, treść). Nadawcą zostaje `source.id` z koperty, więc stare pola nie zmieniają znaczenia.

### 2026-12-21 — §4 / §4.2: `/cmd` tylko z konta `guardian`; pola `reason` i `basis_ts`
- **Co:** w wariancie A na `/cmd` publikuje wyłącznie `agent.guardian` (ACL: osobne konto `guardian`; konto `agent` traci prawo zapisu `/cmd`; `agent.simple` → konto `baseline`). Nowe pola opcjonalne `/cmd`: `reason` (uzasadnienie, trafia do logu GT) i `basis_ts` (czas stanu świata, na którym oparto decyzję).
- **Dlaczego:** (1) kontrakt od fazy 1 mówi, że decydenci nie piszą na `/cmd` — teraz broker to wymusza, także dla agentów LLM w fazie 4; (2) wymaganie „każda akcja ma pole reason”; (3) `basis_ts` jest potrzebny do reguły o przeterminowanych komendach.

### 2026-12-21 — §4.6: kolejność walidacji, `stale_command`, pole `field`
- **Co:** kolejność walidacji: format → wartości (typ, zakres, krok) → świeżość (`deadline_ts`, wiek `basis_ts`/`ts`) → stan urządzenia (`actuator_failed`). Nowy powód `stale_command` (próg `validation.max_cmd_age_s`, domyślnie 30 s). Odrzucenie ma pole `field` z nazwą pola (np. `params.setpoint_c`), a `detail` zaczyna się od pola i wartości.
- **Dlaczego:** uwagi po fazie 2 — (1) odrzucenie ma mówić, co jest nie tak (agent i LLM muszą wiedzieć, które pole poprawić); (2) komendy oparte na starym stanie świata nie mogą być wykonane (w fazie 4 odpowiedź LLM przyjdzie po kilkunastu sekundach); (3) najpierw format i zakres, potem stan urządzenia — wcześniej `deadline_ts` był sprawdzany przed parametrami. Zmiana kolejności nie zmienia zbioru przyjmowanych poleceń, tylko powód odrzucenia poleceń z kilkoma błędami naraz.

### 2026-12-21 — §5.3–5.5: `context/presence`, `context/occupants`, `context/habits` w fazie 3
- **Co:** nowe pola opcjonalne `tick`, `last_evidence_age_s`, `failed_sensors` w `context/presence`; `tick` w `context/occupants` (sygnał „kontekst taktu gotowy”); opis klasycznego estymatora nawyków.
- **Dlaczego:** wymaganie świadomości kontekstu w warunkach niepewności — odbiorcy muszą wiedzieć, jak stary jest ostatni dowód obecności i które czujniki uznano za niesprawne; `tick` jest potrzebny do deterministycznej rundy decyzyjnej.

### 2026-12-21 — §6: nowe tematy `agents/cfp` (§6.7) i `agents/replies/{agent_id}` (§6.8), pola w `intents`, `proposals`, `decisions`, `conflicts`
- **Co:** ogłoszenie zadania (Contract Net) i wiadomości adresowane do jednego agenta (`accept/reject_proposal` od koordynatora, `inform`/`failure` z wynikiem wykonania od guardiana). W propozycjach: `reason` przy każdej akcji, `prev_params`, `kind` (`intent`/`auto`/`safety`), priorytety wariantu A, odmowa `refuse` z `refuse_reason`, odpowiedź `inform` z `answer`. W intencjach: `text`, `prompt_injection_flag`, lista slotów fazy 3. W decyzjach: rozróżnienie planu koordynatora (`request`) i wyniku bramki (`inform`, `gate_reason`). W konfliktach: `reason` i lista wartości `resolution`.
- **Dlaczego:** wymaganie fazy 3 — działający mechanizm koordynacji (Contract Net dla poleceń + rozstrzyganie konfliktów priorytetów) i reakcja agentów na odrzucenia (agent musi dostać informację o odrzuceniu swojej akcji, także gdy na `/cmd` publikuje guardian).

### 2026-12-21 — §6.9 „Runda decyzyjna w takcie” (nowa sekcja), §6.6
- **Co:** kolejność kroków agentów w jednym takcie `context/time`; wszyscy agenci wariantu A potwierdzają takt na `agents/ack`; agent offline (heartbeat) nie blokuje rundy.
- **Dlaczego:** powtarzalność (ten sam seed ⇒ identyczny log GT) przy siedmiu procesach w pętli i ta sama kadencja decyzji dla wariantu A i wariantu LLM. Uzasadnienie: `docs/adr/0010-runda-decyzyjna.md`.

### 2026-12-21 — §8.4: `sim/ground_truth/intent` w fazie 3
- **Co:** symulator publikuje intencję referencyjną (i zapisuje w logu GT), gdy wpis skryptu `voice_command` ma pole `expect`.
- **Dlaczego:** metryka ISR (hipoteza H1) liczona z prawdy, a nie z tego, co widzą agenci; scenariusz S2 w ewaluacji fazy 3.

### 2026-12-21 — §10 subskrypcje, §11 p. 6, §12 historia
- **Co:** wiersze dla agentów wariantu A; wymaganie niefunkcjonalne o świeżości poleceń; wiersz „`homemind.v1` (faza 3)”.
- **Dlaczego:** spójność kontraktu z implementacją.
