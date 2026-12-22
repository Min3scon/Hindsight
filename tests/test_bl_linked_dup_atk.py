"""Throwaway attack on PR #412 (chk-409). Never merged."""
import hashlib, os, random, sys, tempfile, time, traceback
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bmesh, bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, meshio, runtime
from hindsight.core import globaltl

C, D = bpy.context, bpy.data
NAMES = "ABCEFGHIJK"
PACK = [""]


def idle():
    """What Blender's idle tick does between two actions: big meshes' topology is packed (runtime.pack_idle_states)."""
    if PACK[0] == "all":
        runtime.TOPO_PACK_MIN[0] = 0
        runtime.pack_idle_states(wait=True)
    elif PACK[0] == "tick":
        for _ in range(40):
            runtime.pack_idle_states()
            if not runtime._PACKING: break
            time.sleep(.02)


ob = lambda n: D.objects[n]
count = lambda: sum(len(h.entries) for h in runtime.reg().histories.values())
groups = lambda: len(globaltl.global_groups(runtime.reg(), runtime._visible_uids()))


def dig(o):
    h = hashlib.sha1()
    for k, v in sorted(H.snapshot(o).items()):
        h.update(k.encode() + v.tobytes())
    if o.data.shape_keys:
        for kb in o.data.shape_keys.key_blocks:
            a = np.empty(len(kb.data) * 3, np.float32)
            kb.data.foreach_get("co", a)
            h.update(kb.name.encode() + a.tobytes())
    return f"{len(o.data.vertices)}v-{h.hexdigest()[:8]}"


class S:
    def __init__(self, n=2, track=True, verts=300, prep=None):
        H.fresh()
        t = H.make_mesh(8, "T"); H.enter(t, "SCULPT"); H.enter(t, "OBJECT"); D.objects.remove(t)
        a = H.make_mesh(verts, "A")
        for i in range(1, n):
            o = D.objects.new(NAMES[i], a.data); C.collection.objects.link(o); o.location = (3 * i, 0, 0)
        if prep:
            prep()
        self.bad, self.off = [], []
        if track:
            for x in [*[o for o in D.objects if o.type == "MESH"], C.scene]:
                datarec.set_tracked(x, True)
            C.view_layer.update()
            datarec.finish_operation("Start")
        self.n, self.g, self.states = count(), groups(), [self.look()]

    def look(self):
        return {o.name: (tuple(round(v, 4) for v in o.location), dig(o)) for o in D.objects
                if o.type == "MESH" and o.library is None and o.users_scene}

    def done(self, what, new=1):
        C.view_layer.update()
        datarec.finish_operation(what)
        idle()
        d, g = count() - self.n, groups()
        if new is not None and d != new:
            self.bad.append(f"{what}: {d} entries, not {new}")
        self.n += d
        grow = g - self.g
        self.states += [None] * (grow - 1) + ([self.look()] if grow > 0 else [])
        self.g = g

    def stroke(self, name, seed, channel="position", new=1):
        H.enter(ob(name), "SCULPT")
        H.fake_stroke(ob(name), seed, n=40, channel=channel)
        runtime.commit(ob(name))
        H.enter(ob(name), "OBJECT")
        self.done(f"stroke {name}", new)

    def move(self, name, v, new=1):
        ob(name).location = v
        self.done(f"move {name}", new)

    def edit(self, name, topo=False, new=1):
        H.enter(ob(name), "EDIT")
        bm = bmesh.from_edit_mesh(ob(name).data)
        bm.verts.ensure_lookup_table()
        if topo:
            bmesh.ops.poke(bm, faces=list(bm.faces)[:5])
        else:
            bm.verts[3].co.x += .2
        bmesh.update_edit_mesh(ob(name).data)
        H.enter(ob(name), "OBJECT")
        self.done(f"edit {name}", new)

    def back(self, k):
        """Go back k positions; what comes next replaces them."""
        C.scene.hindsight.use_global = True
        runtime.global_goto(C, groups() - k)
        self.states = self.states[:-k]
        self.cmp("back", self.states[-1])
        self.g -= k
        self.n = None

    def cut(self, name, seed):
        H.enter(ob(name), "SCULPT"); H.fake_stroke(ob(name), seed, n=40); runtime.commit(ob(name)); H.enter(ob(name), "OBJECT")
        self.n = count()
        self.done("cut", 0)
        if self.states[-1] != self.look():
            self.bad.append("cut: no new position")

    def cmp(self, tag, want):
        got = self.look()
        if want is not None and got != want:
            self.bad.append(f"{tag}: " + "; ".join(f"{k} {got.get(k)} want {want.get(k)}" for k in sorted({*got, *want})
                                                   if got.get(k) != want.get(k))[:170])

    def check(self, tag="jump"):
        C.scene.hindsight.use_global = True
        n0, last, top = count(), len(self.states) - 1, groups()
        r = random.Random(4)
        for k in [*range(last + 1), *reversed(range(last + 1)), *[r.randint(0, last) for _ in range(12)], last]:
            runtime.global_goto(C, top - (last - k))
            self.cmp(f"{tag} {k}/{last}", self.states[k])
            datarec.finish_operation("Idle"); idle()
            if count() != n0 or groups() != top:
                self.bad.append(f"{tag} {k}: jump changed entries {n0}->{count()} groups {top}->{groups()}")
                n0, top = count(), groups()
        C.scene.hindsight.use_global = False
        n0 = count()
        for name in [o.name for o in C.view_layer.objects if o.type == "MESH"]:
            C.view_layer.objects.active = ob(name)
            h = runtime.history_of(ob(name))
            for p in [*range(len(h.entries), -1, -1), *range(len(h.entries) + 1)] if h else ():
                runtime.goto(C, p)
                datarec.finish_operation("Idle")
        if count() != n0:
            self.off.append(f"entries {n0}->{count()}")
        if self.look() != self.states[-1]:
            self.off.append("end is not the last state")
        self.n, self.g = count(), groups()


