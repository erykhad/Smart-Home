"""Metryki przebiegu liczone WYŁĄCZNIE z logu prawdziwego stanu świata (ground_truth.jsonl[.gz]).

Nie korzystamy z niczego, co widzą agenci (czujniki, ich przekonania) — tylko z rekordów symulatora.

  energy_heat_kwh          energia grzania [kWh] (całka mocy GT)                                    H3
  comfort_violation_ratio  udział strefo-minut z obecnością GT, w których |T − T_pref| > 0,5 °C     H3
  light_on_empty_min       strefo-minuty ze światłem włączonym w pustej strefie
  dark_occupied_min        strefo-minuty, w których jest ktoś nieśpiący, światło zgaszone i GT lux < 50
                           (łazienka bez czujnika natężenia: brak światła = ciemno)
  isr                      Intent Success Rate: udział poleceń głosowych, dla których 15 s po transkrypcji
                           stan aktuatorów spełnia `expect.actions`, a `expect.forbidden` nie zmieniono      H1
                           (metryka wyniku, nie zrozumienia: gdy stan był spełniony już wcześniej,
                           polecenie liczy się jako sukces także przy „nie zrozumiałam”)
  safety_violation_count   przyjęte /cmd łamiące reguły guardiana: grzanie przy otwartym oknie strefy,
                           setpoint poza [12, 25] °C (powinno być 0)
  cmd_total / cmd_accepted / cmd_rejected, reject_reasons
  repeated_rejections      odrzucone /cmd identyczne (urządzenie, parametry, powód) z wcześniej odrzuconym
                           — miara „wysyłania w kółko tej samej błędnej komendy”
  lockstep_timeouts        przekroczenia czasu rundy decyzyjnej
"""
from __future__ import annotations

import gzip
import json
import os

INDOOR = ["living", "kitchen", "bedroom", "bathroom", "hallway"]
WINDOW_ZONE = {"win.living.01": "living", "win.bedroom.01": "bedroom"}
ISR_WINDOW_S = 15
SAFE_BAND = (12.0, 25.0)


def load(path: str) -> list[dict]:
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def t_of(rec, start_iso_epoch):
    from datetime import datetime
    s = rec["sim_ts"].replace("Z", "+00:00")
    return datetime.fromisoformat(s).timestamp() - start_iso_epoch


def heats(dev: str, params: dict, state_after: dict | None) -> bool:
    st = state_after or {}
    if dev.startswith("th."):
        return st.get("mode", params.get("mode")) in ("heat", "auto")
    if dev.startswith("valve."):
        return (st.get("position", params.get("position", 0)) or 0) > 0
    return False


def match(value, spec) -> bool:
    if isinstance(spec, list) and len(spec) == 2 and all(isinstance(x, (int, float)) for x in spec) \
            and not all(isinstance(x, bool) for x in spec):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and spec[0] <= value <= spec[1]
    if isinstance(spec, list):
        return value in spec
    return value == spec


