"""Wizualizator HomeMind: świat na żywo, decyzje i rozmowy agentów wariantu A (faza 3).

Serwer (stdlib + paho) przekazuje wiadomości MQTT do przeglądarki przez Server-Sent Events.
Operator może wyłącznie publikować na `sim/control` i `sim/faults` (kontrakt §10) —
wizualizator nigdy nie wysyła /cmd.

Uruchomienie: python -m homemind.viz --port 8080   ->  http://localhost:8080
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import signal
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ..common import IdGen, broker_from_env, connect_retry, dumps, envelope, iso, make_client, prefix

log = logging.getLogger("viz")
STATIC = os.path.join(os.path.dirname(__file__), "static")


class Hub:
    """Ostatnia wiadomość na temat (dla nowych przeglądarek) + rozgłaszanie do klientów SSE."""

    def __init__(self):
        self.lock = threading.Lock()
        self.last: dict[str, str] = {}
        self.clients: list[queue.Queue] = []

    def push(self, topic: str, payload: bytes):
        try:
            data = json.loads(payload)
        except Exception:
            data = {"_raw": payload.decode("utf-8", "replace")[:300]}
        line = json.dumps({"topic": topic, "msg": data}, ensure_ascii=False)
        with self.lock:
            # nie cache'ujemy strumieni zdarzeń (tylko stan)
            transient = "/agents/" in topic and "/agents/heartbeat/" not in topic
            if not (topic.endswith("/cmd") or "/sim/events" in topic or transient):
                self.last[topic] = line
            for q in list(self.clients):
                try:
                    q.put_nowait(line)
                except queue.Full:
                    pass

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=5000)
        with self.lock:
            for line in self.last.values():
                q.put_nowait(line)
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)


def make_handler(hub: Hub, mqtt_client, house: str):
    pfx = prefix(house)
    ids = IdGen()

    def publish_op(topic_suffix: str, fields: dict):
        msg = envelope(ts=iso(datetime.now(timezone.utc)), source_kind="viz", source_id="viz.operator",
                       zone_id=None, house_id=house, msg_id=ids(), **fields)
        mqtt_client.publish(f"{pfx}/{topic_suffix}", dumps(msg), qos=1)
        return msg

    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _send(self, code, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                with open(os.path.join(STATIC, "index.html"), "rb") as fh:
                    return self._send(200, fh.read(), "text/html; charset=utf-8")
            if self.path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                q = hub.subscribe()
                try:
                    while True:
                        try:
                            line = q.get(timeout=10)
                            self.wfile.write(f"data: {line}\n\n".encode("utf-8"))
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    hub.unsubscribe(q)
                return
            self._send(404, b'{"error":"not found"}')

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._send(400, b'{"error":"bad json"}')
            if self.path == "/api/fault":
                fields = {"active": bool(body.get("active")), "fault_type": body.get("fault_type"),
                          "device_ids": body.get("device_ids") or [], "params": body.get("params") or {}}
                msg = publish_op("sim/faults", fields)
            elif self.path == "/api/control":
                fields = {"command": body.get("command")}
                for k in ("seed", "speed", "run_id", "scenario_id", "variant"):
                    if body.get(k) not in (None, ""):
                        fields[k] = body[k]
                msg = publish_op("sim/control", fields)
            else:
                return self._send(404, b'{"error":"not found"}')
            self._send(200, dumps({"published": msg}).encode("utf-8"))

    return H


def main(argv=None):
    ap = argparse.ArgumentParser(description="Wizualizator HomeMind (faza 3)")
    ap.add_argument("--house", default="h1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("HM_VIZ_PORT", "8080")))
    ap.add_argument("--bind", default=os.environ.get("HM_VIZ_BIND", "127.0.0.1"))
    ap.add_argument("--mqtt-host")
    ap.add_argument("--mqtt-port", type=int)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    hub = Hub()
    c = make_client(f"viz-{os.getpid()}", "viz")
    c.on_connect = lambda cl, u, f, rc, p=None: cl.subscribe(f"{prefix(a.house)}/#", qos=0)
    # agents/ack (potwierdzenia rundy lockstep) to szum dla człowieka — nie przesyłamy do przeglądarki
    c.on_message = lambda cl, u, m: None if "/agents/ack/" in m.topic else hub.push(m.topic, m.payload)
    host, port = broker_from_env(a.mqtt_host, a.mqtt_port)
    connect_retry(c, host, port, log=log)
    c.loop_start()
    srv = ThreadingHTTPServer((a.bind, a.port), make_handler(hub, c, a.house))
    srv.daemon_threads = True
    log.info("wizualizator: http://%s:%d  (MQTT %s:%d)", "localhost" if a.bind in ("0.0.0.0", "127.0.0.1") else a.bind,
             a.port, host, port)
    def _stop(signum, frame):  # docker compose stop: bez tego PID 1 czeka na SIGKILL
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _stop)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
