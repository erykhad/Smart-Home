#!/usr/bin/env bash
# Demo bez Dockera: broker (mosquitto z systemu) + symulator + 7 agentów wariantu A + wizualizator.
# Użycie: scripts/demo.sh [config]      np. HM_SEED=7 scripts/demo.sh config/scenarios/s2.yaml
#         HM_AGENT=baseline scripts/demo.sh config/batch.yaml   # prosty agent fazy 2 zamiast MAS
# Wymaga: python3 (3.11+), mosquitto (apt install mosquitto / brew install mosquitto).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
CONFIG="${1:-config/demo.yaml}"
PY="${PYTHON:-python3}"
if [ ! -d .venv ]; then
  "$PY" -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
PY=.venv/bin/python
PIDS=()
cleanup() { echo; echo "zatrzymuję…"; for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM

mkdir -p .run
if ! (exec 3<>/dev/tcp/127.0.0.1/1883) 2>/dev/null; then
  scripts/mosquitto_local.sh 1883 > .run/mosquitto.log 2>&1 &
  PIDS+=($!)
  sleep 1
else
  echo "broker już działa na 127.0.0.1:1883 — używam go"
fi
if [ "${HM_AGENT:-mas}" = "baseline" ]; then
  "$PY" -m homemind.agent --chaos "${HM_CHAOS:-0}" & PIDS+=($!)
else
  "$PY" -m homemind.mas --config "${HM_MAS_CONFIG:-config/mas.yaml}" & PIDS+=($!)   # każdy agent = osobny proces
fi
"$PY" -m homemind.viz --port "${HM_VIZ_PORT:-8080}" & PIDS+=($!)
sleep 1
SEED_ARGS=()
[ -n "${HM_SEED:-}" ] && SEED_ARGS=(--seed "$HM_SEED")
echo "wizualizator: http://localhost:${HM_VIZ_PORT:-8080}"
"$PY" -m homemind.sim --config "$CONFIG" ${SEED_ARGS[@]+"${SEED_ARGS[@]}"}
