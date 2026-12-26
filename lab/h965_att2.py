"""h965_att.py [CASE ...]: attacks on #965. Every case: play, walk back and forward, save at places, open, walk again. Compares WHICH steps and every object's modifiers."""
import os, sys, time, statistics, traceback, shutil
W = os.environ["PYTHONPATH"].split(os.pathsep)[0]
sys.path.insert(0, W)
import bpy, hindsight
print("RESULT product", hindsight.__file__, bpy.app.version_string, flush=True)
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import h965_t as T
from hindsight.bl import datarec, prefs, runtime
D, C, O = bpy.data, bpy.context, bpy.ops
V5 = bpy.app.version >= (5, 0, 0)
FILE, LIB, LIB2 = T.FILE, T.LIB, os.path.join(T.DIR, "sub", "lib.blend")
os.makedirs(os.path.dirname(LIB2), exist_ok=True)
which, count = T.which, T.count
Q = os.path.join(T.DIR, "moved.blend")


def floats(m):
    """[(holder, key)] of a modifier's float inputs (5.2 on: modifier.properties.inputs.<id>.value)"""
    i = getattr(getattr(m, "properties", None), "inputs", None)
    if not m.node_group:
        return []
    if i is None:
        return [(m, k) for k in m.keys() if isinstance(m[k], float)]
    ids = [x.identifier for x in m.node_group.interface.items_tree if getattr(x, "socket_type", "") == "NodeSocketFloat" and x.in_out == "INPUT"] if m.node_group else []
    return [(getattr(i, k), "value") for k in ids if hasattr(i, k)]


def val(m):
    if m.type != "NODES":
        return None
    return [round(h[k] if h is m else h.value, 3) for h, k in floats(m)]


def state(lib=True):
    return {o.name: (len(o.data.vertices) if o.type == "MESH" else 0, bool(o.type == "MESH" and len(o.data.polygons) and o.data.polygons[0].use_smooth),
            [(m.name, m.type == "NODES" and m.node_group and (m.node_group.name, bool(m.node_group.library)), val(m)) for m in o.modifiers]) for o in D.objects}


def sel(*names):
    O.object.select_all(action="DESELECT")
    for n in names:
        D.objects[n].select_set(True)
    C.view_layer.objects.active = D.objects[names[0]]


def auto(*names):
    def smooth():
        sel(*names)
        if V5:
            O.object.shade_auto_smooth()
        else:       # (cancelled in the background there: the same group, by script)
            with D.libraries.load([p for p in T.ASSETS if "smooth_by_angle" in p or "geometry_nodes_essentials" in p][0], link=True) as (s, d):
                d.node_groups = [g for g in s.node_groups if g == "Smooth by Angle"]
            for n in names:
                D.objects[n].modifiers.new("Smooth by Angle", "NODES").node_group = d.node_groups[0]
    return smooth


def angle(n):
    def turn():
        m = D.objects[n].modifiers[0]
        h, k = floats(m)[0]
        if h is m:
            m[k] = 1.25
        else:
            h.value = 1.25
        D.objects[n].update_tag()
    return turn


def on(f, *names, **k):
    def step():
        sel(*names)
        f(**k)
    step.__name__ = getattr(f, "idname", lambda: "op")() if callable(getattr(f, "idname", None)) else "op"
    return step


def flat(*n): return on(O.object.shade_flat, *n)
def mv(n):
    def mv_():
        D.objects[n].location.x += 1
    return mv_


def link(path, n, name="G", **how):
    def grp():
        with D.libraries.load(path, **how) as (s, d):
            d.node_groups = [name]
        D.objects[n].modifiers.new("N", "NODES").node_group = d.node_groups[0]
    return grp


def local(n):
    def loc():
        D.objects[n].modifiers["N"].node_group.make_local()
    return loc


def scene2():
    s = D.scenes.new("S2")
    s.collection.objects.link(D.objects["B"])


def off(n):
    def gone():
        D.objects[n].modifiers.clear()
    return gone


CASES = {
    "five": [auto("A", "B", "C", "E", "F"), mv("A"), angle("B"), flat("A", "B", "C", "E", "F"), mv("C")],
    "scenes": [scene2, auto("A", "B"), mv("B"), flat("A", "B"), mv("A")],
    "apply": [auto("A"), angle("A"), on(O.object.modifier_apply, "A", modifier="Smooth by Angle"), mv("A")],
    "remove": [auto("A"), off("A"), mv("A"), auto("B"), off("B"), mv("B")],
    "join": [auto("A", "B"), mv("A"), on(O.object.join, "A", "B"), mv("A")],
    "altd": [auto("A"), on(O.object.duplicate, "A", linked=True), mv("A"), flat("A"), mv("A")],
    "shiftd": [auto("A"), on(O.object.duplicate, "A"), mv("A"), flat("A", "A.001"), mv("A")],
    "delete": [auto("A", "B"), mv("A"), on(O.object.delete, "A"), off("B"), mv("B")],
    "samename": [link(LIB, "A", link=True), link(LIB2, "B", link=True), mv("A"), off("A"), off("B"), mv("B")],
    "local": [link(LIB, "A", link=True), local("A"), mv("A"), off("A"), mv("A")],
    "append": [link(LIB, "A", link=False), mv("A"), off("A"), mv("A")],
    "linked": [link(LIB, "A", link=True), mv("A"), off("A"), mv("A")],
}
if V5:
    CASES["samepack"] = [link(LIB, "A", link=True, pack=True), link(LIB, "B", link=True), link(LIB2, "C", link=True, pack=True), mv("A"), off("A"), off("B"), off("C"), mv("B")]


