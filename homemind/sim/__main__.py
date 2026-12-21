"""Uruchomienie: python -m homemind.sim --config config/demo.yaml [--seed 7] [--speed 20] [--decision-period 10]"""
from __future__ import annotations

import argparse
import logging
import os

import yaml

from ..common import broker_from_env
from .simulator import Simulator


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    base = cfg.pop("extends", None)
    if base:
        parent = load_config(os.path.join(os.path.dirname(path), base))
        cfg = deep_merge(parent, cfg)
    return cfg


def deep_merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Symulator HomeMind")
    ap.add_argument("--config", default="config/demo.yaml")
    ap.add_argument("--seed", type=int, help="nadpisuje run.seed")
    ap.add_argument("--run-id", help="nadpisuje run.run_id")
    ap.add_argument("--speed", type=float, help="krotność czasu ściennego 1…120; 0 = najszybciej")
    ap.add_argument("--duration", type=float, help="czas przebiegu [s symulacji]; 0 = bez końca")
    ap.add_argument("--house", help="nadpisuje house_id")
    ap.add_argument("--out-dir", help="nadpisuje output.dir (katalog logów ground truth)")
    ap.add_argument("--no-lockstep", action="store_true")
    ap.add_argument("--lockstep-agents", help="lista agent_id po przecinku (nadpisuje lockstep.agents)")
    ap.add_argument("--variant", help="nadpisuje run.variant (classic | baseline | llm)")
    ap.add_argument("--decision-period", type=int, help="nadpisuje run.decision_period_s (kadencja decyzji)")
    ap.add_argument("--exit-on-end", action="store_true", help="zakończ proces po końcu przebiegu")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    cfg = load_config(a.config)
    run = cfg.setdefault("run", {})
    if a.seed is None and os.environ.get("HM_SEED"):
        a.seed = int(os.environ["HM_SEED"])
    if a.seed is not None:
        run["seed"] = a.seed
        run["run_id"] = None
    if a.run_id:
        run["run_id"] = a.run_id
    if a.speed is not None:
        run["speed"] = a.speed
    if a.duration is not None:
        run["duration_s"] = a.duration
    if a.out_dir:
        cfg.setdefault("output", {})["dir"] = a.out_dir
    if a.house:
        cfg["house_id"] = a.house
    if a.no_lockstep:
        cfg.setdefault("lockstep", {})["enabled"] = False
    if a.lockstep_agents:
        cfg.setdefault("lockstep", {})["agents"] = [x for x in a.lockstep_agents.split(",") if x]
    if a.variant:
        run["variant"] = a.variant
    if a.decision_period:
        run["decision_period_s"] = a.decision_period
    host, port = broker_from_env(a.host, a.port)
    Simulator(cfg, host, port, exit_on_end=a.exit_on_end).serve()


if __name__ == "__main__":
    main()
