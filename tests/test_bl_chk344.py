"""Throwaway checks of PR 344: prints one CHK line per case; bad ones start with CHK !!"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile, traceback
import numpy as np
import bpy
import bmesh
import hindsight
import tests.harness as H
from hindsight.bl import runtime, prefs, datarec
try:
    from hindsight.core.step import is_wall
except ImportError:          # the base branch
    def is_wall(b):
        return False
from hindsight.core.types import SETTINGS
C = bpy.context
N = "Ob"

import builtins
def print(*a, **k):
    k.pop("flush", None); builtins.print(*a, flush=True)
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ci-out"); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, os.path.basename(__file__)[:-3] + ".txt"), "a", encoding="utf8") as f: f.write(" ".join(map(str, a)) + "\n")


def setup(tr=False, crash="LAST_SAVED"):
    H.fresh()
    SETTINGS.crash_recovery = crash
    C.preferences.filepaths.save_version = 0
    if tr:
        prefs.FORCE["record_scope"] = "EVERYTHING"


def snap(ob):
    me = ob.data
    d = {k: v.tobytes() for k, v in H.snapshot(ob).items() if "select" not in k and not k.startswith("attr:.")}
    if len(ob.vertex_groups):
        d["_w"] = repr([(g.name, [round(next((e.weight for e in v.groups if e.group == g.index), -1), 5) for v in me.vertices])
                        for g in ob.vertex_groups])
    if me.shape_keys:
        d["_sk"] = repr([(k.name, [round(c, 5) for p in k.data for c in p.co]) for k in me.shape_keys.key_blocks])
    return d


def diff(a, b):
    return sorted(k.split("/")[0][:24] for k in set(a) | set(b) if a.get(k) != b.get(k))


def poke(ob, i=0):
    bm = bmesh.new(); bm.from_mesh(ob.data); bm.faces.ensure_lookup_table()
    bmesh.ops.poke(bm, faces=[bm.faces[i]]); bm.to_mesh(ob.data); bm.free(); ob.data.update()


def cut(ob):
    bm = bmesh.new(); bm.from_mesh(ob.data); bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=bm.verts[:20], context="VERTS"); bm.to_mesh(ob.data); bm.free(); ob.data.update()


def rec(ob, st, fn, tr, mode="SCULPT"):
    H.enter(ob, mode)
    fn()
    if tr and mode == "OBJECT":
        datarec.catch_up(ob, "x")
    else:
        runtime.commit(ob, full=mode == "OBJECT")
    H.enter(ob, "OBJECT")
    st[runtime.history_of(ob).cursor] = snap(ob)


def base(tag, topo, tr, extras=False, n=600, build=None):
    setup(tr)
    ob = H.make_mesh(n, name=N)
    if extras:
        g = ob.vertex_groups.new(name="G"); g.add(list(range(100)), 0.5, "REPLACE")
        ob.shape_key_add(name="Basis"); ob.shape_key_add(name="K").data[3].co.z += 2
    if build:
        build(ob)
    if tr:
        datarec.set_tracked(ob, True)
    H.enter(ob, "OBJECT")
    runtime.ensure_state(ob, refresh=True)
    st = {0: snap(ob)}
    rec(ob, st, lambda: H.fake_stroke(ob, 1, n=60), tr)
    if topo:
        rec(ob, st, lambda: poke(ob), tr, "OBJECT")
    rec(ob, st, lambda: H.fake_stroke(ob, 2, n=60), tr)
    path = os.path.join(tempfile.mkdtemp(prefix="chk_"), tag + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path, st


def outside(path, fn):
    H.fresh(register=False)
    C.preferences.filepaths.save_version = 0
    bpy.ops.wm.open_mainfile(filepath=path)
    fn(bpy.data.objects.get(N))
    bpy.ops.wm.save_mainfile()


def opened(path, tr=False, crash="LAST_SAVED", name=N):
    setup(tr, crash)
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects.get(name)
    return ob, runtime.history_of(ob) if ob else None


def notes():
    return [t[:60] for _s, t in runtime.load_notes if "wasn't running" in t]


def walk(ob, h, st, now=None):
    """Every reachable position against what it was. Returns the list of wrong ones."""
    bad = []
    lo, hi = h.reach()
    last = len(h.entries)
    H.enter(ob, "OBJECT")
    if now is not None:
        st = {**st, last: now}
    for i in [*range(hi, lo - 1, -1), *range(lo, hi + 1)]:
        runtime.goto(C, i)
        if h.cursor != i:
            bad.append((i, f"cursor {h.cursor}"))
        elif i in st and (d := diff(snap(ob), st[i])):
            bad.append((i, d))
    return bad


def line(tag, ok, *what):
    print("CHK" + ("   " if ok else " !! ") + tag, "|", *what, flush=True)


def case(tag, fn):
    try:
        fn(tag)
    except Exception as e:
        tb = traceback.extract_tb(e.__traceback__)[-1]
        line(tag, False, "RAISED", type(e).__name__, str(e)[:200].replace("\n", " "), os.path.basename(tb.filename), tb.lineno)


def describe(ob, h, n0):
    return (f"steps {n0}->{len(h.entries)} walls {[i for i, e in enumerate(h.entries) if is_wall(e._bc[0])]} reach {h.reach()} cur {h.cursor}"
            f" labels {[e.meta.get('label') for e in h.entries[n0:]]} notes {notes()}")


def one(mut, topo, tr, extras=False, build=None, prep=None):
    def go(tag):
        path, st = base("m", topo, tr, extras, build=build)
        n0 = max(st)
        outside(path, mut)
        if prep:
            prep()
        ob, h = opened(path, tr)
        now = snap(ob)
        if h is None:
            return line(tag, False, "no history", notes())
        d = describe(ob, h, n0)
        bad = walk(ob, h, st, now)
        bpy.ops.wm.save_mainfile()
        n1 = len(h.entries)
        ob, h = opened(path, tr)
        again = [] if diff(snap(ob), now) == [] else ["mesh after reopening", diff(snap(ob), now)]
        ok = not bad and not again and len(h.entries) == n1 >= n0 and not notes()
        line(tag, ok, d, "BAD", bad, again, f"after save+open: {len(h.entries)} notes {notes()}")
    return go


def other_mesh(shared):
    def f(ob):
        q = H.make_mesh(300, name="Q")
        ob.data = q.data
        if not shared:
            bpy.data.objects.remove(q)
    return f


def recreate(ob):
    me = ob.data
    bpy.data.objects.remove(ob); bpy.data.meshes.remove(me)
    o = H.make_mesh(400, name=N); o.location.x = 3


def material(ob):
    for k in "ab":
        ob.data.materials.append(bpy.data.materials.new(k))
    ob.data.polygons.foreach_set("material_index", np.arange(len(ob.data.polygons), dtype=np.int32) % 2)


def weights(ob):
    ob.vertex_groups["G"].add(list(range(50)), 0.9, "REPLACE")


def shape(ob):
    ob.data.shape_keys.key_blocks["K"].data[7].co.z += 1


def uv(ob):
    l = ob.data.uv_layers.active or ob.data.uv_layers.new(name="UVMap")
    a = np.random.default_rng(1).random(len(l.data) * 2).astype(np.float32); l.data.foreach_set("uv", a)


def no_extras(ob):
    ob.vertex_groups.clear(); ob.shape_key_clear()


def dup(ob):
    c = ob.copy(); c.data = ob.data.copy(); C.collection.objects.link(c); H.fake_stroke(ob, 50, n=60)


both = lambda *f: lambda ob: [g(ob) for g in f]
move = lambda ob: H.fake_stroke(ob, 50, n=60)
MUTS = {"points": move, "added": lambda ob: poke(ob, 5), "removed": cut, "othermesh-own": other_mesh(False),
        "othermesh-shared": other_mesh(True), "recreated": recreate, "materials": material, "uv": uv, "duplicated": dup}
for name, m in MUTS.items():
    for topo in (False, True):
        for tr in (False, True):
            case(f"{name} topo={topo} tracked={tr}", one(m, topo, tr))
EX = {"weights": weights, "shape": shape, "points+weights": both(move, weights), "points+extras-removed": both(no_extras, move), "extras+points": move}
for name, m in EX.items():
    for tr in (False, True):
        case(f"EX {name} tracked={tr}", one(m, True, tr, True))


def late_extras(tag):
    """weights and a shape key made after the whole-mesh step and saved; taken away outside. Not recorded with Record everything."""
    path, st = base("late", True, False)
    setup(); bpy.ops.wm.open_mainfile(filepath=path); ob = bpy.data.objects[N]
    ob.vertex_groups.new(name="G").add(list(range(100)), 0.5, "REPLACE")
    saved = snap(ob); bpy.ops.wm.save_mainfile()
    outside(path, both(no_extras, move))
    ob, h = opened(path); n0 = max(st)
    d = describe(ob, h, n0)
    lo, _ = h.reach()
    if lo <= n0:
        runtime.goto(C, n0)
        line(tag, diff(snap(ob), saved) == [], d, "saved position differs from the saved file in", diff(snap(ob), saved))
    else:
        line(tag, True, d)
case("late extras removed outside", late_extras)


def big_weights(tag):
    """over the limit for keeping weights with a topology step (300,000 vertices; lowered here): are the weights there after going back and forward?"""
    keep = runtime.EXTRAS_TOPO_MAX
    try:
        runtime.EXTRAS_TOPO_MAX = 100
        one(move, True, False, True)(tag)
    finally:
        runtime.EXTRAS_TOPO_MAX = keep
case("weights over EXTRAS_TOPO_MAX", big_weights)


def renamed(tag):
    for topo in (False, True):
        path, st = base("ren", topo, False); n0 = max(st)
        outside(path, lambda ob: (setattr(ob, "name", "New"), setattr(ob.data, "name", "NewMe")))
        ob, h = opened(path, name="New")
        line(f"{tag} only topo={topo}", len(h.entries) == n0 and not walk(ob, h, st), describe(ob, h, n0))
        outside(path, lambda _: move(bpy.data.objects["New"]))
        ob, h = opened(path, name="New"); now = snap(ob); d = describe(ob, h, n0); bad = walk(ob, h, st, now)
        line(f"{tag}+points topo={topo}", not bad and len(h.entries) == n0 + 1, d, bad)
case("renamed", renamed)


def stepping(tag):
    """three objects; two changed outside; stepping back with the key reaches the third's steps?"""
    for tr in (False, True):
        for topo in (False, True):
            path, st = base("two", topo, tr)
            setup(tr); bpy.ops.wm.open_mainfile(filepath=path)
            sts = {}
            for nm in ("P", "R"):
                o = H.make_mesh(300, name=nm, location=(4, 0, 0))
                if tr:
                    datarec.set_tracked(o, True)
                runtime.ensure_state(o, refresh=True); s = sts[nm] = {}; s[runtime.history_of(o).cursor if runtime.history_of(o) else 0] = snap(o)
                for k in (1, 2):
                    rec(o, s, lambda: H.fake_stroke(o, k, n=30), tr)
            bpy.ops.wm.save_mainfile()
            for glob in ("control", False, True):
                if glob is False:
                    outside(path, lambda ob: (move(ob), move(bpy.data.objects["P"])))
                ob, h = opened(path, tr)
                r = bpy.data.objects["R"]; hr = runtime.history_of(r); hp = runtime.history_of(bpy.data.objects["P"])
                C.view_layer.objects.active = r
                C.scene.hindsight.use_global = bool(glob)
                c0 = hr.cursor; trail = []
                for _ in range(12):
                    bpy.ops.hindsight.step_back()
                    trail.append((h and h.cursor, hp and hp.cursor, hr.cursor))
                line(f"{tag} tracked={tr} topo={topo} global={glob}", hr.cursor == min(sts["R"]), f"R from {c0} to {hr.cursor}; trail {trail[:3]}..{trail[-1]}",
                     f"notes {len(notes())}")
