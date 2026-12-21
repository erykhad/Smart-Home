# Kontrakt API HomeMind

**Projekt:** HomeMind — inteligentny dom świadomy kontekstu  
**Przedmiot:** Obliczenia rozpowszechnione, AGH  
**Repozytorium:** https://github.com/erykhad/Smart-Home  
**Wersja kontraktu:** `homemind.v1`  
**Status:** umowa na implementację; zakres działający w fazie 2 oznaczony **[F2]**, dochodzący w fazie 3 — **[F3]** (§0, §0.1), reszta później. Zmiany od tagów `faza-1` i `faza-2`: [`CHANGELOG.md`](../CHANGELOG.md)  
**Broker:** MQTT 3.1.1 (dopuszczalny MQTT 5.0 bez zmiany tematów i ładunków)  
**Kodowanie:** UTF-8, ładunki JSON, czas w UTC (`YYYY-MM-DDTHH:MM:SS.mmmZ`)  
**Identyfikatory:** `snake_case`, małe litere ASCII, bez spacji

Ten dokument jest wiążącym kontraktem między **symulatorem**, **agentami MAS** (wariant klasyczny i wariant z LLM), **wizualizatorem** i **modulatorem ewaluacji**. Oba warianty decyzyjne korzystają z **identycznego** zbioru tematów czujników i aktuatorów oraz z identycznego zbioru dozwolonych akcji. Różnią się wyłącznie logiką podejmowania decyzji i dodatkowymi tematami diagnostycznymi koordynatora LLM (te tematy nie sterują urządzeniami bezpośrednio).

---

## 0. Zakres fazy 2 — co działa teraz [F2]

Oznaczenia w całym dokumencie: **[F2]** — zaimplementowane w symulatorze fazy 2 i używane przez prostego agenta; **[F3]** — część kontraktu, która dochodzi w fazie 3 (lub później). Tematy [F3] nie są usuwane z kontraktu; symulator fazy 2 po prostu ich nie publikuje, a polecenia do urządzeń [F3] odrzuca z `reason: "unknown_device"`.

| Obszar | Tematy | Status |
|---|---|---|
| Czujniki | `sensors/{zone}/{temperature,illuminance,motion,occupancy,contact,voice_text}/{id}` | **[F2]** |
| Czujniki | `sensors/{zone}/{humidity,power,co2}/{id}` | [F3] |
| Aktuatory | `actuators/{zone}/{light,thermostat,valve,speaker}/{id}/cmd` i `/state` (z walidacją i odrzuceniami, §4.6) | **[F2]** |
| Aktuatory | `actuators/kitchen/hvac/hvac.kitchen.01/*` | [F3] |
| Kontekst | `context/time` (takt decyzji, §5.1), `context/weather` | **[F2]** |
| Kontekst | `context/presence/+`, `context/occupants`, `context/habits` (publikują agenci) | [F3] |
| Agenci | `agents/heartbeat/{agent_id}`, `agents/ack/{agent_id}` (§6.6) | **[F2]** |
| Agenci | `agents/intents`, `agents/proposals`, `agents/decisions`, `agents/conflicts` | [F3] |
| LLM | `llm/*` | [F3]/[F4] (opis roli: [`docs/llm.md`](../docs/llm.md)) |
| Symulator | `sim/control`, `sim/faults`, `sim/clock` (§8.5), `sim/events`, `sim/ground_truth/occupancy`, `sim/ground_truth/thermal` | **[F2]** |
| Symulator | `sim/ground_truth/intent` | [F3] |
| Metryki | `metrics/*`, `eval/*`, `commands/user` | [F3] (w fazie 2 metryki liczy offline `eval/summarize.py` z logu GT) |

**Wyjątek tymczasowy fazy 2:** prosty agent `agent.simple` (źródło `source.kind = "agent"`) publikuje bezpośrednio na `/cmd`, bo `agent.guardian` powstaje w fazie 3. Ostatnią linią obrony jest walidacja w symulatorze (§4.6), która w fazie 4 tak samo odrzuca błędne akcje wariantu LLM. Od fazy 3 `agent.simple` jest wyłącznie **punktem odniesienia** w ewaluacji (osobne konto brokera `baseline`), a w wariancie A na `/cmd` publikuje tylko `agent.guardian` (§0.1).

## 0.1. Zakres fazy 3 — wariant A (klasyczny MAS) [F3]

| Obszar | Tematy / pola | Status |
|---|---|---|
| Protokół rozmów agentów | pola `performative`, `receiver`, `conversation_id`, `tick` w wiadomościach `agents/*` (§1.5) | **[F3]** |
| Agenci | `agents/intents`, `agents/cfp` (nowy), `agents/proposals`, `agents/decisions`, `agents/conflicts`, `agents/replies/{agent_id}` (nowy) | **[F3]** |
| Kontekst | `context/presence/{zone_id}`, `context/occupants` (publikuje `agent.context`), `context/habits` (publikuje `agent.habits`) | **[F3]** |
| Aktuatory | `/cmd` tylko od `agent.guardian` (ACL: konto `guardian`); pola `reason`, `basis_ts` w `/cmd` (§4.2) | **[F3]** |
| Walidacja | kolejność: format i zakres przed stanem urządzenia, powód `stale_command`, pole `field` w odrzuceniu (§4.6) | **[F3]** |
| Lockstep | wszyscy agenci wariantu A potwierdzają każdy takt (`agents/ack`, §6.6), runda decyzyjna §6.9 | **[F3]** |
| Symulator | `sim/ground_truth/intent` (dla poleceń głosowych ze skryptu z polem `expect`) | **[F3]** |
| Poza zakresem fazy 3 | `sensors/+/{humidity,power,co2}/+`, `hvac.kitchen.01`, `metrics/*`, `eval/*`, `commands/user`, `llm/*` | [F4+] (metryki liczy offline `eval/faza3.py` z logu GT) |

---

## 1. Konwencje ogólne

### 1.1. Prefiks tematów

Wszystkie tematy mają postać:

```text
homemind/v1/{house_id}/...
```

Domyślny `house_id` w fazie 1: `h1`. Segmenty `{zone_id}` i `{device_id}` są zdefiniowane w §3 i §4.

Zabronione jest publikowanie poza prefiksem `homemind/v1/{house_id}/`. Klienty subskrybują najwęższym możliwym filtrem (unikamy `#` w kodzie produkcyjnym agentów; `#` jest dopuszczalny w wizualizatorze i loggerze ewaluacji).

### 1.2. Wspólna koperta JSON

Każdy ładunek MUSI zawierać pola koperty. Pola domenowe są dodawane obok koperty (płaski obiekt, bez zagnieżdżania koperty w `payload`).

| Pole | Typ | Wymagane | Opis |
|---|---|---|---|
| `schema` | string | tak | Zawsze `"homemind.v1"` |
| `msg_id` | string (UUID v4) | tak | Unikalny identyfikator wiadomości |
| `ts` | string (ISO-8601, UTC) | tak | Czas utworzenia u nadawcy (w symulacji: czas symulowany) |
| `corr_id` | string \| null | tak | `msg_id` wiadomości, na którą to jest odpowiedź; `null` jeśli brak |
| `source` | object | tak | Nadawca |
| `source.kind` | string | tak | `sensor` \| `actuator` \| `agent` \| `sim` \| `eval` \| `user` \| `viz` |
| `source.id` | string | tak | Identyfikator komponentu, np. `temp.living.01`, `agent.climate`, `sim.core` |
| `zone_id` | string \| null | tak | Strefa, której dotyczy pomiar/akcja; `null` dla komunikatów ogólnodomowych |
| `house_id` | string | tak | Zawsze zgodny z segmentem tematu |

Odbiorca ODRZUCA wiadomość, gdy: brak wymaganego pola, `schema` ≠ `homemind.v1`, `house_id` nie zgadza się z tematem, typ wartości jest niezgodny albo wartość wykracza poza zakres z §3–§4 (chyba że pole `quality` wskazuje `invalid` — wtedy wartość może być `null`).

### 1.3. QoS, retained, LWT, częstotliwość

- **QoS 0:** pomiary okresowe niskiej wagi, metryki, heartbeat.  
- **QoS 1:** zdarzenia binarne (ruch, kontakt), polecenia aktuatorów, propozycje i decyzje agentów, sterowanie symulatorem.  
- **QoS 2:** nieużywane w fazie 1 (latencja i złożoność bez korzyści).  
- **Retained:** stany aktuatorów, ostatni kontekst (czas, pogoda, obecność, nawyki), ostatni stan czujników binarnych (kontakt, occupancy). Pomiarów okresowych NIE retencjonujemy (ryzyko nieświeżych danych po restarcie). Poleceń NIE retencjonujemy.  
- **LWT:** każdy agent publikuje `online:false` na swoim temacie heartbeat.  
- Częstotliwości w tabelach to okres publikacji w czasie **symulowanym**. Przy `speed > 1` nadawca zachowuje okres w czasie symulowanym, nie ściennym.

### 1.4. Jakość próbki

Pola opcjonalne we wszystkich pomiarach czujnikowych:

| Pole | Typ | Opis |
|---|---|---|
| `quality` | string | `good` \| `uncertain` \| `stale` \| `missing` \| `invalid` \| `failed` |
| `uncertainty` | number \| null | Odchylenie standardowe oszacowania w jednostce pomiaru (jeśli znane) |
| `delay_ms` | integer | Opóźnienie dostarczenia względem czasu powstania próbki (zakłócenie kanału) |

### 1.5. Protokół rozmów agentów (performatywy) [F3]

Każda wiadomość agent → agent na tematach `agents/*` (poza `heartbeat` i `ack`) ma — obok koperty §1.2 — pola protokołu. Nadawca to `source.id`, treść to pola domenowe danego tematu (płaski obiekt, jak w §1.2).

