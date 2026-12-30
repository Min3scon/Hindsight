"""mk2_attack.py SEED GLOBAL(0/1): every row of the attack; every mesh and every object's mesh at every place, against a
truth noted at each commit. Wanted: a mesh shows its last applied step, and the applied steps of a mesh are its first ones in time."""
import os, sys, random, tempfile, traceback
W = os.environ["HS_W"]
sys.path.insert(0, W)
import bpy
import tests.test_bl_mesh_kin as K
from hindsight.bl import runtime, datarec, idmap
from hindsight.core import globaltl
import hindsight
seed, glob = int(sys.argv[-2]), sys.argv[-1] == "1"
C, D = bpy.context, bpy.data
print("RESULT product", hindsight.__file__, bpy.app.version_string, "seed", seed, "global", glob, "hash", os.environ.get("PYTHONHASHSEED"), flush=True)
SHAPE, USE, FIRST = {}, {}, {}


def of(e):
    return {u for u in ((e.of if e.kind != "DATA" and e.kind != runtime.DATA else None), *((e.meta.get("extra") or {}).get("bodies") or ())) if u}


def look():
    return {idmap.uid_of(m): [tuple(round(c, 3) for c in v.co) for v in m.vertices] for m in D.meshes if idmap.uid_of(m)}


def uses():
    return {idmap.uid_of(o): idmap.uid_of(o.data) for o in D.objects if o.type == "MESH" and idmap.uid_of(o)}


def every():
    return {(h.uid, e.seq): (e.meta.get("label"), e.target) for h in runtime.reg().histories.values() for e in h.entries}


def note(old, before, used):
    now, use = look(), uses()
    new = sorted((e.seq, h.uid, e) for h in runtime.reg().histories.values() for e in h.entries if (h.uid, e.seq) not in old)
    last = {u: s for s, _h, e in new for u in of(e)}
    for s, _h, e in new:
        for u in of(e):
            SHAPE[u, s] = now.get(u) if last[u] == s else before.get(u)
        USE[s] = use if s == new[-1][0] else used
    for u, v in now.items():
        FIRST.setdefault(u, before.get(u, v))
    return len(new)


def act(f, *a):
    old, before, used = every(), look(), uses()
    f(*a)
    K.tick()
    gone = set(old) - set(every())
    assert not gone, ("LOST", f.__name__, len(gone))
    return note(old, before, used)


def check(where, was):
    now, use = look(), uses()
    assert every() == was, ("STEPS", where, len(every()), len(was))
    reg = runtime.reg().histories.values()
    steps = {}
    for h in reg:
        for i, e in enumerate(h.entries):
            for u in of(e):
                steps.setdefault(u, []).append((e.seq, i < h.cursor))
    for u, l in steps.items():
        l.sort()
        on = [s for s, a in l if a]
        assert on == [s for s, _a in l][:len(on)], ("ORDER", where, l)
        want = SHAPE[u, on[-1]] if on else FIRST[u]
        assert u not in now or now[u] == want, ("SHAPE", where, now[u][:6], want[:6])
    for h in reg:
        o = h.members[0] if h.members else None
        if o in use and h.cursor and h.entries[h.cursor - 1].seq in USE:
            want = USE[h.entries[h.cursor - 1].seq].get(o)
            assert want is None or use[o] == want, ("MESH OF", where)


def walk(what, was):
    names = [None] if glob else [o.name for o in D.objects if runtime.history_of(o) is not None]
    for n in names:
        n = n or D.objects[0].name
        C.view_layer.objects.active = D.objects[n]
        top = globaltl.global_length(runtime.reg()) if glob else len(K.hist(n).entries)
        for p in [*range(top, -1, -1), *range(top + 1), *(random.randint(0, top) for _ in range(6)), top]:
            if n not in D.objects:
                n = D.objects[0].name       # back before it was there
            C.view_layer.objects.active = D.objects[n]
            runtime.goto(C, p)
            K.tick()
            if not glob:
                assert K.hist(n).cursor == p, ("ARRIVES", what, n, p, K.hist(n).cursor)
            check((what, n, p), was)


