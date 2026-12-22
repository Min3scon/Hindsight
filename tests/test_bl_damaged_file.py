"""A damaged .blend never closes Blender because of Hindsight, and never loses its history without a word.

Every damaged file is opened in a Blender of its own. The loop at the end takes a file with a real history,
damages it a few hundred times (seeded, spread evenly over the whole file) and allows no crash that Blender
doesn't have without Hindsight, no step lost without a note, and no wrong shape. HS_DAMAGE_N sets how many.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import faulthandler
import json
import random
import shutil
import struct
import subprocess
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import bpy
import bmesh
import numpy as np

import tests.harness as H
from hindsight.bl import meshio, persistence, runtime
from hindsight.core.types import CORNER_EDGE_KEY, CORNER_VERT_KEY, EDGE_VERTS_KEY, FACE_OFFSETS_KEY

C = bpy.context
STEPS = 6
N = int(os.environ.get("HS_DAMAGE_N", "300"))
LIMIT = 480             # seconds for the loop: what isn't done by then is left out, and the count says so
TMP = tempfile.mkdtemp(prefix="hs_damaged_")
GOOD = os.path.join(TMP, "good.blend")


def co(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return a


def save(path, **kw):
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=False, **kw)


def steps(ob):
    h = runtime.history_of(ob)
    return len(h.entries) if h is not None else 0


def make_good():
    H.fresh()
    ob = H.make_mesh(400, name="A")
    shapes = [co(ob)]
    for i in range(STEPS):
        bpy.ops.object.mode_set(mode="SCULPT")
        a = co(ob)
        a[i * 9:i * 9 + 90] += 0.1 * (i + 1)
        ob.data.vertices.foreach_set("co", a)
        ob.data.update()
        runtime.commit(ob, label=f"Stroke {i}", mode="SCULPT")
        bpy.ops.object.mode_set(mode="OBJECT")
        shapes.append(co(ob))
    assert steps(ob) == STEPS, steps(ob)
    ob["faces"] = len(ob.data.polygons)
    save(GOOD)
    np.save(os.path.join(TMP, "shapes.npy"), np.array(shapes))


# ------------------------------------------------------------------- in a Blender of its own
def change(kind, path):
    """The good file, changed and saved by a Blender without Hindsight."""
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=GOOD)
    ob, text = bpy.data.objects["A"], bpy.data.texts[persistence.TEXT_NAME]
    me = ob.data
    if kind == "faces":
        me.polygons[len(me.polygons) // 2].loop_start += 1 << 22
    elif kind == "corners":
        me.loops[5].vertex_index = 1 << 22
    elif kind == "edges":
        me.edges[5].vertices = (0, 1 << 22)
    elif kind == "emptied":
        for k in list(text.keys()):
            del text[k]
    elif kind == "renamed":
        text.name = "other"
    elif kind == "moved":
        me.vertices[7].co.z += 1.0
    elif kind == "unlinked":
        for k in [k for k in ob.keys() if k != "faces"]:
            del ob[k]
    save(path)


def look(path, on, again=""):
    """What opening the file gives: the steps, the notes, and whether every position plays its own shape."""
    H.fresh(register=on == "on")
    got = {"opened": False, "there": False, "n": 0, "said": [], "wrong": ""}
    shapes = np.load(os.path.join(os.path.dirname(GOOD_FROM), "shapes.npy"))
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
        got["opened"] = True
    except RuntimeError:
        return got
    ob = bpy.data.objects.get("A")
    if on == "on":
        got["said"] = [t for _s, t in runtime.load_notes]
        got["there"] = ob is not None
        text = bpy.data.texts.get(persistence.TEXT_NAME)
        got["text"] = sorted(text.keys()) if text is not None else [t.name for t in bpy.data.texts]
        got["ids"] = sorted(ob.keys()) if ob is not None else None
        if ob is not None:
            got["n"] = n = steps(ob)
            if "A" in C.view_layer.objects:     # damage can leave it in no collection
                C.view_layer.objects.active = ob
            same = len(ob.data.vertices) * 3 == shapes.shape[1] and np.array_equal(co(ob), shapes[-1])
            left_alone = any("so Hindsight doesn't read or record it" in t for t in got["said"])
            if n and (n == STEPS or got["said"]):
                for i in range(n, -1, -1) if n <= STEPS and same else ():
                    runtime.goto(C, i)
                    if not np.array_equal(co(ob), shapes[-1 if left_alone else STEPS - n + i]):
                        got["wrong"] = f"position {i} of {n}"
                        break
    if again:
        save(again)
        bpy.ops.wm.open_mainfile(filepath=again)
        text = bpy.data.texts.get(persistence.TEXT_NAME)
        got["kept"] = len(text.get(persistence.LOST_PROP, b"")) if text is not None else 0
        got["said again"] = [t for _s, t in runtime.load_notes]
    return got


def aside(path, then=""):
    """What an opening says and holds; then one stroke, and a save to `then` or "clear" and a save in place."""
    H.fresh()
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects["A"]
    h = runtime.history_of(ob)
    behind = h.reach()[0] if h is not None else 0       # the step no jump crosses is the last one of these (#309)
    got = {"said": [t for _s, t in runtime.load_notes], "here": len(h.entries) - behind if h is not None else 0,
           "aside": [behind - 1] if behind else []}
    C.view_layer.objects.active = ob
    if then == "clear":
        runtime.reset_all(C)
    ob.data.vertices[0].co.x += 0.5
    ob.data.update()
    assert runtime.commit(ob, label="After", mode="SCULPT") is not None
    if then:
        save(path if then == "clear" else then)
    else:
        persistence.drain_journal_writer()
        persistence._J["journal"].flush(fsync=False)
    return got


def numbers(me):
    """The mesh's own numbers as stored, one by one (never what Blender derives from them)."""
    return [list(e.vertices) for e in me.edges], [(c.vertex_index, c.edge_index) for c in me.loops], \
        [p.loop_start for p in me.polygons]


