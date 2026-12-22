"""Throwaway: the checker of PR 384 tries to lose a step. Every case runs; reds are listed at the end."""
import io
import itertools
import json
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import subprocess
import tarfile
import tempfile
import traceback

import bmesh
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_real_undo as RU
from hindsight.bl import datarec, idmap, prefs, runtime
from hindsight.core import globaltl

C, D = bpy.context, bpy.data
TMP = tempfile.mkdtemp(prefix="hs_chk_")
CUBE = ([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)],
        [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
ZERO = [("sharp_face", "BOOLEAN", "FACE"), ("material_index", "INT", "FACE"), ("sharp_edge", "BOOLEAN", "EDGE"),
        ("uv_seam", "BOOLEAN", "EDGE"), (".uv_seam", "BOOLEAN", "EDGE"), (".hide_vert", "BOOLEAN", "POINT"),
        (".hide_edge", "BOOLEAN", "EDGE"), (".hide_poly", "BOOLEAN", "FACE")]
ZKEYS = set(ZERO)
SKIP = (".select", ".vs.", ".es.", ".pn.", ".uv_select", ".edge_verts", ".corner_vert", ".corner_edge", "position")
OUT, INFO = [], []


def case(name, fn, *a):
    try:
        note = fn(*a)
        OUT.append(("ok", name, str(note or "")))
    except AssertionError as e:
        OUT.append(("RED", name, str(e)[:420]))
    except Exception as e:
        where = traceback.extract_tb(e.__traceback__)[-1]
        OUT.append(("ERR", name, f"{type(e).__name__}: {str(e)[:200]} at {os.path.basename(where.filename)}:{where.lineno}"))
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False


# ---- reading the scene from Blender itself
def values(a):
    p = {"FLOAT_VECTOR": "vector", "FLOAT2": "vector", "FLOAT_COLOR": "color", "BYTE_COLOR": "color"}.get(a.data_type, "value")
    return tuple(tuple(round(q, 5) for q in getattr(x, p)) if p != "value" or a.data_type in ("INT32_2D", "INT16_2D")
                 else getattr(x, p) for x in a.data)


def ctree(c):
    return sorted((ch.name, bool(ch.library), sorted(o.name for o in ch.objects), ctree(ch)) for ch in c.children)


def clayers(lc):
    return sorted((c.name, bool(c.collection.library), c.exclude, c.hide_viewport, clayers(c)) for c in lc.children)


def one(o):
    row = {"loc": tuple(round(x, 5) for x in o.location)}
    if o.type != "MESH":
        return row
    if o.mode == "EDIT":
        o.update_from_editmode()
    d = o.data
    row.update(co=[tuple(round(x, 5) for x in v.co) for v in d.vertices], edges=[tuple(e.vertices) for e in d.edges],
               faces=[tuple(p.vertices) for p in d.polygons], mats=[m.name if m else None for m in d.materials],
               groups=sorted(g.name for g in o.vertex_groups),
               weights=[sorted((g.group, round(g.weight, 5)) for g in v.groups) for v in d.vertices],
               keys=[(k.name, [tuple(round(x, 5) for x in q.co) for q in k.data]) for k in (d.shape_keys.key_blocks if d.shape_keys else ())],
               mods=[(m.name, getattr(m, "total_levels", None)) for m in o.modifiers])
    at = {}
    for a in d.attributes:
        if a.name.startswith(SKIP):
            continue
        v = values(a)
        if (a.name, a.data_type, a.domain) in ZKEYS and not any(v):
            continue
        at[a.name] = (a.domain, a.data_type, v)
    row["attrs"] = at
    return row


def seen():
    leave()
    out = {o.name: one(o) for o in C.scene.objects}
    out["_tree"] = {"t": ctree(C.scene.collection), "l": clayers(C.view_layer.layer_collection)}
    return out


def differ(want, got):
    out = []
    for k in sorted(set(want) | set(got)):
        w, g = want.get(k) or {}, got.get(k) or {}
        out += [f"{k}.{f}: want {str(w.get(f))[:80]} got {str(g.get(f))[:80]}" for f in sorted(set(w) | set(g)) if w.get(f) != g.get(f)]
    return "; ".join(out[:2])


def length():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def last_step():
    e = max((e for h in runtime.reg().histories.values() for e in h.entries), key=lambda e: e.seq)
    return str({k: str(getattr(e, k))[:40] for k in ("label", "mode", "kind") if hasattr(e, k)})


def goto(p):
    runtime.global_goto(C, p)


def at(p, want, end, what):
    got = seen()
    L.tick_like("read")
    bad = differ(want[p], got)
    assert length() == end, f"{what}: {end} steps became {length()}" + (f" (and {bad})" if bad else "")
    assert not bad, f"{what}: {bad}"


def record(ops):
    L.track_all()
    L.tick_like("start")
    want = {length(): seen()}
    for i, op in enumerate(ops):
        n = length()
        op()
        L.tick_like(f"op{i}")
        assert length() > n, f"op {i} made NO step"
        want[length()] = seen()
    return want


def all_pairs(want, what=""):
    end = max(want)
    for a, b in itertools.permutations(sorted(want), 2):
        for p in (a, b):
            goto(p)
            L.tick_like("tick")
            at(p, want, end, f"{what} {a}->{b} at {p}")


# ---- building
def add(name, data):
    ob = D.objects.new(name, data)
    C.scene.collection.objects.link(ob)
    return ob


def mesh(name, verts=(), edges=(), faces=()):
    me = D.meshes.new(name)
    me.from_pydata(list(verts), list(edges), list(faces))
    return add(name, me)


KINDS = ("none", "points", "edges", "faces", "zero", "keys", "uv", "multires")


def build(kind, name="Odd"):
    parts = {"none": (), "points": ([(i, 0, 0) for i in range(12)],), "edges": (CUBE[0], [(0, 1), (1, 3)])}.get(kind, (CUBE[0], (), CUBE[1]))
    ob = mesh(name, *parts)
    me = ob.data
    g = ob.vertex_groups.new(name="G")
    if len(me.vertices):
        g.add([0, 1], 0.5, "REPLACE")
        me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
    if kind == "zero":
        for n, t, dom in ZERO:
            if n != ".uv_seam" or bpy.app.version >= (5, 0):
                a = me.attributes.get(n) or me.attributes.new(n, t, dom)
                a.data.foreach_set("value", [0] * len(a.data))
        me.attributes.new("crease_edge", "FLOAT", "EDGE")
    if kind == "uv":
        me.uv_layers.new(name="UV")
        me.uv_layers.new(name="UV2")
    if kind == "keys":
        ob.shape_key_add(name="Basis")
        ob.shape_key_add(name="K").data[0].co.x += 0.25
    if kind == "multires":
        only(ob)
        ob.modifiers.new("Multires", "MULTIRES")
        bpy.ops.object.multires_subdivide(modifier="Multires")
    return ob


def only(ob):
    if C.view_layer.objects.active is not None and C.view_layer.objects.active.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for o in C.scene.objects:
        o.select_set(o == ob)
    C.view_layer.objects.active = ob


def move(name):
    D.objects[name].location.x += 1.0


def raise_z(name="Odd"):
    me = D.objects[name].data
    bm = bmesh.from_edit_mesh(me)
    for v in bm.verts:
        v.co.z += 1.0
    bmesh.update_edit_mesh(me)


def in_edit(name, op):
    only(D.objects[name])
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    op()
    bpy.ops.object.mode_set(mode="OBJECT")


def leave():
    if C.view_layer.objects.active is not None and C.view_layer.objects.active.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def start(kind):
    H.fresh()
    build(kind)
    mesh("Z", CUBE[0], (), CUBE[1])


def ops_of(kind):
    second = (lambda: in_edit("Odd", bpy.ops.mesh.primitive_cube_add)) if kind == "none" else (lambda: in_edit("Odd", raise_z))
    return [lambda: move("Odd"), second, lambda: move("Z"), lambda: in_edit("Odd", lambda: bpy.ops.mesh.delete(type="VERT")),
            lambda: move("Odd")]


# ---- 1: jumps out of a mode without an edit
def from_mode(kind, mode, push, tick):
    start(kind)
    want = record(ops_of(kind))
    end = max(want)
    datarec.PUSH_IN_BACKGROUND[0] = push
    for a, b in itertools.permutations(sorted(want), 2):
        leave()
        goto(a)
        only(D.objects["Odd"])
        bpy.ops.object.mode_set(mode=mode)
        runtime.check_mode_transition()
        if tick:
            L.tick_like("mode")
            assert length() == end, f"{a}->{b}: entering {mode} made {length() - end} steps: {last_step()}"
        goto(b)
        L.tick_like("tick")
        at(b, want, end, f"{a}->{b}")
        leave()
        L.tick_like("left")
        at(b, want, end, f"{a}->{b} after leaving")


# ---- 2: jumps with an unfinished edit
def do_edit(mode):
    ob = D.objects["Odd"]
    if mode == "EDIT":
        raise_z()
    elif mode == "SCULPT":
        H.fake_stroke(ob, 3)
    elif mode == "WEIGHT_PAINT":
        ob.vertex_groups["G"].add([0], 0.9, "REPLACE")
    else:
        ob.data.color_attributes["Col"].data[0].color = (1.0, 0.25, 0.0, 1.0)


def unfinished(kind, mode, push, back):
    """At the last step an edit nobody has recorded yet, then a jump: it is one step more, and every other one stays."""
    start(kind)
    want = record(ops_of(kind)[:3])
    end = max(want)
    datarec.PUSH_IN_BACKGROUND[0] = push
    only(D.objects["Odd"])
    bpy.ops.object.mode_set(mode=mode)
    runtime.check_mode_transition()
    L.tick_like("mode")
    assert length() == end, f"entering {mode} made a step: {last_step()}"
    do_edit(mode)
    goto(back)
    L.tick_like("tick")
    leave()
    L.tick_like("left")
    n = length()
    assert n == end + 1, f"{n - end} steps for the edit"
    at(back, want, n, f"jump to {back}")
    goto(n)
    L.tick_like("t")
    want[n] = seen()
    assert differ(want[end], want[n]), "the edit is gone"
    all_pairs(want, "then")


def in_the_past(kind, push):
    """Edit in the past, unrecorded, then a jump forward: what is before stays, the edit is a step."""
    start(kind)
    want = record(ops_of(kind)[:3])
    end = max(want)
    datarec.PUSH_IN_BACKGROUND[0] = push
    first = min(want) + 1
    goto(first)
    only(D.objects["Odd"])
    bpy.ops.object.mode_set(mode="EDIT")
    runtime.check_mode_transition()
    L.tick_like("mode")
    raise_z()
    goto(end)
    L.tick_like("tick")
    leave()
    L.tick_like("left")
    n = length()
    for p in (first, min(want), first):
        goto(p)
        L.tick_like("t")
        at(p, want, n, f"then to {p}")
    INFO.append(f"past {kind} push={push}: {end} -> {n}")


# ---- 3: two objects in Edit Mode
def two(kind, edits, push, tick):
    start(kind)
    build(kind, "Two")
    want = record([lambda: move("Odd"), lambda: in_edit("Two", lambda: raise_z("Two")), lambda: in_edit("Odd", raise_z), lambda: move("Z")])
    end = max(want)
    datarec.PUSH_IN_BACKGROUND[0] = push
    for a, b in itertools.permutations(sorted(want), 2) if not edits else [(end, min(want))]:
        leave()
        goto(a)
        only(D.objects["Odd"])
        D.objects["Two"].select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        runtime.check_mode_transition()
        assert D.objects["Two"].mode == D.objects["Odd"].mode == "EDIT"
        for n in edits:
            raise_z(n)
        if tick:
            L.tick_like("mode")
        goto(b)
        L.tick_like("tick")
        leave()
        L.tick_like("left")
        if not edits:
            at(b, want, end, f"{a}->{b}")
    if edits:
        n = length()
        assert end < n <= end + len(edits), f"{n - end} steps for {len(edits)} edits"
        at(b, want, n, "after the jump")
        goto(n)
        L.tick_like("t")
        got = seen()
        for name in edits:
            assert got[name]["co"][0][2] == want[end][name]["co"][0][2] + 1.0, f"the edit of {name} is gone"
        want[n] = got
        all_pairs(want, "then")


# ---- 4: saved and reopened
def reopen(path):
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"


def saved(kind, mode, where):
    start(kind)
    want = record(ops_of(kind))
    end = max(want)
    p = {"end": end, "mid": min(want) + 2, "start": min(want)}[where]
    goto(p)
    L.tick_like("t")
    only(D.objects["Odd"])
    bpy.ops.object.mode_set(mode=mode)
    runtime.check_mode_transition()
    reopen(os.path.join(TMP, f"s_{kind}_{mode}_{where}.blend"))
    L.tick_like("opened")
    leave()
    L.tick_like("left")
    at(p, want, end, "after opening")
    all_pairs(want, "reopened")


# ---- 5: absent and all zero: what a user does with those
def put(name, value, at_index=None, dtype=None, domain=None):
    me = D.objects["Odd"].data
    t, dom = next(((t, d) for n, t, d in ZERO if n == name), (dtype, domain))
    a = me.attributes.get(name) or me.attributes.new(name, dtype or t, domain or dom)
    if a is None:
        raise RuntimeError("Blender refuses this one")
    if at_index is None:
        a.data.foreach_set("value", [value] * len(a.data))
    else:
        a.data[at_index].value = value
    me.update()


def zero_values(name):
    """Empty one added (nothing changes), one value set (a step), all zero again (a step), taken out (nothing)."""
    start("faces")
    L.track_all()
    L.tick_like("start")
    n0 = length()
    want = {n0: seen()}
    steps = []
    for what, op in (("empty", lambda: put(name, 0)), ("one", lambda: put(name, 1, 2)), ("cleared", lambda: put(name, 0)),
                     ("removed", lambda: D.objects["Odd"].data.attributes.remove(D.objects["Odd"].data.attributes[name])),
                     ("again", lambda: put(name, 1, 3)), ("removed with a value", lambda: D.objects["Odd"].data.attributes.remove(D.objects["Odd"].data.attributes[name]))):
        n = length()
        op()
        L.tick_like(what)
        steps.append(length() - n)
        want[length()] = seen()
    all_pairs(want, str(steps))
    assert [steps[i] for i in (1, 2, 4, 5)] == [1, 1, 1, 1], f"a change of value without a step: {steps}"
    return steps


def other_type(name, dtype, domain):
    """An attribute of the user's own with such a name but another kind: Blender doesn't read it as its own"""
    start("faces")
    want = record([lambda: move("Odd"), lambda: put(name, 0, dtype=dtype, domain=domain), lambda: move("Z")])
    all_pairs(want)


def empties(which):
    me = lambda: D.objects["Odd"].data
    mat = lambda: me().materials.append(D.materials.get("M") or D.materials.new("M"))
    ops = {"slot": [mat, lambda: me().materials.append(None), lambda: me().materials.pop(index=1), lambda: me().materials.pop(index=0)],
           "crease": [lambda: me().attributes.new("crease_edge", "FLOAT", "EDGE") and None, lambda: move("Z"),
                      lambda: me().attributes.remove(me().attributes["crease_edge"])],
           "crease_vert": [lambda: me().attributes.new("crease_vert", "FLOAT", "POINT") and None, lambda: move("Z"),
                           lambda: me().attributes.remove(me().attributes["crease_vert"])],
           "uv": [lambda: me().uv_layers.new(name="E") and None, lambda: move("Z"), lambda: me().uv_layers.remove(me().uv_layers["E"])],
           "mask": [lambda: me().attributes.new(".sculpt_mask", "FLOAT", "POINT") and None, lambda: move("Z"),
                    lambda: me().attributes.remove(me().attributes[".sculpt_mask"])],
           "seam in edit": [lambda: in_edit("Odd", bpy.ops.mesh.mark_seam), lambda: in_edit("Odd", lambda: bpy.ops.mesh.mark_seam(clear=True)), lambda: move("Z")],
           "sharp in edit": [lambda: in_edit("Odd", bpy.ops.mesh.mark_sharp), lambda: in_edit("Odd", lambda: bpy.ops.mesh.mark_sharp(clear=True)), lambda: move("Z")],
           "flat": [lambda: in_edit("Odd", bpy.ops.mesh.faces_shade_smooth), lambda: in_edit("Odd", bpy.ops.mesh.faces_shade_flat), lambda: move("Z")],
           "hide in edit": [lambda: in_edit("Odd", bpy.ops.mesh.hide), lambda: in_edit("Odd", bpy.ops.mesh.reveal), lambda: move("Z")],
           "assign": [mat, lambda: me().materials.append(D.materials.new("N")), lambda: put("material_index", 1), lambda: put("material_index", 0),
                      lambda: in_edit("Odd", raise_z), lambda: put("material_index", 1, 4)]}[which]
    start("faces")
    if which == "flat":
        put("sharp_face", 1)
    all_pairs(record(ops))


# ---- 6: Blender's own Ctrl+Z
def ctrl_z(setup, ops, jump=None):
    H.fresh()
    setup()
    L.track_all()
    L.tick_like("start")
    r = RU.RealUndo()
    try:
        looks = {0: seen()}
        for i, op in enumerate(ops):
            r.op(f"op{i}", op)
            looks[r.at] = seen()
        if jump is not None:
            for p in jump:
                goto(length() + p if p < 0 else p)
                L.tick_like("t")
                looks[r.at] = seen()
        top, bad = r.at, []
        for d in ["undo"] * top + ["redo"] * top + ["undo", "undo", "redo", "redo"]:
            n = length()
            _label, problems = r.move(d)
            L.tick_like("after")
            diff = differ(looks[r.at], seen())
            if length() != n or problems or diff:
                bad.append(f"{d} to {r.at}: steps {n}->{length()} {str(problems)[:150]} {diff[:150]}")
        assert not bad, f"{len(bad)} bad; " + " | ".join(bad[:2])
    finally:
        r.close()


# ---- 7: linked collections
def make_library(path, uid=None):
    inner, outer = D.collections.new("Inner"), D.collections.new("LibColl")
    outer.children.link(inner)
    outer.objects.link(D.objects.new("LibA", D.meshes.new("LibAMesh")))
    if uid:
        outer[idmap.UID_PROP] = uid
    os.makedirs(os.path.dirname(path), exist_ok=True)
    D.libraries.write(path, {outer}, fake_user=True)
    for c in (inner, outer):
        D.collections.remove(c)
    D.objects.remove(D.objects["LibA"])


def link(path, parent=None):
    with D.libraries.load(path, link=True) as (_src, dst):
        dst.collections = ["LibColl"]
    (parent or C.scene.collection).children.link(dst.collections[0])


def linked():
    return next(c for c in D.collections if c.library is not None and c.name == "LibColl")


def exclude(value=True):
    next(c for c in C.view_layer.layer_collection.children if c.collection == linked()).exclude = value


LIBN = itertools.count()


def lib_setup(uid=None, now=True):
    path = os.path.join(TMP, f"lib{next(LIBN)}", "lib.blend")

    def setup():
        make_library(path, uid)
        if now:
            link(path)
        mesh("Local", CUBE[0], (), CUBE[1])
        C.scene.collection.children.link(D.collections.new("Mine"))
    return setup, path


def lib_ops():
    top = C.scene.collection
    return [lambda: move("Local"), exclude, lambda: exclude(False), lambda: top.children.unlink(linked()), lambda: move("Local"),
            lambda: D.collections["Mine"].children.link(linked()), lambda: move("Local")]


def lib_jumps(uid, after):
    H.fresh()
    setup, path = lib_setup(uid)
    setup()
    want = record(lib_ops())
    if after == "reopen":
        reopen(os.path.join(os.path.dirname(path), "main.blend"))
        L.tick_like("opened")
        at(max(want), want, max(want), "after opening")
    if after == "relative":
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.dirname(path), "main.blend"))
        for op in (bpy.ops.file.make_paths_absolute, bpy.ops.file.make_paths_relative):
            op()
            L.tick_like("paths")
            at(max(want), want, max(want), op.idname())
    if after == "moved":
        old, new = os.path.dirname(path), os.path.dirname(path) + "_new"
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(old, "main.blend"))
        bpy.ops.file.make_paths_relative()
        bpy.ops.wm.save_mainfile()
        bpy.ops.wm.read_homefile(use_empty=True)
        shutil.move(old, new)
        bpy.ops.wm.open_mainfile(filepath=os.path.join(new, "main.blend"))
        prefs.FORCE["record_scope"] = "EVERYTHING"
        L.tick_like("opened")
        at(max(want), want, max(want), "after opening the moved folder")
    all_pairs(want, after)


