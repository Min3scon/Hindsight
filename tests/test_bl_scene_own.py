"""#792, #777: a scene or a view layer made, copied, renamed or deleted is a step of the scene, not one of every object:
an object's own slider and the scene's go to every place and back, through a save, with no step lost and none made."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime

P = os.path.join(tempfile.mkdtemp(), "a.blend")


def look():
    datarec.tick(flush=True); bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick(flush=True)


def op(f):
    f(); bpy.context.view_layer.update(); datarec.finish_operation("mine"); look()


def steps():
    return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def own(x):
    return next((h for h in runtime.reg().histories.values() if idmap.uid_of(x) in h.members), None)


def main_scene():
    return next(s for s in bpy.data.scenes if s.get("main"))


def new(kind):
    def f():
        bpy.context.window.scene = main_scene()
        bpy.ops.scene.new(type=kind)
        bpy.context.scene.pop("main", None)
        bpy.context.window.scene = main_scene()
    return f


def delete():
    bpy.data.scenes.remove(next(s for s in bpy.data.scenes if not s.get("main")))


ACTS = {**{k: (new(k),) for k in ("NEW", "EMPTY", "LINK_COPY", "FULL_COPY")},
        "delete": (new("NEW"), delete), "delete a linked copy": (new("LINK_COPY"), delete),
        "rename": (lambda: setattr(main_scene(), "name", "Zz"),),
        "view layer": (lambda: main_scene().view_layers.new("V2"),),
        "view layer removed": (lambda: main_scene().view_layers.new("V2"),
                               lambda: main_scene().view_layers.remove(main_scene().view_layers["V2"]))}


def setup(glob):
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; H.make_mesh(8, name="O"); H.make_mesh(8, name="Q")
    bpy.context.scene["main"] = 1
    for x in (*bpy.data.objects, *bpy.data.scenes):
        datarec.set_tracked(x, True)
    datarec.finish_operation("set up"); look()
    bpy.context.scene.hindsight.use_global = glob


def walk(acts, glob):
    """What was lost or made, and what an object got from an act that isn't its own."""
    setup(glob); bad = []
    O = lambda: bpy.data.objects["O"]
    op(lambda: setattr(O(), "location", (1, 0, 0)))
    n = {x: len(own(bpy.data.objects[x]).entries) if own(bpy.data.objects[x]) else 0 for x in "OQ"}
    for a in acts:
        op(a)
    for x, k in n.items():
        h = own(bpy.data.objects[x])
        if (len(h.entries) if h else 0) != k:
            bad.append(f"{x} got a step from the scene's")
    op(lambda: setattr(O(), "location", (2, 0, 0)))
    want, names = steps(), sorted(s.name for s in bpy.data.scenes)
    if glob:
        sliders = [(lambda p: runtime.global_goto(bpy.context, p), len(runtime._groups(runtime._visible_uids())))]
    else:
        sliders = [(lambda p, u=h.uid: runtime._goto_history(runtime.reg().histories[u], p, True), len(h.entries))
                   for h in (*filter(None, map(own, bpy.data.scenes)), own(O()))]
    for i, (go, end) in enumerate(sliders):
        for p in (*reversed(range(end)), *range(1, end + 1), 0, "save", end):
            if p == "save":
                bpy.ops.wm.save_as_mainfile(filepath=P); bpy.ops.wm.open_mainfile(filepath=P)
            else:
                go(p)
            look(); now = steps()
            if now != want:
                bad.append(f"slider {i} at {p}: lost {len(want - now)} made {len(now - want)}"); want = now
    if sorted(s.name for s in bpy.data.scenes) != names or O().location.x != 2:
        bad.append(f"at the end {[s.name for s in bpy.data.scenes]} {O().location.x}")
    return bad


def hidden_in_it():
    """What is hidden in a view layer or scene is hidden again when it is back, and hiding it is a step."""
    bad = []
    for name in ("NEW", "LINK_COPY", "view layer"):      # u: its history, s: the scene
        setup(False); op(ACTS[name][0]); sc = next((s for s in bpy.data.scenes if not s.get("main")), main_scene())
        u, s, o = own(sc).uid, idmap.uid_of(sc), bpy.data.objects["O"]
        if name == "NEW":
            op(lambda: sc.collection.objects.link(o))
        k = len(own(o).entries) if own(o) else 0
        op(lambda: o.hide_set(True, view_layer=sc.view_layers[-1]))
        if (len(own(o).entries) if own(o) else 0) != k + 1:
            bad.append(f"{name}: hiding is no step"); continue
        want, end = steps(), len(runtime.reg().histories[u].entries)
        for p in (0, end):
            runtime._goto_history(runtime.reg().histories[u], p, True); look()
        sc = idmap.find(s)
        if steps() != want or not bpy.data.objects["O"].hide_get(view_layer=sc.view_layers[-1]):
            bad.append(f"{name}: lost {len(want - steps())} made {len(steps() - want)} hidden "
                       f"{bpy.data.objects['O'].hide_get(view_layer=sc.view_layers[-1])}")
    return bad


fails = 0
for glob in (False, True):
    for name, acts in ACTS.items():
        bad = walk(acts, glob); fails += bool(bad)
        print("FAIL" if bad else "PASS", "Global" if glob else "own", name, "; ".join(bad)[:150], flush=True)
bad = hidden_in_it(); fails += bool(bad)
print("FAIL" if bad else "PASS", "hidden in it", "; ".join(bad), flush=True)
print("RESULT", "FAILED" if fails else "all passed", fails, flush=True)
os._exit(1 if fails else 0)