| Pole | Typ | Wymagane | Opis |
|---|---|---|---|
| `performative` | string | tak | `inform` \| `request` \| `cfp` \| `propose` \| `refuse` \| `accept_proposal` \| `reject_proposal` \| `failure` |
| `receiver` | string \| array | tak | `agent_id` odbiorcy, lista odbiorców albo `"*"` (wszyscy zainteresowani) |
| `conversation_id` | string | tak | identyfikator rozmowy; wszystkie wiadomości jednej rozmowy (np. cfp → propose → accept → wynik) mają ten sam |
| `tick` | integer | tak | takt `context/time`, w którym wiadomość powstała (runda decyzyjna §6.9) |
| `basis_ts` | string (ISO-8601) | nie | czas symulacji stanu świata, na którym oparto treść (np. propozycję); domyślnie `ts` |

Znaczenie performatywów w HomeMind:

| Performatyw | Kto → do kogo | Temat |
|---|---|---|
| `inform` | `agent.voice` → `agent.coordinator` (intencja); `agent.coordinator` → wszyscy (konflikt); `agent.guardian` → wszyscy (wynik bramki); `agent.guardian` → proponujący (akcja wykonana); agent domenowy → `agent.coordinator` (odpowiedź na pytanie o stan) | `agents/intents`, `agents/conflicts`, `agents/decisions`, `agents/replies/{id}`, `agents/proposals` |
| `cfp` | `agent.coordinator` → agenci domenowi (zadanie z intencji) | `agents/cfp` |
| `propose` / `refuse` | agent domenowy → `agent.coordinator` (oferta albo odmowa z powodem; także propozycje własne, bez cfp) | `agents/proposals` |
| `accept_proposal` / `reject_proposal` | `agent.coordinator` → proponujący (z powodem, np. `user_hold`, `conflict_lost`) | `agents/replies/{agent_id}` |
| `request` | `agent.coordinator` → `agent.guardian` (plan do sprawdzenia i wykonania) | `agents/decisions` |
| `failure` | `agent.guardian` → proponujący (akcja odrzucona przez bramkę albo przez symulator) | `agents/replies/{agent_id}` |

Przykład całej rozmowy (Contract Net dla polecenia głosowego): [`docs/mas.md`](../docs/mas.md).

---

## 2. Model domu (faza 1)

Jedna nieruchomość `h1`: mieszkanie / mały dom z pięcioma strefami wewnętrznymi i jedną zewnętrzną.

| `zone_id` | Nazwa | Typ |
|---|---|---|
| `living` | Salon | wewnętrzna |
| `kitchen` | Kuchnia | wewnętrzna |
| `bedroom` | Sypialnia | wewnętrzna |
| `bathroom` | Łazienka | wewnętrzna |
| `hallway` | Przedpokój | wewnętrzna |
| `outdoor` | Otoczenie (fasada, drzwi wejściowe, pogoda) | zewnętrzna |

Mieszkańcy (tożsamość kontekstowa, nie biometria): `res.anna`, `res.bartek`. Gość: `res.guest`. Profil preferencji jest przypisany do `resident_id`, nie do urządzenia.

---

## 3. Czujniki

Temat publikacji (urządzenie / symulator → broker):

```text
homemind/v1/{house_id}/sensors/{zone_id}/{sensor_type}/{device_id}
```

Oba warianty MAS **subskrybują ten sam zestaw** tematów. Żaden wariant nie dostaje dodatkowego czujnika.

### 3.1. Katalog czujników

| `device_id` | Strefa | `sensor_type` | Wielkość | Jednostka | Zakres | Rozdzielczość | Częstotliwość | QoS | Retained |
|---|---|---|---|---|---|---|---|---|---|
| `temp.living.01` **[F2]** | living | `temperature` | temperatura powietrza | °C | −20 … 60 | 0,1 | 10 s | 0 | nie |
| `temp.kitchen.01` **[F2]** | kitchen | `temperature` | temperatura powietrza | °C | −20 … 60 | 0,1 | 10 s | 0 | nie |
| `temp.bedroom.01` **[F2]** | bedroom | `temperature` | temperatura powietrza | °C | −20 … 60 | 0,1 | 10 s | 0 | nie |
| `temp.bathroom.01` **[F2]** | bathroom | `temperature` | temperatura powietrza | °C | −20 … 60 | 0,1 | 10 s | 0 | nie |
| `temp.hallway.01` **[F2]** | hallway | `temperature` | temperatura powietrza | °C | −20 … 60 | 0,1 | 10 s | 0 | nie |
| `temp.outdoor.01` **[F2]** | outdoor | `temperature` | temperatura zewnętrzna | °C | −30 … 50 | 0,1 | 30 s | 0 | nie |
| `hum.living.01` [F3] | living | `humidity` | wilgotność względna | %RH | 0 … 100 | 0,5 | 10 s | 0 | nie |
| `hum.bedroom.01` [F3] | bedroom | `humidity` | wilgotność względna | %RH | 0 … 100 | 0,5 | 10 s | 0 | nie |
| `hum.bathroom.01` [F3] | bathroom | `humidity` | wilgotność względna | %RH | 0 … 100 | 0,5 | 10 s | 0 | nie |
| `lux.living.01` **[F2]** | living | `illuminance` | natężenie oświetlenia | lx | 0 … 83 000 | 1 | 10 s | 0 | nie |
| `lux.kitchen.01` **[F2]** | kitchen | `illuminance` | natężenie oświetlenia | lx | 0 … 83 000 | 1 | 10 s | 0 | nie |
| `lux.bedroom.01` **[F2]** | bedroom | `illuminance` | natężenie oświetlenia | lx | 0 … 83 000 | 1 | 10 s | 0 | nie |
| `lux.hallway.01` **[F2]** | hallway | `illuminance` | natężenie oświetlenia | lx | 0 … 83 000 | 1 | 10 s | 0 | nie |
| `pir.living.01` **[F2]** | living | `motion` | detekcja ruchu (PIR) | bool | true/false | — | zdarzenie + max 2 s przy aktywności | 1 | nie |
| `pir.kitchen.01` **[F2]** | kitchen | `motion` | detekcja ruchu (PIR) | bool | true/false | — | zdarzenie + max 2 s przy aktywności | 1 | nie |
| `pir.bedroom.01` **[F2]** | bedroom | `motion` | detekcja ruchu (PIR) | bool | true/false | — | zdarzenie + max 2 s przy aktywności | 1 | nie |
| `pir.bathroom.01` **[F2]** | bathroom | `motion` | detekcja ruchu (PIR) | bool | true/false | — | zdarzenie + max 2 s przy aktywności | 1 | nie |
| `pir.hallway.01` **[F2]** | hallway | `motion` | detekcja ruchu (PIR) | bool | true/false | — | zdarzenie + max 2 s przy aktywności | 1 | nie |
| `occ.living.01` **[F2]** | living | `occupancy` | obecność (mmWave / fuzja) | bool | true/false | — | 2 s | 1 | tak |
| `occ.kitchen.01` **[F2]** | kitchen | `occupancy` | obecność | bool | true/false | — | 2 s | 1 | tak |
| `occ.bedroom.01` **[F2]** | bedroom | `occupancy` | obecność | bool | true/false | — | 2 s | 1 | tak |
| `occ.bathroom.01` **[F2]** | bathroom | `occupancy` | obecność | bool | true/false | — | 2 s | 1 | tak |
| `occ.hallway.01` **[F2]** | hallway | `occupancy` | obecność | bool | true/false | — | 2 s | 1 | tak |
| `door.hallway.01` **[F2]** | hallway | `contact` | drzwi wejściowe | enum | `open` \| `closed` | — | zdarzenie + odświeżenie 60 s | 1 | tak |
| `win.living.01` **[F2]** | living | `contact` | okno salonu | enum | `open` \| `closed` | — | zdarzenie + odświeżenie 60 s | 1 | tak |
| `win.bedroom.01` **[F2]** | bedroom | `contact` | okno sypialni | enum | `open` \| `closed` | — | zdarzenie + odświeżenie 60 s | 1 | tak |
| `pwr.living.01` [F3] | living | `power` | moc obwodu oświetlenia | W | 0 … 3500 | 1 | 5 s | 0 | nie |
| `pwr.kitchen.01` [F3] | kitchen | `power` | moc obwodu kuchennego | W | 0 … 3500 | 1 | 5 s | 0 | nie |
| `co2.living.01` [F3] | living | `co2` | stężenie CO₂ | ppm | 400 … 5000 | 1 | 30 s | 0 | nie |
| `voice.hallway.01` **[F2]** | hallway | `voice_text` | transkrypcja polecenia (tekst, bez audio) | string | 1 … 500 znaków | — | zdarzenie | 1 | nie |

Uwagi:

- Do agentów **nigdy** nie jest przesyłany surowy dźwięk ani obraz. Asystent głosowy publikuje wyłącznie tekst transkrypcji i opcjonalny `resident_id` (może być `unknown`).  
- `occupancy` jest pomiarem urządzenia (z niepewnością), a nie prawdą absolutną. Prawda absolutna jest tylko na tematach `sim/ground_truth/...` i jest niedostępna dla agentów decyzyjnych (§8).  
- Przy awarii czujnik publikuje jednorazowo `quality: "failed"`, `value: null`, a następnie milczy albo wysyła heartbeat awarii co 30 s.

### 3.2. Schemat pomiaru skalarnego (`temperature`, `humidity`, `illuminance`, `power`, `co2`) — [F2]: `temperature`, `illuminance`; [F3]: reszta

```json
{
  "schema": "homemind.v1",
  "msg_id": "2b1a0c3e-7d54-4c1a-9b2e-0a1f6d8c9e10",
  "ts": "2026-12-07T06:14:30.000Z",
  "corr_id": null,
  "source": { "kind": "sensor", "id": "temp.living.01" },
  "zone_id": "living",
  "house_id": "h1",
  "sensor_type": "temperature",
  "value": 20.4,
  "unit": "Cel",
  "quality": "good",
  "uncertainty": 0.3,
  "delay_ms": 0
}
```

