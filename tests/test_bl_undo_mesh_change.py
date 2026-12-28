"""#615: Ctrl+Z over a change of mesh takes the new mesh out of the file; the slider shows it again, and the steps stay."""
import os, sys, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

# the clock runs on by 0.3 s with every tick, and what the product leaves to Blender's timer runs when it is due
SHIFT, DUE, _real = [0.0], [], (time.time, time.monotonic, time.perf_counter)
time.time = lambda: _real[0]() + SHIFT[0]
time.monotonic = lambda: _real[1]() + SHIFT[0]
time.perf_counter = lambda: _real[2]() + SHIFT[0]
bpy.app.timers.register = lambda fn, first_interval=0, persistent=False: DUE.append((time.time() + first_interval, fn))

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime
from hindsight.core import globaltl

D, O = bpy.data, bpy.ops


def check(ok, what):
    if not ok:
        raise AssertionError(what)


def hists():
    return runtime.reg().histories.values()


def ids():
    return {(h.uid, e.seq, str(e.meta.get("label"))) for h in hists() for e in h.entries}


def place():
    return frozenset((h.uid, h.entries[h.cursor - 1].seq) for h in hists() if h.cursor)


def shown():
    return {o.name: (tuple(round(x, 3) for x in o.location), o.data.name, [m and m.name for m in o.data.materials],
                     [round(x, 3) for v in o.data.vertices for x in v.co]) for o in bpy.context.scene.objects if o.type == "MESH"}


def look():
    bpy.context.view_layer.update()
    for _ in range(5):
        SHIFT[0] += 0.3
        for d in [d for d in DUE if d[0] <= time.time()]:
            DUE.remove(d)
            again = d[1]()
            if again is not None:
                DUE.append((time.time() + again, d[1]))
        runtime._tick_once()
        datarec.tick()


def new_mesh():
    me = D.meshes.new("Other")
    me.from_pydata([(0, 0, 0), (2, 0, 0), (2, 3, 0), (0, 3, 1), (1, 1, 5)], [], [(0, 1, 2, 3), (0, 1, 4)])
    me.materials.append(D.materials.get("Red") or D.materials.new("Red"))
    D.objects["A"].data = me


def single_user():
    D.objects["A"].data = D.objects["A"].data.copy()
    D.objects["A"].data.vertices[0].co.z += 2


def stroke():
    for v in D.objects["A"].data.vertices[:4]:
        v.co *= 1.2
    D.objects["A"].data.update()
    D.objects["A"].update_tag()


def play(change):
    L.fresh_scene()
    bpy.context.preferences.edit.undo_steps = 100
    bpy.context.scene.hindsight.use_global = True
    L.track_all()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    O.ed.undo_push(message="start")
    look()
    at = {place(): shown()}

    def do(label, fn):
        before = ids()
        fn()
        bpy.context.view_layer.update()
        O.ed.undo_push(message=label)
        L.tick_like(label)
        look()
        check(ids() > before, f"{label}: a step, none cut")
        at[place()] = shown()

    def walk():
        before, seen = ids(), 0
        n = globaltl.global_length(runtime.reg(), runtime._visible_uids())
        for g in [*range(n + 1), *range(n, -1, -1), n]:
            runtime.global_goto(bpy.context, g, True)
            look()
            check(ids() == before, f"slide {g}: no step made or cut")
            if place() in at:
                seen += 1
                check(shown() == at[place()], f"slide {g} of {n} shows what was there: {[(k, a, b) for k in shown() for a, b in zip(at[place()][k], shown()[k]) if a != b]}")
        check(seen > n, "the walk met the places")
    do("move C", lambda: setattr(D.objects["C"].location, "x", 4))
    do("change", change)
    check({"FINISHED"} == O.ed.undo(), "undo")
    look()
    do("move B", lambda: setattr(D.objects["B"].location, "x", 5))
    walk()
    do("stroke", stroke)
    do("move A", lambda: setattr(D.objects["A"].location, "z", 3))
    walk()


def test_new_mesh_after_an_undo():
    play(new_mesh)


def test_single_user_after_an_undo():
    play(single_user)


H.run(test_new_mesh_after_an_undo)
H.run(test_single_user_after_an_undo)
H.finish()
