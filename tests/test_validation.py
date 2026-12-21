"""Testy walidacji poleceń symulatora: python -m unittest discover -s tests"""
import json
import unittest
from datetime import datetime, timezone

from homemind.validation import validate_cmd

NOW = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)
T = "homemind/v1/h1/actuators/{z}/{t}/{d}/cmd"


def cmd(dev="th.living.01", zone="living", typ="thermostat", params=None, **over):
    m = {"schema": "homemind.v1", "msg_id": "00000000-0000-4000-8000-000000000001",
         "ts": "2026-12-07T06:00:00.000Z", "corr_id": None, "source": {"kind": "agent", "id": "agent.test"},
         "zone_id": zone, "house_id": "h1", "actuator_type": typ, "device_id": dev,
         "params": params if params is not None else {"mode": "heat", "setpoint_c": 21.0}}
    m.update(over)
    return T.format(z=zone, t=typ, d=dev), json.dumps(m).encode()


class TestValidation(unittest.TestCase):
    def check(self, topic, payload, reason):
        r = validate_cmd(topic, payload, "h1", NOW)
        self.assertEqual(r.reason, reason, r.detail)
        self.assertEqual(r.ok, reason is None)

    def test_ok(self):
        self.check(*cmd(), None)
        self.check(*cmd("light.living.01", "living", "light", {"on": True, "brightness": 35, "color_temp": 2700}), None)
        self.check(*cmd("valve.bedroom.01", "bedroom", "valve", {"position": 40}), None)

    def test_bad_json(self):
        self.check(T.format(z="living", t="thermostat", d="th.living.01"), b'{"schema": "homemind.v1", "params": {', "invalid_json")
        self.check(T.format(z="living", t="thermostat", d="th.living.01"), b"[1,2]", "invalid_json")

    def test_unknown_device(self):
        self.check(*cmd("light.living.99", "living", "light", {"on": True}), "unknown_device")
        self.check(*cmd("hvac.kitchen.01", "kitchen", "hvac", {"mode": "fan"}), "unknown_device")  # [F3]

    def test_range_and_step(self):
        self.check(*cmd(params={"setpoint_c": 35.0}), "range_violation")
        self.check(*cmd(params={"setpoint_c": 21.3}), "step_violation")
        self.check(*cmd("light.living.01", "living", "light", {"brightness": 101}), "range_violation")
        self.check(*cmd("light.living.01", "living", "light", {"color_temp": 2725}), "step_violation")

    def test_types_and_params(self):
        self.check(*cmd(params={"mode": "turbo"}), "invalid_value")
        self.check(*cmd("light.living.01", "living", "light", {"on": 1}), "invalid_value")
        self.check(*cmd(params={"fan": 50}), "unsupported_param")
        self.check(*cmd("light.bathroom.01", "bathroom", "light", {"color_temp": 3000}), "unsupported_param")
        self.check(*cmd(params={}), "schema_violation")

    def test_envelope(self):
        self.check(*cmd(schema="homemind.v2"), "schema_violation")
        self.check(*cmd(house_id="h2"), "house_mismatch")
        self.check(*cmd(source={"kind": "sensor", "id": "x"}), "unauthorized_source")
        self.check(*cmd(device_id="th.bedroom.01"), "topic_mismatch")
        self.check(*cmd(deadline_ts="2026-12-07T05:59:59.000Z"), "deadline_expired")
        t, p = cmd()
        m = json.loads(p); del m["msg_id"]
        self.check(t, json.dumps(m).encode(), "schema_violation")


if __name__ == "__main__":
    unittest.main()


class TestValidationFaza3(unittest.TestCase):
    """Faza 3: pole `field`, kolejność walidacji (format i zakres przed świeżością), stale_command."""

    def test_field_names_the_problem(self):
        r = validate_cmd(*cmd(params={"setpoint_c": 35.0}), "h1", NOW)
        self.assertEqual((r.reason, r.field), ("range_violation", "params.setpoint_c"))
        self.assertTrue(r.detail.startswith("setpoint_c=35.0"))
        t, p = cmd()
        m = json.loads(p); del m["msg_id"]
        r = validate_cmd(t, json.dumps(m).encode(), "h1", NOW)
        self.assertEqual((r.reason, r.field), ("schema_violation", "msg_id"))
        r = validate_cmd(*cmd(params={"fan": 1}), "h1", NOW)
        self.assertEqual(r.field, "params.fan")

    def test_stale_command(self):
        old = "2026-12-07T05:59:00.000Z"   # 60 s przed NOW
        r = validate_cmd(*cmd(ts=old), "h1", NOW, max_age_s=30)
        self.assertEqual((r.reason, r.field), ("stale_command", "ts"))
        r = validate_cmd(*cmd(basis_ts=old), "h1", NOW, max_age_s=30)
        self.assertEqual((r.reason, r.field), ("stale_command", "basis_ts"))
        self.assertTrue(validate_cmd(*cmd(basis_ts="2026-12-07T05:59:40.000Z"), "h1", NOW, max_age_s=30).ok)
        self.assertTrue(validate_cmd(*cmd(ts=old), "h1", NOW, max_age_s=0).ok)   # 0 = wyłączone

    def test_values_checked_before_freshness(self):
        # błędna wartość w przeterminowanej komendzie: powód opisuje błąd komendy, nie jej wiek
        r = validate_cmd(*cmd(params={"setpoint_c": 35.0}, ts="2026-12-07T05:00:00.000Z",
                              deadline_ts="2026-12-07T05:00:01.000Z"), "h1", NOW, max_age_s=30)
        self.assertEqual(r.reason, "range_violation")
