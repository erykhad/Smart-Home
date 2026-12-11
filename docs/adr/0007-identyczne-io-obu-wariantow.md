# ADR 0007: Identyczne wejścia i wyjścia obu wariantów MAS

- **Status:** przyjęta (2026-12-05, faza 1; spisana w fazie 2; uzupełniona przez ADR 0002)

## Kontekst
Celem projektu jest uczciwe porównanie A/B klasycznego MAS i MAS z LLM. Jeśli warianty dostaną inne dane albo inne akcje, różnice w metrykach nie będą wynikać z logiki decyzyjnej.

## Decyzja
Oba warianty subskrybują ten sam zestaw tematów `sensors/*` i `context/*`, wysyłają akcje z tego samego katalogu aktuatorów i przez tego samego guardiana. Różnią się tylko `agent.voice`, `agent.habits` i `agent.coordinator`. Tematy `llm/*` są wyłącznie diagnostyczne. W fazie 2 dochodzi ta sama kadencja decyzji (`context/time` co `decision_period_s`, ADR 0002).

## Konsekwencje
- Hipotezy H1–H3 można testować parami przebiegów z tym samym seedem.
- Żaden wariant nie dostaje dodatkowego czujnika ani „skrótu” do ground truth (ADR 0003).
