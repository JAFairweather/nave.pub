"""MQTT -> dashboard bridge for the Esterones pump house.

The LOGO! 8.4 publishes its own JSON to the broker (Mosquitto, same box). This process
subscribes, keeps the latest value of every tag, and posts samples to the telemetry API's
/api/ingest in the same shape the old Raspberry Pi poller used, so the dashboard and its
run-time accounting work unchanged.

  - a sample is sent at once whenever a digital tag (I/Q/M/NI/NQ/V bit) changes,
  - and a snapshot every HEARTBEAT_S seconds,
  - each sample carries _ok = 1 if the source in OK_SOURCE has spoken within STALE_S.

LOGO payload ("LOGO! Web Server format" or the 8.4 decimal format), for example:
  {"state":{"reported":{"Q1":{"desc":"Q-bit-1-1","value":[1]},"AI1":{"desc":"AI-word-1-1","value":[412]}}}}
The tag name comes from desc when it can be parsed ("Q-bit-1-1" -> Q1, "V-bit-0.0-1" -> V0.0,
"VW-word-74-1" or "V-word-74-1" -> VW74), otherwise from the key the installer typed.

Shelly Gen2 (later, optional): <prefix>/status/em1:0 etc. are mapped to SH_<component>_<field>.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request

import paho.mqtt.client as mqtt

log = logging.getLogger("bridge")

MQTT_HOST = os.environ.get("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER", "pump-bridge")
MQTT_PASS = os.environ.get("MQTT_PASS", "")
LOGO_TOPIC = os.environ.get("LOGO_TOPIC", "esterones/logo/#")
SHELLY_TOPIC = os.environ.get("SHELLY_TOPIC", "esterones/shelly/#")
INGEST_URL = os.environ.get("INGEST_URL", "http://pump-api:8080/api/ingest")
INGEST_TOKEN = os.environ.get("INGEST_TOKEN", "")
SITE = os.environ.get("SITE", "esterones-pump-house")
OK_SOURCE = os.environ.get("OK_SOURCE", "logo")  # logo | shelly | any
STALE_S = float(os.environ.get("STALE_S", "180"))
HEARTBEAT_S = float(os.environ.get("HEARTBEAT_S", "60"))
HEX_VALUES = os.environ.get("LOGO_HEX", "0") == "1"  # old web-server format sends hex strings

DESC_RE = re.compile(r"^(?P<area>[A-Z]+)-(?P<kind>bit|byte|word|dword)-(?P<addr>[\d.]+)-\d+$", re.I)
DIGITAL = re.compile(r"^(I|Q|M|NI|NQ)\d+$|^V\d+\.\d+$")


def tag_from_desc(desc: str | None) -> str | None:
    m = DESC_RE.match(desc or "")
    if not m:
        return None
    area, kind, addr = m["area"].upper(), m["kind"].lower(), m["addr"]
    if area in ("V", "VB", "VW", "VD"):
        if kind == "bit":
            return f"V{addr}"
        return {"byte": "VB", "word": "VW", "dword": "VD"}[kind] + addr
    return f"{area}{addr}"


def _num(x):
    if isinstance(x, bool):
        return int(x)
    if isinstance(x, (int, float)):
        return x
    if isinstance(x, str):
        s = x.strip()
        try:
            if HEX_VALUES or s.lower().startswith("0x"):
                return int(s, 16)
            return float(s) if "." in s else int(s)
        except ValueError:
            return None
    return None


def parse_logo(payload: bytes) -> dict:
    """Return {tag: number} from one LOGO message. Unknown shapes give {}."""
    try:
        obj = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return {}
    if isinstance(obj, dict) and isinstance(obj.get("state"), dict):
        obj = obj["state"]
    if isinstance(obj, dict) and isinstance(obj.get("reported"), dict):
        obj = obj["reported"]
    if not isinstance(obj, dict):
        return {}
    out = {}
    for key, item in obj.items():
        desc = None
        val = item
        if isinstance(item, dict):
            desc = item.get("desc")
            val = item.get("value")
        if isinstance(val, list):
            if not val:
                continue
            val = val[0]
        n = _num(val)
        if n is None:
            continue
        out[tag_from_desc(desc) or str(key)] = n
    return out


def parse_shelly(topic: str, payload: bytes) -> dict:
    """Shelly Gen2 status topics and NotifyStatus events -> {SH_<comp>_<field>: number}."""
    try:
        obj = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return {}
    comps = {}
    if "/status/" in topic and isinstance(obj, dict):
        comps[topic.rsplit("/status/", 1)[1]] = obj
    elif topic.endswith("/events/rpc") and isinstance(obj, dict) and obj.get("method") == "NotifyStatus":
        comps = {k: v for k, v in (obj.get("params") or {}).items() if isinstance(v, dict)}
    out = {}
    for comp, fields in comps.items():
        name = comp.replace(":", "")
        for f, v in fields.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and f not in ("id", "ts"):
                out[f"SH_{name}_{f}"] = v
            elif isinstance(v, dict) and f in ("aenergy",) and isinstance(v.get("total"), (int, float)):
                out[f"SH_{name}_energy_wh"] = v["total"]
    return out


class Bridge:
    def __init__(self, post=None, now=time.time):
        self.values: dict = {}
        self.seen = {"logo": 0.0, "shelly": 0.0}
        self.queue: list[dict] = []
        self.last_ts = 0.0
        self.lock = threading.Lock()
        self.now = now
        self.post = post or self._post

    def ok(self) -> int:
        t = self.now()
        fresh = {k: (t - v) < STALE_S for k, v in self.seen.items()}
        return int(any(fresh.values()) if OK_SOURCE == "any" else fresh.get(OK_SOURCE, False))

    def sample(self):
        ts = round(max(self.now(), self.last_ts + 0.001), 3)
        self.last_ts = ts
        self.queue.append({"ts": ts, "v": dict(self.values, _ok=self.ok())})
        if len(self.queue) > 20000:  # API down for ~2 weeks: drop oldest
            del self.queue[: len(self.queue) - 20000]

    def on_values(self, source: str, vals: dict):
        if not vals:
            return
        with self.lock:
            was_ok = self.ok()
            self.seen[source] = self.now()
            changed = any(DIGITAL.match(k) and self.values.get(k) != v for k, v in vals.items())
            self.values.update(vals)
            if changed or was_ok != self.ok():
                self.sample()

    def tick(self):
        with self.lock:
            if self.values or any(self.seen.values()):
                self.sample()

    def flush(self):
        with self.lock:
            batch, self.queue = self.queue[:500], self.queue[500:]
        if not batch:
            return
        try:
            self.post(batch)
        except Exception as e:  # keep for the next try, oldest first
            log.warning("ingest failed (%s); %d samples kept", e, len(batch))
            with self.lock:
                self.queue[:0] = batch

    def _post(self, batch):
        body = json.dumps({"site": SITE, "poller": "mqtt-bridge", "samples": batch}).encode()
        req = urllib.request.Request(INGEST_URL, data=body, method="POST", headers={
            "content-type": "application/json", "authorization": f"Bearer {INGEST_TOKEN}"})
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    br = Bridge()
    logo_prefix = LOGO_TOPIC.rstrip("#").rstrip("/")

    def on_connect(c, userdata, flags, reason, props=None):
        log.info("connected to %s:%s (%s)", MQTT_HOST, MQTT_PORT, reason)
        c.subscribe([(LOGO_TOPIC, 1), (SHELLY_TOPIC, 0)])

    def on_message(c, userdata, msg):
        if msg.topic.startswith(logo_prefix):
            vals = parse_logo(msg.payload)
            if not vals:
                log.warning("unparsed LOGO message on %s: %.200r", msg.topic, msg.payload)
            br.on_values("logo", vals)
        else:
            br.on_values("shelly", parse_shelly(msg.topic, msg.payload))

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="pump-bridge")
    c.username_pw_set(MQTT_USER, MQTT_PASS)
    c.on_connect = on_connect
    c.on_message = on_message
    c.reconnect_delay_set(1, 60)
    c.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
    c.loop_start()
    nxt = time.time() + HEARTBEAT_S
    while True:
        time.sleep(2)
        if time.time() >= nxt:
            br.tick()
            nxt += HEARTBEAT_S
        br.flush()


if __name__ == "__main__":
    main()
