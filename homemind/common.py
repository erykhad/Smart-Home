"""Wspólne narzędzia: koperta JSON, tematy MQTT, czas, połączenie z brokerem."""
from __future__ import annotations

import json
import os
import random
import socket
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import paho.mqtt.client as mqtt

from . import SCHEMA


# --------------------------------------------------------------------------- czas

def iso(dt: datetime) -> str:
    """Czas UTC w formacie kontraktu: YYYY-MM-DDTHH:MM:SS.mmmZ."""
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def parse_iso(s: str) -> datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def wall_now() -> str:
    return iso(datetime.now(timezone.utc))


# --------------------------------------------------------------------------- tematy

def prefix(house_id: str) -> str:
    return f"homemind/v1/{house_id}"


def sensor_topic(house_id: str, zone: str, sensor_type: str, device_id: str) -> str:
    return f"{prefix(house_id)}/sensors/{zone}/{sensor_type}/{device_id}"


def actuator_topic(house_id: str, zone: str, actuator_type: str, device_id: str, kind: str) -> str:
    return f"{prefix(house_id)}/actuators/{zone}/{actuator_type}/{device_id}/{kind}"


# --------------------------------------------------------------------------- koperta

class IdGen:
    """Generator UUID v4. Z seedem daje powtarzalne identyfikatory (symulator)."""

    def __init__(self, seed: Any | None = None):
        self._rng = random.Random(f"{seed}:ids") if seed is not None else None

    def __call__(self) -> str:
        if self._rng is None:
            return str(uuid.uuid4())
        return str(uuid.UUID(int=self._rng.getrandbits(128), version=4))


def envelope(
    *,
    ts: str,
    source_kind: str,
    source_id: str,
    zone_id: str | None,
    house_id: str,
    msg_id: str,
    corr_id: str | None = None,
    **fields: Any,
) -> dict:
    msg = {
        "schema": SCHEMA,
        "msg_id": msg_id,
        "ts": ts,
        "corr_id": corr_id,
        "source": {"kind": source_kind, "id": source_id},
        "zone_id": zone_id,
        "house_id": house_id,
    }
    msg.update(fields)
    return msg


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


# --------------------------------------------------------------------------- MQTT

def make_client(client_id: str, role: str) -> mqtt.Client:
    """Tworzy klienta MQTT. Dane logowania z env: HM_MQTT_USER_<ROLE> / HM_MQTT_PASS_<ROLE>
    albo wspólne HM_MQTT_USER / HM_MQTT_PASS. Bez nich łączy się anonimowo."""
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, protocol=mqtt.MQTTv311)
    user = os.environ.get(f"HM_MQTT_USER_{role.upper()}", os.environ.get("HM_MQTT_USER"))
    pwd = os.environ.get(f"HM_MQTT_PASS_{role.upper()}", os.environ.get("HM_MQTT_PASS"))
    if user is None and os.environ.get("HM_MQTT_AUTH", "1") == "1":
        # domyślne konta demonstracyjne z mosquitto/passwd.plain (rola = użytkownik)
        user, pwd = role, f"{role}-demo"
    if user:
        c.username_pw_set(user, pwd)
    def _nodelay(client, userdata, sock):
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except (OSError, AttributeError):
            pass
    c.on_socket_open = _nodelay  # małe wiadomości bez opóźnienia Nagle'a (lockstep)
    c.max_inflight_messages_set(0)  # brak limitu -> zachowana kolejność publikacji
    c.max_queued_messages_set(0)
    return c


def broker_from_env(host: str | None = None, port: int | None = None) -> tuple[str, int]:
    return (
        host or os.environ.get("HM_MQTT_HOST", "localhost"),
        int(port or os.environ.get("HM_MQTT_PORT", "1883")),
    )


def add_seconds(dt: datetime, s: float) -> datetime:
    return dt + timedelta(seconds=s)


def connect_retry(client: mqtt.Client, host: str, port: int, attempts: int = 60, log=None):
    """Łączy z brokerem, ponawiając (np. gdy kontener brokera jeszcze startuje)."""
    import time
    for i in range(attempts):
        try:
            client.connect(host, port, keepalive=30)
            return
        except OSError as e:
            if log:
                log.warning("broker %s:%s niedostępny (%s), ponawiam…", host, port, e)
            time.sleep(1.0)
    raise ConnectionError(f"brak połączenia z brokerem {host}:{port}")