case("step back key", stepping)


def linked(tag):
    for topo in (False, True):
        path, st = base("lnk", topo, False); n0 = max(st)
        setup(); bpy.ops.wm.open_mainfile(filepath=path); ob = bpy.data.objects[N]
        l = bpy.data.objects.new("L", ob.data); C.collection.objects.link(l)
        rec(l, {}, lambda: H.fake_stroke(l, 9, n=30), False)
        runtime._tick_once(); hs = [runtime.history_of(o) for o in (ob, l)]
        before = [len(x.entries) if x else None for x in hs]
        bpy.ops.wm.save_mainfile()
        outside(path, move)
        ob, h = opened(path); now = snap(ob); l = bpy.data.objects["L"]; hl = runtime.history_of(l)
        d = describe(ob, h, n0) if h else "none"
        bad = walk(ob, h, st if before[0] == n0 else {}, now) if h else []
        line(f"{tag} topo={topo}", not bad, "before", before, "same history", hs[0] is hs[1], "after", d, "L", (len(hl.entries), hl.reach()) if hl else None, bad)
case("linked duplicate", linked)


def again(tag):
    for topo in (False, True):
        path, st = base("again", topo, False, n=20000); sizes = [os.path.getsize(path)]
        for r in range(3):
            outside(path, lambda ob: H.fake_stroke(ob, 60 + r, n=60)); a = os.path.getsize(path)
            ob, h = opened(path); st[h.cursor] = snap(ob)
            rec(ob, st, lambda: H.fake_stroke(ob, 80 + r, n=60), False)
            bpy.ops.wm.save_mainfile(); sizes.append((a, os.path.getsize(path)))
        outside(path, move); ob, h = opened(path)
        line(f"{tag} topo={topo}", not (bad := walk(ob, h, st, snap(ob))), describe(ob, h, 0)[:330], bad, "sizes", sizes)