def broken(path):
    """A file with a damaged mesh, opened, used, saved and opened again, then repaired by the user."""
    got = {"said": {}, "n": {}, "same": {}}

    def note(when):
        ob = bpy.data.objects["A"]
        got["said"][when] = [t for _s, t in runtime.load_notes]
        got["n"][when], got["same"][when] = steps(ob), numbers(ob.data) == first
    H.fresh()
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects["A"]
    C.view_layer.objects.active = ob
    first = numbers(ob.data)
    note("opened")
    assert runtime.commit(ob, label="Stroke", mode="SCULPT") is None
    runtime.goto(C, 2)
    note("used")
    save(path + "2.blend")
    bpy.ops.wm.open_mainfile(filepath=path + "2.blend")
    note("again")
    ob = bpy.data.objects["A"]
    C.view_layer.objects.active = ob
    ob.data.validate()
    runtime.commit(ob, label="Repair", mode="SCULPT")
    note("repaired")
    a = co(ob)
    a[:90] += 0.5
    ob.data.vertices.foreach_set("co", a)
    n = steps(ob)
    got["stroke"] = (runtime.commit(ob, label="Stroke", mode="SCULPT") is not None) and steps(ob) - n
    return got


def child(*args):
    """The child's result, or None when its Blender ended before it had one."""
    d = tempfile.mkdtemp(dir=TMP)
    out, err = os.path.join(d, "out.json"), os.path.join(d, "err.txt")
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python"] if exe else [sys.executable]
    with open(err, "wb") as fh:
        p = subprocess.Popen(cmd + [os.path.abspath(__file__), "--", "child", GOOD, out, *args],
                             stdout=subprocess.DEVNULL, stderr=fh)
        try:
            p.wait(timeout=120)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    try:
        if os.path.exists(out):
            with open(out, encoding="utf-8") as fh:
                return json.load(fh)
        with open(err, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        at = text.find("Current thread")
        CRASHES.append(text[at:at + 700] if at >= 0 else text[-300:])
        return None
    finally:
        shutil.rmtree(d, ignore_errors=True)


CRASHES = []


def changed(kind, again=False):
    path = os.path.join(TMP, kind + ".blend")
    assert child("change", kind, path) == {}, CRASHES[-1:]
    got = child("look", path, "on", *([os.path.join(TMP, kind + "2.blend")] if again else []))
    assert got is not None, f"Blender closed: {CRASHES[-1]}"
    assert got["opened"], got
    return got


# --------------------------------------------------------------------------------- the tests
def damaged_mesh(kind):
    """Blender stays open, the mesh and its history are left as they are, and one sentence says so. Repaired by
    the user, it is recorded again."""
    path = os.path.join(TMP, kind + ".blend")
    assert child("change", kind, path) == {}, CRASHES[-1:]
    got = child("broken", path)
    assert got is not None, f"Blender closed: {CRASHES[-1]}"
    assert not got.get("wrong"), got
    for when in ("opened", "used", "again"):
        assert len(got["said"][when]) == 1 and "'A' is damaged" in got["said"][when][0], got
        assert got["n"][when] == STEPS and got["same"][when], got
    assert not any("is damaged" in s for s in got["said"]["repaired"]), got
    assert got["stroke"] == 1, got


def test_a_mesh_with_damaged_faces_is_left_alone():
    damaged_mesh("faces")


def test_a_mesh_with_damaged_corners_is_left_alone():
    damaged_mesh("corners")


def test_a_mesh_with_damaged_edges_is_left_alone():
    damaged_mesh("edges")


def test_a_damaged_shape_is_never_written():
    """A step an older build recorded from a damaged mesh: refused before the mesh is touched."""
    H.fresh()
    ob = H.make_mesh(400, name="B")
    snap = meshio.read_snapshot(ob.data)
    was = numbers(ob.data)
    for key in (EDGE_VERTS_KEY, CORNER_VERT_KEY, CORNER_EDGE_KEY, FACE_OFFSETS_KEY):
        arrays = {k: v.copy() for k, v in snap.arrays.items()}
        arrays[key].reshape(-1)[5] = 1 << 22
        try:
            meshio.write_snapshot(ob.data, type(snap)(dict(snap.counts), arrays))
        except meshio.DamagedMesh:
            assert numbers(ob.data) == was, key
        else:
            raise AssertionError(f"{key} was written")


def test_a_jump_refused_at_a_damaged_shape_keeps_state_and_mesh_together():
    """The jump can't write one saved shape: history, kept state and mesh stay where they were, and it is said."""
    H.fresh()
    ob = H.make_mesh(400, name="J")
    C.view_layer.objects.active = ob
    first, points = co(ob), len(ob.data.vertices)
    runtime.commit(ob, label="Start", mode="SCULPT")

    def stroke(by):
        a = co(ob)
        a[:90] += by
        ob.data.vertices.foreach_set("co", a)
        ob.data.update()
        assert runtime.commit(ob, label="Stroke", mode="SCULPT") is not None
    stroke(0.1)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:20], cuts=1)
    bm.to_mesh(ob.data)
    bm.free()
    assert runtime.commit(ob, label="Subdivide", mode="EDIT", full=True) is not None
    stroke(0.2)
    n, last, was = steps(ob), co(ob), numbers(ob.data)
    h, real = runtime.history_of(ob), meshio._sound_numbers
    meshio._sound_numbers = lambda c, *a: c["POINT"] != points and real(c, *a)     # the shape before Subdivide
    try:
        for _ in range(2):
            runtime.goto(C, 0)
            assert h.cursor == n and numbers(ob.data) == was and np.array_equal(co(ob), last), h.cursor
        said = [t for _s, t in runtime.load_notes if "saved shape" in t]
        assert len(said) == 1 and "'J'" in said[0], runtime.load_notes
    finally:
        meshio._sound_numbers = real
    stroke(0.3)
    after = co(ob)
    assert steps(ob) == n + 1, steps(ob)
    runtime.goto(C, n)
    assert np.array_equal(co(ob), last)
    runtime.goto(C, 0)
    assert np.array_equal(co(ob), first)
    runtime.goto(C, n + 1)
    assert np.array_equal(co(ob), after)


