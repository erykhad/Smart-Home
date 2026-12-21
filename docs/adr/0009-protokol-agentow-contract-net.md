# ADR 0009: Protokół agentów (performatywy FIPA) i Contract Net dla poleceń głosowych

- **Status:** przyjęta (2026-12-21, faza 3)

## Kontekst
Faza 3 wymaga komunikacji agentów przez MQTT z jawnym performatywem, nadawcą, odbiorcą i identyfikatorem rozmowy oraz co najmniej jednego mechanizmu koordynacji. Polecenie głosowe może dotyczyć kilku domen naraz („zrób przytulnie” = światło + temperatura), a automaty komfortu i oszczędzania mogą w tym samym takcie chcieć innego stanu tego samego urządzenia.

## Decyzja
- Każda wiadomość `agents/*` ma pola `performative` (`inform`, `cfp`, `propose`, `refuse`, `accept_proposal`, `reject_proposal`, `request`, `failure`), `receiver` (id agenta, lista albo `*`), `conversation_id`, `tick`, `basis_ts` — w kopercie `homemind.v1` (kontrakt §1.5). Nadawca = `source.id`. Zmiana jest dopisaniem pól (kompatybilna), więc schemat zostaje `homemind.v1`.
- **Contract Net** dla intencji: `agent.coordinator` ogłasza `cfp` na `agents/cfp` do wykonawców (`agent.lighting`, `agent.climate`); każdy odpowiada `propose` (akcje + `reason`), `refuse` (`not_my_domain`, `no_change_needed`, `device_failed`) albo `inform` (odpowiedź na pytanie); koordynator wysyła `accept_proposal` / `reject_proposal` na `agents/replies/{agent_id}`.
- **Rozstrzyganie konfliktów priorytetów** w koordynatorze: dla każdego urządzenia wygrywa najwyższy priorytet (bezpieczeństwo 95 > polecenie 80 > odpowiedź głosowa 70 > ostrzeżenie 60 > komfort 50 > energia 30), remis — kolejność źródeł. Polecenie mieszkańca zakłada **blokadę** urządzenia (`user_hold_s` = 30 min dla komfortu, `user_hold_energy_s` = 5 min dla oszczędzania). Komunikaty dla głośnika są łączone (`merged`). Każdy konflikt jest publikowany na `agents/conflicts` z `resolution` i `reason`.

## Konsekwencje
- Rozmowę da się odtworzyć z logu MQTT po `conversation_id` (wizualizator pokazuje ją na żywo).
- Wariant LLM (faza 4) podmienia tylko politykę (`policy`) agentów — protokół, koordynator i guardian zostają.
- Koordynator jest pojedynczym punktem awarii dla poleceń głosowych; guardian działa bez niego w trybie awaryjnym (przepuszcza tylko akcje `safety`, np. wyłączenie grzania przy oknie) — opis w `docs/mas.md`.
