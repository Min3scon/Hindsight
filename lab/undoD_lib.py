"""Ctrl+Z, redo and Edit > Undo History beside the slider: one act per issue (the number is in the test's name).
After every act: which steps exist, and that the scene shows what it showed at that place when the place was made."""
import os, random, sys, time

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
            self.check(f"slide {g} of {end}", before, ("Undo in Blender",))

    def end(self, *walk):
        self.slide(*walk or (0, 1, 2, 3, 4, 5, 6, 7, "end"))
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


def short(v, n=150):
    s = repr(v)
    return s if len(s) < n else s[:n] + "..."


def name_of(uid):
    from hindsight.bl import idmap
    i = idmap.find(uid)
    return f"{type(i).__name__}:{i.name}" if i is not None else uid[:6]


def deep(a, b, at=""):
    """where two values differ"""
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in sorted(a.keys() | b.keys(), key=str) for x in deep(a.get(k, "<none>"), b.get(k, "<none>"), f"{at}.{k}")]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b):
        return [x for i, (p, q) in enumerate(zip(a, b)) for x in deep(p, q, f"{at}[{i}]")]
    return [] if a == b else [f"{at}: {short(a, 90)} -> {short(b, 90)}"]


def tell(steps, was, max_=6):
    for s in steps:
        print("  STEP", s.label, "seq", s.seq, s.kind, "of", name_of(s.target), "extra", short(s.extra, 120))
        for r in s.records or ():
            ds = [d for p, (o, n) in r.changes.items() for d in deep(o, n, f"{r.adapter}/{p}")]
            for d in ds[:max_]:
                print("     ", name_of(r.target), d)
            if len(ds) > max_:
                print("      ...", len(ds))


TRACE = [False]
_real_commit = datarec._commit


def _traced(label, *a, **k):
    out = _real_commit(label, *a, **k)
    if TRACE[0] and out:
        import traceback
        print("  COMMIT", label, "by", "<".join(f.name for f in reversed(traceback.extract_stack()[-7:-1])))
        tell(out, None)
    return out


datarec._commit = _traced