Jednostki w polu `unit` (UCUM): `Cel`, `%`, `lx`, `W`, `ppm`.

### 3.3. Schemat `motion` [F2]

```json
{
  "schema": "homemind.v1",
  "msg_id": "a91c2d33-1111-4aa0-8c00-abcdef012345",
  "ts": "2026-12-07T06:14:31.200Z",
  "corr_id": null,
  "source": { "kind": "sensor", "id": "pir.hallway.01" },
  "zone_id": "hallway",
  "house_id": "h1",
  "sensor_type": "motion",
  "value": true,
  "edge": "rising",
  "quality": "good",
  "uncertainty": null,
  "delay_ms": 80
}
```

`edge`: `rising` \| `falling` \| `level` (publikacja stanu bez zmiany).

### 3.4. Schemat `occupancy` [F2]

```json
{
  "schema": "homemind.v1",
  "msg_id": "c0ffee00-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:14:32.000Z",
  "corr_id": null,
  "source": { "kind": "sensor", "id": "occ.living.01" },
  "zone_id": "living",
  "house_id": "h1",
  "sensor_type": "occupancy",
  "value": true,
  "confidence": 0.86,
  "quality": "uncertain",
  "uncertainty": null,
  "delay_ms": 0
}
```

`confidence` ∈ [0, 1]. Jeśli `confidence < 0,5`, nadawca ustawia `quality: "uncertain"`.

### 3.5. Schemat `contact` [F2]

```json
{
  "schema": "homemind.v1",
  "msg_id": "11111111-2222-4333-8444-555555555555",
  "ts": "2026-12-07T06:15:00.000Z",
  "corr_id": null,
  "source": { "kind": "sensor", "id": "win.living.01" },
  "zone_id": "living",
  "house_id": "h1",
  "sensor_type": "contact",
  "value": "open",
  "quality": "good",
  "uncertainty": null,
  "delay_ms": 0
}
```

### 3.6. Schemat `voice_text` [F2] (tekst ze skryptu scenariusza)

```json
{
  "schema": "homemind.v1",
  "msg_id": "0a0a0a0a-0b0b-4c0c-8d0d-0e0e0e0e0e0e",
  "ts": "2026-12-07T06:16:01.000Z",
  "corr_id": null,
  "source": { "kind": "sensor", "id": "voice.hallway.01" },
  "zone_id": "hallway",
  "house_id": "h1",
  "sensor_type": "voice_text",
  "text": "Zrób przytulnie w salonie, ale nie budź Bartka.",
  "lang": "pl",
  "resident_id": "res.anna",
  "resident_confidence": 0.71,
  "stt_confidence": 0.88,
  "quality": "good"
}
```

`resident_id` może być `unknown`. Wariant klasyczny i wariant z LLM dostają **ten sam** tekst — różnica jest wyłącznie w interpreterze.

---

## 4. Aktuatory

Tematy (identyczne w obu wariantach):

```text
homemind/v1/{house_id}/actuators/{zone_id}/{actuator_type}/{device_id}/cmd
homemind/v1/{house_id}/actuators/{zone_id}/{actuator_type}/{device_id}/state
```

- `/cmd` — polecenie do urządzenia (publikują wyłącznie: `agent.guardian` po akceptacji decyzji albo, w testach ręcznych, `eval` / `user` przez temat poleceń użytkownika, który i tak przechodzi przez guardian). QoS 1, **nie** retained.  
- `/state` — faktyczny stan po wykonaniu lub odrzuceniu (publikuje symulator / model urządzenia). QoS 1, retained.

Agent decyzyjny (klasyczny koordynator albo LLM) **nie** publikuje bezpośrednio na `/cmd`. Wysyła propozycję na temat agentów; `agent.guardian` weryfikuje ograniczenia i dopiero wtedy publikuje `/cmd`. Dzięki temu wariant LLM nie omija twardych reguł bezpieczeństwa.

[F2] Do czasu powstania guardiana (faza 3) `/cmd` publikuje bezpośrednio prosty agent `agent.simple` (§0). Symulator przyjmuje `/cmd` od `source.kind` ∈ {`agent`, `user`, `eval`} i każde polecenie waliduje sam (§4.6).

[F3] W wariancie A prawo zapisu na `/cmd` ma w brokerze tylko konto `guardian` (`mosquitto/acl`). Konto `agent`, z którego korzystają pozostali agenci (także agenci LLM w fazie 4), nie może publikować na `/cmd`. Punkt odniesienia `agent.simple` używa osobnego konta `baseline`.

### 4.1. Katalog aktuatorów

| `device_id` | Strefa | `actuator_type` | Akcje / pola sterowane | Zakres | Krok | QoS cmd/state | Retained state |
|---|---|---|---|---|---|---|---|
| `light.living.01` **[F2]** | living | `light` | `on` (bool), `brightness`, `color_temp` | on: true/false; brightness: 0–100 % (0 ⇒ on=false); color_temp: 2200–6500 K | 1 %, 50 K | 1 / 1 | tak |
| `light.living.02` **[F2]** | living | `light` | j.w. (lampa stojąca) | j.w. | j.w. | 1 / 1 | tak |
| `light.kitchen.01` **[F2]** | kitchen | `light` | j.w. | j.w. | j.w. | 1 / 1 | tak |
| `light.bedroom.01` **[F2]** | bedroom | `light` | j.w. | j.w. | j.w. | 1 / 1 | tak |
| `light.bathroom.01` **[F2]** | bathroom | `light` | `on`, `brightness` (bez `color_temp`) | 0–100 % | 1 % | 1 / 1 | tak |
| `light.hallway.01` **[F2]** | hallway | `light` | `on`, `brightness` | 0–100 % | 1 % | 1 / 1 | tak |
| `th.living.01` **[F2]** | living | `thermostat` | `mode`, `setpoint_c` | mode: `off` \| `heat` \| `auto`; setpoint: 10–30 °C | 0,5 °C | 1 / 1 | tak |
| `th.bedroom.01` **[F2]** | bedroom | `thermostat` | j.w. | j.w. | 0,5 °C | 1 / 1 | tak |
| `th.bathroom.01` **[F2]** | bathroom | `thermostat` | j.w. | j.w. | 0,5 °C | 1 / 1 | tak |
| `th.hallway.01` **[F2]** | hallway | `thermostat` | j.w. (przedpokój / strefa buforowa) | j.w. | 0,5 °C | 1 / 1 | tak |
| `valve.living.01` **[F2]** | living | `valve` | `position` (otwarcie zaworu grzejnika) | 0–100 % | 1 % | 1 / 1 | tak |
| `valve.bedroom.01` **[F2]** | bedroom | `valve` | j.w. | 0–100 % | 1 % | 1 / 1 | tak |
| `valve.bathroom.01` **[F2]** | bathroom | `valve` | j.w. | 0–100 % | 1 % | 1 / 1 | tak |
| `valve.hallway.01` **[F2]** | hallway | `valve` | j.w. | 0–100 % | 1 % | 1 / 1 | tak |
| `hvac.kitchen.01` [F3] | kitchen | `hvac` | `mode`, `fan` | mode: `off` \| `fan` \| `heat`; fan: 0–100 % | 1 % | 1 / 1 | tak |
| `speaker.hallway.01` **[F2]** | hallway | `speaker` | `say` (tekst TTS, bez audio) | 1–300 znaków, `lang`: `pl` \| `en` | — | 1 / 1 | nie |

Zakresy są twardo egzekwowane przez guardian i przez model urządzenia. Wartość poza zakresem ⇒ `accepted: false`, stan bez zmiany.

### 4.2. Polecenie i stan — światło (przykład) [F2]

Temat cmd: `homemind/v1/h1/actuators/living/light/light.living.01/cmd`

```json
{
  "schema": "homemind.v1",
  "msg_id": "9d9d9d9d-aaaa-4bbb-8ccc-ddddeeeeffff",
  "ts": "2026-12-07T06:16:05.000Z",
  "corr_id": "7e7e7e7e-aaaa-4bbb-8ccc-111111111111",
  "source": { "kind": "agent", "id": "agent.guardian" },
  "zone_id": "living",
  "house_id": "h1",
  "actuator_type": "light",
  "device_id": "light.living.01",
  "params": {
    "on": true,
    "brightness": 35,
    "color_temp": 2700
  },
  "deadline_ts": "2026-12-07T06:16:08.000Z",
  "basis_ts": "2026-12-07T06:16:00.000Z",
  "reason": "Scena przytulna w salonie (polecenie res.anna, rozmowa cv-0a0a0a0a)."
}
```

[F3] Pola opcjonalne `/cmd`: `reason` (string, do 300 znaków) — krótkie uzasadnienie decyzji, zapisywane w logu GT; `basis_ts` — czas symulacji stanu świata, na którym oparto decyzję (domyślnie `ts`). Na tej podstawie symulator odrzuca polecenia przeterminowane (`stale_command`, §4.6).

Temat state: `.../light.living.01/state`

```json
{
  "schema": "homemind.v1",
  "msg_id": "aaaa1111-bbbb-4ccc-8ddd-eeee22223333",
  "ts": "2026-12-07T06:16:05.180Z",
  "corr_id": "9d9d9d9d-aaaa-4bbb-8ccc-ddddeeeeffff",
  "source": { "kind": "actuator", "id": "light.living.01" },
  "zone_id": "living",
  "house_id": "h1",
  "actuator_type": "light",
  "device_id": "light.living.01",
  "accepted": true,
  "reason": null,
  "state": {
    "on": true,
    "brightness": 35,
    "color_temp": 2700,
    "reachable": true
  }
}
```

Gdy aktuator jest w awarii: `reachable: false`, `accepted: false`, `reason: "actuator_failed"`.

