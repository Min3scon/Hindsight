"""An object that moves to another scene (linked there, deleted here), is linked in both, or is pasted there: no slider
takes it out of the file, loses a change of it, or makes or cuts a step. The ids are fixed: the order of writing hung on them.

Run: blender -b --factory-startup --python tests/test_bl_scene_move.py (or tests/run_tests.py).
"""
import os, random, sys, uuid; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import datarec, idmap, prefs, runtime

D, C, ops = bpy.data, bpy.context, bpy.ops
clock = [100.0]


def wait(dt=2.0):
    end = clock[0] + dt
    C.view_layer.update()
    while clock[0] < end - 1e-9:
        clock[0] = min(end, clock[0] + .05); runtime._tick_once(); datarec.tick()


def steps():
    """Which steps exist: every history's, by number, with what they hold."""
    return {(h.uid, e.seq): repr([(r.adapter, sorted(r.changes)) for r in getattr(h.step(i), "records", ())])
            for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}


def where():
    return {s.name: sorted((o.name, [round(x, 3) for x in o.location], len(getattr(o.data, "vertices", ())), round(getattr(o.data, "energy", 0), 2),
                            [round(x, 3) for b in getattr(o.pose, "bones", ()) for x in b.location]) for o in s.objects) for s in D.scenes}


def same(is_, want, what):
    if is_ != want:
        odd = {k for k in {*is_, *want} if is_.get(k) != want.get(k)}
        raise AssertionError(f"{what}: " + "; ".join(f"{k} is {is_.get(k)} not {want.get(k)}" for k in sorted(odd, key=str)[:3])[:600])


def only(o):
    for x in C.view_layer.objects:
        x.select_set(False)
    o.select_set(True); C.view_layer.objects.active = o


def walk(case, kind, seed):
    rnd = random.Random(seed)
    uuid.uuid4 = lambda: uuid.UUID(int=rnd.getrandbits(128), version=4)
    H.fresh(); prefs.FORCE.update(record_scope="EVERYTHING", record_kinds=None)
    for o in list(D.objects):
        D.objects.remove(o)
    one, two = C.scene, D.scenes.new("Two")
    {"mesh": ops.mesh.primitive_cube_add, "arm": ops.object.armature_add, "light": ops.object.light_add}[kind]()
    m = C.object; m.name = "M"
    one.collection.objects.link(D.objects.new("Keep", None)); two.collection.objects.link(D.objects.new("There", None))
    datarec._now = lambda: clock[0]; datarec._CLOCK.update(last=None, gap=0.0, batch=None)
    L.track_all(); datarec.set_tracked(two, True); L.tick_like("baseline"); datarec._RECENT.clear(); wait(3)
    runtime.set_global(C, True)
    seen = []

    def did():
        wait(); seen.append((max((s for _u, s in steps()), default=0), where()))
    did(); only(m); m.location.x = 1; did()
    if kind == "arm":
        m.pose.bones[0].location = (0, .5, 0); m.update_tag(); did()
    if case == "paste":
        two.collection.objects.link(D.objects.new("M.001", m.data.copy())); did()    # what Ctrl+V leaves in the file
    else:
        ops.object.make_links_scene(scene="Two"); did()
        if case == "move":
            only(m); ops.object.delete(use_global=False); did()
    C.window.scene = two; wait()
    o = next(x for x in two.objects if x.name.startswith("M")); only(o); o.location.y = 2; did()
    if case == "move":                                               # and back again
        ops.object.make_links_scene(scene=one.name); did(); only(o); ops.object.delete(use_global=False); did()
    C.window.scene = one; wait(.5); D.objects["Keep"].location.z = 3; did()
    was, top, tag = steps(), seen[-1][1], (case, kind, seed)
    for seq, want in (*seen[::-1], *seen) * 2:                       # the shared slider
        groups = globaltl.global_groups(runtime.reg(), runtime._visible_uids())
        runtime.goto(C, sum(g[-1][0] <= seq for g in groups)); wait()
        same(where(), want, f"{tag} the shared slider at {seq}"); same(steps(), was, f"{tag} the steps, shared slider at {seq}")
    for u in [idmap.uid_of(x) for x in (one, two, o)]:                # each scene's own and the object's own
        if (h := runtime.reg().history_for(u)) is None:
            continue                                                 # linked in both: the first scene has no step
        name, n = idmap.find(u).name, len(h.entries)
        for i in (*range(n, -1, -1), *range(n + 1)):
            runtime._goto_history(h, i, True); wait(); same(steps(), was, f"{tag} the steps, {name}'s own slider at {i}")
        same(where(), top, f"{tag} {name}'s own slider there and back")


def test_no_slider_loses_it_or_touches_the_steps():
    real = uuid.uuid4
    try:
        for seed in range(1, 9):
            for case, kind in (("move", "mesh"), ("both", "mesh"), ("paste", "mesh"), ("move", ("arm", "light")[seed % 2])):
                walk(case, kind, seed)
    finally:
        uuid.uuid4 = real


H.run(test_no_slider_loses_it_or_touches_the_steps)
H.finish()
