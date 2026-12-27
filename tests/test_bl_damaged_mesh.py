"""A file with a damaged mesh never closes Blender because of Hindsight: the mesh and its steps are left as they are,
one sentence says so, and once the person has repaired it, it is recorded again. Each file is opened in a Blender of
its own, so that a crash is a result and not the end of the test."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import faulthandler
import json
import subprocess
import tempfile
import traceback

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import runtime

C = bpy.context
STEPS = 6
TMP = tempfile.mkdtemp(prefix="hs_damaged_mesh_")
GOOD = os.path.join(TMP, "good.blend")


def co(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return a


def save(path):
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=False)


def steps(ob):
    h = runtime.history_of(ob)
    return len(h.entries) if h is not None else 0


def stroke(ob, i):
    C.view_layer.objects.active = ob
    runtime.ensure_state(ob)        # as entering the mode does
    a = co(ob)
    a[i * 9:i * 9 + 90] += 0.1 * (i + 1)
    ob.data.vertices.foreach_set("co", a)
    ob.data.update()
    return runtime.commit(ob, label=f"Stroke {i}", mode="SCULPT")


def make_good():
    H.fresh()
    ob, other = H.make_mesh(400, name="A"), H.make_mesh(400, name="B")
    for i in range(STEPS):
        assert stroke(ob, i) is not None and stroke(other, i) is not None
    assert steps(ob) == steps(other) == STEPS
    save(GOOD)


def numbers(me):
    """The mesh's own numbers as stored, one by one (never what Blender derives from them)."""
    return [list(e.vertices) for e in me.edges], [(c.vertex_index, c.edge_index) for c in me.loops], \
        [p.loop_start for p in me.polygons]


def change(good, kind, path):
    """The good file, damaged and saved by a Blender without Hindsight."""
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=good)
    me = bpy.data.objects["A"].data
    if kind == "faces":
        me.polygons[len(me.polygons) // 2].loop_start += 1 << 22
    elif kind == "corners":
        me.loops[5].vertex_index = 1 << 22
    else:
        me.edges[5].vertices = (0, 1 << 22)
    save(path)


def use(path):
    """The damaged file opened, used, saved and opened again, then repaired by the person."""
    got = {"said": {}, "n": {}, "same": {}}

    def note(when):
        ob = bpy.data.objects["A"]
        got["said"][when] = [t for _s, t in runtime.load_notes]
        got["n"][when], got["same"][when] = steps(ob), numbers(ob.data) == first
    H.fresh()
    bpy.ops.wm.open_mainfile(filepath=path)
    ob, other = bpy.data.objects["A"], bpy.data.objects["B"]
    first = numbers(ob.data)
    note("opened")
    assert not runtime.can_record(ob) and runtime.can_record(other)
    assert runtime.commit(ob, label="Stroke", mode="SCULPT") is None
    C.view_layer.objects.active = ob
    runtime.goto(C, 2)
    runtime.global_goto(C, 3)
    runtime.global_goto(C, 2 * STEPS)
    assert stroke(other, 3) is not None
    got["other"] = steps(other)
    note("used")
    save(path + "2.blend")
    bpy.ops.wm.open_mainfile(filepath=path + "2.blend")
    note("again")
    ob = bpy.data.objects["A"]
    C.view_layer.objects.active = ob
    ob.data.validate()
    runtime.commit(ob, label="Repair", mode="SCULPT")
    note("repaired")
    got["stroke"] = stroke(ob, 4) is not None and steps(ob) - got["n"]["repaired"]
    return got


def child(what, *args):
    """The child's result; what Blender printed last when it closed before it had one."""
    out, err = os.path.join(TMP, "out.json"), os.path.join(TMP, "err.txt")
    if os.path.exists(out):
        os.remove(out)
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python"] if exe else [sys.executable]
    with open(err, "wb") as fh:
        subprocess.run(cmd + [os.path.abspath(__file__), "--", "child", out, what, *args], stdout=subprocess.DEVNULL,
                       stderr=fh, timeout=240)
    if os.path.exists(out):
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)
    with open(err, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    raise AssertionError("Blender closed: " + text[max(0, text.find("Current thread")):][:600])


def damaged(kind):
    path = os.path.join(TMP, kind + ".blend")
    assert child("change", GOOD, kind, path) == {}
    got = child("use", path)
    assert "error" not in got, got["error"]
    for when in ("opened", "used", "again"):
        assert len([t for t in got["said"][when] if "'A' is damaged" in t]) == 1, (when, got["said"])
        assert got["n"][when] == STEPS and got["same"][when], (when, got["n"], got["same"])
    assert got["other"] == STEPS + 1, got["other"]
    assert not any("is damaged" in t for t in got["said"]["repaired"]), got["said"]
    assert got["n"]["repaired"] >= STEPS and got["stroke"] == 1, got


def test_a_mesh_with_damaged_faces_is_left_alone():
    damaged("faces")


def test_a_mesh_with_damaged_corners_is_left_alone():
    damaged("corners")


def test_a_mesh_with_damaged_edges_is_left_alone():
    damaged("edges")


if __name__ == "__main__":
    if "child" in sys.argv:
        out_, what_, *rest_ = sys.argv[sys.argv.index("child") + 1:]
        faulthandler.enable()       # Blender itself ignores PYTHONFAULTHANDLER
        try:
            res_ = {"change": change, "use": use}[what_](*rest_) or {}
        except Exception:
            res_ = {"error": traceback.format_exc()[-900:]}
        with open(out_, "w", encoding="utf-8") as fh_:
            json.dump(res_, fh_)
        os._exit(0)
    make_good()
    for name_, fn_ in list(globals().items()):
        if name_.startswith("test_"):
            H.run(fn_)
    H.finish()