def lib_link_op(uid):
    H.fresh()
    setup, path = lib_setup(uid, now=False)
    setup()
    all_pairs(record([lambda: move("Local"), lambda: link(path), lambda: move("Local"), lambda: C.scene.collection.children.unlink(linked())]))


GEN = r'''
import sys, json, os
sys.path.insert(0, {build!r}); sys.path.insert(1, {root!r})
import hindsight, hindsight.bl
import tests
sys.argv = [sys.argv[0]]
import importlib.util
spec = importlib.util.spec_from_file_location("chk384", {me!r}); m = importlib.util.module_from_spec(spec)
m_run = spec.loader.exec_module(m)
import hindsight; assert hindsight.__file__.replace("\\", "/").startswith({build!r}.replace("\\", "/")), hindsight.__file__
m.old_make({path!r}, {uid!r})
print("GENERATED")
'''


def old_make(path, uid):
    H.fresh()
    make_library(path, uid)
    link(path)
    mesh("Local", CUBE[0], (), CUBE[1])
    C.scene.collection.children.link(D.collections.new("Mine"))
    C.scene.collection.children.link(D.collections.new("Other"))
    top = C.scene.collection
    want = record([lambda: move("Local"), lambda: top.children.unlink(D.collections["Mine"]), lambda: move("Local"),
                   lambda: top.children.link(D.collections["Mine"]), lambda: move("Local")])
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.dirname(path), "main.blend"))
    with open(path + ".json", "w") as fh:
        json.dump({str(k): v for k, v in want.items()}, fh)


