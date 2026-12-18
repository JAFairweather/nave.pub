"""Pump telemetry server: ingest from the pump-house poller, store in SQLite, serve API + dashboard.

Storage
  raw      one row per sample exactly as the poller sent it (JSON). ~1.5 MB/day. Source of truth.
  minutes  per-minute accounting derived at ingest: seconds with a good LOGO read, seconds pump on.
  runs     pump runs (start, end) derived at ingest.
Meaning (which tag is the pump, labels, scaling) comes from tags.yaml and is applied at query
time, so relabelling never touches stored data. If the pump tag changes, POST /api/admin/recompute.
"""
from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import logging
import os
import sqlite3
import threading
import time
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

log = logging.getLogger("pump")
HERE = Path(__file__).parent
DB_PATH = os.environ.get("DB_PATH", "/data/pump.db")
TAGS_PATH = os.environ.get("TAGS_PATH", str(HERE.parent / "tags.yaml"))
INGEST_TOKEN = os.environ.get("INGEST_TOKEN", "")
GAP_LIMIT_S = float(os.environ.get("GAP_LIMIT_S", "200"))  # > snapshot interval + slack

_lock = threading.Lock()
_db: sqlite3.Connection | None = None
_cfg_cache: tuple[float, dict] = (0.0, {})


# ---------------------------------------------------------------- config
def cfg() -> dict:
    global _cfg_cache
    mtime = os.path.getmtime(TAGS_PATH)
    if mtime != _cfg_cache[0]:
        _cfg_cache = (mtime, yaml.safe_load(open(TAGS_PATH)) or {})
    return _cfg_cache[1]


def tz() -> ZoneInfo:
    return ZoneInfo(cfg().get("timezone", "America/Costa_Rica"))


def pump_on(v: dict) -> int | None:
    p = cfg().get("pump", {})
    val = v.get(p.get("tag", "Q1"))
    if val is None:
        return None
    return int(float(val) > float(p.get("on_above", 0.5)))


def scale(tag: str, raw):
    if raw is None:
        return None
    t = (cfg().get("tags") or {}).get(tag) or {}
    return raw * float(t.get("scale", 1)) + float(t.get("offset", 0))


# ---------------------------------------------------------------- database
def db() -> sqlite3.Connection:
    global _db
    if _db is None:
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        _db = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
        _db.execute("PRAGMA journal_mode=WAL")
        _db.executescript(
            """
            CREATE TABLE IF NOT EXISTS raw (site TEXT, ts REAL, body TEXT, PRIMARY KEY (site, ts)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS minutes (site TEXT, minute INTEGER, ok_s REAL DEFAULT 0, on_s REAL DEFAULT 0,
                PRIMARY KEY (site, minute)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS runs (site TEXT, start_ts REAL, end_ts REAL, end_known INTEGER DEFAULT 1,
                PRIMARY KEY (site, start_ts)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS state (site TEXT PRIMARY KEY, body TEXT);
            """
        )
    return _db


