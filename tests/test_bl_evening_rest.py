import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#793: what a slider jump leaves different by itself (what a scene records of unused data, an object's collections) is
no step, or it would cut every recorded step ahead. Few acts, then both sliders to 0, 1, 0 and the end, each followed by
Blender's whole timer."""
import random
import types
import uuid

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import adapters, datarec, idmap, prefs, runtime, scrubber
from hindsight.core import registry

D = bpy.data
CLOCK = [100.0]
SEEDS = (1, 2, 3)        # each of 1 to 10 lost steps before #793's rule


def look():
    bpy.context.view_layer.update()
    for _ in range(5):
        CLOCK[0] += 0.3
        runtime._tick_once()
        datarec.tick()


def steps():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def act(f):
    f()
    for x in (*D.objects, *D.scenes, *D.materials):
        x.update_tag()
    bpy.context.view_layer.update()
    datarec.finish_operation(f.__name__)
    look()


def material():
    m = D.materials.new("Ma")
    m.use_fake_user = True
    m["n"] = 1


def text():
    D.texts.new("Tx").write("hello")


def scene():
    D.scenes.new("Sc")


def share():
    D.scenes["Sc"].collection.objects.link(D.objects["O"])


def move():
    D.objects["O"].location.x += 1


def goto(tl, k, objects_first=False):
    if tl == "global":
        runtime.global_goto(bpy.context, min(k, len(runtime._groups(runtime._visible_uids()))))
        look()
        return
    for h in sorted(runtime.reg().histories.values(), key=lambda h: not isinstance(idmap.find(h.members[0]), bpy.types.Scene), reverse=objects_first):
        if h.entries and idmap.find(h.members[0]) is not None:      # (nobody can pick an object that is gone)
            runtime._goto_history(h, min(k, len(h.entries)), True)
            look()


def seeded(seed):
    """the ids decide whether a step is lost: the same ones at every run"""
    r = random.Random(seed)
    registry.uuid = types.SimpleNamespace(uuid4=lambda: uuid.UUID(int=r.getrandbits(128), version=4))


def bar(path, cancel=False, between=None):
    """the timeline bar's own drag: the press at the first place, the moves, the release; the timer runs between"""
    d = scrubber._Drag(None, runtime.scrub_info(bpy.context))
    old = scrubber.pos_from_x, scrubber._clock, datarec._operation_running
    scrubber.pos_from_x, scrubber._clock = lambda x, lay, n: max(0, min(x, n)), lambda: CLOCK[0]
    datarec._operation_running = lambda own=False: True
    try:
        d.begin(bpy.context, path[0])
        look()
        for i, x in enumerate(path[1:]):
            d.move(bpy.context, x)
            look()
            if i == 1 and between:
                between()
        d.end(bpy.context, cancel)
        look()
    finally:
        scrubber.pos_from_x, scrubber._clock, datarec._operation_running = old
    look()


def way(k):
    """five moves from here to k"""
    i = runtime.scrub_info(bpy.context)
    a, b = int(i["pos"]), min(k, int(i["len"]))
    return [round(a + (b - a) * x / 5) for x in range(6)]


def drag(tl, k, first=None):
    if tl == "global":
        if first:
            first(k)
        bar(way(k))
        return
    for h in sorted(runtime.reg().histories.values(), key=lambda h: not isinstance(idmap.find(h.members[0]), bpy.types.Scene)):
        ob = idmap.find(h.members[0])
        if h.entries and isinstance(ob, bpy.types.Object) and ob.name in bpy.context.view_layer.objects:
            bpy.context.view_layer.objects.active = ob
            bar(way(k))
        elif h.entries:
            runtime._goto_history(h, min(k, len(h.entries)), True)
            look()


def escape(k):
    pos = runtime.scrub_info(bpy.context)["pos"]
    bar(way(k), cancel=True)
    assert runtime.scrub_info(bpy.context)["pos"] == pos, "Escape went somewhere else"


