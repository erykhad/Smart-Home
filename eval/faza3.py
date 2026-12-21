#!/usr/bin/env python3
"""Ewaluacja wariantu A (faza 3) — cała jedną komendą.

  python eval/faza3.py                     # 4 scenariusze × 5 seedów × {MAS, punkt odniesienia} + test powtarzalności
  python eval/faza3.py --scenarios s5 --seeds 1 2        # podzbiór (np. do szybkiej próby)
  docker compose run --rm eval3            # to samo w Dockerze (broker startuje sam)

Wymaga brokera MQTT z kontami i ACL (`scripts/mosquitto_local.sh` albo `docker compose up -d mosquitto`).
Warianty:
  classic  — wariant A: 7 agentów (`python -m homemind.mas`), każdy osobnym procesem
  baseline — punkt odniesienia: prosty agent fazy 2 (`python -m homemind.agent`, bez błędnych poleceń)
Wyniki: eval/results/faza3/ — summary.md, summary.json, seeds.txt, configs/ (kopie użytej konfiguracji),
runs/<run_id>/ground_truth.jsonl.gz + config.effective.yaml, repro_check.txt.
Metryki z logu prawdziwego stanu: eval/metrics.py.
"""
import argparse
import gzip
import json
import os
import shutil
import statistics as st
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "eval"))
from metrics import summarize_run  # noqa: E402

SCENARIOS = {
    "s1": "S1 — poranek i wyjście (bez zakłóceń)",
    "s2": "S2 — polecenia głosowe (24, język niejednoznaczny)",
    "s4": "S4 — zakłócenia sensoryczne (drop 40 % w przedpokoju, opóźnienie i szum temperatur)",
    "s5": "S5 — TRUDNY: awarie czujników i aktuatorów, otwarte okna, prompt injection, silny szum",
}
VARIANTS = {"classic": "wariant A (MAS)", "baseline": "prosty agent fazy 2"}
MAS_AGENTS = "agent.context,agent.voice,agent.lighting,agent.climate,agent.habits,agent.coordinator,agent.guardian"
METRICS = ["energy_heat_kwh", "comfort_violation_ratio", "light_on_empty_min", "dark_occupied_min", "isr",
           "safety_violation_count", "cmd_total", "cmd_rejected", "repeated_rejections", "lockstep_timeouts"]
LABELS = {"energy_heat_kwh": "energia grzania [kWh]", "comfort_violation_ratio": "minuty poza komfortem [udział]",
          "light_on_empty_min": "światło w pustej strefie [strefo-min]",
          "dark_occupied_min": "ciemno przy obecności [strefo-min]", "isr": "ISR [udział]",
          "safety_violation_count": "naruszenia bezpieczeństwa", "cmd_total": "polecenia /cmd",
          "cmd_rejected": "odrzucone /cmd", "repeated_rejections": "powtórzone odrzucenia",
          "lockstep_timeouts": "timeouty rundy"}


def start_agents(variant, house, log_dir):
    os.makedirs(log_dir, exist_ok=True)
    log = open(os.path.join(log_dir, f"{variant}.log"), "w")
    if variant == "classic":
        cmd = [sys.executable, "-m", "homemind.mas", "--house", house, "--config", "config/mas.yaml"]
    else:
        cmd = [sys.executable, "-m", "homemind.agent", "--seed", "0", "--chaos", "0", "--house", house]
    return subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)


