# ADR 0011: Guardian jedynym nadawcą `/cmd`, odrzucanie przeterminowanych poleceń i kolejność walidacji

- **Status:** przyjęta (2026-12-21, faza 3); uzupełnia ADR 0003 i 0007

## Kontekst
Uwagi po fazie 2: odrzucenie powinno wskazywać pole i wartość, komenda oparta na starym stanie świata powinna być odrzucona, a walidacja powinna najpierw sprawdzać format i zakres, a dopiero potem stan urządzenia. W fazie 3 każda akcja musi przejść przez deterministyczny walidator reguł.

## Decyzja
- ACL brokera: zapis na `actuators/+/+/+/cmd` ma tylko konto `guardian` (oraz `baseline` dla punktu odniesienia z fazy 2). Pozostali agenci (konto `agent`) mogą jedynie proponować.
- Guardian sprawdza każdy plan regułami G1–G12 (`homemind/mas/safety.py`, opis w `docs/llm.md` §2) — te same reguły posłużą wariantowi LLM.
- Symulator (`homemind/validation.py`) sprawdza w kolejności: JSON → temat i urządzenie → koperta → zgodność z tematem → parametry (typ, zakres, krok) → `deadline_ts` → świeżość → stan urządzenia (`actuator_failed`). Świeżość: wiek `basis_ts` (stan świata, na którym oparto decyzję) albo `ts` względem czasu symulacji; ponad `validation.max_cmd_age_s` (domyślnie 30 s) ⇒ `stale_command`. Odrzucenie zawiera `field` (np. `params.setpoint_c`) i `detail` zaczynający się od pola i wartości.

## Konsekwencje
- Błąd agenta domenowego nie może bezpośrednio zmienić świata; błąd guardiana nadal zatrzyma symulator (dwie niezależne warstwy).
- Agent może rozróżnić błąd wartości (nie ponawiać tej samej komendy) od chwilowej awarii urządzenia (ponowić z wydłużającą się przerwą) i od przeterminowania (zdecydować od nowa na świeżych danych).
- Zmiana GT (nowe pola w rekordach `action`) wymagała odświeżenia `runs/faza-2/`.
