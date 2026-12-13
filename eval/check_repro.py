#!/usr/bin/env python3
"""Sprawdza powtarzalność: porównuje dwa logi ground truth z pominięciem czasu rzeczywistego.

Użycie: python eval/check_repro.py runs/a/ground_truth.jsonl runs/b/ground_truth.jsonl
Pomijane pola: wall_ts (czas ścienny) oraz run_id (nazwa katalogu przebiegu).
"""
import json
import sys

IGNORED = {"wall_ts", "run_id"}


def load(path):
    with open(path, encoding="utf-8") as fh:
        return [{k: v for k, v in json.loads(line).items() if k not in IGNORED} for line in fh]


def main(a, b):
    la, lb = load(a), load(b)
    for i, (x, y) in enumerate(zip(la, lb)):
        if x != y:
            print(f"RÓŻNICA w linii {i + 1}:\n  A: {json.dumps(x, ensure_ascii=False)[:400]}\n"
                  f"  B: {json.dumps(y, ensure_ascii=False)[:400]}")
            return 1
    if len(la) != len(lb):
        print(f"RÓŻNA liczba linii: {len(la)} vs {len(lb)}")
        return 1
    print(f"IDENTYCZNE: {len(la)} linii (pominięto pola {sorted(IGNORED)})")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
