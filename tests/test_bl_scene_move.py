"""An object that moves to another scene (linked there, deleted here), is linked in both, or is pasted there: no slider
takes it out of the file, loses a change of it, or makes or cuts a step. The ids are fixed: the order of writing hung on them.
Nor does one take out an object that was in the file in no collection before a step linked it, or that a shared collection holds.

Run: blender -b --factory-startup --python tests/test_bl_scene_move.py (or tests/run_tests.py).
"""
import os, random, sys, uuid; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import adapters, datarec, idmap, prefs, runtime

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


def empty_file(seed):
    rnd = random.Random(seed)
    uuid.uuid4 = lambda: uuid.UUID(int=rnd.getrandbits(128), version=4)
    H.fresh(); prefs.FORCE.update(record_scope="EVERYTHING", record_kinds=None)
    for o in list(D.objects):
        D.objects.remove(o)


def begin():
    datarec._now = lambda: clock[0]; datarec._CLOCK.update(last=None, gap=0.0, batch=None)
    L.track_all()
    for s in D.scenes:
        datarec.set_tracked(s, True)
    L.tick_like("baseline"); datarec._RECENT.clear(); wait(3)


def walk(case, kind, seed):
    empty_file(seed)
    one, two = C.scene, D.scenes.new("Two")
    {"mesh": ops.mesh.primitive_cube_add, "arm": ops.object.armature_add, "light": ops.object.light_add}[kind]()
    m = C.object; m.name = "M"
    one.collection.objects.link(D.objects.new("Keep", None)); two.collection.objects.link(D.objects.new("There", None))
    begin(); runtime.set_global(C, True)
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


def one_act(how, seed, scenes=2, fake=False):
    """One act of the person is one step; back over it the file is as it was, and forward again as the act left it."""
    def file():
        return where() | {"file": sorted((o.name, o.use_fake_user, len(o.users_collection), round(o.location.x, 3)) for o in D.objects)}
    empty_file(seed); mine, both = C.scene.collection, D.collections.new("Both")
    mine.objects.link(D.objects.new("Keep", None)); tri = D.meshes.new("Tri"); tri.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    x = D.objects.new("X", {"light": D.lights.new("Lamp", "POINT"), "mesh": tri}.get(how)); x.use_fake_user = fake; x.location.x = 5
    acts = {"add": lambda: both.objects.link(D.objects.new("N", None)), "delete": lambda: (only(x), ops.object.delete(use_global=False)),
            "link": lambda: mine.children.link(both), "unlink": lambda: mine.children.unlink(both)}      # a collection both scenes hold
    scenes > 1 and D.scenes.new("Two").collection.children.link(both)
    if how in acts:
        both.objects.link(x); how == "link" or mine.children.link(both)
    z = D.objects.new("Z", None); begin()
    if how == "late":        # one goes and one comes between two looks: the count stays
        D.objects.remove(z); x = D.objects.new("X2", None); wait()
    low = file(); acts.get(how, lambda: mine.objects.link(x))(); wait(); top, was = file(), steps()       # else: X is in no collection
    for shared in (True, False):
        runtime.set_global(C, shared); h = runtime.reg().history_for(idmap.uid_of(C.scene)); n = len(h.entries)
        for i, want in ((0, low), (n, top)) * 2:
            runtime.goto(C, i) if shared else runtime._goto_history(h, i, True)
            wait(); tag = f"{how}, {scenes} scenes, fake user {fake}, seed {seed}, shared {shared}, at {i}"
            same(file(), want, tag); same(steps(), was, tag + ", the steps")


def test_what_was_in_the_file_stays_in_it():
    real, bad = uuid.uuid4, []
    for seed in range(1, 9):
        for a in [(("empty", "mesh", "light")[seed % 3], seed, n, k) for n in (1, 2) for k in (False, True)] + [(h, seed) for h in ("link", "add", "unlink", "delete", "late")]:
            try:
                one_act(*a)
            except AssertionError as e:
                bad.append(str(e)[:330])
    uuid.uuid4 = real
    assert not bad, f"{len(bad)} wrong: " + "\n".join(bad[:8])