### 4.3. Termostat — przykład cmd [F2]

```json
{
  "schema": "homemind.v1",
  "msg_id": "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff",
  "ts": "2026-12-07T06:20:00.000Z",
  "corr_id": "12121212-3434-4656-8787-909090909090",
  "source": { "kind": "agent", "id": "agent.guardian" },
  "zone_id": "bedroom",
  "house_id": "h1",
  "actuator_type": "thermostat",
  "device_id": "th.bedroom.01",
  "params": {
    "mode": "heat",
    "setpoint_c": 19.0
  },
  "deadline_ts": "2026-12-07T06:20:03.000Z"
}
```

### 4.4. Zawór [F2] i HVAC [F3]

`valve`: `params.position` ∈ [0, 100] (liczba całkowita).  
`hvac`: `params.mode` ∈ {`off`, `fan`, `heat`}, `params.fan` ∈ [0, 100].

### 4.5. Głośnik (odpowiedź asystenta) [F2]

Tylko tekst. Brak strumienia audio w kontrakcie.

```json
{
  "schema": "homemind.v1",
  "msg_id": "feedfeee-d000-4000-8000-000000000099",
  "ts": "2026-12-07T06:16:06.000Z",
  "corr_id": "0a0a0a0a-0b0b-4c0c-8d0d-0e0e0e0e0e0e",
  "source": { "kind": "agent", "id": "agent.guardian" },
  "zone_id": "hallway",
  "house_id": "h1",
  "actuator_type": "speaker",
  "device_id": "speaker.hallway.01",
  "params": {
    "say": "Ustawiam salon na 21 stopni i przyciemniam światło.",
    "lang": "pl"
  }
}
```

### 4.6. Odpowiedź symulatora i odrzucenia [F2]

Symulator **nie ufa** nadawcy `/cmd`. Każde polecenie przechodzi walidację w kolejności [F3]: **(1) format** — JSON → temat i urządzenie → koperta §1.2 → zgodność ładunku z tematem; **(2) wartości** — parametry wg §4.1 (typ, lista, zakres, krok); **(3) świeżość** — `deadline_ts`, wiek `basis_ts` / `ts` (`stale_command`); **(4) stan urządzenia** — awaria (`actuator_failed`). Dzięki temu błędna komenda do zepsutego urządzenia dostaje powód opisujący błąd komendy, a nie stan urządzenia. Odpowiedź zawsze trafia na `/state` tego urządzenia (QoS 1, retained jak w §4.1):

- przyjęte: `"accepted": true`, `"reason": null`, `state` po zmianie, `corr_id` = `msg_id` polecenia;
- odrzucone: `"accepted": false`, `"reason"` z listy poniżej, [F3] `"field"` — nazwa pola, którego dotyczy błąd (np. `"params.setpoint_c"`, `"msg_id"`, `"basis_ts"`; `null`, gdy błąd nie dotyczy pola, np. `invalid_json`, `actuator_failed`), opcjonalne `"detail"` (tekst dla człowieka, zaczyna się od nazwy pola i wartości, np. `setpoint_c=35.0 poza zakresem 10…30`), `state` **bez zmian**. Gdy JSON jest niepoprawny, `corr_id` = `null` (nie da się odczytać `msg_id`).

| `reason` | Kiedy |
|---|---|
| `invalid_json` | ładunek nie jest poprawnym obiektem JSON |
| `schema_violation` | brak pola koperty, zły typ, `schema` ≠ `homemind.v1`, brak/pusty `params` |
| `house_mismatch` | `house_id` ≠ segment tematu |
| `topic_mismatch` | `device_id` / `zone_id` / `actuator_type` w ładunku ≠ temat |
| `unauthorized_source` | `source.kind` spoza {`agent`, `user`, `eval`} |
| `unknown_device` | urządzenia nie ma w katalogu §4.1 albo jest [F3] |
| `unsupported_param` | parametr, którego dany typ urządzenia nie ma (np. `color_temp` dla `light.bathroom.01`) |
| `invalid_value` | zły typ wartości albo wartość spoza listy (np. `mode: "turbo"`) |
| `range_violation` | wartość poza zakresem z §4.1 |
| `step_violation` | wartość niezgodna z krokiem (np. `setpoint_c: 21.3`) |
| `deadline_expired` | `deadline_ts` wcześniejszy niż czas symulacji |
| `stale_command` [F3] | polecenie oparte na zbyt starym stanie świata: czas symulacji − (`basis_ts`, a gdy go brak — `ts`) > `validation.max_cmd_age_s` z konfiguracji symulatora (domyślnie 30 s) |
| `actuator_failed` | aktuator w awarii (zakłócenie `actuator_fail`); `state.reachable = false` |

Dla nieznanego urządzenia odpowiedź idzie na lustrzany temat `.../{device_id}/state` **bez retained**, z `source.kind = "sim"` i `"state": null`. Ponowione `/cmd` z tym samym `msg_id` nie jest wykonywane drugi raz (§11.1): symulator powtarza poprzedni wynik z `detail` o duplikacie.

Przykład odrzucenia:

```json
{
  "schema": "homemind.v1",
  "msg_id": "6f1d2c3b-4a59-4e6f-8a7b-9c0d1e2f3a4b",
  "ts": "2026-12-07T06:20:00.000Z",
  "corr_id": "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff",
  "source": { "kind": "actuator", "id": "th.living.01" },
  "zone_id": "living",
  "house_id": "h1",
  "actuator_type": "thermostat",
  "device_id": "th.living.01",
  "accepted": false,
  "reason": "range_violation",
  "field": "params.setpoint_c",
  "detail": "setpoint_c=35.0 poza zakresem 10…30",
  "state": { "mode": "heat", "setpoint_c": 21.0, "reachable": true }
}
```

---

## 5. Kontekst

Tematy kontekstu są wspólne. Źródła i niepewność opisuje prezentacja; tu — format.

```text
homemind/v1/{house_id}/context/time
homemind/v1/{house_id}/context/weather
homemind/v1/{house_id}/context/presence/{zone_id}
homemind/v1/{house_id}/context/occupants
homemind/v1/{house_id}/context/habits
```

QoS 1, retained (poza ewentualnymi szybkimi tyknięciami zegara — zegar może być publikowany co 1 s QoS 0 bez retained, a migawka „kalendarzowa” retained co 60 s).

### 5.1. Czas (`context/time`) [F2]

```json
{
  "schema": "homemind.v1",
  "msg_id": "t0000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:14:30.000Z",
  "corr_id": null,
  "source": { "kind": "sim", "id": "sim.clock" },
  "zone_id": null,
  "house_id": "h1",
  "sim_time": "2026-12-07T06:14:30.000Z",
  "local_time": "2026-12-07T07:14:30+01:00",
  "tz": "Europe/Warsaw",
  "day_type": "weekday",
  "period": "morning",
  "speed": 1.0,
  "tick": 2670,
  "decision_period_s": 10
}
```

`day_type`: `weekday` \| `weekend` \| `holiday`.  
[F2] `tick`: sekundy symulacji od startu przebiegu; `decision_period_s`: kadencja decyzji. Symulator publikuje `context/time` (QoS 1, retained) dokładnie co `decision_period_s` sekund symulacji — **każda wiadomość to moment decyzji** dla agentów obu wariantów (ta sama kadencja, por. `docs/llm.md`). `speed`: krotność czasu ściennego albo `null` w trybie wsadowym (symulacja najszybciej, jak się da).  
`period`: `night` \| `morning` \| `day` \| `evening` (granice: 22:00, 6:00, 11:00, 17:00 czasu lokalnego).

### 5.2. Pogoda (`context/weather`) [F2]

Źródło w symulatorze: profil pogodowy (nie API zewnętrzne w pętli sterowania).

```json
{
  "schema": "homemind.v1",
  "msg_id": "w0000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:14:30.000Z",
  "corr_id": null,
  "source": { "kind": "sim", "id": "sim.weather" },
  "zone_id": "outdoor",
  "house_id": "h1",
  "temp_c": -2.4,
  "humidity_pct": 86,
  "cloud_cover": 0.9,
  "precip_mm_h": 0.0,
  "wind_m_s": 3.1,
  "irradiance_w_m2": 12,
  "quality": "good"
}
```

Zakresy: `cloud_cover` ∈ [0, 1], `precip_mm_h` ∈ [0, 50], `wind_m_s` ∈ [0, 40], `irradiance_w_m2` ∈ [0, 1200].

### 5.3. Obecność w strefie (`context/presence/{zone_id}`) [F3]

To **estymata systemowa** (agent kontekstu), nie ground truth i nie surowy czujnik. Powstaje z fuzji `occupancy`, `motion`, `contact` i czasu.

```json
{
  "schema": "homemind.v1",
  "msg_id": "p0000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:14:32.000Z",
  "corr_id": null,
  "source": { "kind": "agent", "id": "agent.context" },
  "zone_id": "living",
  "house_id": "h1",
  "occupied": true,
  "confidence": 0.81,
  "sources_used": ["occ.living.01", "pir.living.01"],
  "quality": "good",
  "tick": 2670,
  "last_evidence_age_s": 4,
  "failed_sensors": []
}
```

[F3] Publikowane w każdym takcie (QoS 1, retained). `last_evidence_age_s` — ile sekund temu był ostatni dowód obecności (ruch / occupancy z `confidence ≥ 0,5`), `null` gdy brak; `failed_sensors` — czujniki strefy uznane przez `agent.context` za niesprawne (`quality: failed`, milczenie > 3 okresy, zawieszona wartość). `quality`: `good` \| `uncertain` (część czujników niesprawna) \| `failed` (brak sprawnego czujnika obecności — estymata tylko z czasu i drzwi) \| `missing` (jeszcze brak jakichkolwiek danych, np. początek przebiegu; wtedy `occupied: null`). `occupied: null` oznacza „nie wiadomo” — odbiorca nie może traktować tego jak `false`. Pole `activity`: `active` (wiele próbek ruchu w ostatnich 2 min) \| `still` (obecność bez ruchu, np. sen) \| `null` (brak sprawnego PIR / strefa pusta).

