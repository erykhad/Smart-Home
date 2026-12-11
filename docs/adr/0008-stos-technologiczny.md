# ADR 0008: Python + paho-mqtt + Mosquitto, wizualizator bez frameworka

- **Status:** przyjęta (2026-12-11, faza 2)

## Kontekst
Demo 14.12: uruchomienie od zera według README w kilka minut, na różnych laptopach. Cztery osoby, różne doświadczenie.

## Decyzja
- Python 3.11+ z trzema zależnościami (`paho-mqtt`, `PyYAML`, `tzdata`). Broker: Eclipse Mosquitto 2.
- Wizualizator: serwer na bibliotece standardowej (`http.server`) + Server-Sent Events + jedna strona HTML/JS bez bibliotek i bez CDN (działa offline na sali).
- Uruchomienie: `docker compose up --build` (jedna komenda) albo lokalnie `scripts/demo.sh` (venv + mosquitto z systemu).

## Konsekwencje
- Brak kroku budowania frontendu; wizualizator jest prosty, ale wystarczający na fazę 2. W fazie 3 można go rozbudować (metryki H1–H3, przełącznik wariantu) bez zmiany serwera.
