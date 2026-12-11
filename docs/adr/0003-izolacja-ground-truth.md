# ADR 0003: Izolacja ground truth — plik w katalogu symulatora + ACL brokera

- **Status:** przyjęta (2026-12-11, faza 2)

## Kontekst
Agenci mają znać świat tylko z czujników. Kontrakt z fazy 1 zabraniał im czytania `sim/*`, ale „zakaz w dokumencie” nie jest sprawdzalny.

## Decyzja
- Pełny log GT jest plikiem `runs/<run_id>/ground_truth.jsonl`. W Dockerze katalog `runs/` jest montowany tylko do kontenerów `sim` i `batch`, nie do `agent`.
- Broker działa z kontami i ACL (`mosquitto/acl`): `sim` (wszystko), `agent` (czujniki, kontekst, `/state`, `/cmd`, `agents/*`, `llm/*`), `viz` (odczyt wszystkiego, zapis tylko `sim/control` i `sim/faults`), `eval` (wszystko). Anonimowe połączenia są odrzucane.
- `eval/check_isolation.py` loguje się jako `agent`, subskrybuje `sim/#` i sprawdza, że nie przychodzi nic.

## Konsekwencje
- Izolacja jest wymuszona i demonstrowalna. Hasła w `mosquitto/passwd.plain` są wyłącznie demonstracyjne (broker nasłuchuje lokalnie / w sieci Dockera).
- Wizualizator widzi GT w trybie diagnostycznym (kontrakt §8) — pokazuje je obok odczytów czujników, żeby było widać skutek zakłóceń.