def older_file(uid):
    base = os.path.join(TMP, "oldbuild")
    if not os.path.isdir(base):
        tar = subprocess.run(["git", "-C", H.ROOT, "archive", "2cef445c820fc8c2b3930351da037d50fafb90ee", "hindsight"], capture_output=True, check=True)
        with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as t:
            t.extractall(base)
    path = os.path.join(TMP, f"older{next(LIBN)}", "lib.blend")
    script = path + ".py"
    os.makedirs(os.path.dirname(path))
    with open(script, "w") as fh:
        fh.write(GEN.format(build=base, root=H.ROOT, me=os.path.abspath(__file__), path=path, uid=uid))
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", script] if exe else [sys.executable, script]
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=600, env=dict(os.environ, CHK384_LIB="1"))
    if "GENERATED" not in r.stdout:
        raise RuntimeError("old build: " + (r.stdout + r.stderr)[-190:])
    with open(path + ".json") as fh:
        want = {int(k): v for k, v in json.load(fh).items()}
    H.fresh()
    bpy.ops.wm.open_mainfile(filepath=os.path.join(os.path.dirname(path), "main.blend"))
    prefs.FORCE["record_scope"] = "EVERYTHING"
    L.tick_like("opened")

    def plain(x):
        return json.loads(json.dumps(x))
    end = max(want)
    for a, b in [(end, end), *itertools.permutations(sorted(want), 2)]:
        for p in (a, b):
            goto(p)
            L.tick_like("t")
            bad = differ(want[p], plain(seen()))
            assert length() == end and not bad, f"{a}->{b} at {p}: {end} steps now {length()}; {bad}"