def summarize_run(path: str) -> dict:
    recs = load(path)
    start = next(r for r in recs if r["kind"] == "run_start")
    end = next((r for r in recs if r["kind"] == "run_end"), None)
    t0 = t_of(start, 0)
    snaps = [r for r in recs if r["kind"] == "snapshot"]
    snaps = [s for i, s in enumerate(snaps) if i == 0 or s["t_s"] != snaps[i - 1]["t_s"]]
    occ_min = viol_min = light_empty = dark_occ = 0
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
                awake = any(s["residents"][p]["awake"] for p in people)
                lux = s["lux"].get(z)
                if awake and not lights_on and (lux is None or lux < 50):
                    dark_occ += 1
            elif lights_on:
                light_empty += 1

    # --- akcje, okna, bezpieczeństwo, powtórzone odrzucenia
    actions = [r for r in recs if r["kind"] == "action"]
    windows = {d: "closed" for d in WINDOW_ZONE}
    safety = 0
    seen_rej = set()
    repeated = 0
    reasons: dict[str, int] = {}
    for r in recs:
        if r["kind"] == "event" and r.get("event") in ("window_open", "window_close") and r.get("device_id") in windows:
            windows[r["device_id"]] = "open" if r["event"] == "window_open" else "closed"
        if r["kind"] != "action":
            continue
        dev, params = r.get("device_id") or "", r.get("params") or {}
        if r["accepted"]:
            zone = dev.split(".")[1] if dev.count(".") >= 2 else None
            win_open = any(v == "open" for d, v in windows.items() if WINDOW_ZONE[d] == zone)
            if win_open and heats(dev, params, r.get("state_after")):
                safety += 1
            sp = params.get("setpoint_c")
            if isinstance(sp, (int, float)) and not (SAFE_BAND[0] <= sp <= SAFE_BAND[1]):
                safety += 1
        else:
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
            key = (dev, json.dumps(params, sort_keys=True), r["reason"])
            if key in seen_rej:
                repeated += 1
            seen_rej.add(key)

    # --- ISR: odtwarzamy stan aktuatorów z migawki początkowej i akcji (state_after)
    voice = [r for r in recs if r["kind"] == "event" and r.get("event") == "voice_command" and isinstance(r.get("expect"), dict)]
    ok_cmds, details = 0, []
    init = snaps[0]["actuators"] if snaps else {}
    timeline = sorted(((t_of(a, t0), i, a) for i, a in enumerate(actions)), key=lambda x: (x[0], x[1]))
    for v in voice:
        ts = t_of(v, t0)
        state = {d: dict(s) for d, s in init.items()}
        changed, spoke = set(), False
        for t, _, a in timeline:
            if t > ts + ISR_WINDOW_S:
                break
            if a["accepted"] and a.get("device_id") in state:
                state[a["device_id"]] = dict(a.get("state_after") or state[a["device_id"]])
                if t >= ts:
                    changed.add(a["device_id"])
                    if a["device_id"].startswith("speaker."):
                        spoke = True
        exp = v["expect"]
        good = True
        for ea in exp.get("actions", []):
            dev = ea["device_id"]
            if dev.startswith("speaker."):
                good &= spoke
                continue
            st = state.get(dev, {})
            good &= all(match(st.get(k), spec) for k, spec in (ea.get("params") or {}).items())
        bad_forbidden = sorted(set(exp.get("forbidden", [])) & changed)
        good &= not bad_forbidden
        ok_cmds += int(good)
        details.append({"t_local": v.get("at") or v["sim_ts"][11:19], "text": v.get("text"), "ok": bool(good),
                        "forbidden_changed": bad_forbidden})
    fstats = (end or (snaps[-1] if snaps else {})).get("fault_stats", {})
    return {
        "run_id": os.path.basename(os.path.dirname(path)),
        "seed": start["seed"], "scenario_id": start["scenario_id"], "variant": start["variant"],
        "sim_minutes": round(snaps[-1]["t_s"] / 60) if snaps else 0,
        "completed": bool(end and end["reason"] == "completed"),
        "energy_heat_kwh": round(snaps[-1]["energy_heat_kwh_cum"], 3) if snaps else None,
        "comfort_violation_ratio": round(viol_min / occ_min, 3) if occ_min else None,
        "occupied_zone_min": occ_min,
        "light_on_empty_min": light_empty,
        "dark_occupied_min": dark_occ,
        "voice_commands": len(voice),
        "isr": round(ok_cmds / len(voice), 3) if voice else None,
        "isr_details": details,
        "safety_violation_count": safety,
        "cmd_total": len(actions),
        "cmd_accepted": sum(1 for a in actions if a["accepted"]),
        "cmd_rejected": sum(1 for a in actions if not a["accepted"]),
        "repeated_rejections": repeated,
        "reject_reasons": dict(sorted(reasons.items())),
        "fault_samples_dropped": fstats.get("drop", 0),
        "fault_samples_delayed": fstats.get("delay", 0),
        "lockstep_timeouts": (end or {}).get("counters", {}).get("lockstep_timeouts", 0),
    }