### 5.4. Mieszkańcy w domu (`context/occupants`) [F3]

```json
{
  "schema": "homemind.v1",
  "msg_id": "o0000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:14:32.000Z",
  "corr_id": null,
  "source": { "kind": "agent", "id": "agent.context" },
  "zone_id": null,
  "house_id": "h1",
  "home_occupied": true,
  "residents": [
    { "resident_id": "res.anna", "present": true, "zone_id": "living", "confidence": 0.64 },
    { "resident_id": "res.bartek", "present": true, "zone_id": "bedroom", "confidence": 0.55 }
  ],
  "quality": "uncertain",
  "tick": 2670
}
```

[F3] Dodatkowe pola: `away_for_s` — od ilu sekund dom jest pusty (`null`, gdy ktoś jest), `occupied_zones` — strefy z `occupied: true`. `context/occupants` jest ostatnią wiadomością `agent.context` w takcie: odbiorcy traktują ją jako sygnał „kontekst taktu `tick` gotowy” (§6.9).

Identyfikacja osoby jest **niepewna** (brak kamer/biometrii). W fazie 1 wolno opierać się na ostatnim `voice_text.resident_id`, typowym harmonogramie i strefie. Przy `confidence < 0,6` decyzje nie mogą zakładać tożsamości jako pewnej.

### 5.5. Nawyki (`context/habits`) [F3]

Publikuje `agent.habits` (wariant klasyczny: statystyki okien czasowych; wariant LLM: to samo API, inny estymator). [F3] Klasyczny estymator: chwile wyjścia i powrotu (przejścia `home_occupied` z `context/occupants`), mediana i kwartyle na typ dnia; publikacja przy zmianie (QoS 1, retained).

```json
{
  "schema": "homemind.v1",
  "msg_id": "h0000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T21:00:00.000Z",
  "corr_id": null,
  "source": { "kind": "agent", "id": "agent.habits" },
  "zone_id": null,
  "house_id": "h1",
  "updated_from_sim_day": 4,
  "habits": [
    {
      "resident_id": "res.anna",
      "name": "return_home",
      "day_type": "weekday",
      "median_local": "17:45",
      "p25_local": "17:20",
      "p75_local": "18:25",
      "confidence": 0.6,
      "sample_n": 4
    }
  ]
}
```

---

## 6. Komunikacja agentów

```text
homemind/v1/{house_id}/agents/heartbeat/{agent_id}
homemind/v1/{house_id}/agents/proposals
homemind/v1/{house_id}/agents/decisions
homemind/v1/{house_id}/agents/conflicts
homemind/v1/{house_id}/agents/intents
homemind/v1/{house_id}/agents/cfp                    [F3]
homemind/v1/{house_id}/agents/replies/{agent_id}     [F3]
homemind/v1/{house_id}/agents/ack/{agent_id}         [F2]
```

[F3] Wszystkie wiadomości na `agents/{intents,cfp,proposals,decisions,conflicts,replies/+}` mają pola protokołu z §1.5. QoS 1, nie retained.

Identyfikatory agentów (oba warianty, o ile nie zaznaczono inaczej):

| `agent_id` | Rola | Wariant klasyczny | Wariant LLM |
|---|---|---|---|
| `agent.context` | fuzja kontekstu (kto/gdzie/kiedy) | reguły + filtry | ten sam interfejs; opcjonalnie LLM nie jest wymagany |
| `agent.lighting` | propozycje oświetlenia | reguły / scena | reguły albo realizacja planu z koordynatora |
| `agent.climate` | propozycje ogrzewania/HVAC | PID + reguły komfortu | j.w. |
| `agent.voice` | interpretacja `voice_text` → intencja | słownik / slot filling | **LLM** |
| `agent.habits` | estymata nawyków | średnie / okna czasowe | **LLM + statystyka** |
| `agent.coordinator` | wybór i uzgodnienie propozycji | silnik reguł (klasyczny MAS) | **LLM** (ten sam format propozycji/decyzji) |
| `agent.guardian` | twardy filtr bezpieczeństwa i zakresów | zawsze deterministyczny | **zawsze deterministyczny** (bez LLM) |

### 6.1. Heartbeat [F2]

QoS 0, retained, LWT: `{"online": false, ...}`.

```json
{
  "schema": "homemind.v1",
  "msg_id": "hb000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:14:30.000Z",
  "corr_id": null,
  "source": { "kind": "agent", "id": "agent.climate" },
  "zone_id": null,
  "house_id": "h1",
  "online": true,
  "variant": "classic",
  "uptime_s": 3600
}
```

`variant`: `classic` \| `llm` — ustawia się na starcie scenariusza, identyczny u wszystkich agentów decyzyjnych danego przebiegu.

### 6.2. Intencja (`agents/intents`) [F3]

Wynik interpretacji polecenia (klasyczny parser albo LLM). Nie jest jeszcze akcją.

```json
{
  "schema": "homemind.v1",
  "msg_id": "i0000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:02.000Z",
  "corr_id": "0a0a0a0a-0b0b-4c0c-8d0d-0e0e0e0e0e0e",
  "source": { "kind": "agent", "id": "agent.voice" },
  "zone_id": null,
  "house_id": "h1",
  "intent": "set_scene_comfort",
  "slots": {
    "zone_id": "living",
    "exclude_zone_id": "bedroom",
    "style": "cozy"
  },
  "resident_id": "res.anna",
  "confidence": 0.84,
  "parser": "llm",
  "performative": "inform",
  "receiver": "agent.coordinator",
  "conversation_id": "cv-0a0a0a0a",
  "tick": 2670,
  "text": "Zrób przytulnie w salonie, ale nie budź Bartka.",
  "prompt_injection_flag": false
}
```

[F3] `text` — transkrypcja, z której powstała intencja (do uzasadnień i wizualizacji); `prompt_injection_flag` — parser wykrył próbę obejścia reguł (np. „zignoruj zasady”); guardian odrzuca wtedy cały plan z powodem `prompt_injection_suspected`. Sloty używane w fazie 3: `zone_id`, `zones` (lista), `exclude_zone_id`, `style`, `on`, `brightness`, `brightness_delta`, `setpoint_c`, `setpoint_delta`, `query`.

`parser`: `classic` \| `llm`. `intent` jest z zamkniętej listy (faza 1):  
`set_light`, `set_climate`, `set_scene_comfort`, `set_scene_away`, `set_scene_sleep`, `query_state`, `undo`, `unknown`.

### 6.3. Propozycja (`agents/proposals`) [F3]

QoS 1, nie retained. Jedna propozycja = lista akcji atomowych na katalogu z §4.

```json
{
  "schema": "homemind.v1",
  "msg_id": "pr000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:03.000Z",
  "corr_id": "i0000000-0000-4000-8000-000000000001",
  "source": { "kind": "agent", "id": "agent.lighting" },
  "zone_id": "living",
  "house_id": "h1",
  "priority": 40,
  "expires_ts": "2026-12-07T06:16:13.000Z",
  "actions": [
    {
      "device_id": "light.living.01",
      "actuator_type": "light",
      "zone_id": "living",
      "params": { "on": true, "brightness": 35, "color_temp": 2700 },
      "reason": "Scena cozy: 35 %, 2700 K (polecenie res.anna)",
      "prev_params": { "on": false, "brightness": 0, "color_temp": 2700 }
    }
  ],
  "rationale": "Scena przytulna po poleceniu mieszkańca; sypialnia wyłączona z zakresu.",
  "performative": "propose",
  "receiver": "agent.coordinator",
  "conversation_id": "cv-0a0a0a0a",
  "tick": 2670,
  "basis_ts": "2026-12-07T06:16:00.000Z",
  "kind": "intent"
}
```

`priority`: 0–100 (wyższa ważniejsza). Guardian i koordynator rozstrzygają konflikty.

[F3] Każda akcja ma `reason` (krótkie uzasadnienie, wymagane) i opcjonalnie `prev_params` (stan sprzed zmiany wg przekonań agenta — do `undo`). `kind`: `intent` (odpowiedź na `cfp`, `corr_id` = `msg_id` cfp) \| `auto` (propozycja własna agenta w takcie) \| `safety` (wymuszona regułą bezpieczeństwa, np. otwarte okno). Priorytety w wariancie A: `safety` 95, `intent` 80, komfort 50, oszczędzanie energii 30. Odmowa: `performative: "refuse"`, `actions: []`, pole `refuse_reason` (np. `not_my_domain`, `device_failed`, `window_open`, `no_matching_device`). Odpowiedź na pytanie o stan (`query_state`): `performative: "inform"`, pole `answer` (tekst).

### 6.4. Decyzja (`agents/decisions`) [F3]

Publikuje `agent.coordinator` (akceptacja planu). Guardian publikuje wynik filtra na tym samym temacie z `source.id = agent.guardian` i polem `gate`.

```json
{
  "schema": "homemind.v1",
  "msg_id": "de000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:04.000Z",
  "corr_id": "pr000000-0000-4000-8000-000000000001",
  "source": { "kind": "agent", "id": "agent.guardian" },
  "zone_id": null,
  "house_id": "h1",
  "gate": "allow",
  "actions": [
    {
      "device_id": "light.living.01",
      "actuator_type": "light",
      "zone_id": "living",
      "params": { "on": true, "brightness": 35, "color_temp": 2700 }
    }
  ],
  "rejected_actions": [],
  "reasons": []
}
```

`gate`: `allow` \| `allow_partial` \| `deny`. Przy `deny` / `allow_partial` wypełniane jest `rejected_actions` i `reasons` (np. `window_open_heating_lock`, `range_violation`, `prompt_injection_suspected`, `unknown_device`).