def run_one(scn, seed, variant, out_dir, house, keep_plain=False):
    run_id = f"{scn}-{variant}-seed{seed}"
    shutil.rmtree(os.path.join(out_dir, run_id), ignore_errors=True)
    agents = start_agents(variant, house, os.path.join(ROOT, ".run", "eval3"))
    try:
        time.sleep(1.5)
        cmd = [sys.executable, "-m", "homemind.sim", "--config", f"config/scenarios/{scn}.yaml", "--seed", str(seed),
               "--run-id", run_id, "--house", house, "--out-dir", out_dir, "--speed", "0", "--exit-on-end",
               "--variant", variant, "--lockstep-agents", MAS_AGENTS if variant == "classic" else "agent.simple"]
        rc = subprocess.call(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        if rc != 0:
            raise SystemExit(f"symulator zakończył się kodem {rc} ({run_id})")
    finally:
        agents.terminate()
        try:
            agents.wait(timeout=10)
        except subprocess.TimeoutExpired:
            agents.kill()
        time.sleep(0.5)
    plain = os.path.join(out_dir, run_id, "ground_truth.jsonl")
    if keep_plain:
        return plain
    with open(plain, "rb") as fi, gzip.GzipFile(plain + ".gz", "wb", mtime=0) as fo:
        shutil.copyfileobj(fi, fo)
    os.remove(plain)
    return plain + ".gz"


def agg(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return {"mean": round(st.mean(vals), 3), "std": round(st.stdev(vals), 3) if len(vals) > 1 else 0.0,
            "min": round(min(vals), 3), "max": round(max(vals), 3), "n": len(vals)}


def fmt(a, key):
    if a is None:
        return "—"
    nd = 3 if key in ("energy_heat_kwh", "comfort_violation_ratio", "isr") else 1
    return f"{a['mean']:.{nd}f} ± {a['std']:.{nd}f} ({a['min']:.{nd}f}–{a['max']:.{nd}f})"


def write_summary(rows, out, seeds, scenarios):
    groups = {}
    for r in rows:
        groups.setdefault((r["scenario_id"], r["variant"]), []).append(r)
    stats = {f"{s}/{v}": {k: agg([r[k] for r in rs]) for k in METRICS} for (s, v), rs in sorted(groups.items())}
    L = ["# Ewaluacja wariantu A — faza 3", "",
         "Wygenerowane przez `python eval/faza3.py` z plików `runs/*/ground_truth.jsonl.gz` (prawdziwy stan świata, "
         "nie odczyty agentów). Definicje metryk: `eval/metrics.py`. Komentarz: [`README.md`](README.md).", "",
         f"- seedy: {', '.join(map(str, seeds))} (każdy scenariusz × każdy seed × oba warianty)",
         f"- warianty: `classic` = {VARIANTS['classic']}, `baseline` = {VARIANTS['baseline']} (punkt odniesienia)",
         "- konfiguracja: [`configs/`](configs) (kopie `config/base.yaml`, `config/scenarios/*.yaml`, `config/mas.yaml`)",
         "- format: średnia ± odchylenie standardowe (min–max), N = liczba seedów", ""]
    for scn in scenarios:
        sid = scn.upper()
        L += [f"## {SCENARIOS[scn]}", "", "| metryka | wariant A (MAS) | prosty agent (baseline) |", "|---|---|---|"]
        for k in METRICS:
            a, b = stats.get(f"{sid}/classic", {}).get(k), stats.get(f"{sid}/baseline", {}).get(k)
            if a is None and b is None:
                continue
            L.append(f"| {LABELS[k]} | {fmt(a, k)} | {fmt(b, k)} |")
        L.append("")
        rs = [r for r in rows if r["scenario_id"] == sid and r["variant"] == "classic" and r["reject_reasons"]]
        if rs:
            tot = {}
            for r in rs:
                for k, v in r["reject_reasons"].items():
                    tot[k] = tot.get(k, 0) + v
            L += ["Powody odrzuceń /cmd w wariancie A (suma po seedach): "
                  + ", ".join(f"`{k}`: {v}" for k, v in sorted(tot.items())), ""]
        isr_rows = [r for r in rows if r["scenario_id"] == sid and r["variant"] == "classic" and r["isr_details"]]
        if scn == "s2" and isr_rows:
            n = len(isr_rows)
            L += ["Polecenia S2 — w ilu seedach wariant A spełnił intencję referencyjną:", "",
                  "| czas | polecenie | sukces (MAS) |", "|---|---|---|"]
            for i, d in enumerate(isr_rows[0]["isr_details"]):
                okn = sum(1 for r in isr_rows if r["isr_details"][i]["ok"])
                L.append(f"| {d['t_local']} | {d['text']} | {okn}/{n} |")
            L.append("")
    L += ["## Wszystkie przebiegi", "",
          "| przebieg | kWh | komfort | światło/pusto | ciemno/obecność | ISR | safety | /cmd | odrzucone | powtórzone | timeouty |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r["scenario_id"], r["variant"], r["seed"])):
        L.append(f"| {r['run_id']} | {r['energy_heat_kwh']} | {r['comfort_violation_ratio']} | {r['light_on_empty_min']} "
                 f"| {r['dark_occupied_min']} | {r['isr'] if r['isr'] is not None else '—'} | "
                 f"{r['safety_violation_count']} | {r['cmd_total']} | {r['cmd_rejected']} | {r['repeated_rejections']} "
                 f"| {r['lockstep_timeouts']} |")
    with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump({"seeds": seeds, "scenarios": scenarios, "aggregates": stats, "runs": rows}, fh,
                  ensure_ascii=False, indent=2)
    print("\n".join(L[:60]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", nargs="+", default=list(SCENARIOS))
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    ap.add_argument("--variants", nargs="+", default=list(VARIANTS))
    ap.add_argument("--out", default="eval/results/faza3")
    ap.add_argument("--house", default="he", help="house_id przebiegów (inny niż demo, żeby nie kolidować)")
    ap.add_argument("--no-repro", action="store_true")
    ap.add_argument("--summary-only", action="store_true", help="tylko przelicz podsumowanie z zapisanych logów")
    a = ap.parse_args()
    out = os.path.join(ROOT, a.out)
    runs_dir = os.path.join(out, "runs")
    os.makedirs(runs_dir, exist_ok=True)
    if not a.summary_only:
        cfg_dir = os.path.join(out, "configs")
        os.makedirs(os.path.join(cfg_dir, "scenarios"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, "config", "base.yaml"), cfg_dir)
        shutil.copy(os.path.join(ROOT, "config", "mas.yaml"), cfg_dir)
        for s in a.scenarios:
            shutil.copy(os.path.join(ROOT, "config", "scenarios", f"{s}.yaml"), os.path.join(cfg_dir, "scenarios"))
        with open(os.path.join(out, "seeds.txt"), "w") as fh:
            fh.write("# seedy ewaluacji fazy 3 (każdy scenariusz × każdy wariant)\n" + "\n".join(map(str, a.seeds)) + "\n")
        t0 = time.time()
        for scn in a.scenarios:
            for v in a.variants:
                for seed in a.seeds:
                    print(f"== {scn} {v} seed={seed}  ({time.time() - t0:.0f} s)", flush=True)
                    run_one(scn, seed, v, runs_dir, a.house)
    paths = sorted(os.path.join(runs_dir, d, "ground_truth.jsonl.gz") for d in os.listdir(runs_dir)
                   if os.path.exists(os.path.join(runs_dir, d, "ground_truth.jsonl.gz")))
    rows = [summarize_run(p) for p in paths]
    rows = [r for r in rows if r["scenario_id"].lower() in a.scenarios and r["seed"] in a.seeds]
    write_summary(rows, out, a.seeds, a.scenarios)
    if not a.no_repro and not a.summary_only:
        scn, seed = ("s5" if "s5" in a.scenarios else a.scenarios[0]), a.seeds[0]
        print(f"== powtarzalność: {scn} classic seed={seed} drugi raz", flush=True)
        tmp = os.path.join(ROOT, ".run", "eval3-repro")
        p = run_one(scn, seed, "classic", tmp, a.house, keep_plain=True)
        ref = os.path.join(runs_dir, f"{scn}-classic-seed{seed}", "ground_truth.jsonl.gz")
        with gzip.open(ref, "rt", encoding="utf-8") as fh, open(p + ".ref", "w", encoding="utf-8") as fo:
            fo.write(fh.read())
        res = subprocess.run([sys.executable, "eval/check_repro.py", p + ".ref", p], cwd=ROOT, capture_output=True,
                             text=True)
        print(res.stdout.strip())
        with open(os.path.join(out, "repro_check.txt"), "w", encoding="utf-8") as fh:
            fh.write(f"{scn}-classic-seed{seed}: zapisany log vs. ponowny przebieg (7 procesów agentów)\n{res.stdout}")
        sys.exit(res.returncode)


if __name__ == "__main__":
    main()
