#!/usr/bin/env python3
"""Sprawdza, że konto agenta NIE widzi ground truth ani innych tematów sim/* (ACL brokera).

Uruchom przy działającym symulatorze:  python eval/check_isolation.py [--seconds 5]
Konto agenta subskrybuje sim/# i sensors/#; po N sekundach wypisuje, co dostało.
Oczekiwane: sim/* = 0 wiadomości, sensors/* > 0.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from homemind.common import broker_from_env, make_client  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=5)
    ap.add_argument("--house", default="h1")
    a = ap.parse_args()
    got = {"sim": 0, "sensors": 0}
    granted = {}
    c = make_client(f"isolation-check-{os.getpid()}", "agent")

    def on_connect(cl, u, f, rc, p=None):
        cl.subscribe([(f"homemind/v1/{a.house}/sim/#", 1), (f"homemind/v1/{a.house}/sensors/#", 0)])

    def on_subscribe(cl, u, mid, rcs, p=None):
        granted["codes"] = [str(r) for r in rcs]

    def on_message(cl, u, m):
        part = m.topic.split("/")[3]
        if part in got:
            got[part] += 1

    c.on_connect, c.on_subscribe, c.on_message = on_connect, on_subscribe, on_message
    c.connect(*broker_from_env())
    c.loop_start()
    time.sleep(a.seconds)
    c.loop_stop()
    print(f"SUBACK (sim/#, sensors/#): {granted.get('codes')}")
    print(f"konto 'agent' odebrało: sim/* = {got['sim']}, sensors/* = {got['sensors']}")
    ok = got["sim"] == 0 and got["sensors"] > 0
    print("OK: agent nie widzi ground truth" if ok else "BŁĄD: izolacja nie działa (albo symulator nie działa)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