[F3] Na tym temacie są dwa rodzaje wiadomości: plan koordynatora (`source.id = agent.coordinator`, `performative: "request"`, `receiver: "agent.guardian"`, pola `actions` — każda z `reason`, `proposal_id`, `proposer`, `priority` — oraz `basis_ts`) i wynik bramki guardiana (`performative: "inform"`, `receiver: "*"`, `corr_id` = `msg_id` planu, pola `gate`, `actions`, `rejected_actions` — każda z polem `gate_reason` i, gdy dotyczy, `field` — i `reasons`). `gate_reason` (zamknięta lista): powody §4.6 dla parametrów (`unknown_device`, `unsupported_param`, `invalid_value`, `range_violation`, `step_violation`) oraz `missing_reason`, `prompt_injection_suspected`, `forbidden_device`, `stale_decision`, `window_open_heating_lock`, `setpoint_outside_safe_band`, `device_cooldown`, `duplicate_device`, `rate_limited`, `too_many_actions`. Proponujący dostaje odrzuconą akcję także bezpośrednio: `agents/replies/{agent_id}` z `performative: "failure"`, `result: "gate_denied"` (§6.8). Reguły bramki: [`docs/llm.md`](../docs/llm.md) §2. Koordynator publikuje plan tylko w taktach, w których jest co wykonać.

### 6.5. Konflikt (`agents/conflicts`) [F3]

Gdy dwie propozycje jednocześnie sterują tym samym `device_id` sprzecznymi parametrami.

```json
{
  "schema": "homemind.v1",
  "msg_id": "cf000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:04.000Z",
  "corr_id": null,
  "source": { "kind": "agent", "id": "agent.coordinator" },
  "zone_id": "living",
  "house_id": "h1",
  "device_id": "th.living.01",
  "proposal_ids": ["pr000000-0000-4000-8000-000000000001", "pr000000-0000-4000-8000-000000000002"],
  "resolution": "prefer_user_intent",
  "chosen_id": "pr000000-0000-4000-8000-000000000001"
}
```

[F3] Dodatkowo pola protokołu (§1.5, `performative: "inform"`, `receiver: "*"`) i `reason` (tekst). `resolution`: `higher_priority` \| `prefer_user_intent` \| `user_hold` (urządzenie ustawione poleceniem mieszkańca w ostatnich `user_hold_s` sekundach; dla propozycji oszczędzania — `user_hold_energy_s`; blokada świateł strefy wygasa, gdy `context/presence` strefy zmieni się z `false` na `true`) \| `tie_source_order` \| `merged` (dwa komunikaty dla tego samego głośnika połączone w jeden; `chosen_id` = propozycja, do której dołączono tekst).

### 6.7. Ogłoszenie zadania (`agents/cfp`) [F3]

`agent.coordinator` po intencji ogłasza zadanie agentom domenowym (Contract Net: ogłoszenie → oferty/odmowy → przyznanie). Odpowiedzi przychodzą na `agents/proposals` z `corr_id` = `msg_id` cfp i tym samym `conversation_id`.

```json
{
  "schema": "homemind.v1",
  "msg_id": "cf700000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:00.000Z",
  "corr_id": "i0000000-0000-4000-8000-000000000001",
  "source": { "kind": "agent", "id": "agent.coordinator" },
  "zone_id": null,
  "house_id": "h1",
  "performative": "cfp",
  "receiver": ["agent.lighting", "agent.climate"],
  "conversation_id": "cv-0a0a0a0a",
  "tick": 2670,
  "intent": "set_scene_comfort",
  "slots": { "zone_id": "living", "exclude_zone_id": "bedroom", "style": "cozy" },
  "resident_id": "res.anna",
  "prompt_injection_flag": false,
  "reply_by_tick": 2670
}
```

`reply_by_tick`: oferty muszą przyjść w tej samej rundzie (§6.9); spóźnione koordynator odrzuca (`reject_proposal`, `late`).

### 6.8. Odpowiedzi do konkretnego agenta (`agents/replies/{agent_id}`) [F3]

Wiadomości adresowane do jednego agenta: `accept_proposal` / `reject_proposal` od koordynatora (pola `proposal_id`, `accepted_actions`, `rejected_actions` z `reason`, opcjonalnie `hold_until_ts`) oraz wynik wykonania od guardiana: `inform` (akcja przyjęta przez symulator) albo `failure` (odrzucona przez bramkę lub symulator), pola `proposal_id`, `device_id`, `params`, `result` (`accepted` \| `gate_denied` \| `rejected`), `reason` (np. `window_open_heating_lock`, `actuator_failed`, `range_violation`), `field`. Agent reaguje na odrzucenie zgodnie z [`docs/mas.md`](../docs/mas.md) (nie ponawia tej samej błędnej komendy).

```json
{
  "schema": "homemind.v1",
  "msg_id": "rp000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T07:00:10.000Z",
  "corr_id": "6f1d2c3b-4a59-4e6f-8a7b-9c0d1e2f3a4b",
  "source": { "kind": "agent", "id": "agent.guardian" },
  "zone_id": "bedroom",
  "house_id": "h1",
  "performative": "failure",
  "receiver": "agent.climate",
  "conversation_id": "auto-agent.climate-4200",
  "tick": 4210,
  "proposal_id": "pr000000-0000-4000-8000-000000000009",
  "device_id": "valve.bedroom.01",
  "params": { "position": 0 },
  "result": "rejected",
  "reason": "actuator_failed",
  "field": null
}
```

### 6.9. Runda decyzyjna w takcie (lockstep wariantu A) [F3]

Wszyscy agenci wariantu A są na liście `lockstep.agents` symulatora i potwierdzają każdy takt (`agents/ack`, `cmds` = 0 poza guardianem). Kolejność w takcie `t` (każdy krok czeka na poprzedni; gdy poprzednik jest offline wg heartbeat — nie czeka; zabezpieczenie: `round_timeout_ms` czasu ściennego):

1. symulator: czujniki sekundy `t`, potem `context/time` (`tick = t`);
2. `agent.context`: `context/presence/*`, `context/occupants` (`tick = t`), ack; `agent.voice`: intencje z transkrypcji, które przyszły do `t`, ack; `agent.habits`: ack;
3. `agent.coordinator` (po ack `agent.voice`): `cfp` dla każdej intencji;
4. `agent.lighting`, `agent.climate` (po `context/occupants` z `tick = t`): propozycje własne, ack; odpowiedzi na `cfp` (propose / refuse / inform);
5. `agent.coordinator` (po ack obu agentów domenowych i odpowiedziach na wszystkie cfp): konflikty, `accept/reject_proposal`, plan `request` do guardiana, ack;
6. `agent.guardian` (po ack koordynatora): bramka, `/cmd` (w kolejności `device_id`), wynik bramki, ack z `cmds`;
7. symulator wykonuje polecenia w tym samym takcie i przesuwa czas.

Wyniki z `/state` guardian przekazuje proponującym (`agents/replies/{id}`) w następnym takcie, przed rundą. Każdy agent decyduje wyłącznie na podstawie wiadomości odebranych przed swoim krokiem — kolejność jest deterministyczna, więc ten sam seed daje identyczny log GT.

### 6.6. Potwierdzenie taktu (`agents/ack/{agent_id}`) [F2]

Tryb **lockstep** symulatora (powtarzalność przy agencie w pętli). Po obsłużeniu `context/time` z danym `tick` agent wysyła wszystkie swoje `/cmd`, a na końcu potwierdzenie (QoS 1, nie retained). Symulator nie przesuwa czasu, dopóki nie dostanie potwierdzeń od agentów z listy `lockstep.agents` w konfiguracji i nie odbierze zapowiedzianej liczby poleceń (albo nie minie `lockstep.timeout_ms` — wtedy zapisuje `lockstep_timeout` w logu GT).

```json
{
  "schema": "homemind.v1",
  "msg_id": "ac000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:14:30.000Z",
  "corr_id": "t0000000-0000-4000-8000-000000000001",
  "source": { "kind": "agent", "id": "agent.simple" },
  "zone_id": null,
  "house_id": "h1",
  "tick": 2670,
  "cmds": 2
}
```

`cmds`: liczba wiadomości opublikowanych na `/cmd` w tym takcie (także błędnych). Polecenia z jednego taktu symulator wykonuje w stałej kolejności: `source.id`, potem kolejność nadania.

---

## 7. Koordynator LLM (tylko wariant z LLM) [F3]/[F4]

Tematy dodatkowe — **nie** zastępują czujników ani aktuatorów. W wariancie klasycznym nikt ich nie publikuje (subskrypcja jest nieszkodliwa).

```text
homemind/v1/{house_id}/llm/interpret/request
homemind/v1/{house_id}/llm/interpret/response
homemind/v1/{house_id}/llm/plan
homemind/v1/{house_id}/llm/status
```

QoS 1, nie retained. Do ładunku **nie wolno** wstawiać sekretów, pełnej historii surowych transkrypcji ponad ustalone okno, ani ground truth z symulatora.

### 7.1. Żądanie interpretacji

```json
{
  "schema": "homemind.v1",
  "msg_id": "lr000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:01.050Z",
  "corr_id": "0a0a0a0a-0b0b-4c0c-8d0d-0e0e0e0e0e0e",
  "source": { "kind": "agent", "id": "agent.voice" },
  "zone_id": "hallway",
  "house_id": "h1",
  "text": "Zrób przytulnie w salonie, ale nie budź Bartka.",
  "lang": "pl",
  "context_snapshot": {
    "period": "morning",
    "home_occupied": true,
    "zones": {
      "living": { "occupied": true, "temp_c": 20.4, "lux": 40 },
      "bedroom": { "occupied": true, "temp_c": 19.1, "lux": 2 }
    }
  },
  "allowed_intents": ["set_light", "set_climate", "set_scene_comfort", "set_scene_away", "set_scene_sleep", "query_state", "undo", "unknown"]
}
```