def back(n, k):
    """n's slider k places back from its end (Global: the scene's)."""
    top = globaltl.global_length(runtime.reg()) if glob else len(K.hist(n).entries)
    K.go(n, top - k)


def base():
    for d in (SHAPE, USE, FIRST):
        d.clear()
    K.start(E="e", B="b", C="c")
    runtime.set_global(C, glob)
    note({}, look(), uses())
    act(change, "E", "b")
    for i in range(6):
        act(K.put, random.choice("EB") if i > 3 else "EBEB"[i], (i + 1) / 10)


def change(n, me):
    D.objects[n].data = D.meshes[me]
    C.view_layer.objects.active = D.objects[n]
    C.view_layer.update()
    datarec.finish_operation("Change Mesh")


def topo(n):
    me = D.objects[n].data
    C.view_layer.objects.active = D.objects[n]
    me.vertices.add(3)
    me.update()
    C.view_layer.update()
    datarec.finish_operation("Add Vertices")


def r_turn(): pass
def r_stroke_b_back(): back("E", 2); act(K.put, "B", 0.91)
def r_topo(): act(topo, "B"); act(K.put, "E", 0.8); back("E", 2); act(K.put, "E", 0.92); act(K.put, "B", 0.93)
def r_chain(): act(K.put, "C", 0.5); act(change, "B", "c"); act(K.put, "B", 0.6); act(K.put, "C", 0.7)
def r_never(): K.obj("D", D.meshes["b"]); act(K.put, "E", 0.71)


def r_movie():
    was = every()
    C.view_layer.objects.active = D.objects["E"]
    top = globaltl.global_length(runtime.reg()) if glob else len(K.hist("E").entries)
    for p in [*range(top, 0, -1), *range(top + 1)]:
        runtime.goto._movie = runtime.IN_HANDLER[0] = True
        try:
            runtime.goto(C, p, final=False)
        finally:
            runtime.goto._movie = runtime.IN_HANDLER[0] = False
        K.tick()
        check(("movie", p), was)


def r_undo():
    was = every()
    bpy.ops.ed.undo_push(message="before")
    back("E", 3)
    check("jumped", was)
    for w in ("undo", "redo", "undo"):
        getattr(bpy.ops.ed, w)()
        K.tick()
        check(w, was)
    act(K.put, "B", 0.94)


def r_saved():
    was = every()
    back("E", 2)
    path = os.path.join(tempfile.mkdtemp(), "k.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    K.tick()
    check("opened", was)
    walk("opened", was)
    act(K.put, "E", 0.95)


def join():
    for o in D.objects:
        o.select_set(o.name in "EB")
    C.view_layer.objects.active = D.objects["E"]
    bpy.ops.object.join()
    datarec.finish_operation("Join")


def r_join(): act(join)
def r_deleted(): act(lambda: (D.objects.remove(D.objects["B"]), datarec.finish_operation("Delete"))); back("E", 3); act(K.put, "E", 0.96)


bad = 0
rows = [f for n, f in list(globals().items()) if n.startswith("r_")]
for f in rows:
    random.seed(seed)
    try:
        base()
        f()
        was = every()
        check("end", was)
        walk(f.__name__, was)
        print("RESULT ok", f.__name__, len(was), "steps", flush=True)
    except BaseException as e:
        bad += 1
        print("RESULT BAD", f.__name__, type(e).__name__, str(e)[:260], [(os.path.basename(x.filename), x.lineno) for x in traceback.extract_tb(e.__traceback__)[-2:]], flush=True)
print("RESULT end", len(rows) - bad, "of", len(rows), flush=True)
sys.stdout.flush()
os._exit(bad != 0)
