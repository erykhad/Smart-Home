"""Log prawdziwego stanu świata (ground truth) w formacie JSONL.

Każda linia: {"seq", "sim_ts", "wall_ts", "kind", ...}. Pole `wall_ts` (czas rzeczywisty)
jest jedynym polem zależnym od zegara systemowego — porównanie powtarzalności je pomija.
Plik trafia do katalogu `runs/<run_id>/`, którego agenci nie widzą (inny proces / kontener).
"""
from __future__ import annotations

import json
import os

from ..common import wall_now


class GroundTruthLog:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self.f = open(path, "w", encoding="utf-8")
        self.seq = 0

    def write(self, sim_ts: str, kind: str, **data):
        self.seq += 1
        rec = {"seq": self.seq, "sim_ts": sim_ts, "wall_ts": wall_now(), "kind": kind}
        rec.update(data)
        self.f.write(json.dumps(rec, ensure_ascii=False, sort_keys=False) + "\n")

    def flush(self):
        self.f.flush()

    def close(self):
        if not self.f.closed:
            self.f.close()