WAYS = {"click": goto, "objects first": lambda tl, k: goto(tl, k, True), "drag": drag, "there and back": lambda tl, k: drag(tl, k, lambda k: bar(way(k) + way(k)[::-1])),
        "escape": lambda tl, k: drag(tl, k, escape), "press": lambda tl, k: drag(tl, k, lambda k: bar(way(k)[:1]))}


def run(*acts, how="click", seeds=(None,), tls=("own", "global")):
    bad = []
    for tl, seed in ((tl, seed) for tl in tls for seed in seeds):
        seeded(seed)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        H.make_mesh(8, name="S")
        bpy.context.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        bpy.context.scene.hindsight.use_global = tl == "global"
        for f in acts:
            act(f)
        want = steps()
        assert want, "nothing was recorded"
        for k in (0, 1, 0, 99):
            WAYS[how](tl, k)
            if steps() != want:
                bad.append((how, tl, seed, k, want, steps()))
                break
    assert not bad, bad


def test_unused_material():
    run(material, scene, seeds=SEEDS)


def test_unused_text():
    run(text, scene, seeds=SEEDS)


def test_dragged():
    run(material, scene, how="drag", seeds=SEEDS)
    run(text, scene, how="drag", seeds=SEEDS)


def test_there_and_back():
    run(material, scene, how="there and back", seeds=SEEDS)


def test_escape():
    run(material, scene, how="escape", seeds=SEEDS)


def test_press_without_a_move():
    run(material, scene, how="press", seeds=SEEDS)


def test_rename_after_a_slider_move():
    """renaming a material nothing uses is one step after a slider move too, and it holds the name and the record"""
    for seed in SEEDS:
        seeded(seed)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        D.materials.new("Kept").use_fake_user = True
        bpy.context.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        for f in (material, scene, move):
            act(f)
        for h in list(runtime.reg().histories.values()):    # no look between the move and the rename
            if h.entries:
                runtime._goto_history(h, 0, True)
        was = {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}
        D.materials["Kept"].name = "Kx"
        look()
        act(lambda: None)
        new = [(h, i) for h in runtime.reg().histories.values() for i, e in enumerate(h.entries) if (h.uid, e.seq) not in was]
        assert len(new) == 1, (seed, len(new))
        keys = {str(p) for h, i in new for r in (h.entries[i].step or h.step(i)).records for p in r.changes}
        assert all(any(x in k for k in keys) for x in ("@lx:", "@lm:")), (seed, keys)


def test_object_alone():
    """the object's own slider goes back into a scene that its scene's slider has taken away"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    bpy.context.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    for f in (scene, share, move):
        act(f)
    want = steps()
    of = {type(idmap.find(h.members[0])).__name__: h for h in runtime.reg().histories.values() if h.entries}
    for h, n in ((of["Scene"], 0), (of["Object"], 0), (of["Object"], len(of["Object"].entries) - 1)):
        runtime._goto_history(h, n, True)
        look()
    assert steps() == want, (want, steps())


def test_move_reads_nothing():
    """a slider over plain moves doesn't read the unused data (the price of a jump); over a new scene it does"""
    for acts, reads in ((move,), False), ((scene,), True):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        bpy.context.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        for f in acts:
            act(f)
        assert steps(), "nothing was recorded"
        bpy.context.scene.hindsight.use_global = True
        read, calls = adapters.scene_loose, []
        adapters.scene_loose = lambda *a: calls.append(1) or read(*a)
        try:
            runtime.global_goto(bpy.context, 0)
        finally:
            adapters.scene_loose = read
        assert bool(calls) == reads, (acts, calls)


def test_drag_over_moves_reads_nothing():
    """a drag over plain moves doesn't read the unused data; once it gets to a new scene it does, once"""
    for acts, reads in ((move, move, move), False), ((scene, move, move), True):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        bpy.context.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        for f in acts:
            act(f)
        bpy.context.scene.hindsight.use_global = True
        real, calls = datarec.left_behind, []
        datarec.left_behind = lambda moves, first=None, gone=(): (calls.append(1) if first == (None, None) else None, real(moves, first, gone))[1]
        try:
            bar(way(0))
        finally:
            datarec.left_behind = real
        assert len(calls) == reads, (reads, calls)
        assert runtime.scrub_info(bpy.context)["pos"] == 0


