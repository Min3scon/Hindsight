"""#215: subnormal floats where the thread flushes them (flush-to-zero and denormals-are-zero, as Blender 5.3's Linux
binary runs the add-on; the FTZ tier, run_tests.py --ftz). The engine writes and reads them bit for bit in a step's
JSON (its own reader and writer, and json's for what those leave), the format 5 header and version 1 steps, and
framing.fit takes a subnormal tangent as IEEE floats do, as its reference. The same in both tiers. No bpy.
Run: <bpy python> tests/test_core_subnormals_engine.py"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
import random
import struct

import numpy as np

from tests import equiv
from tests.reference import framing as rframing
from hindsight.core import codec, framing, native, persist as P, step
from hindsight.core.history import History
from hindsight.core.registry import Registry
from hindsight.core.types import DATA, DataChange, Entry, Step

N = native.ENGINE
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# bits, and float's repr of them with IEEE floats (under DAZ it says 0.0 for every subnormal)
SUB = [(0x1, "5e-324"), (0x8000000000000003, "-1.5e-323"), (0xFFFFFFFFFFFFF, "2.225073858507201e-308"),
       (0x123456789ABCD, "1.58227474382734e-309"), (0x10000000000000, "2.2250738585072014e-308")]


def f(b):
    return struct.unpack("<d", struct.pack("<Q", b))[0]


def bits(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def test_step_json_keeps_subnormal_bits():
    for b, text in SUB:
        x, t = f(b), text.encode()
        assert step._dumps({"t": x}) == b'{"t":' + t + b"}", (text, step._dumps({"t": x}))     # the engine's writer
        assert step._dumps({"t": np.float64(x)}) == b'{"t":' + t + b"}", text   # a float subclass: json's, exact
        assert step._dumps({x: 0}) == b'{"' + t + b'":0}', text                   # a float key: json's too
        for raw in (b'{"t":' + t + b"}", b'{"s":"\\ud800","t":' + t + b"}"):     # the engine's reader; json's
            assert bits(N.json_loads(raw)["t"]) == b, (text, raw)
        assert bits(step._extra(b'{"t":' + t + b"}")["t"]) == b, text
        back = step.records_from_bytes(step.records_to_bytes([DataChange("xform", "o", {"p": (x, [x, -x])})]))
        o, n = back[0].changes["p"]
        assert (bits(o), bits(n[0]), bits(n[1])) == (b, b, bits(-x)), text


def test_format5_header_keeps_subnormal_bits():
    x = f(SUB[0][0])
    reg = Registry()
    h = History("0123456789abcdef", ["objA"])
    h.entries = [Entry(step=Step(seq=1, label="Move", mode="OBJECT", target="objA", time=1.0, kind=DATA,
                                 records=[DataChange("xform", "objA", {"p": (x, -x)})], extra={"t": x, "l": [x]}))]
    h.cursor = 1
    reg.histories, reg.by_object, reg.next_seq = {h.uid: h}, {"objA": h.uid}, 2
    reg.saved = {"objA": {"mesh": "f1", "values": [["obj", "p", [x, -x]]]}}
    index, parts = P.registry_to_format5(reg)
    group = {uid: {str(i): p for i, p in enumerate(ps)} for uid, ps in parts.items()}
    back = P.registry_from_format5(index, index, lambda uid, i: group.get(uid, {}).pop(str(i), None))
    assert back.load_report["damaged"] == [], back.load_report
    assert [bits(v) for v in back.saved["objA"]["values"][0][2]] == [1, bits(-x)], back.saved
    e = back.histories[h.uid].entries[0]
    assert (bits(e.meta["extra"]["t"]), bits(e.meta["extra"]["l"][0])) == (1, 1), e.meta


def test_version_1_step_keeps_subnormal_bits():
    for b, text in SUB:
        head = ('{"meta":{"seq":1,"label":"x","mode":"OBJECT","target":"o","time":%s,"extra":{"t":%s,"l":[%s]}},'
                '"deltas":[]}' % (text, text, text)).encode()
        st = step.step_from_bytes(b"HSS1" + struct.pack("<I", len(head)) + head + codec.compress(b"", "zlib"))
        assert (bits(st.time), bits(st.extra["t"]), bits(st.extra["l"][0])) == (b, b, b), (text, st.time, st.extra)


def test_references_read_and_write_json_as_the_engine():
    """The references' exactjson is the engine's (the step JSON's fallback and the format 5 header run it)."""
    with open(os.path.join(ROOT, "native", "src", "exactjson.py"), "rb") as a, \
            open(os.path.join(ROOT, "tests", "reference", "exactjson.py"), "rb") as b:
        assert a.read() == b.read()


def test_fit_takes_a_subnormal_tangent_as_ieee_does():
    eye, tiny = np.eye(3), f(1)
    got = framing.fit([0, 0, 1, 1, 0, 1], eye, tiny, 1.0)      # (A + B) / (2 tan_x) is 0 / 1e-323: 0, never NaN
    assert got is not None and got["location"] == (0.0, 0.0, 1.0 + 1e-3) and got["far"] == 1.0 + 1e-3, got
    rng = random.Random(215)
    for _ in range(300):
        ext = [rng.choice([0.0, -0.0, f(rng.getrandbits(52)), 1.0, -2.5, 1e-300]) for _ in range(6)]
        tx, ty = (f(rng.getrandbits(52)) if rng.random() < .6 else rng.choice([1.0, 0.0, -f(1)]) for _ in range(2))
        equiv.check(rframing.fit, framing.fit, ext, eye, tx, ty, key=equiv.nan_as_nan)


for fn in (test_step_json_keeps_subnormal_bits, test_format5_header_keeps_subnormal_bits,
           test_version_1_step_keeps_subnormal_bits, test_references_read_and_write_json_as_the_engine,
           test_fit_takes_a_subnormal_tangent_as_ieee_does):
    R.run(fn)
R.finish()