def main():
    for kind in KINDS:
        for mode in ("EDIT", "SCULPT", "WEIGHT_PAINT", "VERTEX_PAINT"):
            for push in (False, True):
                for tick in (True, False):
                    case(f"mode {kind} {mode} push={int(push)} tick={int(tick)}", from_mode, kind, mode, push, tick)
                if kind != "none" and not (kind == "multires" and mode == "SCULPT"):
                    for back in (0, 2):
                        case(f"unfinished {kind} {mode} push={int(push)} to {back}", unfinished, kind, mode, push, back)
        if kind != "none":
            for push in (False, True):
                case(f"past {kind} push={int(push)}", in_the_past, kind, push)
                for edits in ((), ("Odd",), ("Two",), ("Odd", "Two")):
                    for tick in (True, False):
                        case(f"two {kind} edits={'+'.join(edits) or '-'} push={int(push)} tick={int(tick)}", two, kind, edits, push, tick)
        for mode in ("OBJECT", "EDIT", "SCULPT"):
            for where in ("end", "mid", "start"):
                case(f"saved {kind} {mode} {where}", saved, kind, mode, where)
    for name, _t, _d in ZERO:
        if name != ".uv_seam" or bpy.app.version >= (5, 0):
            case(f"zero {name}", zero_values, name)
    for spec in (("material_index", "FLOAT", "POINT"), ("sharp_face", "BOOLEAN", "POINT"), ("uv_seam", "FLOAT", "CORNER"), ("sharp_edge", "INT", "FACE")):
        case(f"own attribute {spec}", other_type, *spec)
    for which in ("slot", "crease", "crease_vert", "uv", "mask", "seam in edit", "sharp in edit", "flat", "hide in edit", "assign"):
        case(f"empties {which}", empties, which)
    for kind in KINDS:
        for jump in (None, (-2,), (0, 3)):
            case(f"ctrl-z {kind} jump={jump}", ctrl_z, lambda: (build(kind), mesh("Z", CUBE[0], (), CUBE[1])), ops_of(kind), jump)
    for uid in (None, "0123456789abcdef"):
        u = "id" if uid else "no id"
        for after in ("", "reopen", "relative", "moved"):
            case(f"linked ({u}) {after or 'jumps'}", lib_jumps, uid, after)
        case(f"linked ({u}) link is a step", lib_link_op, uid)
        for jump in (None, (-2,), (0, 3)):
            case(f"linked ({u}) ctrl-z jump={jump}", ctrl_z, lib_setup(uid)[0], [lambda i=i: lib_ops()[i]() for i in range(7)], jump)
        setup, path = lib_setup(uid, now=False)
        case(f"linked ({u}) ctrl-z over the link", ctrl_z, setup, [lambda: move("Local"), lambda: link(path), lambda: move("Local")])
        case(f"older file ({u})", older_file, uid)
    shutil.rmtree(TMP, ignore_errors=True)
    ver = bpy.app.version_string.split()[0]
    os.makedirs(os.path.join(H.ROOT, ".tmp", "results"), exist_ok=True)
    with open(os.path.join(H.ROOT, ".tmp", "results", f"chk384_{ver}_{sys.platform}.json"), "w") as fh:
        json.dump({"out": OUT, "info": INFO}, fh, indent=0)
    red = [o for o in OUT if o[0] != "ok"]
    print(f"CHK384 {ver}: {len(OUT)} cases, {len(red)} not ok")
    for o in red[:24]:
        print("  ", *(s[:200] for s in o))
    print("PASS chk384" if not red else "FAIL chk384", flush=True)
    os._exit(1 if red else 0)


if not os.environ.get("CHK384_LIB"):
    main()
