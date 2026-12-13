"""Katalog urządzeń z contracts/api.md (§3.1, §4.1), zakres fazy 2 ([F2])."""
from __future__ import annotations

from dataclasses import dataclass, field

INDOOR_ZONES = ["living", "kitchen", "bedroom", "bathroom", "hallway"]
ZONES = INDOOR_ZONES + ["outdoor"]


@dataclass(frozen=True)
class Sensor:
    device_id: str
    zone: str
    sensor_type: str
    period_s: float | None  # okres publikacji (czas symulowany); None = tylko zdarzenia
    qos: int
    retained: bool
    lo: float | None = None
    hi: float | None = None
    resolution: float | None = None
    unit: str | None = None


def _temp(zone, outdoor=False):
    return Sensor(f"temp.{zone}.01", zone, "temperature", 30 if outdoor else 10, 0, False,
                  -30 if outdoor else -20, 50 if outdoor else 60, 0.1, "Cel")


SENSORS: dict[str, Sensor] = {}
for _s in (
    [_temp(z) for z in INDOOR_ZONES]
    + [_temp("outdoor", True)]
    + [Sensor(f"lux.{z}.01", z, "illuminance", 10, 0, False, 0, 83000, 1, "lx")
       for z in ["living", "kitchen", "bedroom", "hallway"]]
    + [Sensor(f"pir.{z}.01", z, "motion", 2, 1, False) for z in INDOOR_ZONES]
    + [Sensor(f"occ.{z}.01", z, "occupancy", 2, 1, True) for z in INDOOR_ZONES]
    + [Sensor("door.hallway.01", "hallway", "contact", 60, 1, True),
       Sensor("win.living.01", "living", "contact", 60, 1, True),
       Sensor("win.bedroom.01", "bedroom", "contact", 60, 1, True),
       Sensor("voice.hallway.01", "hallway", "voice_text", None, 1, False)]
):
    SENSORS[_s.device_id] = _s


@dataclass(frozen=True)
class Param:
    kind: str  # bool | int | number | enum | text
    lo: float | None = None
    hi: float | None = None
    step: float | None = None
    choices: tuple = ()


@dataclass(frozen=True)
class Actuator:
    device_id: str
    zone: str
    actuator_type: str
    params: dict = field(default_factory=dict)
    retained: bool = True


LIGHT_FULL = {
    "on": Param("bool"),
    "brightness": Param("int", 0, 100, 1),
    "color_temp": Param("int", 2200, 6500, 50),
}
LIGHT_SIMPLE = {"on": Param("bool"), "brightness": Param("int", 0, 100, 1)}
THERMOSTAT = {
    "mode": Param("enum", choices=("off", "heat", "auto")),
    "setpoint_c": Param("number", 10, 30, 0.5),
}
VALVE = {"position": Param("int", 0, 100, 1)}
SPEAKER = {"say": Param("text", 1, 300), "lang": Param("enum", choices=("pl", "en"))}

ACTUATORS: dict[str, Actuator] = {}
for _a in (
    [Actuator("light.living.01", "living", "light", LIGHT_FULL),
     Actuator("light.living.02", "living", "light", LIGHT_FULL),
     Actuator("light.kitchen.01", "kitchen", "light", LIGHT_FULL),
     Actuator("light.bedroom.01", "bedroom", "light", LIGHT_FULL),
     Actuator("light.bathroom.01", "bathroom", "light", LIGHT_SIMPLE),
     Actuator("light.hallway.01", "hallway", "light", LIGHT_SIMPLE)]
    + [Actuator(f"th.{z}.01", z, "thermostat", THERMOSTAT) for z in ["living", "bedroom", "bathroom", "hallway"]]
    + [Actuator(f"valve.{z}.01", z, "valve", VALVE) for z in ["living", "bedroom", "bathroom", "hallway"]]
    + [Actuator("speaker.hallway.01", "hallway", "speaker", SPEAKER, retained=False)]
):
    ACTUATORS[_a.device_id] = _a

# Urządzenia z kontraktu, które istnieją, ale w fazie 2 nie są symulowane (dochodzą w F3).
F3_SENSORS = ["hum.living.01", "hum.bedroom.01", "hum.bathroom.01", "pwr.living.01",
              "pwr.kitchen.01", "co2.living.01"]
F3_ACTUATORS = ["hvac.kitchen.01"]
