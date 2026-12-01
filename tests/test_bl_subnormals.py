import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Subnormal values. Blender 5.3's Linux binary runs with flush-to-zero and denormals-are-zero on (MXCSR 0x9fe0; the FTZ
tier, run_tests.py --ftz, runs every test so): its arithmetic reads a subnormal as 0, yet a mesh or a custom property
still holds one bit for bit (written from a buffer, read from a file). Hindsight records and puts back exactly the bits
Blender holds. A change from 0 to a subnormal, or between two subnormals, compares equal by value there, so a step
found by comparing values would be lost."""
import struct

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.bl import prefs

C = bpy.context
SUB32 = np.array([0x00000001, 0x80000001, 0x007FFFFF, 0x00400000], np.uint32).view(np.float32)   # by their bits


def _f64(bits):
    return struct.unpack("<d", struct.pack("<Q", bits))[0]


def _get(a, prop, n):
    v = np.empty(len(a.data) * n, np.float32)
    a.data.foreach_get(prop, v)
    return v


def _set(ob, a, prop, v):
    a.data.foreach_set(prop, v)
    ob.data.update()


def _channel_steps(ob, name, prop, n):
    """Steps that change only the first values of one float channel: to 0.5, 0, subnormals, other subnormals; then
    jumps between them put back the bits each step left."""
    h = runtime.history_of(ob)
    base = len(h.entries) if h else 0
    states = [_get(ob.data.attributes[name], prop, n)]
    for new in (np.full(4, 0.5, np.float32), np.zeros(4, np.float32), SUB32, np.roll(SUB32, 1), -SUB32):
        v = states[-1].copy()
        v[:4] = new
        _set(ob, ob.data.attributes[name], prop, v)
        assert H.commit(ob) is not None, f"{name}: no step for {new.view(np.uint32)}"
        states.append(_get(ob.data.attributes[name], prop, n))
        assert states[-1][:4].view(np.uint32).tolist() == new.view(np.uint32).tolist(), "Blender kept other bits"
    for t in [0, 5, 2, 4, 3, 5, 1, 3, 5]:
        runtime.goto(C, base + t)
        got = _get(ob.data.attributes[name], prop, n)
        assert got.view(np.uint32).tobytes() == states[t].view(np.uint32).tobytes(), (name, t, got[:4].view(np.uint32))


def test_sculpt_steps_of_subnormal_positions_and_mask():
    H.fresh()
    ob = H.make_mesh(400)
    ob.data.attributes.new(".sculpt_mask", "FLOAT", "POINT")
    H.enter(ob, "SCULPT")
    _channel_steps(ob, "position", "vector", 3)
    _channel_steps(ob, ".sculpt_mask", "value", 1)


def test_object_steps_of_subnormal_custom_properties():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    ob = H.make_mesh(100)
    ob["v"] = 0.0
    ob["arr"] = [0.0, 1.0]
    datarec.set_tracked(ob, True)
    uid = runtime.obj_uid(ob)
    datarec.commit(uids=[uid])
    want = [(0.0, [0.0, 1.0])]
    for bits in (1, 0x8000000000000001, 0x000FFFFFFFFFFFFF, 0x8000000000000000):     # the last one is -0.0
        x = _f64(bits)
        ob["v"] = x
        ob["arr"] = [x, 1.0]
        assert struct.pack("<d", ob["v"]) == struct.pack("<d", x), "Blender kept other bits"
        steps = datarec.commit(uids=[uid])
        assert len(steps) == 1, (hex(bits), steps)
        want.append((x, [x, 1.0]))
    bits = lambda v: struct.pack(f"<{len(v)}d", *v)  # noqa: E731
    for t in [0, 4, 1, 3, 2, 0, 4, 3, 0]:
        runtime.goto(C, t)
        assert bits([ob["v"]]) == bits([want[t][0]]), (t, bits([ob["v"]]).hex())
        assert bits(list(ob["arr"])) == bits(want[t][1]), (t, bits(list(ob["arr"])).hex())


if __name__ == "__main__":
    for t in H.chosen([test_sculpt_steps_of_subnormal_positions_and_mask, test_object_steps_of_subnormal_custom_properties]):
        H.run(t)
    H.finish()