def orders(n, track):
    s = S(n, track)
    nm = NAMES[:n]
    for i, x in enumerate([*nm, *reversed(nm), nm[-1], nm[0]]):
        s.stroke(x, i)
        if track and i % 3 == 0:
            s.move(x, (i, 1, 0))
    if track:
        s.check()
        s.stroke(nm[1], 99); s.check("again")
        return s
    h = runtime.history_of(ob("A"))
    if any(runtime.history_of(ob(x)) is not h for x in nm) or len(h.entries) != 2 * n + 2:
        s.bad.append(f"not one history: {len(h.entries)}")
    want = [s.states[0]] + [None] * len(h.entries)
    for p in [*range(len(h.entries), -1, -1), *range(len(h.entries) + 1), 1, n, 0, len(h.entries)]:
        runtime._goto_history(h, p, True)
        if want[p] is None: want[p] = s.look()
        s.cmp(f"pos {p}", want[p])
    if len({w["A"][1] for w in want}) != len(want):
        s.bad.append("two positions with one shape")
    return s


def mixed(s, extra=None):
    """Strokes on both, moves, `extra` in the middle, strokes again, every jump, then back and a new stroke."""
    s.stroke("A", 1); s.move("B", (5, 1, 0)); s.stroke("B", 2)
    if extra:
        extra(s)
    live = [x for x in "AB" if x in D.objects and C.view_layer.objects.get(x) and ob(x).visible_get()]
    for i, x in enumerate(live[::-1] * 2):
        s.stroke(x, 10 + i)
    s.move(live[0], (0, 2, 2))
    s.check()
    s.back(2); s.cut(live[-1], 77); s.stroke(live[0], 78); s.check("after cut")
    return s


def keys():
    a = ob("A"); a.shape_key_add(name="Basis"); k = a.shape_key_add(name="K"); k.data[5].co.z += .5; k.value = .5


def multires(s):
    C.view_layer.objects.active = ob("B")
    ob("B").modifiers.new("M", "MULTIRES")
    bpy.ops.object.multires_subdivide(modifier="M")
    s.done("multires", None)
    H.enter(ob("B"), "SCULPT"); H.enter(ob("B"), "OBJECT"); s.done("multires visit", 0)
    C.view_layer.objects.active = ob("A")