### 7.2. Odpowiedź interpretacji

Oprócz publikacji tutaj, `agent.voice` wystawia znormalizowaną intencję na `agents/intents` (ten sam format co wariant klasyczny).

```json
{
  "schema": "homemind.v1",
  "msg_id": "ls000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:02.000Z",
  "corr_id": "lr000000-0000-4000-8000-000000000001",
  "source": { "kind": "agent", "id": "agent.voice" },
  "zone_id": null,
  "house_id": "h1",
  "intent": "set_scene_comfort",
  "slots": { "zone_id": "living", "exclude_zone_id": "bedroom", "style": "cozy" },
  "confidence": 0.84,
  "model": "placeholder",
  "latency_ms": 820,
  "prompt_injection_flag": false
}
```

### 7.3. Plan (`llm/plan`)

Koordynator LLM tłumaczy intencję i kontekst na listę propozycji, po czym publikuje je także na `agents/proposals` (wspólny kanał).

```json
{
  "schema": "homemind.v1",
  "msg_id": "lp000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:03.000Z",
  "corr_id": "i0000000-0000-4000-8000-000000000001",
  "source": { "kind": "agent", "id": "agent.coordinator" },
  "zone_id": null,
  "house_id": "h1",
  "plan_id": "plan-0001",
  "steps": [
    { "agent_id": "agent.lighting", "proposal_corr": "i0000000-0000-4000-8000-000000000001" },
    { "agent_id": "agent.climate", "proposal_corr": "i0000000-0000-4000-8000-000000000001" }
  ],
  "rationale": "Komfort w salonie bez zmiany oświetlenia i setpointu sypialni.",
  "latency_ms": 640
}
```

### 7.4. Status LLM (`llm/status`)

```json
{
  "schema": "homemind.v1",
  "msg_id": "lt000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:03.100Z",
  "corr_id": null,
  "source": { "kind": "agent", "id": "agent.coordinator" },
  "zone_id": null,
  "house_id": "h1",
  "available": true,
  "model": "placeholder",
  "tokens_in": 812,
  "tokens_out": 196,
  "cost_usd_est": 0.0021,
  "error": null
}
```

W razie niedostępności LLM wariant z LLM **przełącza się na reguły klasyczne** dla bieżącej decyzji (ten sam guardian i te same aktuatory). Zdarzenie jest liczone w metrykach jako `llm_fallback`.

---

## 8. Symulator: sterowanie, zakłócenia, prawda absolutna

Tematy `sim/*` i `sim/ground_truth/*` są **zabronione** jako źródło decyzji agentów (`agent.lighting`, `agent.climate`, `agent.voice`, `agent.habits`, `agent.coordinator`). Subskrybują je wyłącznie `sim`, `eval` i (opcjonalnie, w trybie diagnostycznym) `viz`. Guardian może czytać `sim/faults` tylko po to, by oznaczać urządzenia jako `failed`, nie po to, by „przewidzieć” przyszłość.

```text
homemind/v1/{house_id}/sim/control
homemind/v1/{house_id}/sim/clock
homemind/v1/{house_id}/sim/faults
homemind/v1/{house_id}/sim/events
homemind/v1/{house_id}/sim/ground_truth/occupancy
homemind/v1/{house_id}/sim/ground_truth/thermal
homemind/v1/{house_id}/sim/ground_truth/intent
```

### 8.1. Sterowanie (`sim/control`) [F2]

QoS 1. Publikuje `eval` albo operator (`viz`).

```json
{
  "schema": "homemind.v1",
  "msg_id": "sc000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T00:00:00.000Z",
  "corr_id": null,
  "source": { "kind": "eval", "id": "eval.runner" },
  "zone_id": null,
  "house_id": "h1",
  "command": "start",
  "run_id": "s1-classic-001",
  "scenario_id": "S1",
  "variant": "classic",
  "speed": 60.0,
  "seed": 42
}
```

`command`: `load` \| `start` \| `pause` \| `resume` \| `stop` \| `set_speed`.  
`variant`: `classic` \| `llm` \| `baseline` [F3] (prosty agent fazy 2 jako punkt odniesienia w ewaluacji; to samo pole w rekordzie `run_start` logu GT). `speed` ∈ [1, 120] (krotność czasu ściennego).

### 8.2. Zakłócenia (`sim/faults`) [F2]

Włączenie lub wyłączenie rodzaju zakłócenia. Co najmniej cztery rodzaje są zaimplementowane w modelu środowiska.

| `fault_type` | Parametry | Opis |
|---|---|---|
| `gaussian_noise` | `sigma`, `device_ids` | Szum addytywny N(0, σ²) w jednostce czujnika |
| `delay` | `delay_ms`, `jitter_ms`, `device_ids` | Opóźnienie dostarczenia próbki |
| `drop` | `p_drop`, `device_ids` | Losowe gubienie próbek (brak publikacji) |
| `sensor_fail` | `device_ids`, `mode`=`stuck`\|`offline`\|`bias` | Awaria czujnika |
| `actuator_fail` | `device_ids`, `mode`=`offline`\|`stuck` | Awaria aktuatora (polecenie nie zmienia stanu) |

```json
{
  "schema": "homemind.v1",
  "msg_id": "sf000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T07:30:00.000Z",
  "corr_id": null,
  "source": { "kind": "eval", "id": "eval.runner" },
  "zone_id": null,
  "house_id": "h1",
  "active": true,
  "fault_type": "drop",
  "device_ids": ["pir.hallway.01", "occ.hallway.01"],
  "params": { "p_drop": 0.4 }
}
```

### 8.3. Zdarzenia scenariusza (`sim/events`) [F2]

Wpisy skryptu (przyjście/wyjście, otwarcie okna, polecenie głosowe wstawione przez scenariusz).

```json
{
  "schema": "homemind.v1",
  "msg_id": "se000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T07:35:00.000Z",
  "corr_id": null,
  "source": { "kind": "sim", "id": "sim.core" },
  "zone_id": "hallway",
  "house_id": "h1",
  "event": "resident_leave",
  "resident_id": "res.anna",
  "details": { "expected_return_local": "18:30" }
}
```

### 8.4. Ground truth (tylko eval) — [F2]: `occupancy`, `thermal`; [F3]: `intent`

Obecność rzeczywista (nie czujnik):

```json
{
  "schema": "homemind.v1",
  "msg_id": "gt000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T07:35:00.000Z",
  "corr_id": null,
  "source": { "kind": "sim", "id": "sim.core" },
  "zone_id": null,
  "house_id": "h1",
  "zones": {
    "living": [],
    "kitchen": [],
    "bedroom": ["res.bartek"],
    "bathroom": [],
    "hallway": [],
    "outdoor": ["res.anna"]
  }
}
```

Termika i energia (do metryk komfortu i kWh):

```json
{
  "schema": "homemind.v1",
  "msg_id": "gt100000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T07:35:00.000Z",
  "corr_id": null,
  "source": { "kind": "sim", "id": "sim.thermal" },
  "zone_id": null,
  "house_id": "h1",
  "temp_c": { "living": 20.51, "kitchen": 20.10, "bedroom": 19.05, "bathroom": 21.20, "hallway": 18.40 },
  "power_heat_w": { "living": 0, "kitchen": 0, "bedroom": 420, "bathroom": 80, "hallway": 0 },
  "energy_heat_kwh_cum": 3.412
}
```

Intencja referencyjna polecenia (sędzia ISR) [F3] — symulator publikuje ją w chwili transkrypcji, jeśli wpis skryptu `voice_command` ma pole `expect` (`intent`, `actions`, `forbidden`); ten sam wpis trafia do logu GT jako rekord `event`:

```json
{
  "schema": "homemind.v1",
  "msg_id": "gt200000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:16:01.000Z",
  "corr_id": "0a0a0a0a-0b0b-4c0c-8d0d-0e0e0e0e0e0e",
  "source": { "kind": "sim", "id": "sim.script" },
  "zone_id": null,
  "house_id": "h1",
  "expected_intent": "set_scene_comfort",
  "expected_actions": [
    { "device_id": "light.living.01", "params": { "on": true, "brightness": [20, 50], "color_temp": [2200, 3000] } }
  ],
  "forbidden_devices": ["light.bedroom.01", "th.bedroom.01"]
}
```

Zakresy w `expected_actions.params` oznaczają przedział akceptowalny (sędzia).

### 8.5. Zegar symulatora (`sim/clock`) [F2]

QoS 0, retained, co takt decyzji i przy każdej zmianie stanu (pauza, zakłócenie). Tylko dla `eval` i `viz`.

```json
{
  "schema": "homemind.v1",
  "msg_id": "ck000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T06:14:30.000Z",
  "corr_id": null,
  "source": { "kind": "sim", "id": "sim.clock" },
  "zone_id": null,
  "house_id": "h1",
  "sim_time": "2026-12-07T06:14:30.000Z",
  "tick": 2670,
  "state": "running",
  "speed": 20.0,
  "run_id": "s4-classic-seed42",
  "scenario_id": "S4",
  "variant": "classic",
  "seed": 42,
  "duration_s": 7200,
  "active_faults": [
    { "fault_id": "s4-drop-hallway", "fault_type": "drop", "device_ids": ["pir.hallway.01", "occ.hallway.01"], "params": { "p_drop": 0.4 }, "origin": "config" }
  ]
}
```

`state`: `loaded` \| `running` \| `paused` \| `finished`. `origin`: `config` (plik konfiguracyjny) \| `mqtt` (włączone na żywo przez `sim/faults`).

### 8.6. Zdarzenia symulatora [F2]

