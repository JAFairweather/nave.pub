"""pytest -q deploy/pump/tests  (needs paho-mqtt installed)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import bridge  # noqa: E402


def test_tag_from_desc():
    assert bridge.tag_from_desc("Q-bit-1-1") == "Q1"
    assert bridge.tag_from_desc("I-bit-3-1") == "I3"
    assert bridge.tag_from_desc("AM-word-1-1") == "AM1"
    assert bridge.tag_from_desc("AI-word-2-1") == "AI2"
    assert bridge.tag_from_desc("V-bit-0.0-1") == "V0.0"
    assert bridge.tag_from_desc("V-word-74-1") == "VW74"
    assert bridge.tag_from_desc("nonsense") is None


def test_parse_logo_web_format():
    p = {"state": {"reported": {"Pstatus": {"desc": "I-bit-3-1", "value": [0]},
                                "Pvalue": {"desc": "AM-word-1-1", "value": [189]},
                                "pump": {"desc": "Q-bit-1-1", "value": [1]}}}}
    assert bridge.parse_logo(json.dumps(p).encode()) == {"I3": 0, "AM1": 189, "Q1": 1}


def test_parse_logo_plain_and_bad():
    assert bridge.parse_logo(b'{"Q1": 1, "AI1": "412"}') == {"Q1": 1, "AI1": 412}
    assert bridge.parse_logo(b"not json") == {}
    assert bridge.parse_logo(b'{"state":{"reported":{"x":{"value":[]}}}}') == {}


def test_parse_shelly():
    v = bridge.parse_shelly("esterones/shelly/em/status/em1:0",
                            b'{"id":0,"current":24.8,"voltage":221.4,"act_power":5390.0,"pf":0.97}')
    assert v == {"SH_em10_current": 24.8, "SH_em10_voltage": 221.4, "SH_em10_act_power": 5390.0, "SH_em10_pf": 0.97}


def test_samples_on_change_and_ok():
    t = [1000.0]
    sent = []
    b = bridge.Bridge(post=sent.extend, now=lambda: t[0])
    b.on_values("logo", {"Q1": 1, "AI1": 400})
    assert len(b.queue) == 1 and b.queue[0]["v"]["_ok"] == 1 and b.queue[0]["v"]["Q1"] == 1
    t[0] += 5
    b.on_values("logo", {"AI1": 410})          # analog only: no extra sample
    assert len(b.queue) == 1
    b.on_values("logo", {"Q1": 0})             # pump stops: sample at once
    assert len(b.queue) == 2 and b.queue[1]["v"]["Q1"] == 0
    t[0] += 500                                # LOGO silent > STALE_S
    b.tick()
    assert b.queue[-1]["v"]["_ok"] == 0
    b.flush()
    assert len(sent) == 3 and not b.queue
    assert [s["ts"] for s in sent] == sorted(s["ts"] for s in sent)


def test_flush_keeps_samples_on_failure():
    def boom(_):
        raise OSError("down")
    b = bridge.Bridge(post=boom, now=lambda: 1.0)
    b.on_values("logo", {"Q1": 1})
    b.flush()
    assert len(b.queue) == 1