def scene2(s):
    s2 = D.scenes.new("S2"); s2.collection.objects.link(ob("B")); C.collection.objects.unlink(ob("B"))
    s.done("to scene 2", None)


def coll(s, exclude=False):
    c = D.collections.new("Col"); C.scene.collection.children.link(c); c.objects.link(ob("B")); C.scene.collection.objects.unlink(ob("B"))
    if exclude:
        C.view_layer.layer_collection.children["Col"].exclude = True
    s.done("collection", None)


def hide(s, how):
    ob("B").hide_set(True) if how == "set" else setattr(ob("B"), "hide_viewport", True)
    s.done("hide", None)


def gone(s, name):
    C.view_layer.objects.active = None
    D.objects.remove(ob(name)); s.done(f"delete {name}", None)


def gone_back(s, name):
    bpy.ops.ed.undo_push(message="before"); gone(s, name); bpy.ops.ed.undo_push(message="deleted")
    bpy.ops.ed.undo(); C.view_layer.update(); datarec.finish_operation("undo")
    s.states = s.states[:max(1, len(s.states) - max(0, s.g - groups()))]; s.n, s.g = count(), groups()
    s.cmp("undo delete", s.states[-1])


def single(s): ob("B").data = ob("B").data.copy(); s.done("single user", None)
def swap(s):
    m = H.make_mesh(80, "X").data; ob("B").data = m; D.objects.remove(ob("X")); s.done("swap", None)
def joined(s):
    for o in C.view_layer.objects: o.select_set(True)
    C.view_layer.objects.active = ob("A"); bpy.ops.object.join(); s.done("join", None)
def reopen(s):
    p = os.path.join(tempfile.mkdtemp(), "x.blend"); bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p)
    C.view_layer.update(); datarec.finish_operation("open"); s.cmp("reopened", s.states[-1])
    if count() != s.n: s.bad.append(f"reopened: entries {s.n}->{count()}")
    s.n, s.g = count(), groups()
def ctrlz(s):
    bpy.ops.ed.undo_push(message="0"); s.stroke("A", 50); bpy.ops.ed.undo_push(message="1"); s.stroke("B", 51); bpy.ops.ed.undo_push(message="2")
    n0 = count()
    bpy.ops.ed.undo(); datarec.finish_operation("u"); s.cmp("ctrl+z", s.states[-2])
    bpy.ops.ed.redo(); datarec.finish_operation("r"); s.cmp("redo", s.states[-1])
    if count() != n0: s.bad.append(f"ctrl+z: entries {n0}->{count()}")
    bpy.ops.ed.undo(); datarec.finish_operation("u"); s.states.pop(); s.g -= 1; s.cut("A", 52)
def toggled(s):
    for i, x in enumerate("ABBA"):
        C.scene.hindsight.use_global = bool(i % 2); s.stroke(x, 60 + i)
def library(s):
    p = os.path.join(tempfile.mkdtemp(), "lib.blend"); l = H.make_mesh(60, "L"); D.libraries.write(p, {l}); D.objects.remove(l); s.done("L", None)
    with D.libraries.load(p, link=True) as (src, dst): dst.objects = ["L"]
    for x in ("P", "Q"):
        o = D.objects.new(x, dst.objects[0].data); C.collection.objects.link(o); datarec.set_tracked(o, True)
    s.done("link", None); s.move("P", (1, 1, 1)); s.move("Q", (2, 1, 1)); s.move("P", (3, 1, 1))


