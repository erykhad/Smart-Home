"""Testy symulatora bez brokera: python -m unittest discover -s tests"""
import json
import os
import tempfile
import unittest

from homemind.sim.__main__ import load_config
from homemind.sim.simulator import Simulator
from homemind.sim.world import World

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cfg():
    c = load_config(os.path.join(ROOT, "config", "demo.yaml"))
    c["lockstep"]["enabled"] = False
    return c


class TestLight(unittest.TestCase):
    def apply(self, params, before=None):
        w = World(cfg(), 1)
        if before:
            w.act["light.living.01"].update(before)
        return w.apply_params("light.living.01", params)

    def test_brightness_zero_means_off(self):
        st = self.apply({"on": True, "brightness": 0})
        self.assertEqual((st["on"], st["brightness"]), (False, 0))
        st = self.apply({"brightness": 0}, {"on": True, "brightness": 40})
        self.assertEqual((st["on"], st["brightness"]), (False, 0))

    def test_on_and_brightness(self):
        self.assertEqual(self.apply({"on": True})["brightness"], 100)
        st = self.apply({"brightness": 35})
        self.assertEqual((st["on"], st["brightness"]), (True, 35))
        st = self.apply({"on": False, "brightness": 50})
        self.assertEqual((st["on"], st["brightness"]), (False, 50))
        st = self.apply({"on": False}, {"on": True, "brightness": 40})
        self.assertEqual((st["on"], st["brightness"]), (False, 40))


class TestControl(unittest.TestCase):
    """Błędne sim/control ma być odrzucone (control_rejected), a nie wywracać symulatora."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        c = cfg()
        c["output"]["dir"] = self.tmp.name
        self.sim = Simulator(c, "localhost", 1883)
        self.sim.client.publish = lambda *a, **k: None  # bez brokera
        self.sim.start_run(1, "t", "S4", "classic")

    def tearDown(self):
        self.sim.run.gt.close()
        self.tmp.cleanup()

    def send(self, **fields):
        m = {"schema": "homemind.v1", "msg_id": "x", "ts": "2026-12-07T05:30:00.000Z", "corr_id": None,
             "source": {"kind": "eval", "id": "t"}, "zone_id": None, "house_id": "h1"}
        m.update(fields)
        self.sim.on_control(json.dumps(m).encode())

    def test_bad_payloads_do_not_crash(self):
        speed = self.sim.speed
        for f in ({"command": "set_speed", "speed": "abc"}, {"command": "set_speed", "speed": None},
                  {"command": "set_speed"}, {"command": "set_speed", "speed": 500},
                  {"command": "start", "seed": "x"}, {"command": "start", "seed": 1.5},
                  {"command": "start", "run_id": "../x"}, {"command": "turbo"},
                  {"command": "start", "house_id": "h2"}, {"command": "start", "schema": "homemind.v2"}):
            self.send(**f)
        self.sim.on_control(b"[1]")
        self.sim.on_control(b"{zly json")
        self.assertEqual(self.sim.speed, speed)
        self.assertEqual(self.sim.run.run_id, "t")  # żaden błędny start nie zrestartował przebiegu

    def test_valid_set_speed(self):
        self.send(command="set_speed", speed=30)
        self.assertEqual(self.sim.speed, 30.0)


if __name__ == "__main__":
    unittest.main()
