#!/usr/bin/env python3
"""Porównuje świeże przebiegi z wynikami zapisanymi w repozytorium (CI).

Użycie: python eval/compare_runs.py runs/faza-2 /tmp/ci-runs
Sprawdza: (1) każdy log GT z katalogu wzorcowego (bez katalogów 'repro') jest identyczny
z dokładnością do wall_ts / run_id, (2) summary.json jest identyczne.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_repro import load  # noqa: E402


def main(ref_dir, new_dir):
    ok = True
    runs = sorted(d for d in os.listdir(ref_dir)
                  if os.path.isfile(os.path.join(ref_dir, d, "ground_truth.jsonl")) and "repro" not in d)
    if not runs:
        print(f"BŁĄD: brak przebiegów w {ref_dir}")
        return 1
    for d in runs:
        a = os.path.join(ref_dir, d, "ground_truth.jsonl")
        b = os.path.join(new_dir, d, "ground_truth.jsonl")
        if not os.path.exists(b):
            print(f"BŁĄD: brak świeżego przebiegu {b}")
            ok = False
            continue
        la, lb = load(a), load(b)
        if la != lb:
            i = next((i for i, (x, y) in enumerate(zip(la, lb)) if x != y), min(len(la), len(lb)))
            print(f"RÓŻNICA {d}: linia {i + 1} (zapisane {len(la)} linii, świeże {len(lb)})")
            ok = False
        else:
            print(f"IDENTYCZNE {d}: {len(la)} linii")
    sa = json.load(open(os.path.join(ref_dir, "summary.json"), encoding="utf-8"))
    sb = json.load(open(os.path.join(new_dir, "summary.json"), encoding="utf-8"))
    if sa != sb:
        print("RÓŻNICA summary.json")
        ok = False
    else:
        print("IDENTYCZNE summary.json")
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