def cube():
    H.make_mesh(8, name="C")


def nodes():
    D.objects["C"].modifiers.new("G", "NODES").node_group = D.node_groups.new("Ng", "GeometryNodeTree")


def test_node_group_of_an_object_taken_away():
    """#875: before the cube nothing uses its node group: the jump left it so, also when an add-on moves another object just then"""
    run(cube, nodes, how="objects first", seeds=SEEDS)
    for how in ("click", "drag"):        # own history, the scene's first: #883, with any modifier
        run(cube, nodes, how=how, seeds=SEEDS, tls=("global",))
    want, n = steps(), runtime.scrub_info(bpy.context)["len"]
    bar([n, 1, 0, 1, n], between=lambda: setattr(D.objects["S"], "location", (9.125, 0, 0)))
    now = steps()
    assert all({*v} <= {*now.get(u, ())} for u, v in want.items()), (want, now)
    assert said("9.125") and "C" in D.objects


def test_group_changed_between_two_drags():
    """#838: own history, the slider before the modifier: Fake User or a new name on its unused group is one step, also
    when the next drag puts the group back in use"""
    for change in (lambda g: setattr(g, "use_fake_user", True), lambda g: setattr(g, "name", "Other")):
        seeded(1)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        CLOCK[0] = 100.0
        H.make_mesh(8, name="O")
        bpy.context.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        bpy.context.scene.hindsight.use_global = False
        for f in (cube, nodes, move):
            act(f)
        bpy.context.view_layer.objects.active = D.objects["C"]
        bar(way(0))
        assert not D.objects["C"].modifiers
        was = {(u, x) for u, v in steps().items() for x in v}
        change(D.node_groups["Ng"])
        bar(way(1))
        now = {(u, x) for u, v in steps().items() for x in v}
        assert D.objects["C"].modifiers[0].node_group and was < now and len(now - was) == 1, (was, now)


def group_in_material():
    m = D.materials.new("Mg")
    m.use_nodes = True
    m.node_tree.nodes.new("ShaderNodeGroup").node_tree = D.node_groups.new("Ng", "ShaderNodeTree")
    H.make_mesh(8, name="C").data.materials.append(m)


def test_node_group_in_a_material():
    """#871: the cube comes back with the group in its material"""
    for how in ("click", "drag"):
        run(group_in_material, how=how, seeds=SEEDS, tls=("global",))
        assert [n.node_tree.name for n in D.objects["C"].data.materials[0].node_tree.nodes if n.type == "GROUP"] == ["Ng"]


def said(word):
    return sum(word in repr((r.changes, [*r.changes.values()])) for h in runtime.reg().histories.values() for i in range(len(h.entries))
               for r in (getattr(h.step(i), "records", None) or ()))


