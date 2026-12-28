"""Ctrl+Z, redo and Edit > Undo History beside the slider: one act per issue (the number is in the test's name).
After every act: which steps exist, and that the scene shows what it showed at that place when the place was made."""
import os, random, sys, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

# the clock runs on by 0.3 s with every tick, and what the product leaves to Blender's timer runs when it is due
SHIFT, DUE, _real = [0.0], [], (time.time, time.monotonic, time.perf_counter)
time.time = lambda: _real[0]() + SHIFT[0]
time.monotonic = lambda: _real[1]() + SHIFT[0]
time.perf_counter = lambda: _real[2]() + SHIFT[0]
_register = bpy.app.timers.register


def later(fn, first_interval=0, persistent=False):
    DUE.append((time.time() + first_interval, fn))


bpy.app.timers.register = later

import hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime
from hindsight.core import globaltl

C, D, O = bpy.context, bpy.data, bpy.ops
OLD = bpy.app.version < (5, 0)


def ids():
    return {(h.uid, e.seq): str(e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}


def place():
    return frozenset((h.uid, h.entries[h.cursor - 1].seq) for h in runtime.reg().histories.values() if h.cursor)


def glen():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def one(o):
    r = lambda v: tuple(round(x, 3) + 0.0 for x in v)
    mesh = None if o.type != "MESH" or o.mode == "EDIT" else tuple(round(x, 3) + 0.0 for v in o.data.vertices for x in v.co)
    return r(o.location), r(o.rotation_euler), r(o.scale), o.parent and o.parent.name, mesh


def shown():
    return {(o.name if s == C.scene and len(D.scenes) == 1 else f"{s.name}/{o.name}"): one(o) for s in D.scenes for o in s.objects}


def differs(was, now):
    out = [f"{n} {'missing' if n in was else 'extra'}" for n in was.keys() ^ now.keys()]
    for n in was.keys() & now.keys():
        for k, a, b in zip(("location", "rotation", "scale", "parent", "mesh"), was[n], now[n]):
            if a != b and not (k == "mesh" and None in (a, b)):
                out.append(f"{n} {k}" + ("" if k == "mesh" else f" {a} -> {b}"))
    return sorted(out)


def look():
    C.view_layer.update()
    for _ in range(5):
        SHIFT[0] += 0.3
        for d in [d for d in DUE if d[0] <= time.time()]:
            DUE.remove(d)
            again = d[1]()
            if again is not None:
                DUE.append((time.time() + again, d[1]))
        runtime._tick_once()
        datarec.tick()


def pick(*names):
    if C.object is not None and C.object.mode != "OBJECT":
        O.object.mode_set(mode="OBJECT")
    for o in C.view_layer.objects:
        o.select_set(o.name in names)
    C.view_layer.objects.active = D.objects[names[-1]]


class Play:
    keep = ()

    def __init__(self, glob=True, scope="EVERYTHING"):
        DUE.clear()
        L.fresh_scene()
        self.n, self.bad, self.at, self.log = 0, [], {}, []
        C.preferences.edit.undo_steps = 200
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = self.push, True
        for i in range(3):                          # which entry of Blender's list is ours
            C.scene["fu"] = i
            O.ed.undo_push(message=f"cal {i}")
        O.ed.undo_history(item=1)
        self.n = 1
        C.scene.hindsight.use_global = glob
        L.track_all()
        prefs.FORCE["record_scope"] = scope
        self.glob = glob
        self.push("start")
        look()
        self.at[place()] = shown()

    def push(self, message=""):
        O.ed.undo_push(message=message or "Hindsight jump")
        self.n += 1
        return True

    def wrong(self, act, *what):
        self.bad.append((len(self.log), act, *what))

    def check(self, act, before, may_make=()):
        now, key = ids(), place()
        lost, made = [before[k] for k in before.keys() - now.keys()], [now[k] for k in now.keys() - before.keys()]
        if lost or [m for m in made if m not in may_make]:
            self.wrong(act, "lost", lost, "made", made)
        d = differs(self.at[key], shown()) if key in self.at else []
        if d:
            self.wrong(act, "shows another place", d[:3])

    def do(self, label, fn, step=True):
        """What a person does: a step"""
        before = ids()
        self.log.append(label)
        fn()
        C.view_layer.update()
        self.push(label)
        L.tick_like(label)
        look()
        if step and not ids().keys() - before.keys():
            self.wrong(label, "no step")
        self.at[place()] = shown()

    def still(self, label, fn):
        """What changes nothing: no step made, none cut"""
        before = ids()
        self.log.append(label)
        fn()
        C.view_layer.update()
        L.tick_like(label)
        look()
        self.check(label, before)

    def native(self, act, times=1):
        for _ in range(times):
            if not getattr(O.ed, act).poll():
                return
            before = ids()
            self.log.append(act)
            if {"FINISHED"} != getattr(O.ed, act)():
                return
            self.n += -1 if act == "undo" else 1
            look()
            self.check(act, before)
            for n in self.keep:
                if n not in C.scene.objects:
                    self.wrong(act, "SIGN", n, "is missing")

    def back(self, k):
        """Edit > Undo History: k entries at once"""
        before = ids()
        self.log.append(f"history {k}")
        self.n -= k
        O.ed.undo_history(item=self.n)
        look()
        self.check(f"history {k}", before)

    def slide(self, *to):
        for g in to:
            before = ids()
            if not self.glob and (C.object is None or runtime.history_of(C.object) is None):
                C.view_layer.objects.active = next(o for o in C.view_layer.objects if (h := runtime.history_of(o)) and h.entries)
            end = glen() if self.glob else len(runtime.history_of(C.object).entries)
            g = end if g == "end" else min(g, end)
            self.log.append(f"slide {g}")
            (runtime.global_goto if self.glob else runtime.goto)(C, g, True)
            look()
            self.check(f"slide {g} of {end}", before)

    def end(self, *walk):
        self.slide(*walk or (0, 1, 2, 3, 4, 5, 6, 7, "end"))
        if not self.bad and os.environ.get("AFTER", "1") == "1":
            self.log.append("AFTER")
            self.at.clear()                        # a place's scene from here on is what the walk shows
            mine = [o.name for o in C.scene.objects if (h := runtime.history_of(o)) and h.entries]
            if mine:
                n = "A" if "A" in mine else mine[0]
                self.slide(max(1, (glen() if self.glob else len(runtime.history_of(ob(n)).entries)) - 1))
                n = n if n in D.objects and n in C.scene.objects else next((m for m in mine if m in C.scene.objects), None)
                if n:
                    pick(n)
                    for k in (0.37, 0.53):          # a value no step has
                        self.do(f"after {k}", lambda: setattr(ob(n), "location", (k, k, ob(n).location.z)))
            for walk2 in (range(0, 40), range(39, -1, -1)):
                top = glen() if self.glob else len(runtime.history_of(C.object).entries) if C.object and runtime.history_of(C.object) else 7
                self.slide(*[g for g in walk2 if g <= top])
                for g in (top,) if walk2[0] == 0 else ():
                    self.at.setdefault(place(), shown())
        kinds = {}
        for b in self.bad:
            kinds.setdefault(str(b[2]), []).append(b)
        assert not self.bad, "; ".join(f"{k} x{len(v)}: at {v[0][0]} {v[0][1]} {str(v[0][3:])[:170]}" for k, v in kinds.items()) + " LOG " + ",".join(self.log[:self.bad[0][0] + 1])


def ob(n):
    return D.objects[n]


def move(n, x=1):
    ob(n).location.x += x


def turn(n):
    ob(n).rotation_euler.z += 0.5


def grow(n):
    ob(n).scale *= 1.5


def stroke(n, k=1.13):
    for v in list(ob(n).data.vertices)[:6]:
        v.co = v.co * k
    ob(n).data.update()
    ob(n).update_tag()


def sculpt(n, k=1.13):
    pick(n)
    O.object.mode_set(mode="SCULPT")
    stroke(n, k)
    O.object.mode_set(mode="OBJECT")


def swap(n, size):
    O.mesh.primitive_circle_add(vertices=size)
    new = C.object.data
    D.objects.remove(C.object)
    ob(n).data = new
    pick(n)


def delete(*names):
    pick(*names)
    O.object.delete()


def linked(n, new):
    pick(n)
    O.object.duplicate(linked=True)
    C.object.name = new
    C.object.location.y += 3


def join(into, other):
    pick(other, into)
    O.object.join()


def edit(n, fn):
    pick(n)
    O.object.mode_set(mode="EDIT")
    O.mesh.select_all(action="SELECT")
    fn()


def shift():
    O.transform.translate(value=(0, 0, .5))


def visit(n, mode="EDIT"):
    pick(n)
    O.object.mode_set(mode=mode)
    look()
    O.object.mode_set(mode="OBJECT")


def drive(n):
    f = ob(n).driver_add("location", 1).driver
    f.type, f.expression = "SCRIPTED", "0.25"


def test_380():
    for glob in (True, False):
        for fns in ((move, turn, grow), (stroke, stroke, stroke)):
            p = Play(glob)
            pick("A")
            for f in fns:
                p.do(f.__name__, lambda: f("A"))
            p.back(2)
            p.end()


def test_499():
    for to in (0, 1):
        p = Play(False)
        pick("A")
        p.do("stroke", lambda: stroke("A"))
        p.do("swap", lambda: swap("A", 70))
        p.do("stroke", lambda: stroke("A"))
        p.slide(1)
        p.native("undo", 2)
        p.end(to, 0, 1, 2, 3)


def test_508():
    p = Play(False)
    def multires():
        pick("A")
        O.object.modifier_add(type="MULTIRES")
        O.object.multires_subdivide(modifier="Multires")
    def shape(k):
        me = D.meshes.new_from_object(ob("A").evaluated_get(C.evaluated_depsgraph_get()))
        for v in me.vertices:
            v.co *= k
        o = D.objects.new("Src", me)
        C.scene.collection.objects.link(o)
        o.location = ob("A").location
        n = o.name
        pick(n, "A")
        O.object.multires_reshape(modifier="Multires")
        D.objects.remove(ob(n))
    p.do("multires", multires)
    p.do("shape", lambda: shape(1.5))
    p.do("shape", lambda: shape(2))
    p.slide(2)
    def only_look():
        pick("A")
        O.object.mode_set(mode="SCULPT")
        p.push("somebody's entry")
        look()
        O.object.mode_set(mode="OBJECT")
    p.still("sculpt visit", only_look)
    p.end()


def test_510():
    p = Play(False)
    pick("A")
    for f in (move, turn, grow):
        p.do(f.__name__, lambda: f("A"))
    n = ids()
    O.hindsight.record_everything(on=False)
    edit("A", lambda: O.transform.resize(value=(1, 1, .3)))
    O.object.mode_set(mode="OBJECT")
    p.push("flat")
    look()
    O.ed.undo(); look()
    O.ed.redo(); look()
    pick("A")
    O.hindsight.record_everything(on=True)
    look()
    if len(ids()) != len(n) + 1:
        p.wrong("record again", "no step for the change")
    p.end(3, 0, 1, 2, 3)


def test_535():
    p = Play(False)
    pick("A")
    for _ in range(5):
        p.do("move", lambda: move("A"))
    was = {(m, n): getattr(m, n) for m in (datarec, runtime) for n in ("_data_diff", "tracked_uids") if hasattr(m, n)}
    assert was, "nothing to plant the error in"
    on, look0 = [0], datarec.on_undo
    def in_look(*a, **k):
        on[0] += 1
        try:
            return look0(*a, **k)
        finally:
            on[0] -= 1
    def planted(f):
        def fail(*a, **k):
            if on[0]:
                raise RuntimeError("planted")
            return f(*a, **k)
        return fail
    was[datarec, "on_undo"] = look0
    for (m, n), f in list(was.items()):
        setattr(m, n, in_look if n == "on_undo" else planted(f))
    try:
        O.ed.undo()
        O.ed.undo()
    finally:
        for (m, n), f in was.items():
            setattr(m, n, f)
    n = ids()
    look()
    p.check("after the error", n)
    p.end(5, 0, 3, 5)


def test_544():
    p = Play()
    for n in "ABC":
        p.do("move", lambda: move(n))
    p.slide(0, "end")
    p.do("delete all", lambda: delete(*[o.name for o in C.scene.objects]))
    p.native("undo")
    if "A" not in C.scene.objects:
        p.wrong("undo", "the objects stay away")
    p.end()


def test_587():
    p = Play(False)
    p.do("stroke", lambda: sculpt("C"))
    p.do("stroke", lambda: sculpt("C"))
    p.slide(1)
    def dyntopo():
        pick("C")
        O.object.mode_set(mode="SCULPT")
        O.sculpt.dynamic_topology_toggle()
        O.sculpt.dynamic_topology_toggle()
        O.object.mode_set(mode="OBJECT")
    p.still("dyntopo on and off", dyntopo)
    p.end()


def test_590():
    p = Play(False)
    pick("A")
    p.do("move", lambda: move("A"))
    p.do("linked", lambda: linked("A", "A2"))
    p.do("stroke", lambda: sculpt("A2"))
    p.do("stroke", lambda: sculpt("A2"))
    p.slide(0)
    p.keep = ("A",)
    p.native("undo", 4)
    p.native("redo", 4)
    if "A" not in D.objects:
        p.wrong("redo", "A is missing")
    p.end()


def test_602():
    p = Play()
    p.do("delete", lambda: delete("B"))
    p.do("move", lambda: move("A"))
    p.do("linked", lambda: linked("A", "A2"))
    p.do("stroke", lambda: sculpt("A2"))
    p.do("stroke", lambda: sculpt("A2"))
    p.slide(0)
    p.native("undo")
    p.native("redo", 3)
    p.end()


def test_604():
    p = Play(False)
    p.do("join", lambda: join("A", "B"))
    p.do("move", lambda: move("A"))
    p.do("stroke", lambda: sculpt("A"))
    p.slide(1)
    p.native("undo")
    p.end()


def test_614():
    p = Play()
    def dup():
        pick("A")
        O.object.duplicate()
    p.do("duplicate", dup)
    p.do("rename", lambda: setattr(C.object, "name", "Copy"))
    p.slide("end")
    p.native("undo", 2)
    p.end()


def test_615():
    for what in (lambda: swap("A", 70), lambda: edit("A", shift)):
        p = Play()
        p.do("move", lambda: move("C"))
        p.do("change", what)
        p.native("undo")
        p.do("move B", lambda: move("B"))
        if globaltl.global_position(runtime.reg(), runtime._visible_uids()) != glen():
            p.wrong("move B", "the slider isn't at the end")
        p.end()


def test_622():
    p = Play()
    def child():
        O.mesh.primitive_cube_add(location=(5, 5, 0))
        C.object.name = "N"
        ob("A").parent = ob("N")
    p.do("child", child)
    p.do("move", lambda: move("N"))
    p.slide(0, "end", 0, "end")
    p.native("undo", 4)
    p.native("redo", 2)
    p.end()


def test_625():
    p = Play(False)
    pick("A")
    for _ in range(4):
        p.do("stroke", lambda: stroke("A"))
    def addon(*_):
        D.objects["A"].data.vertices[7].co.z += 0.01
    bpy.app.handlers.depsgraph_update_post.append(addon)
    try:
        runtime.goto(C, 2, True)
        C.view_layer.update()
    finally:
        bpy.app.handlers.depsgraph_update_post.remove(addon)
    look()
    n = ids()
    visit("A")
    look()
    if ids() != n:
        p.wrong("visit", "steps before and after", sorted(n.values()), sorted(ids().values()))
    assert not p.bad, p.bad


def test_630():
    p = Play()
    pick("A")
    p.do("stroke", lambda: stroke("A"))
    p.do("stroke", lambda: stroke("A"))
    p.do("swap", lambda: swap("A", 70))
    p.do("stroke", lambda: stroke("A"))
    p.do("stroke", lambda: stroke("A"))
    p.do("delete", lambda: delete("A"))
    p.slide(1)
    p.native("undo")
    p.back(2)
    p.end()


def test_632():
    red = []
    for seed in range(12):
        rnd, p = random.Random(seed), Play()
        try:
            for _ in range(12):
                here = [n for n in "ABC" if n in C.scene.objects]
                k = rnd.choice(("stroke", "stroke", "move", "delete", "slide", "slide", "back", "back"))
                if k == "slide":
                    p.slide(rnd.randint(0, glen()))
                elif k == "back":
                    p.back(min(rnd.randint(1, 3), p.n - 2)) if p.n > 2 else None
                elif here:
                    n = rnd.choice(here)
                    p.do(k, lambda: {"stroke": stroke, "move": move, "delete": delete}[k](n))
            p.end()
        except Exception as e:
            red.append((seed, str(e)[:260]))
    assert not red, (len(red), "of 12 sessions", red[:2])


def test_645():
    p = Play()
    p.do("linked", lambda: linked("A", "A2"))
    p.do("stroke", lambda: sculpt("A2"))
    p.do("stroke", lambda: sculpt("A", 0.8))
    p.do("delete", lambda: delete("A"))
    p.slide(0, "end", 1, 3, 2)
    p.end()


def test_667():
    from hindsight.core import history
    p = Play(False)
    pick("A")
    for _ in range(3):
        p.do("stroke", lambda: stroke("A"))
    orig, left = history.Entry.load, [1]
    def load(self, *a, **k):
        if left[0]:
            left[0] = 0
            raise MemoryError
        return orig(self, *a, **k)
    history.Entry.load = load
    try:
        p.native("undo")
    finally:
        history.Entry.load = orig
    p.do("move", lambda: move("A"))
    p.end()


def test_688():
    p = Play(False)
    pick("A")
    p.do("move", lambda: move("A"))
    n = ids()
    O.hindsight.record_everything(on=False)
    edit("A", shift)
    p.push("shift"); look()
    O.mesh.subdivide()
    p.push("subdivide"); look()
    O.ed.undo(); look()
    O.hindsight.record_everything(on=True)
    look()
    O.object.mode_set(mode="OBJECT")
    look()
    z = max(v.co.z for v in ob("A").data.vertices)
    assert abs(z - 1.5) < 1e-3, ("the edit is thrown away: top at", z)
    assert len(ids()) > len(n), "no step for the edit"


def test_746():
    for glob in (True, False):
        p = Play(glob)
        for _ in range(3):
            p.do("stroke", lambda: sculpt("C"))
        p.slide(1)
        p.do("join", lambda: join("C", "B"))
        p.native("undo")
        pick("C")
        p.end()


def test_753():
    p = Play(False)
    pick("A")
    p.do("swap", lambda: swap("A", 70))
    p.do("stroke", lambda: stroke("A"))
    p.do("swap", lambda: swap("A", 100))
    p.slide(1)
    p.do("driver", lambda: drive("A"))
    p.native("undo", 2)
    p.do("stroke", lambda: stroke("A", 0.7))
    p.do("stroke", lambda: stroke("A", 0.7))
    p.end(1, 2, 0, 1, 2, 3)


def test_754():
    p = Play()
    for f in (move, stroke):
        p.do(f.__name__, lambda: f("A"))
    p.slide(1)
    p.do("driver", lambda: drive("A"))
    for _ in range(3):
        O.ed.undo()
        p.n -= 1
    p.do("swap", lambda: swap("A", 70))
    p.do("stroke", lambda: stroke("A"))
    p.end()


def test_774():
    p = Play()
    pick("A")
    m = lambda: ob("A").modifiers["Array"].relative_offset_displace
    def broken():
        O.object.modifier_add(type="ARRAY")
        f = ob("A").modifiers["Array"].driver_add("relative_offset_displace", 0).driver
        v = f.variables.new()
        v.name, v.targets[0].id, v.targets[0].data_path = "a", ob("Pivot"), "location.x"
        f.type, f.expression = "SCRIPTED", "1/a"
    p.do("driver", broken)
    p.do("move E", lambda: setattr(ob("Pivot").location, "x", 0))
    for i, x in ((0, .7), (1, .3), (0, .4)):
        p.do(f"type {x}", lambda: m().__setitem__(i, x), step=False)
    p.native("undo")
    if abs(m()[0] - .7) > 1e-4:
        p.wrong("undo", "offset X is", m()[0])
    p.end()


def test_791():
    held = []
    for on in (False, True):
        p = Play(False)
        pick("A")
        O.hindsight.record_everything(on=on)
        k = ob("A").modifiers.new("Hook", "HOOK")
        k.object = ob("Pivot")
        k.vertex_indices_set([0, 1, 2, 3])
        p.push("hook"); look()
        O.object.mode_set(mode="EDIT")
        p.push("tab"); look()
        import bmesh
        b = bmesh.from_edit_mesh(ob("A").data)
        b.verts.ensure_lookup_table()
        bmesh.ops.delete(b, geom=[b.verts[0]], context="VERTS")
        bmesh.update_edit_mesh(ob("A").data)
        p.push("delete"); look()
        O.ed.undo(); look()
        O.object.mode_set(mode="OBJECT")
        look()
        held.append(len(ob("A").modifiers["Hook"].vertex_indices))
    assert held[1] == 4, ("the Hook holds, without and with recording", held)


def test_972():
    p = Play()
    p.do("move", lambda: move("A"))
    p.do("new scene", lambda: O.scene.new(type="FULL_COPY"))
    n = C.scene.objects[0].name
    p.do("move", lambda: move(n))
    p.do("move", lambda: move(n))
    p.native("undo")
    p.end()


def test_991():
    p = Play(False)
    pick("A")
    for f in (grow, turn, move):
        p.do(f.__name__, lambda: f("A"))
    p.slide(1)
    p.do("move", lambda: move("A"))
    p.native("undo", 3)
    p.end(0, 1, 2, 0)


def test_1011():
    p = Play(False)
    p.do("edit", lambda: edit("A", shift), step=False)
    p.do("leave", lambda: O.object.mode_set(mode="OBJECT"), step=False)
    p.do("move", lambda: move("A"))
    p.native("undo", 3)
    if C.object and C.object.mode != "OBJECT":
        O.object.mode_set(mode="OBJECT")
    p.end()


def test_1036():
    for mode in ("SCULPT", "VERTEX_PAINT"):
        p = Play(False, "SCULPT")
        pick("A")
        p.do("colour", O.geometry.color_attribute_add, step=False)     # else Blender adds one on entering Vertex Paint
        p.do("mode", lambda: O.object.mode_set(mode="SCULPT"), step=False)
        for _ in range(2):
            p.do("stroke", lambda: stroke("A"))
        stroke("A")
        L.tick_like("stroke")
        look()
        O.object.mode_set(mode="OBJECT")
        p.push("mode"); look()
        O.ed.undo(); look()
        p.still(f"enter {mode}", lambda: O.object.mode_set(mode=mode))
        O.object.mode_set(mode="OBJECT")
        p.end()


def test_1040():
    p = Play()
    p.do("new scene", lambda: O.scene.new(type="FULL_COPY"), step=False)
    n = C.scene.objects[0].name
    p.do("move", lambda: move(n))
    p.slide(0, "end")
    p.native("undo")
    p.slide(0)
    p.end()


def test_1071():
    p = Play(False)
    pick("A")
    p.do("mode", lambda: O.object.mode_set(mode="SCULPT"), step=False)
    p.do("stroke", lambda: stroke("A"))
    p.do("stroke", lambda: stroke("A"))
    p.slide(1)
    n = ids()
    O.ed.undo()
    O.object.mode_set(mode="EDIT")
    look()
    O.object.mode_set(mode="OBJECT")
    look()
    p.check("undo and Tab", n)
    p.end()


def test_1086():
    p = Play()
    def keyed():
        m = D.materials.new("M")
        m.preview_ensure()
        ob("A").data.materials.append(m)
        m.roughness = 0.2
        m.keyframe_insert("roughness", frame=1)
        m.roughness = 0.8
        m.keyframe_insert("roughness", frame=9)
    p.do("keyed material", keyed)
    p.do("move", lambda: move("A"))
    p.slide(0)
    p.native("undo")
    p.native("redo")
    if globaltl.global_position(runtime.reg(), runtime._visible_uids()):
        p.wrong("redo", "SIGN the marker isn't at 0")
    p.end()


def test_twice():
    for glob in (True, False):
        p = Play(glob)
        pick("A")
        for f in (move, stroke, turn):
            p.do(f.__name__, lambda: f("A"))
        p.slide(0)
        p.native("undo", 2)
        p.native("redo", 2)
        p.end()


print("PRODUCT", hindsight.__file__)
orig = datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0]
try:
    for name, fn in list(globals().items()):
        if name.startswith("test_") and (len(sys.argv) < 2 or not sys.argv[0].endswith(".py") or sys.argv[1] == name.replace('test_', '')):
            H.run(fn)
finally:
    datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = orig
H.finish()
