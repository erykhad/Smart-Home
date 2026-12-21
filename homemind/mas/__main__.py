"""Uruchamia wszystkich agentów wariantu A — każdy jako OSOBNY proces (podproces systemu).

  python -m homemind.mas                         # wszyscy agenci, config/mas.yaml
  python -m homemind.mas --only lighting,climate # wybrani
  python -m homemind.mas --house hb              # inny dom (np. przebiegi wsadowe obok demo)

Zatrzymanie jednego agenta na prezentacji: `kill <pid>` (pid-y wypisane na starcie) albo w Dockerze
`docker compose stop agent-lighting`. Pozostali agenci i symulator działają dalej (heartbeat/LWT).
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time

from .run import ROLES


def main(argv=None):
    ap = argparse.ArgumentParser(description="HomeMind wariant A: wszyscy agenci jako osobne procesy")
    ap.add_argument("--config", default="config/mas.yaml")
    ap.add_argument("--only", help="lista ról po przecinku (domyślnie wszystkie)")
    ap.add_argument("--house")
    ap.add_argument("--quiet", action="store_true", help="logi agentów do .run/agents/<rola>.log")
    a = ap.parse_args(argv)
    roles = a.only.split(",") if a.only else list(ROLES)
    procs = {}
    if a.quiet:
        os.makedirs(".run/agents", exist_ok=True)
    for r in roles:
        cmd = [sys.executable, "-m", "homemind.mas.run", "--role", r, "--config", a.config]
        if a.house:
            cmd += ["--house", a.house]
        out = open(f".run/agents/{r}.log", "w") if a.quiet else None
        procs[r] = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT if out else None)
        print(f"agent.{r:<12} pid {procs[r].pid}", flush=True)
    stop = {"v": False}
    signal.signal(signal.SIGTERM, lambda *x: stop.update(v=True))
    try:
        while not stop["v"]:
            time.sleep(0.5)
            for r, p in list(procs.items()):
                if p.poll() is not None:
                    print(f"agent.{r} zakończył się (kod {p.returncode}) — pozostali działają dalej", flush=True)
                    procs.pop(r)
    except KeyboardInterrupt:
        pass
    for p in procs.values():
        p.terminate()
    for p in procs.values():
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()


if __name__ == "__main__":
    main()