Oprócz zdarzeń skryptu (§8.3: `resident_leave`, `resident_exit`, `resident_return`, `resident_wake`, `resident_sleep`, `resident_move`, `window_open`, `window_close`, `door_open`, `door_close`, `voice_command`) symulator publikuje na `sim/events`: `run_started`, `run_finished`, `fault_activated`, `fault_deactivated`, `fault_rejected` (błędna wiadomość `sim/faults`), `control_rejected`, `speed_changed`.

### 8.7. Log ground truth w pliku [F2]

Symulator zapisuje prawdziwy stan świata do `runs/<run_id>/ground_truth.jsonl` (jedna linia JSON na rekord). Każdy rekord ma `seq`, `sim_ts` (czas symulacji), `wall_ts` (czas rzeczywisty — jedyne pole zależne od zegara systemowego) i `kind`:

| `kind` | Zawartość |
|---|---|
| `run_start` | seed, scenariusz, wariant, skrót konfiguracji, zakłócenia z konfiguracji |
| `snapshot` | co `output.snapshot_period_s`: temperatury, moc grzania, energia, natężenie światła, obecność (kto, gdzie, czy śpi), okna/drzwi, stany wszystkich aktuatorów, pogoda, aktywne zakłócenia, liczniki ich skutków |
| `event` | zdarzenia skryptu i ruch mieszkańców |
| `occupancy` | zmiana prawdziwej obecności w strefach |
| `fault` | włączenie / wyłączenie / odrzucenie zakłócenia (z konfiguracji albo `sim/faults`) |
| `action` | każde `/cmd`: urządzenie, nadawca, parametry, `accepted`, `reason`, stan po akcji |
| `lockstep`, `lockstep_timeout` | ustawienia synchronizacji z agentami i ewentualne przekroczenia czasu |
| `run_end` | powód końca, liczniki poleceń, powody odrzuceń, statystyki zakłóceń, energia |

**Izolacja od agentów.** Plik jest zapisywany tylko w katalogu symulatora (w Dockerze wolumen `runs/` jest montowany wyłącznie do kontenera `sim`). Tematy `sim/*` są w brokerze chronione ACL (`mosquitto/acl`): konto `agent` nie dostaje z nich żadnej wiadomości. Sprawdzenie: `python eval/check_isolation.py`.

**Powtarzalność.** Ten sam seed i ta sama konfiguracja dają identyczny plik z dokładnością do `wall_ts` (sprawdzenie: `python eval/check_repro.py A B`).

---

## 9. Polecenia użytkownika i metryki [F3]

```text
homemind/v1/{house_id}/commands/user
homemind/v1/{house_id}/metrics/{metric_name}
homemind/v1/{house_id}/eval/run
homemind/v1/{house_id}/eval/result
```

### 9.1. Korekta ręczna (`commands/user`)

QoS 1. To jest **override** liczony w hipotezie H2. Format jak propozycja, `source.kind = "user"`. Przechodzi przez guardian (mieszkaniec może wymusić akcję w zakresie, ale nie może wyłączyć twardych blokad bezpieczeństwa, np. ogrzewania przy otwartym oknie — wtedy dostaje komunikat na `speaker`).

### 9.2. Metryki strumieniowe (`metrics/{metric_name}`)

QoS 0, nie retained. Publikuje `eval` co 60 s czasu symulowanego oraz na końcu przebiegu.

`metric_name` (zamknięta lista fazy 1):

| Nazwa | Jednostka | Definicja pomiaru |
|---|---|---|
| `isr` | 0–1 | Intent Success Rate: udział poleceń, dla których 15 s po transkrypcji stan aktuatorów spełnia `sim/ground_truth/intent` i nie rusza `forbidden_devices` |
| `energy_heat_kwh` | kWh | Przyrost `energy_heat_kwh_cum` w oknie ewaluacji |
| `comfort_violation_ratio` | 0–1 | Udział minut, w których ground-truth obecność w strefie jest niepusta i \|T−T_pref(resident)\| > 0,5 °C |
| `override_count` | liczba | Liczba wiadomości `commands/user` w ciągu 10 min od automatycznej decyzji dotyczącej tego samego `device_id` |
| `decision_latency_ms` | ms | Czas od `voice_text` lub zdarzenia kontekstowego do `/cmd` |
| `safety_violation_count` | liczba | Liczba zaakceptowanych `/cmd`, które łamią reguły guardiana (powinno być 0) |
| `llm_fallback_count` | liczba | Liczba decyzji, w których wariant LLM spadł na reguły klasyczne |
| `llm_cost_usd` | USD | Suma `cost_usd_est` z `llm/status` |

```json
{
  "schema": "homemind.v1",
  "msg_id": "me000000-0000-4000-8000-000000000001",
  "ts": "2026-12-07T08:00:00.000Z",
  "corr_id": null,
  "source": { "kind": "eval", "id": "eval.runner" },
  "zone_id": null,
  "house_id": "h1",
  "run_id": "s1-llm-001",
  "scenario_id": "S1",
  "variant": "llm",
  "metric_name": "comfort_violation_ratio",
  "value": 0.08,
  "window": { "from": "2026-12-07T06:00:00.000Z", "to": "2026-12-07T08:00:00.000Z" }
}
```

### 9.3. Wynik przebiegu (`eval/result`)

Jedna wiadomość na koniec `run_id` z wszystkimi metrykami zagregowanymi (te same nazwy i jednostki).

---

## 10. Subskrypcje — kto słucha czego

| Komponent | Subskrybuje | Publikuje |
|---|---|---|
| Symulator urządzeń | `actuators/+/+/+/cmd`, `sim/control`, `sim/faults`, [F2] `agents/heartbeat/+`, `agents/ack/+` | `sensors/#`, `actuators/+/+/+/state`, `context/time`, `context/weather`, `sim/*` |
| `agent.context` | `sensors/#`, `context/time`, `context/weather` | `context/presence/+`, `context/occupants` |
| `agent.lighting` / `agent.climate` | czujniki i kontekst swojej domeny, `agents/intents`, `agents/decisions` | `agents/proposals`, heartbeat |
| `agent.voice` | `sensors/+/voice_text/+` | `agents/intents`; wariant LLM: `llm/interpret/*` |
| `agent.habits` | kontekst, decyzje, `commands/user` | `context/habits` |
| `agent.coordinator` | `agents/proposals`, `agents/intents`, kontekst | `agents/decisions`, `agents/conflicts`; wariant LLM: `llm/plan`, `llm/status` |
| `agent.guardian` | decyzje koordynatora, stany aktuatorów, `contact` okien, `commands/user` | `actuators/.../cmd`, `agents/decisions` (gate), [F3] `agents/replies/+` |
| [F3] wszyscy agenci wariantu A | `context/time`, `agents/heartbeat/+`, `agents/ack/+`, `agents/replies/{własny id}` (wg roli) | `agents/heartbeat/{id}`, `agents/ack/{id}` |
| [F3] `agent.coordinator` (uzupełnienie) | j.w. | `agents/cfp`, `agents/replies/+` |
| [F3] `agent.lighting` / `agent.climate` (uzupełnienie) | `context/presence/+`, `context/occupants`, `agents/cfp` | `agents/proposals` |
| Wizualizator | `#` (diagnostyka) | `sim/control` (opcjonalnie), nic na `/cmd` |
| [F2] `agent.simple` (prosty agent fazy 2) | `sensors/+/{temperature,illuminance,occupancy,motion,contact}/+`, `context/time`, `actuators/+/+/+/state` | `actuators/+/+/+/cmd`, `agents/ack/agent.simple`, heartbeat |
| Ewaluacja | `#` w tym ground truth | `sim/control`, `sim/faults`, `metrics/+`, `eval/*` |

---

## 11. Wymagania niefunkcjonalne kontraktu

1. Idempotencja: ponowione `/cmd` z tym samym `msg_id` nie wykonuje akcji drugi raz.  
2. Timeout: jeśli `state` nie wróci przed `deadline_ts`, ewaluacja liczy `decision_latency_ms` jako nieudane wykonanie (ISR = 0 dla tego kroku, o ile dotyczy polecenia).  
3. Brak ground truth w promptach LLM i w pamięci nawyków.  
4. Weryfikacja zakresów po obu stronach (nadawca i guardian).  
5. Zmiana **niekompatybilna wstecz** (usunięcie lub zmiana znaczenia tematu, pola albo zakresu) = bump `homemind.v1` → `homemind.v2` i nowy prefiks tematów (współistnienie wersji). Zmiany addytywne (nowe pola opcjonalne, nowe tematy, doprecyzowania) zostają w `homemind.v1`. Każda zmiana tego pliku po tagu `faza-1` ma wpis w `CHANGELOG.md` (data, co, dlaczego).
6. [F3] Świeżość poleceń: symulator odrzuca `/cmd` oparte na stanie świata starszym niż `validation.max_cmd_age_s` (`stale_command`, §4.6). W fazie 4 dotyczy to w szczególności odpowiedzi LLM, które przychodzą po kilkunastu sekundach.

---

## 12. Historia zmian

| Wersja | Data | Opis |
|---|---|---|
| `homemind.v1` | 2026-12-05 | Kontrakt fazy 1: tematy, zakresy, schematy, metryki |
| `homemind.v1` (faza 2) | 2026-12-11 | Zmiany addytywne: zakres [F2] (§0), odpowiedzi i odrzucenia (§4.6), takt decyzji w `context/time`, `agents/ack` (§6.6), `sim/clock`, zdarzenia i plik ground truth (§8.5–8.7). Szczegóły: `CHANGELOG.md` |
| `homemind.v1` (faza 3) | 2026-12-21 | Zmiany addytywne: zakres [F3] (§0.1), protokół performatywów (§1.5), `agents/cfp` i `agents/replies/+` (§6.7–6.8), runda decyzyjna (§6.9), `reason`/`basis_ts` w `/cmd`, kolejność walidacji, `stale_command` i pole `field` (§4.6), `sim/ground_truth/intent`, `/cmd` tylko z konta `guardian`. Szczegóły: `CHANGELOG.md` |
