#!/usr/bin/env python3
"""Podsumowanie przebiegów z logów ground truth (faza 2).

Użycie:
  python eval/summarize.py                      # wszystkie runs/faza-2/*/ground_truth.jsonl
  python eval/summarize.py runs/faza-2 --out runs/faza-2

Liczy z PRAWDZIWEGO stanu świata (nie z czujników):
  energy_heat_kwh          — energia grzania [kWh] (całka mocy GT)
  comfort_violation_ratio  — udział strefo-minut z obecnością GT, w których |T − T_pref| > 0,5 °C
  light_on_empty_min       — strefo-minuty ze światłem włączonym w pustej strefie (GT)
  cmd_*                    — polecenia agenta: przyjęte / odrzucone (wg powodów)
  fault_*                  — skutki zakłóceń (zgubione / opóźnione / zaszumione próbki)
"""
import argparse
import glob
import json
import os
import statistics as st

INDOOR = ["living", "kitchen", "bedroom", "bathroom", "hallway"]


def summarize_run(path):
    recs = [json.loads(line) for line in open(path, encoding="utf-8")]
    start = next(r for r in recs if r["kind"] == "run_start")
    end = next((r for r in recs if r["kind"] == "run_end"), None)
    snaps = [r for r in recs if r["kind"] == "snapshot"]
    snaps = [s for i, s in enumerate(snaps) if i == 0 or s["t_s"] != snaps[i - 1]["t_s"]]
    occ_min = viol_min = light_empty = 0
    for s in snaps[1:]:
        prefs = {rid: r["pref_temp_c"] for rid, r in s["residents"].items()}
        for z in INDOOR:
            people = s["occupants"][z]
            lights_on = any(v.get("on") for d, v in s["actuators"].items() if d.startswith(f"light.{z}."))
            if people:
                occ_min += 1
                pref = sum(prefs[p] for p in people) / len(people)
                if abs(s["temp_c"][z] - pref) > 0.5:
                    viol_min += 1
            elif lights_on:
                light_empty += 1
    actions = [r for r in recs if r["kind"] == "action"]
    reasons = {}
    for a in actions:
        if not a["accepted"]:
            reasons[a["reason"]] = reasons.get(a["reason"], 0) + 1
    faults = [r for r in recs if r["kind"] == "fault"]
    fstats = (end or snaps[-1]).get("fault_stats", {})
    return {
        "run_id": os.path.basename(os.path.dirname(path)),
        "seed": start["seed"],
        "scenario_id": start["scenario_id"],
        "variant": start["variant"],
        "sim_minutes": round(snaps[-1]["t_s"] / 60) if snaps else 0,
        "completed": bool(end and end["reason"] == "completed"),
        "energy_heat_kwh": round(snaps[-1]["energy_heat_kwh_cum"], 3),
        "comfort_violation_ratio": round(viol_min / occ_min, 3) if occ_min else None,
        "occupied_zone_min": occ_min,
        "light_on_empty_min": light_empty,
        "cmd_total": len(actions),
        "cmd_accepted": sum(1 for a in actions if a["accepted"]),
        "cmd_rejected": sum(1 for a in actions if not a["accepted"]),
        "reject_reasons": dict(sorted(reasons.items())),
        "fault_activations": sum(1 for f in faults if f.get("action") == "activated"),
        "fault_samples_dropped": fstats.get("drop", 0),
        "fault_samples_delayed": fstats.get("delay", 0),
        "fault_samples_noised": fstats.get("gaussian_noise", 0),
        "lockstep_timeouts": (end or {}).get("counters", {}).get("lockstep_timeouts", 0),
        "events": sum(1 for r in recs if r["kind"] == "event" and r.get("event") != "resident_move"),
    }


def agg(rows, key):
    vals = [r[key] for r in rows if r[key] is not None]
    if not vals:
        return "—"
    if len(vals) == 1:
        return f"{vals[0]}"
    return f"{st.mean(vals):.3f} ± {st.stdev(vals):.3f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs_dir", nargs="?", default="runs/faza-2")
    ap.add_argument("--out", default=None, help="katalog na summary.md / summary.json (domyślnie runs_dir)")
    ap.add_argument("--exclude", default="repro", help="pomiń katalogi zawierające ten napis")
    a = ap.parse_args()
    out = a.out or a.runs_dir
    paths = sorted(p for p in glob.glob(os.path.join(a.runs_dir, "*", "ground_truth.jsonl"))
                   if not (a.exclude and a.exclude in p))
    if not paths:
        raise SystemExit(f"brak logów w {a.runs_dir}")
    rows = [summarize_run(p) for p in paths]
    keys = ["energy_heat_kwh", "comfort_violation_ratio", "light_on_empty_min", "cmd_total", "cmd_accepted",
            "cmd_rejected", "fault_samples_dropped", "fault_samples_delayed", "lockstep_timeouts"]
    lines = ["# Podsumowanie przebiegów — faza 2", "",
             "Wygenerowane przez `eval/summarize.py` z plików `ground_truth.jsonl` (prawdziwy stan świata).", "",
             "| przebieg | seed | min | kWh grzania | naruszenia komfortu | światło w pustej strefie [min] | polecenia | przyjęte | odrzucone | powody odrzuceń | zgubione próbki | opóźnione próbki | timeouty lockstep |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        rr = ", ".join(f"{k}: {v}" for k, v in r["reject_reasons"].items()) or "—"
        lines.append(f"| {r['run_id']} | {r['seed']} | {r['sim_minutes']} | {r['energy_heat_kwh']} | "
                     f"{r['comfort_violation_ratio']} | {r['light_on_empty_min']} | {r['cmd_total']} | "
                     f"{r['cmd_accepted']} | {r['cmd_rejected']} | {rr} | {r['fault_samples_dropped']} | "
                     f"{r['fault_samples_delayed']} | {r['lockstep_timeouts']} |")
    lines += ["", f"**Średnia ± odchylenie (N = {len(rows)}):**", ""]
    lines += [f"- `{k}`: {agg(rows, k)}" for k in keys]
    lines += ["", "Definicje metryk: docstring `eval/summarize.py`. Metryki hipotez H1–H3 (ISR, override) "
              "dochodzą w fazie 3–5 razem z wariantami MAS."]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump({"runs": rows}, fh, ensure_ascii=False, indent=2)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