def begin():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for i, n in enumerate("ABCEF"):
        O.mesh.primitive_cube_add(location=(3 * i, 0, 0))
        C.object.name = n
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    look()


def walk(name, tag, was, seen, bad):
    P = sorted(seen)
    for k in (*P[::-1], *P, P[0]):
        goto("global", k)
        if which() != was:
            bad.append((tag, k, "STEPS", sorted(x[1:] for x in was ^ which())[:4]))
            return
        s = state()
        if s != seen[k]:
            bad.append((tag, k, "STATE", [(n, s.get(n), seen[k].get(n)) for n in sorted(s.keys() | seen[k].keys()) if s.get(n) != seen[k].get(n)][:2]))
            return


def case(name, acts):
    bad, k = [], 0
    n = len(acts) + 1
    for saved in (None, *range(n)):
        begin()
        seen = {count(): state()}
        for f in acts:
            was = which()
            act(f)
            if not was <= which():
                bad.append((saved, f.__name__, "CUT AT ACT"))
            seen[count()] = state()
        was, P = which(), sorted(seen)
        if saved is None:
            walk(name, "live", was, seen, bad)
            continue
        if saved >= len(P):
            break
        goto("global", P[saved])
        O.wm.save_as_mainfile(filepath=FILE)
        O.wm.open_mainfile(filepath=FILE)
        look()
        walk(name, "saved%d" % saved, was, seen, bad)
        k += 1
    print("RESULT", name, "places", k, "OK" if not bad else "BAD %d" % len(bad), str(bad[:3])[:420], flush=True)


def missing(how):
    """the library is renamed, moved or missing at the opening, the slider at the start: no step goes or comes"""
    begin()
    for f in CASES["linked"]:
        act(f)
    was, n = which(), count()
    goto("global", 0)
    O.wm.save_as_mainfile(filepath=FILE)
    shutil.move(LIB, Q)
    try:
        O.wm.open_mainfile(filepath=FILE)
        look()
        r = []
        for k in (n, 0, 1, n):
            goto("global", k)
            r.append(which() == was)
        O.wm.save_as_mainfile(filepath=FILE)
    finally:
        shutil.move(Q, LIB)
    O.wm.open_mainfile(filepath=FILE)
    look()
    goto("global", 1)
    print("RESULT missing", "steps same", r, which() == was, "| library back:", state()["A"][2], flush=True)


def many(n, **how):
    """n linked things no step names: the time of a save, the file's size, what is still there after opening"""
    begin()
    act(link(LIB, "A", link=True)); act(off("A"))
    with D.libraries.load(LIB2, link=True, **how) as (s, d):
        d.materials = [m for m in s.materials][:n]
    look()
    r = []
    for turn in range(3):
        t = []
        for _ in range(3):
            a = time.perf_counter(); O.wm.save_as_mainfile(filepath=FILE); t.append(time.perf_counter() - a)
        r.append(("%.0f ms" % (1000 * statistics.median(t)), "%d kB" % (os.path.getsize(FILE) / 1024)))
        O.wm.open_mainfile(filepath=FILE); look()
        r.append("materials there %d" % len(D.materials))
    print("RESULT many", n, how, r, flush=True)


H.fresh()
D.node_groups.new("G", "GeometryNodeTree").use_fake_user = True
O.wm.save_as_mainfile(filepath=LIB)
for i in range(1000):
    D.materials.new("M%04d" % i).use_fake_user = True
O.wm.save_as_mainfile(filepath=LIB2)
want = [a for a in sys.argv[1:] if a in CASES or a in ("missing", "many")] or [*CASES, "missing", "many"]
for w in want:
    try:
        if w == "missing":
            missing(w)
        elif w == "many":
            many(100); many(1000)
            if V5:
                many(100, pack=True); many(1000, pack=True)
        else:
            case(w, CASES[w])
    except Exception as e:
        print("RESULT", w, "ERROR", repr(e)[:200], traceback.format_exc().splitlines()[-4][:160], flush=True)
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