def test_no_slider_loses_it_or_touches_the_steps():
    real = uuid.uuid4
    try:
        for seed in range(1, 9):
            for case, kind in (("move", "mesh"), ("both", "mesh"), ("paste", "mesh"), ("move", ("arm", "light")[seed % 2])):
                walk(case, kind, seed)
    finally:
        uuid.uuid4 = real


def swap(held, one_tick, seed):
    """Two scenes hold a collection (itself, nested, or one of them only an instance of it): an object goes out and another comes in, so the count stays."""
    empty_file(seed); C, D = bpy.context, bpy.data
    two, both, sub = D.scenes.new("Two"), D.collections.new("Both"), D.collections.new("Sub")
    C.scene.collection.children.link(both)
    if held == "instance":
        e = D.objects.new("Inst", None); e.instance_type = "COLLECTION"; e.instance_collection = both; two.collection.objects.link(e)
    else:
        two.collection.children.link(sub if held == "nested" else both); held == "nested" and sub.children.link(both)
    both.objects.link(D.objects.new("A", None)); begin()
    D.objects.remove(D.objects["A"]); one_tick or wait(); both.objects.link(D.objects.new("N", None)); wait()
    was, there = steps(), where()

    def shared(top):
        runtime.set_global(C, True); runtime.goto(C, len(globaltl.global_groups(runtime.reg(), runtime._visible_uids())) if top else 0); wait()
        same(steps(), was, f"{held} {one_tick} shared {top}"); top and same(where(), there, f"{held} {one_tick}")
        runtime.set_global(C, False)
    for start in (True, False):
        for u in [idmap.uid_of(x) for x in D.scenes]:
            shared(start); h = runtime.reg().history_for(u); n = len(h.entries) if h else 0
            for i in (0, n, n // 2, n) if n else ():
                runtime._goto_history(h, i, True); wait(); same(steps(), was, f"{held} {one_tick} own slider {i} of {n}")
    shared(True)


def test_one_object_out_and_one_in_is_seen():
    real, bad = uuid.uuid4, []
    try:
        for seed, a in enumerate([(h, t) for h in ("itself", "nested", "instance") for t in (False, True)], 1):
            try:
                swap(*a, seed)
            except AssertionError as e:
                bad.append(str(e)[:330])
    finally:
        uuid.uuid4 = real
    assert not bad, f"{len(bad)} wrong: " + "\n".join(bad)


def test_an_object_deleted_after_a_failed_jump():
    """A's own slider puts it back into the first scene and fails; the person deletes A: the next jump works."""
    real, written = uuid.uuid4, datarec.jump_written
    try:
        empty_file(1); one, two = C.scene.collection, D.scenes.new("Two").collection
        a, b = (D.objects.new(x, D.meshes.new(x)) for x in "AB")
        one.objects.link(a); one.objects.link(b); begin(); runtime.set_global(C, False)
        two.objects.link(a); wait(); one.objects.unlink(a); wait(); b.location.y = 1; wait()

        def fails(*_a, **_k):
            raise RuntimeError("planted")
        datarec.jump_written = fails
        try:
            runtime._goto_history(runtime.reg().history_for(idmap.uid_of(a)), 0, True)
        except RuntimeError:
            pass
        datarec.jump_written = written
        assert any(x[0] == a and x[2] for x in adapters.objects._OWN_PUT), "the failed jump left nothing: the test tests nothing"
        D.objects.remove(a); wait(); h = runtime.reg().history_for(idmap.uid_of(b)); n = len(h.entries)
        runtime._goto_history(h, 0, True); wait(); assert D.objects["B"].location.y == 0, "B didn't go back"
        runtime._goto_history(h, n, True); wait(); assert D.objects["B"].location.y == 1 and len(h.entries) == n
    finally:
        uuid.uuid4, datarec.jump_written = real, written


H.run(test_what_was_in_the_file_stays_in_it)
H.run(test_an_object_deleted_after_a_failed_jump)
H.run(test_one_object_out_and_one_in_is_seen)
H.run(test_no_slider_loses_it_or_touches_the_steps)
H.finish()