def test_changed_by_somebody_else_during_a_drag():
    """an add-on's timer while the bar is held: a step at the bar's place, as at any time, never written over by the next frame"""
    changes = {"9.125": lambda: setattr(D.objects["O"], "location", (9.125, 0, 0)), "0.8125": lambda: setattr(D.materials["M"], "roughness", 0.8125),
               "'hide'": lambda: D.objects["S"].hide_set(True), "Zz": lambda: D.texts.new("Zz"),      # (Blender tells nobody of these five)
               "Zm": lambda: setattr(D.materials.new("Zm"), "use_fake_user", True), "gone": lambda: D.texts.remove(D.texts["Q"]),
               "Zg": lambda: group("Zg"), "gone group": lambda: D.node_groups.remove(D.node_groups["Qg"])}
    bad = []
    for word, change in changes.items():
        for others, cancel in ((True, False), (True, True), (False, False), (False, True))[:4 if word != "'hide'" else 1]:
            seeded(1)
            H.fresh()
            prefs.FORCE["record_scope"] = "EVERYTHING"
            o = H.make_mesh(8, name="O")
            H.make_mesh(8, name="S")
            o.data.materials.append(D.materials.new("M"))
            D.texts.new("Q")
            group("Qg")
            bpy.context.view_layer.update()
            L.track_all()
            datarec.finish_operation("set up")
            look()
            for f in (move, move, *((scene, text) if others else ()), *(rough, move) * 3):
                act(f)
            bpy.context.scene.hindsight.use_global = True
            had, n = said(word), sum(map(len, steps().values()))
            bar(way(0), cancel, change)
            got = said(word) - had, sum(map(len, steps().values())) - n
            if word in ("Zz", "Zm", "Zg", "gone", "gone group"):
                ok = got[1] == 1 and ("gone" in word or got[0] >= 1)
            else:
                ok = got == ((1, 1) if word == "'hide'" else (1, -3 if others else -2))       # (what is ahead of a change is cut, as ever)
            if not ok:
                bad.append((word, others, cancel, got))
    assert not bad, bad


def test_made_at_the_release_then_walked():
    """#793, #859: made at place 0 after the last frame of a drag, by an add-on; a second scene whose name comes first owns the
    unused data at the other places. Walked, nothing made is lost, no step is made or cut."""
    for name, make in (("Zz text", lambda: D.texts.new("Zz")), ("Zz group", lambda: group("Zz"))):
        seeded(1)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O").data.materials.append(D.materials.new("M"))
        group("Qg")                         # (nothing uses it: without one the text was never lost)
        bpy.context.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        for f in (move, lambda: D.scenes.new("A first"), text, rough, move):
            act(f)
        bpy.context.scene.hindsight.use_global = True
        real = scrubber._Drag.end

        def end(self, *a, **k):
            make()
            return real(self, *a, **k)
        scrubber._Drag.end = end
        try:
            bar(way(0))
        finally:
            scrubber._Drag.end = real
        look()
        was, n = steps(), sum(map(len, steps().values()))
        there = lambda: "Zz" in D.texts or "Zz" in D.node_groups       # noqa: E731
        for k in (n, n - 1, 0, n, 1, n):
            goto("global", k)
            assert steps() == was, (name, k, was, steps())
            assert k != n or there(), (name, k)


def group(name):
    D.node_groups.new(name, "GeometryNodeTree").use_fake_user = True


def rough():
    D.materials["M"].roughness += 0.01


def group_on_s():
    group("Ng")
    D.objects["S"].modifiers.new("G", "NODES").node_group = D.node_groups["Ng"]


def test_hidden_after_a_scene_came_back():
    """The jump that brings a scene back gives every object's Hidden its view layer: no step; hiding one right after is one."""
    for name in ("O", "S"):
        run(material, scene, how="press", seeds=(1,), tls=("own",))
        for k in (0, 1):
            goto("own", k)
        had = {u: list(v) for u, v in steps().items()}
        D.objects[name].hide_set(True)
        datarec.finish_operation("Hide")
        look()
        now, u = steps(), runtime.reg().history_for(idmap.uid_of(D.objects[name])).uid
        assert len(now[u]) == len(had[u]) + 1 and all(now[x] == v for x, v in had.items() if x != u) and now[u][:len(had[u])] == had[u], (name, had, now)


if __name__ == "__main__":
    datarec._now = lambda: CLOCK[0]
    for t in (test_unused_material, test_unused_text, test_dragged, test_there_and_back, test_escape, test_press_without_a_move,
              test_rename_after_a_slider_move, test_object_alone, test_move_reads_nothing, test_drag_over_moves_reads_nothing,
              test_node_group_of_an_object_taken_away, test_node_group_in_a_material, test_changed_by_somebody_else_during_a_drag, test_made_at_the_release_then_walked,
              test_group_changed_between_two_drags, test_hidden_after_a_scene_came_back):
        H.run(t)
    H.finish()
