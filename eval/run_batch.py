#!/usr/bin/env python3
"""3 przebiegi end-to-end (symulator + prosty agent) z różnymi seedami + podsumowanie.

Użycie (broker MQTT musi działać, np. `scripts/mosquitto_local.sh` albo `docker compose up -d mosquitto`):
  python eval/run_batch.py                       # seedy 1 2 3, config/batch.yaml
  python eval/run_batch.py --seeds 11 12 13 --chaos 0.05
  python eval/run_batch.py --repro               # dodatkowo powtórka seeda 1 i porównanie logów GT
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_one(cfg, seed, run_id, chaos, out_dir, house):
    shutil.rmtree(os.path.join(out_dir, run_id), ignore_errors=True)
    agent = subprocess.Popen([sys.executable, "-m", "homemind.agent", "--seed", str(seed), "--chaos", str(chaos),
                              "--house", house],
                             cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        time.sleep(1.0)
        rc = subprocess.call([sys.executable, "-m", "homemind.sim", "--config", cfg, "--seed", str(seed),
                              "--run-id", run_id, "--house", house, "--out-dir", out_dir, "--exit-on-end"], cwd=ROOT)
        if rc != 0:
            raise SystemExit(f"symulator zakończył się kodem {rc}")
    finally:
        agent.terminate()
        agent.wait(timeout=10)
    return os.path.join(out_dir, run_id, "ground_truth.jsonl")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/batch.yaml")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--chaos", type=float, default=0.05, help="udział celowo błędnych poleceń agenta")
    ap.add_argument("--out", default="runs/faza-2")
    ap.add_argument("--house", default="h1", help="house_id (inny niż demo, jeśli demo działa równolegle)")
    ap.add_argument("--repro", action="store_true", help="powtórz pierwszy seed i porównaj logi GT")
    a = ap.parse_args()
    for s in a.seeds:
        print(f"== przebieg seed={s}", flush=True)
        run_one(a.config, s, f"s4-classic-seed{s}", a.chaos, a.out, a.house)
    subprocess.check_call([sys.executable, "eval/summarize.py", a.out], cwd=ROOT)
    if a.repro:
        s = a.seeds[0]
        print(f"== powtórka seed={s} (sprawdzenie powtarzalności)", flush=True)
        p = run_one(a.config, s, f"repro-s4-classic-seed{s}", a.chaos, a.out, a.house)
        res = subprocess.run([sys.executable, "eval/check_repro.py",
                              os.path.join(a.out, f"s4-classic-seed{s}", "ground_truth.jsonl"), p],
                             cwd=ROOT, capture_output=True, text=True)
        print(res.stdout.strip())
        with open(os.path.join(ROOT, a.out, "repro_check.txt"), "w", encoding="utf-8") as fh:
            fh.write(f"seed={s}: s4-classic-seed{s} vs repro-s4-classic-seed{s}\n{res.stdout}")
        sys.exit(res.returncode)


if __name__ == "__main__":
    main()