case("outside, sculpted, outside again x3", again)


def crash(tag):
    for topo in (False, True):
        path, st = base("crash", topo, False); n0 = max(st)
        outside(path, move)
        ob, h = opened(path); st[h.cursor] = snap(ob)                  # opened, nothing done, crash
        ob, h = opened(path, crash="INTERRUPTED")
        d = describe(ob, h, n0); bad = walk(ob, h, st)
        line(f"{tag} right after opening topo={topo}", not bad and len(h.entries) == n0 + 1, d, bad)
        ob, h = opened(path); rec(ob, st, lambda: H.fake_stroke(ob, 70, n=60), False)     # a stroke, crash, changed outside again
        outside(path, lambda ob: H.fake_stroke(ob, 71, n=60))
        ob, h = opened(path, crash="INTERRUPTED"); now = snap(ob)
        d = describe(ob, h, n0); bad = walk(ob, h, st, now)
        line(f"{tag} then outside again topo={topo}", not bad and len(h.entries) > n0, d, bad)
case("crash", crash)


def off_on(tag):
    for topo in (False, True):
        path, st = base("off", topo, False); n0 = max(st)
        setup(); bpy.ops.wm.open_mainfile(filepath=path)
        hindsight.unregister(); move(bpy.data.objects[N]); hindsight.register()
        for _ in range(3):
            try:
                runtime._tick_once()
            except Exception as e:
                print("tick", e)
        ob = bpy.data.objects[N]; h = runtime.history_of(ob); now = snap(ob)
        if h is None:
            line(f"{tag} topo={topo}", False, "no history after switching on"); continue
        d = describe(ob, h, n0); bad = walk(ob, h, st, now)
        line(f"{tag} topo={topo}", not bad and len(h.entries) >= n0, d, bad)
