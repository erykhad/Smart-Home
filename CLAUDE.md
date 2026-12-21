# CLAUDE.md — zasady dla agentów AI w repo HomeMind

Projekt: HomeMind (AGH, Obliczenia rozpowszechnione). Komunikacja i dokumentacja po polsku.

## Najważniejsze reguły
- `contracts/api.md` jest umową zespołu. **Każda** zmiana tego pliku = wpis w `CHANGELOG.md` (data, co, dlaczego) w tym samym commicie. Zmiana niekompatybilna wymaga `homemind.v2` (§11 p. 5).
- Nowa decyzja architektoniczna = nowy plik w `docs/adr/` (kontekst → decyzja → konsekwencje).
- Agenci decyzyjni nie czytają `sim/*` ani `runs/` (ground truth). Nie dodawaj takich subskrypcji ani ścieżek do kodu agentów.
- Powtarzalność: w kodzie symulatora nie używaj zegara systemowego ani globalnego `random`; tylko czas symulacji i strumienie `World.rng[...]`. Po zmianie symulatora uruchom sprawdzenie powtarzalności.
- Tagów (`faza-N`) nie tworzy ani nie przesuwa agent AI — robi to zespół (moment oddania pracy).
- Commity z pomocą AI opisuj normalnie (co i dlaczego); użycie AI dopisz w README → „Deklaracja użycia narzędzi AI”.

## Komendy
- Testy jednostkowe: `python -m unittest discover -s tests`
- Broker lokalny (konta + ACL jak w Dockerze): `scripts/mosquitto_local.sh`
- Demo: `docker compose up --build` albo `scripts/demo.sh` → http://localhost:8080
- 3 przebiegi + podsumowanie + test powtarzalności: `python eval/run_batch.py --repro`
- CI (każdy PR, wymagane do merge'a): `.github/workflows/ci.yml` — joby `unit` i `e2e`. Zmiana wyników symulatora wymaga odświeżenia `runs/faza-2/` w tym samym PR.
- Ewaluacja fazy 3 (4 scenariusze × 5 seedów × MAS/baseline + powtarzalność): `python eval/faza3.py`. Zmiana zachowania agentów lub symulatora wymaga odświeżenia `eval/results/faza3/` w tym samym PR (CI porównuje S5 seed 1).
- Wariant A lokalnie: `python -m homemind.mas` (7 procesów), jeden agent: `python -m homemind.mas.run --role climate`
- Izolacja GT: `python eval/check_isolation.py` (przy działającym symulatorze)
- Zgodność z zapisanymi wynikami (jak w CI): `python eval/run_batch.py --repro --out /tmp/r && python eval/compare_runs.py runs/faza-2 /tmp/r`

## Mapa kodu
- `homemind/sim/` — symulator (`world.py` fizyka i ludzie, `faults.py` zakłócenia, `simulator.py` MQTT, lockstep, GT)
- `homemind/validation.py` — walidacja `/cmd` (lista powodów odrzucenia = kontrakt §4.6)
- `homemind/catalog.py` — urządzenia [F2] z kontraktu §3.1/§4.1
- `homemind/agent/simple.py` — prosty agent fazy 2 (od fazy 3 punkt odniesienia, konto `baseline`)
- `homemind/mas/` — wariant A: `agents/` (7 agentów), `beliefs.py`, `policies/` (`decide`, wybór w `config/mas.yaml`), `safety.py` (reguły guardiana G1–G12); na `/cmd` pisze tylko guardian
- `homemind/viz/` — wizualizator (SSE + jedna strona HTML)
- `eval/` — przebiegi wsadowe, podsumowanie, sprawdzenia; `faza3.py` + `metrics.py` (metryki z GT)
- `config/*.yaml` — `base.yaml` + `scenarios/s*.yaml` (scenariusz, seed, zakłócenia), `mas.yaml` (agenci), `batch.yaml` (faza 2)