def test_a_damaged_object_is_not_recordable_until_repaired():
    H.fresh()
    ob = H.make_mesh(400, name="B")
    runtime.commit(ob, label="First", mode="SCULPT")
    uid = runtime.obj_uid(ob, create=True)
    assert runtime.can_record(ob)
    runtime._DAMAGED[uid] = None
    kept = ob.data.edges[5].vertices[1]
    ob.data.edges[5].vertices[1] = 1 << 22
    assert not runtime.can_record(ob)
    ob.data.edges[5].vertices[1] = kept
    runtime._STATES.pop(uid, None)
    assert runtime.can_record(ob)
    assert not runtime._mesh_damaged(ob, uid) and uid not in runtime._DAMAGED


def test_a_lost_history_is_said_once():
    got = changed("emptied", again=True)
    assert got["n"] == 0 and got["said"] == [persistence.LOST_TEXT], got
    assert got["said again"] == [], got


def test_a_history_under_another_name_is_found():
    got = changed("renamed")
    assert got["n"] == STEPS and not got["said"] and not got["wrong"], got


def test_a_history_without_its_object_is_said():
    got = changed("unlinked")
    assert len(got["said"]) == 1 and "no object in this file" in got["said"][0], got


def test_a_history_without_its_object_is_said_until_it_is_cleared():
    path = os.path.join(TMP, "gone.blend")
    assert child("change", "unlinked", path) == {}, CRASHES[-1:]
    H.fresh()
    for _ in range(3):
        bpy.ops.wm.open_mainfile(filepath=path)
        said = [t for _s, t in runtime.load_notes]
        assert len(said) == 1 and "no object in this file" in said[0], said
        save(path)
    runtime.reset_all(C)
    save(path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert not runtime.load_notes, runtime.load_notes


def test_the_unreadable_history_is_found_in_the_file():
    with open(GOOD, "rb") as fh:
        raw = fh.read()
    left = persistence._history_blocks(GOOD)
    assert persistence.PARTS_PROP.encode() in left and left in raw and len(left) < len(raw) // 2, len(left)
    packed, cut, plain = (os.path.join(TMP, n) for n in ("packed.blend", "cut.blend", "plain.blend"))
    H.fresh()
    bpy.ops.wm.open_mainfile(filepath=GOOD)
    bpy.ops.wm.save_as_mainfile(filepath=packed, compress=True)
    assert persistence.PARTS_PROP.encode() in persistence._history_blocks(packed)
    with open(cut, "wb") as fh:
        fh.write(raw[:raw.find(left) + len(left) // 2])
    assert persistence._history_blocks(cut), "a file cut inside the history gives what is left of it"
    H.fresh(register=False)
    save(plain)
    assert persistence._history_blocks(plain) == b""


def test_a_history_left_out_is_kept_and_said_at_every_opening():
    """The mesh no longer fits its history: the history stays in the file, through a crash and through a save."""
    path, copy = os.path.join(TMP, "moved.blend"), os.path.join(TMP, "moved2.blend")
    assert child("change", "moved", path) == {}, CRASHES[-1:]
    for i in range(3):          # the child ends without closing Blender's session, so its journal is replayed
        got = child("aside", path)
        assert got is not None, CRASHES[-1:]
        assert len(got["said"]) == 1 and got["said"][0].startswith("A was changed"), (i, got)
        assert got["here"] == min(i, 1), (i, got)         # the stroke made after it is recovered as its own history
        assert got["aside"] == [STEPS], (i, got)
    got = child("aside", path, copy)
    assert got["aside"] == [STEPS] and len(got["said"]) == 1, got
    got = child("aside", copy, "clear")
    assert got["aside"] == [STEPS] and len(got["said"]) == 1 and got["here"] == 1, got
    got = child("aside", copy)
    assert got["aside"] == [] and got["said"] == [] and got["here"] == 1, got


def test_an_unreadable_history_kept_in_the_file_is_said_at_every_opening():
    path = os.path.join(TMP, "kept.blend")
    H.fresh()
    bpy.ops.wm.open_mainfile(filepath=GOOD)
    bpy.data.texts[persistence.TEXT_NAME][persistence.LOST_PROP] = b"left"
    save(path)
    for _ in range(2):
        bpy.ops.wm.open_mainfile(filepath=path)
        assert [t for _s, t in runtime.load_notes] == [persistence.LOST_TEXT + persistence.LOST_KEPT], runtime.load_notes
        save(path)
    runtime.reset_all(C)
    save(path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert not runtime.load_notes, runtime.load_notes


def where(raw, at):
    """What byte `at` of the .blend belongs to: the datablock, and the block of it with the place in the block."""
    new = raw[7:9] == b"17"
    pos, size, fmt, owner = 17 if new else 12, 32 if new else 24, "<q" if new else "<i", ""
    while pos < len(raw):
        code, n = raw[pos:pos + 4], struct.unpack_from(fmt, raw, pos + (16 if new else 4))[0]
        body = raw[pos + size:pos + size + n]
        if code != b"DATA":
            owner = code.strip(b"\0").decode() + " " + body[40:80].split(b"\0")[0].decode("ascii", "replace")
        if at < pos + size + n:
            prop = body[20:84].split(b"\0")[0].decode("ascii", "replace") if n in (136, 144) else ""
            return f"{owner}: {code.strip(bytes(1)).decode()} of {n} bytes {prop!r}, at {at - pos - size}"
        pos += size + n
    return "after the last block"


def one(k, raw):
    """Damage number k: its place in the file, and what is wrong with the result ("" if nothing is)."""
    rng = random.Random(k)
    at = int((k + rng.random()) * (len(raw) - 20) / N)
    data = bytearray(raw)
    if k % 3 == 0:
        data[at] ^= 1 << rng.randrange(8)
    elif k % 3 == 1:
        data[at:at + 4] = rng.randbytes(4)
    else:
        data[at:at + 16] = bytes(16)
    path = os.path.join(TMP, f"d{k}.blend")
    with open(path, "wb") as fh:
        fh.write(data)
    try:
        got = child("look", path, "on")
        if got is None:
            why = CRASHES[-1]
            if any(child("look", path, "off") is None for _ in range(2)):
                return "blender", ""
            return "crash", where(raw, at) + "\n" + why
        if not got["opened"]:
            return "refused", ""
        if got["n"] < STEPS and not got["said"]:
            return "silent", where(raw, at) + " " + json.dumps(got)
        if got["wrong"]:
            return "wrong", where(raw, at) + " " + json.dumps(got)
        return "said" if got["said"] else "whole", ""
    finally:
        os.remove(path)


def test_damage_everywhere_in_the_file():
    with open(GOOD, "rb") as fh:
        raw = fh.read()
    end = time.time() + LIMIT
    order = list(range(N))
    random.Random(0).shuffle(order)         # stopped early, the ones done are still from the whole file
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        res = list(pool.map(lambda k: (k, *one(k, raw)) if time.time() < end else (k, "not done", ""), order))
    count = {}
    for _k, what, _why in res:
        count[what] = count.get(what, 0) + 1
    print(f"  {N} damaged files: {count} (blender: it crashes without Hindsight too)")
    bad = [(k, what, why) for k, what, why in res if what in ("crash", "silent", "wrong")]
    for b in sorted(bad, key=lambda b: b[1])[:12]:
        print("   ", *b)
    assert not bad, f"{len(bad)} of {N}: {count}"
    assert count.get("not done", 0) <= N // 3 and count.get("said", 0) + count.get("whole", 0) > N // 4, count


if __name__ == "__main__":
    if "child" in sys.argv:
        _c, GOOD_FROM, out_path, what, *rest = sys.argv[sys.argv.index("child"):]
        GOOD = GOOD_FROM
        faulthandler.enable()       # Blender itself ignores PYTHONFAULTHANDLER
        try:
            res_ = {"change": change, "look": look, "aside": aside, "broken": broken}[what](*rest) or {}
        except Exception:
            res_ = {"opened": True, "there": False, "n": 0, "said": [], "wrong": traceback.format_exc()[-600:]}
        with open(out_path + ".part", "w", encoding="utf-8") as fh_:
            json.dump(res_, fh_)
        os.replace(out_path + ".part", out_path)
        os._exit(0)
    make_good()
    for name_, fn_ in list(globals().items()):
        if name_.startswith("test_"):
            H.run(fn_)
    H.finish()
    shutil.rmtree(TMP, ignore_errors=True)
