#!/usr/bin/env python3
"""Authenticated HTTP /pub bridge: OwnTracks phone -> local Recorder + Mosquitto."""

import base64
import hmac
import json
import re
import socket
import struct
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

OPTIONS_PATH = Path("/data/options.json")
RECORDER_URL = "http://127.0.0.1:8083/pub"
SAFE_ID = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

MODE_SIGNIFICANT = 1
MODE_MOVE = 2
SIGNIFICANT_CFG = {
    "_type": "configuration",
    "monitoring": MODE_SIGNIFICANT,
    "locatorInterval": 120,
    "locatorDisplacement": 50,
}
MOVE_CFG = {
    "_type": "configuration",
    "monitoring": MODE_MOVE,
    "moveModeLocatorInterval": 2,
    "locatorInterval": 5,
    "locatorDisplacement": 15,
}
DRIVE_VEL_KMH = 18.0      # ~5 m/s (~11 mph) triggers Move mode
STOP_VEL_KMH = 5.0        # ~3 mph counts as stopped
STOP_SETTLE_SECONDS = 180 # 3 min stopped -> drop back to Significant
BACKFILL_SECONDS = 300    # ignore delayed points for live mode switching

_mode_lock = threading.Lock()
_device_state: dict[tuple[str, str], dict] = {}