def cost():
    s = None
    for n in (1, 2, 200):
        s = S(1, True, 20000, prep=lambda: [C.collection.objects.link(D.objects.new(f"d{i:03}", ob("A").data)) for i in range(n - 1)])
        reads, orig = {}, {}
        for k in ("read_snapshot", "topology_equal", "counts"):
            f = orig[k] = getattr(meshio, k)
            def w(*a, _f=f, _k=k, **kw): reads[_k] = reads.get(_k, 0) + 1; return _f(*a, **kw)
            setattr(meshio, k, w)
        name = "A" if n == 1 else "d000"
        s.stroke(name, 1, new=None); reads.clear(); ts, te = [], []
        H.enter(ob(name), "SCULPT")
        for i in range(12):
            H.fake_stroke(ob(name), 100 + i, n=200)
            t = time.perf_counter(); runtime.commit(ob(name)); ts.append(time.perf_counter() - t)
            t = time.perf_counter(); datarec.finish_operation("x"); te.append(time.perf_counter() - t)
        for k, f in orig.items(): setattr(meshio, k, f)
        print(f"ATK COST users {n}: 12 strokes {count() - s.n} entries, reads {reads}, commit ms {sorted(ts)[6] * 1e3:.2f}, end ms {sorted(te)[6] * 1e3:.2f}", flush=True)
        H.enter(ob(name), "OBJECT")
    s.bad = []
    return s


M = lambda extra=None, **k: (lambda: mixed(S(**k), extra))
CASES = {**{f"{n} dups{' sculpt only' * (not t)}": (lambda n=n, t=t: orders(n, t)) for n in (2, 3, 10) for t in (True, False)},
         "plain": M(), "edit": M(lambda s: s.edit("B")), "edit topo B": M(lambda s: s.edit("B", True)),
         "edit topo A": M(lambda s: s.edit("A", True)), "mask": M(lambda s: (s.stroke("B", 5, "mask"), s.stroke("A", 6, "mask"))),
         "face sets, colour": M(lambda s: (s.stroke("B", 5, "fset"), s.stroke("A", 6, "color"))),
         "shape keys": M(prep=keys), "multires": M(multires), "hidden": M(lambda s: hide(s, "set")), "hide_viewport": M(lambda s: hide(s, "vp")),
         "other scene": M(scene2), "collection": M(coll), "excluded": M(lambda s: coll(s, True)), "delete B": M(lambda s: gone(s, "B")),
         "delete A": M(lambda s: gone(s, "A")), "delete A of 3": M(lambda s: gone(s, "A"), n=3), "delete B undone": M(lambda s: gone_back(s, "B")),
         "delete A undone": M(lambda s: gone_back(s, "A")), "single user (#363)": M(single), "swap (#363)": M(swap), "join": M(joined),
         "reopen": M(reopen), "ctrl+z": M(ctrlz), "toggle": M(toggled), "library": M(library), "cost": cost}
for n in (2, 3):
    for tr in (True, False):
        CASES[f"idle {n} dups{' sculpt only' * (not tr)}"] = lambda n=n, tr=tr: orders(n, tr)
CASES.update({"idle plain": M(), "idle edit": M(lambda s: s.edit("B")), "idle topo B": M(lambda s: s.edit("B", True)), "idle mask": CASES["mask"],
              "idle reopen": M(reopen), "idle delete A": M(lambda s: gone(s, "A")), "idle ctrl+z": M(ctrlz),
              "tick plain 20k": M(verts=20000), "tick topo B 20k": M(lambda s: s.edit("B", True), verts=20000)})
MIN0 = runtime.TOPO_PACK_MIN[0]
for name, f in CASES.items():
    random.seed(1)
    runtime.TOPO_PACK_MIN[0] = MIN0
    PACK[0] = "all" if name.startswith("idle") else "tick" if name.startswith("tick") else ""
    try:
        s = f()
        print(f"ATK {'RED' if s.bad else 'OK '} {name} | {len(s.bad)} | {' || '.join(s.bad[:3])} | off: {s.off}", flush=True)
    except Exception as e:
        tb = traceback.extract_tb(e.__traceback__)
        print(f"ATK EXC {name} | {type(e).__name__}: {str(e)[:160]} at {[f'{os.path.basename(x.filename)}:{x.lineno}' for x in tb][-4:]}", flush=True)
print("ATK END", flush=True)
sys.exit(1)       # always red: run_tests.py shows the output of a red file