def _credit(c, site, t0, t1, ok, on):
    """Spread the interval [t0, t1) over minute buckets."""
    t = t0
    while t < t1:
        m = int(t // 60)
        end = min(t1, (m + 1) * 60)
        d = end - t
        c.execute(
            "INSERT INTO minutes (site, minute, ok_s, on_s) VALUES (?,?,?,?) "
            "ON CONFLICT (site, minute) DO UPDATE SET ok_s = ok_s + excluded.ok_s, on_s = on_s + excluded.on_s",
            (site, m, d if ok else 0, d if (ok and on) else 0),
        )
        t = end


def _account(c, site, st: dict, ts: float, v: dict):
    """Advance the derived state machine by one sample. st holds the previous sample."""
    ok = int(v.get("_ok", 1))
    on = pump_on(v) if ok else None
    if st.get("ts") is not None and ts > st["ts"]:
        dt = ts - st["ts"]
        if dt <= GAP_LIMIT_S:
            _credit(c, site, st["ts"], ts, st["ok"], st.get("on"))
        if st.get("on") == 1 and (on != 1 or dt > GAP_LIMIT_S):
            # Run ended. Without a data gap we know it ran until this sample; end_known says whether
            # we actually saw it stop (vs. the LOGO going silent or the link dropping).
            known = on == 0 and dt <= GAP_LIMIT_S
            c.execute(
                "UPDATE runs SET end_ts = ?, end_known = ? WHERE site = ? AND end_ts IS NULL",
                (ts if dt <= GAP_LIMIT_S else st["ts"], int(known), site),
            )
    if on == 1 and (st.get("on") != 1 or (st.get("ts") is not None and ts - st["ts"] > GAP_LIMIT_S)):
        c.execute("INSERT OR IGNORE INTO runs (site, start_ts, end_ts) VALUES (?,?,NULL)", (site, ts))
    if st.get("ts") is None or ts >= st["ts"]:
        st.update(ts=ts, ok=ok, on=on)


def _load_state(c, site) -> dict:
    row = c.execute("SELECT body FROM state WHERE site = ?", (site,)).fetchone()
    return json.loads(row[0]) if row else {}


def ingest_samples(site: str, samples: list[dict], received: float) -> int:
    n = 0
    with _lock:
        c = db()
        c.execute("BEGIN")
        try:
            st = _load_state(c, site)
            for s in sorted(samples, key=lambda s: s["ts"]):
                ts, v = float(s["ts"]), s.get("v") or {}
                if ts > received + 300:
                    continue  # clock wildly ahead; ignore
                cur = c.execute("INSERT OR IGNORE INTO raw (site, ts, body) VALUES (?,?,?)", (site, ts, json.dumps(v)))
                if cur.rowcount and (st.get("ts") is None or ts > st["ts"]):
                    _account(c, site, st, ts, v)
                    st["last_values"] = {**st.get("last_values", {}), **v} if v.get("_ok", 1) else st.get("last_values", {})
                    n += 1
            st["received"] = received
            c.execute("INSERT OR REPLACE INTO state (site, body) VALUES (?, ?)", (site, json.dumps(st)))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    return n


def recompute(site: str) -> int:
    with _lock:
        c = db()
        c.execute("BEGIN")
        c.execute("DELETE FROM minutes WHERE site = ?", (site,))
        c.execute("DELETE FROM runs WHERE site = ?", (site,))
        old = _load_state(c, site)
        st: dict = {"received": old.get("received")}
        n = 0
        for ts, body in c.execute("SELECT ts, body FROM raw WHERE site = ? ORDER BY ts", (site,)).fetchall():
            v = json.loads(body)
            _account(c, site, st, ts, v)
            if v.get("_ok", 1):
                st["last_values"] = {**st.get("last_values", {}), **v}
            n += 1
        c.execute("INSERT OR REPLACE INTO state (site, body) VALUES (?, ?)", (site, json.dumps(st)))
        c.execute("COMMIT")
    return n


# ---------------------------------------------------------------- alerts (optional, ntfy)
_alerted: dict[str, float] = {}


def _notify(key: str, msg: str):
    topic = (cfg().get("alerts") or {}).get("ntfy_topic")
    if not topic or time.time() - _alerted.get(key, 0) < 6 * 3600:
        return
    _alerted[key] = time.time()
    url = topic if topic.startswith("http") else f"https://ntfy.sh/{topic}"
    try:
        urllib.request.urlopen(urllib.request.Request(url, data=msg.encode(), method="POST"), timeout=10)
    except Exception as e:
        log.warning("ntfy failed: %s", e)


def check_alerts():
    a = cfg().get("alerts") or {}
    site = cfg().get("site", "site")
    st = _load_state(db(), site)
    if not st.get("ts"):
        return
    now = time.time()
    if now - st["ts"] > 60 * float(a.get("stale_minutes", 15)):
        _notify("stale", f"No data from the pump house for {int((now - st['ts']) / 60)} min (LTE, power, or Pi down).")
    elif not st.get("ok"):
        _notify("logo", "Pi is online but the LOGO! is not answering (brownout restart? cable?).")
    row = db().execute("SELECT start_ts FROM runs WHERE site = ? AND end_ts IS NULL", (site,)).fetchone()
    max_h = float(a.get("max_run_hours", 20))
    if row and (now - row[0]) / 3600 > max_h:
        _notify("longrun", f"Pump has run continuously for {(now - row[0]) / 3600:.1f} h.")


async def alert_loop():
    while True:
        try:
            await asyncio.to_thread(check_alerts)
        except Exception as e:
            log.warning("alert check failed: %s", e)
        await asyncio.sleep(60)


# ---------------------------------------------------------------- app
@asynccontextmanager
async def lifespan(app):
    db()
    task = asyncio.create_task(alert_loop())
    yield
    task.cancel()


app = FastAPI(title="Esterones pump telemetry", lifespan=lifespan)


def require_token(authorization: str = Header("")):
    if not INGEST_TOKEN or authorization != f"Bearer {INGEST_TOKEN}":
        raise HTTPException(401, "bad token")


@app.post("/api/ingest", dependencies=[Depends(require_token)])
async def ingest(request: Request):
    body = await request.body()
    if request.headers.get("content-encoding") == "gzip":
        body = gzip.decompress(body)
    try:
        payload = json.loads(body)
        site = str(payload["site"])
        samples = payload["samples"]
        assert isinstance(samples, list)
    except Exception:
        raise HTTPException(400, "bad payload")
    n = await asyncio.to_thread(ingest_samples, site, samples, time.time())
    return {"stored": n}


def _site(site: str | None) -> str:
    return site or cfg().get("site", "site")


@app.get("/api/config")
def get_config():
    c = cfg()
    return {k: c.get(k) for k in ("site", "timezone", "pump", "baseline_kwh_day", "tags", "charts")}


@app.get("/api/status")
def status(site: str | None = None):
    site = _site(site)
    st = _load_state(db(), site)
    vals = st.get("last_values", {})
    tags = cfg().get("tags") or {}
    run = db().execute("SELECT start_ts FROM runs WHERE site = ? AND end_ts IS NULL", (site,)).fetchone()
    last_stop = db().execute("SELECT MAX(end_ts) FROM runs WHERE site = ?", (site,)).fetchone()[0]
    return {
        "site": site,
        "now": time.time(),
        "last_sample_ts": st.get("ts"),
        "last_received": st.get("received"),
        "logo_ok": st.get("ok"),
        "pump_on": st.get("on"),
        "pump_since": run[0] if run else last_stop,
        "values": [
            {"tag": k, "raw": v, "value": scale(k, v), "label": (tags.get(k) or {}).get("label", ""),
             "unit": (tags.get(k) or {}).get("unit", "")}
            for k, v in sorted(vals.items(), key=lambda kv: _tag_order(kv[0]))
        ],
    }


def _tag_order(t: str):
    import re

    m = re.match(r"([A-Z_a-z]+)(\d*)", t)
    order = ["I", "Q", "M", "AI", "AQ", "AM", "VW"]
    p = m.group(1) if m else t
    return (order.index(p) if p in order else 99, p, int(m.group(2)) if m and m.group(2) else 0)


def _range(hours: float | None, start: float | None, end: float | None):
    end = end or time.time()
    start = start or end - 3600 * (hours or 24)
    return start, end


@app.get("/api/series")
def series(tags: str, hours: float | None = 24, start: float | None = None, end: float | None = None,
           points: int = Query(1500, le=10000), site: str | None = None):
    """Raw (scaled) values of each tag. Long ranges are averaged into `points` buckets."""
    site = _site(site)
    start, end = _range(hours, start, end)
    out = {}
    for tag in [t.strip() for t in tags.split(",") if t.strip()][:12]:
        path = f'$."{tag}"'
        bucket = max(1.0, (end - start) / points)
        rows = db().execute(
            "SELECT CAST(ts / ? AS INTEGER) * ? AS b, AVG(json_extract(body, ?)) FROM raw "
            "WHERE site = ? AND ts BETWEEN ? AND ? AND json_extract(body, ?) IS NOT NULL GROUP BY b ORDER BY b",
            (bucket, bucket, path, site, start, end, path),
        ).fetchall()
        out[tag] = [[b, scale(tag, v)] for b, v in rows]
    return {"start": start, "end": end, "series": out}


@app.get("/api/duty")
def duty(hours: float = 24 * 7, bucket_min: int = 60, site: str | None = None):
    """Per-bucket pump duty (fraction of known time the pump was on) and data coverage."""
    site = _site(site)
    end = time.time()
    m0 = int((end - hours * 3600) // 60)
    rows = db().execute(
        "SELECT (minute / ?) * ? AS b, SUM(ok_s), SUM(on_s) FROM minutes WHERE site = ? AND minute >= ? GROUP BY b ORDER BY b",
        (bucket_min, bucket_min, site, m0),
    ).fetchall()
    return [{"ts": b * 60, "coverage": ok / (bucket_min * 60), "duty": (on / ok) if ok else None} for b, ok, on in rows]


def _day_bounds(days: int):
    z = tz()
    today = datetime.now(z).replace(hour=0, minute=0, second=0, microsecond=0)
    for i in range(days - 1, -1, -1):
        d0 = today - timedelta(days=i)
        yield d0.date().isoformat(), d0.timestamp(), (d0 + timedelta(days=1)).timestamp()


@app.get("/api/daily")
def daily(days: int = Query(30, le=400), site: str | None = None):
    site = _site(site)
    p = cfg().get("pump", {})
    flow, kw = float(p.get("flow_m3h", 12)), float(p.get("power_kw", 5.5))
    out = []
    for date, t0, t1 in _day_bounds(days):
        ok_s, on_s = db().execute(
            "SELECT COALESCE(SUM(ok_s),0), COALESCE(SUM(on_s),0) FROM minutes WHERE site = ? AND minute >= ? AND minute < ?",
            (site, int(t0 // 60), int(t1 // 60)),
        ).fetchone()
        runs = db().execute(
            "SELECT start_ts, COALESCE(end_ts, ?) FROM runs WHERE site = ? AND start_ts >= ? AND start_ts < ?",
            (time.time(), site, t0, t1),
        ).fetchall()
        run_h = on_s / 3600
        out.append({
            "date": date,
            "coverage": min(1.0, ok_s / max(60.0, min(t1, time.time()) - t0)),  # today: of elapsed time
            "run_h": round(run_h, 3),
            "starts": len(runs),
            "longest_run_h": round(max([(e - s) / 3600 for s, e in runs], default=0), 2),
            "est_m3": round(run_h * flow, 1),
            "est_kwh": round(run_h * kw, 1),
        })
    return out


@app.get("/api/runs")
def runs(days: float = 7, site: str | None = None):
    site = _site(site)
    rows = db().execute(
        "SELECT start_ts, end_ts, end_known FROM runs WHERE site = ? AND start_ts >= ? ORDER BY start_ts DESC",
        (site, time.time() - days * 86400),
    ).fetchall()
    return [{"start": s, "end": e, "end_known": bool(k), "hours": ((e or time.time()) - s) / 3600} for s, e, k in rows]


@app.get("/api/export.csv", response_class=PlainTextResponse)
def export_csv(hours: float | None = 24 * 7, start: float | None = None, end: float | None = None, site: str | None = None):
    """Every raw sample in the range, one column per tag, local time. For spreadsheets."""
    site = _site(site)
    start, end = _range(hours, start, end)
    rows = db().execute("SELECT ts, body FROM raw WHERE site = ? AND ts BETWEEN ? AND ? ORDER BY ts", (site, start, end)).fetchall()
    data = [(ts, json.loads(b)) for ts, b in rows]
    cols = sorted({k for _, v in data for k in v}, key=_tag_order)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["local_time", "unix_ts"] + cols)
    z = tz()
    for ts, v in data:
        w.writerow([datetime.fromtimestamp(ts, z).strftime("%Y-%m-%d %H:%M:%S"), f"{ts:.3f}"] + [v.get(c, "") for c in cols])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{site}.csv"'})


@app.post("/api/admin/recompute", dependencies=[Depends(require_token)])
def admin_recompute(site: str | None = None):
    return {"replayed": recompute(_site(site))}


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")