case("off and on in one session", off_on)


def undo(tag):
    for topo in (False, True):
        path, st = base("undo", topo, False); n0 = max(st)
        outside(path, move)
        ob, h = opened(path); now = snap(ob); n = len(h.entries); st[n] = now
        bpy.ops.ed.undo_push(message="Original")
        ob.location.x += 1; bpy.ops.ed.undo_push(message="move"); bpy.ops.ed.undo(); runtime._tick_once()
        ob = bpy.data.objects[N]; h = runtime.history_of(ob)
        same = diff(snap(ob), now); d = describe(ob, h, n0); bad = walk(ob, h, st)
        line(f"{tag} topo={topo}", not same and not bad and len(h.entries) == n, d, same, bad)
case("undo after opening", undo)


def join_after_wall(tag):
    path, st = base("jw", False, False)
    setup(); bpy.ops.wm.open_mainfile(filepath=path)
    o = H.make_mesh(300, name="Z"); sz = {0: snap(o)}
    runtime.ensure_state(o, refresh=True)
    for k in (1, 2):
        rec(o, sz, lambda: H.fake_stroke(o, k, n=30), False)
    bpy.ops.wm.save_mainfile(); outside(path, move)
    ob, h = opened(path); o = bpy.data.objects["Z"]
    before = (h.reach(), runtime.history_of(o).reach())
    for x in (ob, o):
        x.select_set(True)
    C.view_layer.objects.active = ob
    r = bpy.ops.hindsight.join("EXEC_DEFAULT"); runtime._tick_once()
    h = runtime.history_of(ob); lo, hi = h.reach()
    line(tag, lo <= max(before[1]), r, "reach before", before, "after", (lo, hi), "steps", [(e.meta.get("label"), e.kind) for e in h.entries])
case("join with an object that has steps", join_after_wall)

print("CHK DONE", flush=True)


def show():
    assert False, "red on purpose: the runner prints only red files"


H.run(show)
H.finish()