def _maybe_mode_cmd(user: str, device: str, body: bytes) -> dict | None:
    """Return an OwnTracks setConfiguration cmd if the phone should switch modes."""
    try:
        msg = json.loads(body.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(msg, dict):
        return None

    mtype = msg.get("_type")
    now = time.time()
    tst = msg.get("tst")
    if isinstance(tst, (int, float)) and (now - float(tst)) > BACKFILL_SECONDS:
        return None

    key = (user, device)
    with _mode_lock:
        st = _device_state.setdefault(key, {"mode": None, "last_moving": 0.0})
        cur = st["mode"]
        target = None

        if mtype == "transition" and msg.get("event") == "leave":
            st["last_moving"] = now
            if cur != MODE_MOVE:
                target = MODE_MOVE
        elif mtype == "location":
            vel = msg.get("vel")
            vel_f = float(vel) if isinstance(vel, (int, float)) else 0.0
            if vel_f >= DRIVE_VEL_KMH:
                st["last_moving"] = now
                if cur != MODE_MOVE:
                    target = MODE_MOVE
            elif cur == MODE_MOVE and vel_f < STOP_VEL_KMH:
                if (now - st["last_moving"]) >= STOP_SETTLE_SECONDS:
                    target = MODE_SIGNIFICANT

        if target is None:
            return None
        st["mode"] = target

    cfg = MOVE_CFG if target == MODE_MOVE else SIGNIFICANT_CFG
    return {"_type": "cmd", "action": "setConfiguration", "configuration": cfg}


def _append_cmd(resp_body: bytes, cmd: dict) -> bytes:
    """Append a command dict to the OwnTracks HTTP JSON array response."""
    try:
        parsed = json.loads(resp_body.decode("utf-8")) if resp_body else []
        if not isinstance(parsed, list):
            parsed = []
    except Exception:
        parsed = []
    parsed.append(cmd)
    return json.dumps(parsed).encode("utf-8")


def load_options() -> dict:
    return json.loads(OPTIONS_PATH.read_text(encoding="utf-8"))


def _mqtt_remaining_length(length: int) -> bytes:
    out = bytearray()
    while True:
        byte = length % 128
        length //= 128
        if length > 0:
            byte |= 0x80
        out.append(byte)
        if length == 0:
            break
    return bytes(out)


def _mqtt_str(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("!H", len(raw)) + raw


def mqtt_publish(host: str, port: int, user: str, password: str, topic: str, payload: bytes) -> None:
    """Send one MQTT 3.1.1 QoS 0 PUBLISH packet and disconnect."""
    # Unique client id per publish: a fixed id makes concurrent POSTs kick each other off the broker.
    client_id = f"owntracks-bridge-{uuid.uuid4().hex[:12]}"
    flags = 0x02  # Clean session
    payload_connect = _mqtt_str(client_id)
    if user:
        flags |= 0x80
        payload_connect += _mqtt_str(user)
        if password:
            flags |= 0x40
            payload_connect += _mqtt_str(password)

    var_header = _mqtt_str("MQTT") + bytes([0x04, flags]) + struct.pack("!H", 30)
    body = var_header + payload_connect
    connect_pkt = bytes([0x10]) + _mqtt_remaining_length(len(body)) + body

    pub_body = _mqtt_str(topic) + payload
    pub_pkt = bytes([0x30]) + _mqtt_remaining_length(len(pub_body)) + pub_body
    disc_pkt = bytes([0xE0, 0x00])

    with socket.create_connection((host, port), timeout=5) as sock:
        sock.sendall(connect_pkt)
        connack = sock.recv(4)
        if len(connack) < 4 or connack[0] != 0x20 or connack[3] != 0x00:
            raise RuntimeError(f"MQTT CONNACK rejected: {connack!r}")
        sock.sendall(pub_pkt)
        sock.sendall(disc_pkt)


class BridgeHandler(BaseHTTPRequestHandler):
    opts: dict = {}

    def _check_auth(self) -> str | None:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Basic "):
            return None
        try:
            decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
            username, password = decoded.split(":", 1)
        except Exception:
            return None

        for entry in self.opts.get("users") or []:
            u = entry.get("username", "")
            p = entry.get("password", "")
            if u and p and hmac.compare_digest(username, u) and hmac.compare_digest(password, p):
                return u.lower()
        return None

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/pub":
            self.send_error(404)
            return

        user = self._check_auth()
        if not user:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="OwnTracks"')
            self.end_headers()
            return

        qs = urllib.parse.parse_qs(parsed.query)
        device = (
            self.headers.get("X-Limit-D")
            or (qs.get("d") or [""])[0]
            or "phone"
        ).strip().lower()
        if not SAFE_ID.match(device):
            self.send_error(400, "Invalid device id")
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 262144:
            self.send_error(400, "Invalid payload size")
            return
        body = self.rfile.read(length)

        # 1. Forward to local OwnTracks Recorder (stores real tst timestamp)
        req = urllib.request.Request(
            RECORDER_URL,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Limit-U": user,
                "X-Limit-D": device,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                resp_body = resp.read()
                resp_code = resp.status
        except Exception as err:
            self.log_error("Recorder forward failed: %s", err)
            self.send_error(502, "Recorder unavailable")
            return

        # 2. Publish to local Mosquitto under isolated topic owntracks/<user>/<device>
        topic = f"owntracks/{user}/{device}"
        try:
            mqtt_publish(
                self.opts.get("mqtt_host", "core-mosquitto"),
                int(self.opts.get("mqtt_port", 1883)),
                self.opts.get("mqtt_user", ""),
                self.opts.get("mqtt_password", ""),
                topic,
                body,
            )
        except Exception as err:
            # Non-2xx tells OwnTracks to keep the point queued and retry.
            # A 200 here would drop it from the phone while HA never receives it.
            self.log_error("MQTT publish failed for %s: %s", topic, err)
            self.send_error(502, "MQTT publish failed")
            return

        cmd = _maybe_mode_cmd(user, device, body)
        if cmd is not None:
            resp_body = _append_cmd(resp_body, cmd)

        self.send_response(resp_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp_body)))
        self.end_headers()
        self.wfile.write(resp_body)

    def log_message(self, fmt: str, *args) -> None:
        print(f"[bridge] {self.address_string()} - {fmt % args}", flush=True)


def main() -> None:
    BridgeHandler.opts = load_options()
    server = ThreadingHTTPServer(("0.0.0.0", 8084), BridgeHandler)
    print("[bridge] listening on 0.0.0.0:8084", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
