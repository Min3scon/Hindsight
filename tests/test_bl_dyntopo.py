"""D145: Dyntopo strokes are steps (preference "Record Dyntopo", off by default; meshes up to
runtime.DYNTOPO_TRIS_MAX faces). While Dyntopo is on the mesh is a BMesh: a commit writes it back
(ed.flush_edits) and compares everything; going back leaves Sculpt Mode, writes the mesh, comes back and
turns Dyntopo on again (Blender 4.2 doesn't by itself).

Brush strokes, Detail Flood Fill, Symmetrize and the mesh filter crash or do nothing headless, so the
changes here are turning Dyntopo on (it triangulates the mesh) and edits made in Object Mode between two
visits with Dyntopo on (a subdivision and a move). Real strokes: tests_ui/scenarios/s_dyntopo.py."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hashlib
import tempfile
from types import SimpleNamespace

import bpy
import bmesh
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, guard, meshio, ops_core, runtime
from hindsight.bl import prefs
from hindsight.bl import warnings as W
from hindsight.core.types import Snapshot

C = bpy.context


def state(ob):
    me = ob.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    cv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", cv)
    return (len(me.vertices), len(me.polygons), hashlib.sha1(np.round(co, 5).tobytes() + cv.tobytes()).hexdigest()[:12])


def read(ob):
    """The mesh as Dyntopo has it (written back first)."""
    if runtime.dyntopo_active(ob):
        bpy.ops.ed.flush_edits()
    return state(ob)


def dyntopo(ob, on=True):
    if ob.use_dynamic_topology_sculpting != on:
        bpy.ops.sculpt.dynamic_topology_toggle()
    assert ob.use_dynamic_topology_sculpting == on


def setup():
    H.fresh()
    prefs.FORCE["record_dyntopo"] = True
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8)
    ob = C.active_object
    ob.name = "Dyn"
    H.enter(ob, "SCULPT")
    runtime._tick_once()
    return ob


def in_object_mode(ob, fn):
    """A change made in Object Mode between two Sculpt Mode visits with Dyntopo on (hidden from Hindsight)."""
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
        fn(ob.data)
        bpy.ops.object.mode_set(mode="SCULPT")
        dyntopo(ob)


def subdivide(me):
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:12], cuts=1, use_grid_fill=True)
    bm.to_mesh(me)
    bm.free()


def move(me):
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co[2::3] += 0.05
    me.vertices.foreach_set("co", co)
    me.update()


def recorded_session():
    ob = setup()
    states = [read(ob)]
    dyntopo(ob)
    runtime.commit(ob)                       # turning Dyntopo on triangulates the mesh
    states.append(read(ob))
    for fn in (subdivide, move):
        in_object_mode(ob, fn)
        runtime.commit(ob)
        states.append(read(ob))
    return ob, states


def test_off_by_default_pauses_as_before():
    ob = setup()
    prefs.FORCE["record_dyntopo"] = None
    assert not runtime.dyntopo_on()
    dyntopo(ob)
    assert W.blocking(C, ob), "Dyntopo must still pause recording when the preference is off"
    assert runtime.commit(ob) is None
    assert prefs.HINDSIGHT_AP_prefs.__annotations__["record_dyntopo"].keywords["default"] is False
    print("PASS test_off_by_default_pauses_as_before")


def test_each_change_is_a_step_and_exact():
    ob, states = recorded_session()
    assert len(set(states)) == len(states), states
    assert states[1][1] > states[0][1], "Dyntopo didn't triangulate the mesh"
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == len(states) - 1, (h and [e.meta.get("label") for e in h.entries])
    for pos in (len(states) - 1, 0, 2, 1, len(states) - 1, 0):
        runtime.goto(C, pos)
        assert h.cursor == pos
        # before the toggle (position 0) Dyntopo was off: the quads come back and it stays off, as with
        # Blender's own undo; at every later position it is on again (4.2 too)
        assert ob.mode == "SCULPT" and ob.use_dynamic_topology_sculpting == (pos > 0), ("Dyntopo state", pos)
        assert read(ob) == states[pos], (pos, read(ob), states[pos])
    print("PASS test_each_change_is_a_step_and_exact")


def test_a_change_after_going_back_replaces_the_later_steps():
    ob, states = recorded_session()
    runtime.goto(C, 1)
    in_object_mode(ob, move)
    runtime.commit(ob)
    h = runtime.history_of(ob)
    assert len(h.entries) == 2 and h.cursor == 2, (len(h.entries), h.cursor)
    now = read(ob)
    runtime.goto(C, 1)
    assert read(ob) == states[1]
    runtime.goto(C, 2)
    assert read(ob) == now
    print("PASS test_a_change_after_going_back_replaces_the_later_steps")


def test_a_change_behind_many_steps_puts_dyntopo_on_and_off():
    """#647: Dyntopo is on in the later steps and off in the change that comes after them: both ways it goes with the step."""
    ob, _states = recorded_session()
    h = runtime.history_of(ob)
    was, runtime.SETTINGS.truncation_threshold = runtime.SETTINGS.truncation_threshold, 2
    try:
        n = len(h.entries)
        runtime.goto(C, 0)
        assert not ob.use_dynamic_topology_sculpting
        H.fake_stroke(ob, 700, n=20)
        assert runtime.commit(ob) is not None
        assert (h.cursor, len(h.entries)) == (n + 1, n + 1), (h.cursor, len(h.entries))
        for pos, on in ((n, True), (n + 1, False), (0, False), (n + 1, False)):
            runtime.goto(C, pos)
            assert ob.use_dynamic_topology_sculpting == on, ("Dyntopo state", pos, on)
    finally:
        runtime.SETTINGS.truncation_threshold = was
    print("PASS test_a_change_behind_many_steps_puts_dyntopo_on_and_off")


def test_dyntopo_switched_off_behind_many_steps():
    """#647: back at a place with Dyntopo on, switching it off is the change itself: it goes after the later steps, says
    that it switched Dyntopo off (Ctrl+Z is Hindsight's there), and every place is right."""
    ob, states = recorded_session()
    h = runtime.history_of(ob)
    was, runtime.SETTINGS.truncation_threshold = runtime.SETTINGS.truncation_threshold, 2
    try:
        n = len(h.entries)
        runtime.goto(C, 1)
        dyntopo(ob, False)
        states.append(read(ob))
        if runtime.commit(ob) is None:       # 5.x: the mesh is the same without Dyntopo, so that alone is no step
            assert states[-1] == states[1] and len(h.entries) == n, (states[-1], states[1], len(h.entries))
            H.fake_stroke(ob, 700, n=20)
            states[-1] = read(ob)
            assert runtime.commit(ob) is not None
        else:
            assert states[-1] != states[1], "4.2 renumbers the points"
        assert (h.cursor, len(h.entries)) == (n + 1, n + 1), (h.cursor, len(h.entries))
        assert h.entries[-1].meta["extra"].get("dyn") == [1, 0], h.entries[-1].meta["extra"].get("dyn")
        for pos in [*range(n + 1, -1, -1), *range(n + 2)]:
            runtime.goto(C, pos)
            # 5.x leaves Dyntopo on from place n to n + 1 (only positions differ), also at the end of a history without #647
            if pos <= n or bpy.app.version < (5, 0):
                assert ob.use_dynamic_topology_sculpting == (0 < pos <= n), ("Dyntopo state", pos)
            assert read(ob) == states[pos], ("shape", pos)
    finally:
        runtime.SETTINGS.truncation_threshold = was
    print("PASS test_dyntopo_switched_off_behind_many_steps")


def test_big_mesh_still_pauses():
    ob = setup()
    old = runtime.DYNTOPO_TRIS_MAX
    runtime.DYNTOPO_TRIS_MAX = 10
    try:
        dyntopo(ob)
        assert W.blocking(C, ob)
        txt = W.TXT_DYNTOPO_BIG.format(n=10)
        assert any(t == txt for _lvl, t in W._errors(C, ob)), W._errors(C, ob)
    finally:
        runtime.DYNTOPO_TRIS_MAX = old
    print("PASS test_big_mesh_still_pauses")


def test_dyntopo_layers_are_not_recorded():
    ob = setup()
    dyntopo(ob)
    bpy.ops.ed.flush_edits()
    snap = meshio.read_snapshot(ob.data, ob=ob)
    assert not [k for k in snap.arrays if ".sculpt_dyntopo" in k], list(snap.arrays)
    print("PASS test_dyntopo_layers_are_not_recorded")


def paused_session(big):
    """Strokes recorded, then a Dyntopo visit that pauses recording (the preference off, or the mesh over the
    face limit); while it pauses, Dyntopo triangulates the mesh and an edit (hidden from Hindsight) moves it."""
    ob = setup()
    if not big:
        prefs.FORCE["record_dyntopo"] = False
    for k in range(2):
        H.fake_stroke(ob, k + 1)
        assert runtime.commit(ob) is not None
    states = [None, None, read(ob)]
    h = runtime.history_of(ob)
    dyntopo(ob)
    assert W.blocking(C, ob)
    assert runtime.commit(ob) is None                         # paused: no step for each change
    in_object_mode(ob, move)
    assert runtime.commit(ob) is None
    return ob, h, states


def test_paused_visit_becomes_one_step():
    """D153: a Dyntopo visit that pauses recording is one step when it ends (Dyntopo off, Sculpt Mode left, a
    jump, a save), from the mesh before it to the mesh after; going back over it gives the mesh before it
    exactly (quads and all), and the earlier strokes still come back right. It was baked into the baseline
    with no step, and going back left the triangles."""
    old = runtime.DYNTOPO_TRIS_MAX
    try:
        for big, end in ((False, "dyntopo off"), (False, "leave"), (True, "jump"), (False, "save")):
            if big:
                runtime.DYNTOPO_TRIS_MAX = 10
            ob, h, states = paused_session(big)
            n = len(h.entries)
            if end == "dyntopo off":
                dyntopo(ob, False)
                runtime._tick_once()
            elif end == "leave":
                H.enter(ob, "OBJECT")
                runtime._tick_once()
                runtime._tick_once()
            elif end == "jump":
                after = read(ob)
                runtime.goto(C, n)                            # the paused part is a step first, then the jump
                assert len(h.entries) == n + 1 and h.cursor == n, (end, len(h.entries), h.cursor)
                assert read(ob) == states[2], (end, read(ob), states[2])
                runtime.goto(C, n + 1)
            else:
                import tempfile
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "paused.blend"))
            assert len(h.entries) == n + 1 and h.cursor == n + 1, (end, len(h.entries), h.cursor)
            assert h.entries[-1].kind == "TOPO", (end, h.entries[-1].kind)
            if end != "jump":
                after = read(ob)
            assert after[1] != states[2][1], (end, after, states[2])          # the triangles are in it
            runtime.goto(C, n)
            assert read(ob) == states[2], (end, read(ob), states[2])
            runtime.goto(C, n - 1)
            runtime.goto(C, n)
            assert read(ob) == states[2], (end, "strokes before the visit", read(ob), states[2])
            runtime.goto(C, n + 1)
            assert read(ob)[:2] == after[:2], (end, read(ob), after)
            runtime.DYNTOPO_TRIS_MAX = old
            prefs.FORCE["record_dyntopo"] = True
    finally:
        runtime.DYNTOPO_TRIS_MAX = old
        prefs.FORCE["record_dyntopo"] = True
    print("PASS test_paused_visit_becomes_one_step")


def end_visit(ob, end):
    """The ways a visit ends for a user. Edit Mode is entered straight from Sculpt Mode and left again."""
    if end == "dyntopo off":
        dyntopo(ob, False)
    elif end == "save":
        import tempfile
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "first.blend"))
    elif end == "edit":
        H.enter(ob, "EDIT")
        runtime._tick_once()
        H.enter(ob, "OBJECT")
    elif end == "edit at once":                   # no timer tick while in Edit Mode
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.object.mode_set(mode="OBJECT")
    else:
        H.enter(ob, "OBJECT")
        if end == "other object":
            C.view_layer.objects.active = H.make_mesh(50, name="Other")
    runtime._tick_once()
    runtime._tick_once()


def test_a_visit_is_one_step_with_or_without_earlier_steps():
    """#579: Dyntopo as the first thing done to an object. The visit is one step however it ends, as on an object
    with steps, and the start of the slider is the mesh from before it. It got no step at all: the mesh from before
    was kept only for an object that had a history."""
    old, out = runtime.DYNTOPO_TRIS_MAX, []
    try:
        for first in (True, False):
            for pause in ("off", "big", "off, everything"):
                for end in ("dyntopo off", "leave", "other object", "save", "edit", "edit at once"):
                    ob = setup()
                    if pause == "big":
                        runtime.DYNTOPO_TRIS_MAX = 10
                    else:
                        prefs.FORCE["record_dyntopo"] = False
                    if pause == "off, everything":
                        prefs.FORCE["record_scope"] = "EVERYTHING"
                    if not first:
                        H.fake_stroke(ob, 1)
                        assert runtime.commit(ob) is not None
                    n, before = int(not first), read(ob)
                    dyntopo(ob)
                    assert runtime.commit(ob) is None, "paused"
                    in_object_mode(ob, move)
                    assert runtime.commit(ob) is None, "paused"
                    after = read(ob)
                    end_visit(ob, end)
                    ob = bpy.data.objects["Dyn"]
                    C.view_layer.objects.active = ob
                    h = runtime.history_of(ob)
                    labels = [e.load().label for e in h.entries] if h is not None else []
                    row = f"{'first' if first else 'later'}, {pause}, {end}: "
                    if labels[n:] != ["Dyntopo"]:
                        out.append(row + f"LOST {labels}")
                    else:
                        runtime.goto(C, n)
                        back = read(ob) == before
                        runtime.goto(C, n + 1)
                        out.append(row + ("ok" if back and read(ob)[:2] == after[:2] else "WRONG MESH"))
                    runtime.DYNTOPO_TRIS_MAX = old
                    prefs.FORCE["record_dyntopo"] = True
                    prefs.FORCE["record_scope"] = None
    finally:
        runtime.DYNTOPO_TRIS_MAX = old
        prefs.FORCE["record_dyntopo"] = True
        prefs.FORCE["record_scope"] = None
    print(f"OUTCOMES {sum(o.endswith(': ok') for o in out)} of {len(out)} ok; " + " | ".join(out))
    assert all(o.endswith(": ok") for o in out), [o for o in out if not o.endswith(": ok")]
    print("PASS test_a_visit_is_one_step_with_or_without_earlier_steps")


def shape(me):
    """Positions and faces as they look, whatever order Blender keeps them in: Dyntopo renumbers both."""
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = [tuple(c) for c in np.round(co.reshape(-1, 3), 4).tolist()]
    return hash(tuple(sorted(tuple(sorted(co[v] for v in p.vertices)) for p in me.polygons)))


def test_the_slider_only_shows_shapes_the_mesh_had():
    """#579, seen by hand on 4.2: Dyntopo as the first thing on a ball, two strokes, Object Mode. There were two steps,
    and at the first the ball was torn: the recorder had read the mesh while Dyntopo was on, so positions were applied to
    points in another order. Every position of the slider is one of the shapes the mesh had, in the order it had them;
    the start is the mesh from before, the end the one that was left."""
    out, places, right = [], 0, 0
    sessions = [(first, record, strokes, everything) for first in (True, False) for record in (False, True)
                for strokes in (1, 3) for everything in (False, True)]
    try:
        for first, record, strokes, everything in sessions:
            ob = setup()
            prefs.FORCE["record_dyntopo"] = record
            C.scene.hindsight.use_global = everything
            seen, ends = [shape(ob.data)], [0]
            if not first:
                H.fake_stroke(ob, 1)
                assert runtime.commit(ob) is not None
                seen.append(shape(ob.data))
                ends.append(1)

            def stroke(me, k):
                seen.append(shape(me))                       # what Dyntopo left: triangles at first
                (subdivide if k % 2 else move)(me)
                seen.append(shape(me))

            for visit in range(2):
                H.enter(ob, "SCULPT")
                runtime._tick_once()
                dyntopo(ob)
                runtime.commit(ob)
                for k in range(strokes):
                    in_object_mode(ob, lambda me: stroke(me, k))
                    runtime.commit(ob)
                H.enter(ob, "OBJECT")
                runtime._tick_once()
                seen.append(shape(ob.data))
                ends.append(len(seen) - 1)
            h = runtime.history_of(ob)
            n = len(h.entries) if h is not None else 0
            bad = [] if record or n == len(ends) - 1 else [f"{n} steps, {len(ends) - 1} made"]
            jump = runtime.global_goto if everything else runtime.goto
            at = {}
            for pos in (*range(n, -1, -1), *range(n + 1)):
                jump(C, pos)
                if ob.use_dynamic_topology_sculpting and ob.mode == "SCULPT":
                    bpy.ops.ed.flush_edits()
                got, places = shape(ob.data), places + 1
                want = {0: seen[:1], n: seen[-1:]}.get(pos, seen) if record else [seen[ends[pos]]] if n < len(ends) else seen
                if got in want and at.setdefault(pos, got) == got:
                    right += 1
                else:
                    bad.append(f"{pos} of {n} " + ("is another place's shape" if got in seen else "is a shape it never had"))
            order = [seen.index(at[pos]) for pos in sorted(at)]
            if order != sorted(order):
                bad.append(f"shapes in the order {order}")
            out.append(f"{'first' if first else 'after a step'}, record {'on' if record else 'off'}, {strokes} strokes, "
                       f"{'Global' if everything else 'own'}: {bad or 'ok'}")
    finally:
        prefs.FORCE["record_dyntopo"] = True
    print(f"OUTCOMES shapes: {right} of {places} places right, {sum(o.endswith(': ok') for o in out)} of {len(out)} "
          "sessions; " + " | ".join(out))
    assert right == places and all(o.endswith(": ok") for o in out), [o for o in out if not o.endswith(": ok")]
    print("PASS test_the_slider_only_shows_shapes_the_mesh_had")


def test_another_object_active_during_the_visit():
    """#579, Lock Object Modes off: another object becomes active while this one stays in Sculpt Mode, then this one
    again. Its mesh was read again then, so the mesh from before the visit was gone and the visit had no step."""
    out = []
    for first in (True, False):
        ob = setup()
        prefs.FORCE["record_dyntopo"] = False
        if not first:
            H.fake_stroke(ob, 1)
            runtime.commit(ob)
        had = len(runtime.history_of(ob).entries) if not first else 0
        before = read(ob)
        dyntopo(ob)
        assert runtime.commit(ob) is None
        in_object_mode(ob, move)
        other = bpy.data.objects.new("Other", bpy.data.meshes.new("Other"))
        C.collection.objects.link(other)
        for active in (other, ob):
            C.view_layer.objects.active = active
            runtime._tick_once()
        assert ob.mode == "SCULPT", ob.mode
        in_object_mode(ob, move)
        H.enter(ob, "OBJECT")
        runtime._tick_once()
        after, h = state(ob), runtime.history_of(ob)
        n = len(h.entries) if h is not None else 0
        bad = [] if n > had else [f"{n} steps, {had} before the visit"]
        for pos, want in ((had, before), (n, after)):
            runtime.goto(C, pos)
            if state(ob) != want:
                bad.append(f"wrong mesh at {pos}")
        out.append(f"{'first' if first else 'after a step'}: {bad or 'ok'}")
    print("OUTCOMES other object active: " + " | ".join(out))
    assert all(o.endswith(": ok") for o in out), out


def test_a_file_opened_during_a_visit():
    """#579: File > Revert, or another file with an object of the same id, while a visit is paused. The visit belongs to
    the file that was closed: a stroke in the opened one starts from the mesh as it was opened."""
    import tempfile
    out = []
    for how in ("revert", "other file", "revert, no step on it yet"):
        ob = setup()
        prefs.FORCE["record_dyntopo"] = False
        H.fake_stroke(ob, 1)
        runtime.commit(ob)
        if how == "revert, no step on it yet":       # all triangles: Dyntopo alone is no step when the file is saved
            H.enter(ob, "OBJECT")
            bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3)
            ob = C.active_object
            H.enter(ob, "SCULPT")
            runtime._tick_once()
        name = ob.name
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "visit.blend")
        dyntopo(ob)
        assert runtime.commit(ob) is None
        if how == "other file":
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "other.blend"), copy=True)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        in_object_mode(ob, move)
        assert runtime.commit(ob) is None and runtime._PAUSED, "the visit isn't paused"
        if how.startswith("revert"):
            bpy.ops.wm.revert_mainfile()
        else:
            bpy.ops.wm.open_mainfile(filepath=os.path.join(folder, "other.blend"))
        ob = bpy.data.objects[name]
        bad = [f"still paused after opening: {len(runtime._PAUSED)}"] if runtime._PAUSED else []
        if runtime._DYN_NATIVE:
            bad.append("Ctrl+Z is still Blender's after opening")
        C.view_layer.objects.active = ob
        if ob.mode != "SCULPT":
            bpy.ops.object.mode_set(mode="SCULPT")
        on = ob.use_dynamic_topology_sculpting
        dyntopo(ob)
        loaded = read(ob)
        runtime._tick_once()
        in_object_mode(ob, move)
        runtime.commit(ob)
        H.enter(ob, "OBJECT")
        runtime._tick_once()
        after, h = state(ob), runtime.history_of(ob)
        n = len(h.entries) if h is not None else 0
        for pos, want in ((n - 1, loaded), (n, after)):
            runtime.goto(C, max(pos, 0))
            if state(ob) != want:
                bad.append(f"wrong mesh at {pos} of {n}")
        out.append(f"{how} (Dyntopo {'on' if on else 'off'} as opened): {bad or 'ok'}")
    print("OUTCOMES file opened: " + " | ".join(out))
    assert all(o.endswith(": ok") for o in out), out


def test_blenders_undo_stops_inside_a_visit():
    """#579: Blender 5.2.6 has an undo stop with Dyntopo off and the mesh cut into triangles. An undo never adds a step:
    none is made there, and what the user does next decides. One more undo leaves nothing; anything else that keeps
    the mesh is one step that starts at the mesh from before the visit."""
    import tempfile
    out = []
    for first in (True, False):
        for then in ("undo", "stroke", "object mode", "save", "jump", "dyntopo again"):
            ob = setup()
            prefs.FORCE["record_dyntopo"] = False
            if not first:
                H.fake_stroke(ob, 1)
                runtime.commit(ob)
            uid, had = runtime.obj_uid(ob), 0 if first else 1
            before, kept = state(ob), ob.data.copy()
            dyntopo(ob)
            assert runtime.commit(ob) is None
            in_object_mode(ob, move)
            with runtime.suspended():
                dyntopo(ob, False)               # where Blender's undo lands: Dyntopo off, triangles
            runtime.on_undo()
            runtime._tick_once()
            runtime._DIRTY[uid] = 0.0            # Blender's late updates after its undo
            runtime._tick_once()
            runtime._tick_once()

            def count():
                h = runtime.history_of(ob)
                return len(h.entries) if h is not None else 0
            bad = [] if count() == had else [f"{count() - had} steps by the undo"]
            looks, real = [], runtime.commit
            runtime.commit = lambda *args, **kw: looks.append(1) or real(*args, **kw)
            runtime._tick_once()                 # nothing changed: the whole mesh isn't compared at every tick
            runtime.commit = real
            if looks:
                bad.append("compared again while nothing changed")
            want = state(ob)
            if then == "undo":
                with runtime.suspended():
                    bpy.ops.object.mode_set(mode="OBJECT")
                    bm = bmesh.new()
                    bm.from_mesh(kept)
                    bm.to_mesh(ob.data)
                    bm.free()
                    bpy.ops.object.mode_set(mode="SCULPT")
                want = state(ob)
                assert want == before
                runtime.on_undo()
                runtime._tick_once()
            elif then == "stroke":
                H.fake_stroke(ob, 2)
                want = state(ob)
                runtime._DIRTY[uid] = 0.0
            elif then == "object mode":
                H.enter(ob, "OBJECT")
            elif then == "save":
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "stop.blend"))
            elif then == "jump":
                runtime.goto(C, had)
            else:
                dyntopo(ob)
                runtime.commit(ob)
                in_object_mode(ob, move)
                want = read(ob)
                dyntopo(ob, False)
                want = state(ob)
            runtime._tick_once()
            n = count()
            if n != had + (then != "undo"):
                bad.append(f"{n - had} steps at the end")
            if runtime._PAUSED or getattr(runtime, "_UNDONE", None):
                bad.append("still held")
            if n:
                for pos, mesh in ((had, before), (n, want)):
                    runtime.goto(C, pos)
                    if read(ob) != mesh:
                        bad.append(f"wrong mesh at {pos} of {n}")
            bpy.data.meshes.remove(kept)
            out.append(f"{'first' if first else 'after a step'}, {then}: {bad or 'ok'}")
    print(f"OUTCOMES undo stop, {sum(o.endswith(': ok') for o in out)} of {len(out)} ok: " + " | ".join(out))
    assert all(o.endswith(": ok") for o in out), out


def test_one_back_in_a_running_visit_is_one_back():
    """#579: one step back while a visit goes on took the visit before it too: what isn't a step yet becomes one first,
    and the way back is counted from there."""
    ob = setup()
    prefs.FORCE["record_dyntopo"] = False
    meshes = [state(ob)]
    for fn in (subdivide, move):
        dyntopo(ob)
        runtime.commit(ob)
        in_object_mode(ob, fn)
        meshes.append(state(ob))
        if fn is subdivide:
            dyntopo(ob, False)
            runtime._tick_once()
            meshes[-1] = state(ob)
    h = runtime.history_of(ob)
    assert (h.cursor, len(h.entries)) == (1, 1)
    assert runtime.step(C, -1)
    assert (h.cursor, len(h.entries)) == (1, 2), (h.cursor, len(h.entries))
    assert state(ob) == meshes[1]
    runtime.step(C, 1)
    assert h.cursor == 2 and state(ob)[:2] == meshes[2][:2]

    # the same for a change still waiting to settle, without Dyntopo
    ob = setup()
    for k in range(3):
        H.fake_stroke(ob, k)
        if k < 2:
            runtime.commit(ob)
    runtime._DIRTY[runtime.obj_uid(ob)] = runtime.time.time()
    h = runtime.history_of(ob)
    assert runtime.step(C, -1)
    assert (h.cursor, len(h.entries)) == (2, 3), (h.cursor, len(h.entries))


def test_a_visit_left_after_an_undo_in_it_is_a_step():
    """#579: one stroke of a visit taken back, then Object Mode: that is no undo any more, the visit is its step."""
    ob = setup()
    prefs.FORCE["record_dyntopo"] = False
    dyntopo(ob)
    runtime.commit(ob)
    in_object_mode(ob, move)                     # what is left of the visit after Ctrl+Z
    runtime.on_undo()
    runtime._tick_once()
    runtime._DIRTY.clear()                       # recorded since: only the end of the visit is left to see
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
    runtime._tick_once()
    runtime._tick_once()
    h = runtime.history_of(ob)
    assert h is not None and [e.load().label for e in h.entries] == ["Dyntopo"]


def test_ctrl_z_is_blenders_own_only_while_a_changed_visit_runs():
    """#579: a visit is one step however many strokes it has, so while it runs Ctrl+Z is Blender's undo. Not before it
    changed something, not once it is left and a step, not once Hindsight wrote the mesh, which Blender's undo doesn't
    know, nor over strokes that are steps of their own."""
    for record in (False, True):
        ob = setup()
        prefs.FORCE["record_dyntopo"] = record
        H.fake_stroke(ob, 1)
        runtime.commit(ob)
        assert not runtime.undo_is_blenders(ob)
        dyntopo(ob)
        in_object_mode(ob, subdivide)
        runtime.commit(ob)
        assert runtime.undo_is_blenders(ob) != record
        n = len(runtime.history_of(ob).entries)
        assert runtime.undo_is_blenders(ob) != record and len(runtime.history_of(ob).entries) == n, "asking made a step"
        dyntopo(ob, False)
        runtime._tick_once()
        runtime.commit(ob, full=True)
        assert not runtime.undo_is_blenders(ob), "the visit is left"
        runtime.step(C, -1)
        assert not runtime.undo_is_blenders(ob)
        H.enter(ob, "OBJECT")
        H.enter(ob, "SCULPT")
        dyntopo(ob)
        runtime._tick_once()
        runtime.commit(ob)
        in_object_mode(ob, move)
        assert runtime.undo_is_blenders(ob) != record


def test_the_keys_ask_blender_in_a_visit():
    """#579: the operators behind Ctrl+Z and Ctrl+Shift+Z leave a visit to Blender's undo; a button never does. Back looks
    at the step behind, redo at the one ahead: one recorded with Dyntopo on is Hindsight's."""
    ob = setup()
    dyntopo(ob)
    in_object_mode(ob, move)
    assert runtime.commit(ob) is not None
    prefs.FORCE["record_dyntopo"] = False               # the visit goes on, paused, after a stroke recorded with Dyntopo on
    in_object_mode(ob, move)
    runtime.commit(ob)
    assert [runtime.undo_is_blenders(ob, d) for d in (-1, 1)] == [False, True]

    ob = setup()
    prefs.FORCE["record_dyntopo"] = False
    H.fake_stroke(ob, 1)
    runtime.commit(ob)
    dyntopo(ob)
    runtime.commit(ob)
    in_object_mode(ob, move)
    asked, real = [], runtime.step
    runtime.step = lambda context, delta: asked.append(delta) or True
    try:
        for key in (True, False):
            for delta in (-1, 1):
                ops_core._step(SimpleNamespace(native_fallback=key), C, delta)
            assert asked == ([] if key else [-1, 1]), (key, asked)
    finally:
        runtime.step = real


def test_a_stroke_in_a_visit_is_known_without_reading_the_mesh():
    """#579: a stroke's end marks the visit as changed, so Ctrl+Z after it doesn't read the mesh. Blender's undo and the
    visit's end take the mark away: then the mesh is asked."""
    ob = setup()
    prefs.FORCE["record_dyntopo"] = False
    H.fake_stroke(ob, 1)
    runtime.commit(ob)
    dyntopo(ob)
    runtime.commit(ob)
    uid, asks, real = runtime.obj_uid(ob), [], runtime.commit
    runtime.commit = lambda *a, **k: (asks.append(1) if k.get("_ask") else None, real(*a, **k))[1]
    try:
        in_object_mode(ob, move)
        runtime._STROKE_SEEN.add(uid)
        assert runtime.undo_is_blenders(ob) and not asks, "the stroke the timer hasn't seen yet"
        runtime.commit(ob)
        assert runtime.undo_is_blenders(ob) and not asks, "the stroke the timer has seen"
        runtime.commit(ob)
        assert runtime.undo_is_blenders(ob) and not asks, "a look without a stroke keeps the mark"
        runtime._STROKE_SEEN.add(uid)                # undone before the timer saw its end
        runtime._after_native_undo()
        assert runtime.undo_is_blenders(ob) and len(asks) == 1, "after Blender's undo the mesh says it"
        runtime._STROKE_SEEN.add(uid)
        runtime.commit(ob)
        dyntopo(ob, False)
        runtime._tick_once()
        runtime.commit(ob, full=True)
        dyntopo(ob)
        runtime.commit(ob)
        assert not runtime.undo_is_blenders(ob) and len(asks) == 2, "the next visit has no stroke"
    finally:
        runtime.commit = real


def test_a_mask_painted_in_a_visit_is_a_step():
    """#579: only the empty mask layer Dyntopo adds is no step. A painted mask is one, by the visit's name and in Sculpt
    Mode, also when the object is looked at again (_enter) before the visit's end is seen."""
    H.fresh()
    prefs.FORCE["record_dyntopo"] = False
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3)
    ob = C.active_object
    H.enter(ob, "SCULPT")
    runtime._tick_once()
    dyntopo(ob)
    assert runtime.commit(ob) is None

    def paint(me):
        a = me.attributes.get(".sculpt_mask") or me.attributes.new(".sculpt_mask", "FLOAT", "POINT")
        a.data.foreach_set("value", [0.5] * len(me.vertices))

    def masked():
        a = ob.data.attributes.get(".sculpt_mask")
        return a is not None and any(d.value > 0.4 for d in a.data)
    in_object_mode(ob, paint)
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
    runtime.commit(ob, label="Changes Outside History", mode=ob.mode, full=True)
    h = runtime.history_of(ob)
    assert h is not None and [(e.load().label, e.load().mode) for e in h.entries] == [("Dyntopo", "SCULPT")], h
    for pos in (0, 1):
        runtime.goto(C, pos)
        assert masked() == bool(pos), pos


def click(c):
    """One action or key, then what the timer sees: the cursor and the labels. u, r: Blender's undo and redo; z, y: the
    add-on's keys in Sculpt Mode, Blender's elsewhere, as in its keymap."""
    ob = C.active_object
    if c in "urzy":
        back = c in "uz"
        key = getattr(bpy.ops.ed, "undo" if back else "redo")
        if c in "zy" and ob.mode == "SCULPT":
            key = getattr(bpy.ops.hindsight, "step_back" if back else "step_forward")
        if key.poll():
            key()
    elif c == "D":
        bpy.ops.sculpt.dynamic_topology_toggle("EXEC_DEFAULT", True)
    elif c in "1s":                              # s: with Blender's undo stop after it, as a real stroke
        in_object_mode(ob, move)
        if c == "s":
            bpy.ops.ed.undo_push(message="Stroke")
    elif c == "x":                               # a stroke without Dyntopo
        H.fake_stroke(ob, 1)
        runtime.commit(ob, label="Stroke", full=True)
        bpy.ops.ed.undo_push(message="Stroke")
    elif c == "m":
        datarec._RECENT.clear()                  # moves right after each other would be one step
        bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(1, 0, 0))
    else:
        bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode={"S": "SCULPT", "O": "OBJECT"}[c])
    ob = C.active_object
    if runtime.dyntopo_active(ob):
        bpy.ops.ed.flush_edits()
    for _ in range(3):
        for uid in runtime._DIRTY:
            runtime._DIRTY[uid] = 0.0
        runtime._tick_once()
    datarec.commit(label="Change", settled=True)
    h = runtime.history_of(ob)
    return (h.cursor, [e.load().label for e in h.entries]) if h is not None else (0, [])


def one_undo_list():
    ob = setup()
    bpy.ops.object.mode_set(mode="OBJECT")
    prefs.FORCE["record_dyntopo"], prefs.FORCE["record_scope"] = False, "EVERYTHING"
    datarec.set_file_tracked(True)
    assert ob.data.uv_layers
    for _ in range(8):
        bpy.ops.ed.undo_push(message="Add")


def test_after_a_visit_one_key_is_one_step_without_a_limit():
    """#579: Ctrl+Z is Blender's only while the visit runs. Once it is left it goes through the list, one key one step,
    to the first mesh and place and back again, however few steps Blender's own undo keeps (Undo Steps, Global Undo).
    A key never makes a step or loses one."""
    out, edit = [], C.preferences.edit
    was = edit.undo_steps, edit.use_global_undo

    def look():
        ob = C.active_object
        co = np.array([v.co for v in ob.data.vertices], np.float32).round(4)
        return len(co), hashlib.sha1(co[np.lexsort(co.T)].tobytes()).hexdigest()[:8], round(ob.location.x)

    for steps, whole, clicks, n in ((32, True, "SD11O" + "m" * 35 + "S", 36), (3, True, "SD11OmmmmmS", 6),
                                    (3, True, "SD11Dxxxxx", 6), (0, True, "SD11OmmmmmS", 6), (32, False, "SD11OmmmS", 4)):
        row = f"{steps} {whole} {clicks[:7]}"
        try:
            edit.undo_steps, edit.use_global_undo = 32, True
            one_undo_list()
            edit.undo_steps, edit.use_global_undo = steps, whole
            first = look()
            for c in clicks:
                at = click(c)
            last = look()
            if at[0] != n or len(at[1]) != n:
                out.append(f"{row}: {at[0]} of {len(at[1])}, not {n}")
                continue
            for c, d, end in (("z", -1, first), ("y", 1, last)):
                for k in range(n):
                    now = click(c)
                    if now != (n - 1 - k if d < 0 else k + 1, at[1]):
                        out.append(f"{row}: {c} {k + 1} went to {now[0]} of {len(now[1])}")
                        break
                if look() != end:
                    out.append(f"{row}: after {c} {look()}, not {end}")
        finally:
            edit.undo_steps, edit.use_global_undo = was
    assert not out, out


def test_a_redo_out_of_a_visit_is_recognised_when_its_uv_maps_read_empty():
    """#579: Blender's undo into a visit leaves the mesh without UV maps once it is written back (autosave does it), its
    redo out of the visit has them again. The redone steps are the recorded ones: the next stroke dropped them. UV maps
    really lost, by one more stroke in that visit, go with its step and aren't a "Change" nobody made."""
    out = []

    for clicks, back in (("SDO", "u"), ("SDOSDO", "u"), ("SDOuu1O", "")):
        one_undo_list()
        for c in clicks:
            at = click(c)
        if at != (len(at[1]), ["Dyntopo"] * len(at[1])) or not at[1]:
            out.append(f"{clicks}: {at}")
        for keys in ("u" * len(clicks), "r" * len(clicks)) if back else ():
            for c in keys:
                now = click(c)
                if now[1] != at[1]:
                    out.append(f"{clicks}{keys}: {now}")
        if back and now != at:
            out.append(f"{clicks}, undone and redone: {now}, was {at}")
        if not back:
            ob = C.active_object
            maps = len(ob.data.uv_layers)
            kept = [tuple(map(len, r.changes["uvmaps"])) for e in runtime.history_of(ob).entries
                    for r in e.load().records or () if "uvmaps" in r.changes]
            if kept != ([(1, maps)] if maps != 1 else []):   # 4.2 loses none here
                out.append(f"{clicks}: UV maps before and after the visit in its step {kept}, {maps} in the mesh")
            for pos, n in ((0, 1), (len(at[1]), maps)):
                runtime.goto(C, pos)
                datarec.commit(label="Change", settled=True)
                if len(runtime.history_of(ob).entries) != len(at[1]):
                    out.append(f"{clicks}: a step nobody made at {pos}")
                if len(ob.data.uv_layers) != n:
                    out.append(f"{clicks}: {len(ob.data.uv_layers)} UV maps at {pos}, not {n}")
    assert not out, out


def test_an_undone_visit_in_another_order_is_no_step():
    """#579: 4.2 gives a finished visit's mesh back with its points in another order when Blender's undo goes back into
    it. That is no change of the user's: no step, and the step after the visit is not dropped, redo reaches it."""
    one_undo_list()
    for c in "SDssOm":
        at = click(c)
    assert at == (2, ["Dyntopo", at[1][1]]), at
    out = [click(c) for c in "uuO"]
    assert all(n == 1 and names == at[1] for n, names in out), out
    H.enter(C.active_object, "SCULPT")
    dyntopo(C.active_object, False)
    assert click("y") == at and round(C.active_object.location.x) == 1


def test_an_order_is_no_change_but_a_deletion_is():
    """#579: a mesh in another order is the same mesh; a moved point, a turned face, a painted mask or a UV map or
    colour attribute the user deleted is not. Only Blender 4.2's undo into a visit takes the UV maps itself."""
    ob = setup()
    ob.data.color_attributes.new("Col", "FLOAT_COLOR", "POINT")

    def changed(fn):
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        rng = np.random.default_rng(1)
        for seq in (bm.verts, bm.edges, bm.faces):
            for e, i in zip(seq, rng.permutation(len(seq))):
                e.index = int(i)
            seq.sort()
            seq.ensure_lookup_table()
        me = bpy.data.meshes.new("other")
        fn(bm)
        bm.to_mesh(me)
        bm.free()
        return meshio.read_snapshot(me)

    was = meshio.read_snapshot(ob.data)

    def nudge(bm):
        bm.verts[5].co.x += 1e-3

    def paint(bm):
        mask = bm.verts.layers.float.new(".sculpt_mask")
        bm.verts.ensure_lookup_table()                # a new layer makes the points anew
        bm.verts[5][mask] = 0.5

    def put(seq, layers, name):
        layer = layers.get(name) or layers.new(name)
        seq.ensure_lookup_table()
        seq[5][layer] = 3

    def shift(bm):
        bm.faces.ensure_lookup_table()
        bm.faces[5].loops[0][bm.loops.layers.uv[0]].uv.x += 0.25

    got = {k: [meshio.same_but_order(was, changed(fn), undone) for undone in (False, True)] for k, fn in (
        ("order", lambda bm: None), ("moved", nudge), ("turned", lambda bm: bm.faces[3].normal_flip()), ("mask", paint),
        ("face set", lambda bm: put(bm.faces, bm.faces.layers.int, ".sculpt_face_set")),
        ("crease", lambda bm: put(bm.edges, bm.edges.layers.float, "crease_edge")), ("uv moved", shift),
        ("uv", lambda bm: bm.loops.layers.uv.remove(bm.loops.layers.uv[0])),
        ("colour", lambda bm: bm.verts.layers.float_color.remove(bm.verts.layers.float_color["Col"])))}
    assert got == {"order": [True, True], "moved": [False, False], "turned": [False, False], "mask": [False, False],
                   "face set": [False, False], "crease": [False, False], "uv moved": [False, False],
                   "uv": [False, True], "colour": [False, True]}, got


def test_only_blenders_undo_into_a_visit_may_lose_its_uv_maps():
    """#579: after an undo in a visit a mesh without its UV maps is no change (4.2 drops them), also once Ctrl+Z asked
    what the visit changed. In the next visit the user deleted them: a step."""
    def mirror(me):
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        co[0::3] *= -1
        me.vertices.foreach_set("co", co)
        me.update()

    def lose(me):
        bm = bmesh.new()
        bm.from_mesh(me)
        for v, i in zip(bm.verts, np.random.default_rng(1).permutation(len(bm.verts))):
            v.index = int(i)
        bm.verts.sort()
        bm.loops.layers.uv.remove(bm.loops.layers.uv[0])
        bm.to_mesh(me)
        bm.free()

    def visit(*changes, undo=False):
        dyntopo(ob)
        runtime.commit(ob)
        for fn in changes:
            if undo:
                runtime.on_undo()
            in_object_mode(ob, fn)
            if fn is mirror:
                assert runtime.undo_is_blenders(ob)
            undo = False
        dyntopo(ob, False)
        runtime._tick_once()
        runtime._tick_once()
        return len(runtime.history_of(ob).entries), len(ob.data.uv_layers)

    ob = setup()
    prefs.FORCE["record_dyntopo"] = False
    got = [visit(move), visit(mirror, lambda me: (mirror(me), lose(me)), undo=True), visit(lose)]
    assert got == [(1, 1), (1, 1), (2, 0)], got


def test_global_undo_off_in_a_running_visit_one_key_is_one_step():
    """#579: with Global Undo off Blender's undo in a visit goes back too far: the keys are Hindsight's there too, the
    visit is a step at the first one."""
    out, edit = [], C.preferences.edit
    try:
        one_undo_list()
        edit.use_global_undo = False
        for c in "SxDsss":
            at = click(c)
        for c in "zzyy":
            out.append(click(c))
    finally:
        edit.use_global_undo = True
    n = len(at[1]) + 1
    assert [o[0] for o in out] == [n - 1, n - 2, n - 1, n] and all(o[1] == out[0][1] and len(o[1]) == n for o in out), (at, out)


def test_the_keys_at_the_edges_of_a_visit():
    """#579: with a redo waiting the next Ctrl+Z in a visit is Blender's too; with Undo Steps 0 it is Hindsight's; once
    the visit is left the keys are Hindsight's, also with a redo of Blender's waiting."""
    edit = C.preferences.edit
    one_undo_list()
    for c in "SxDss":
        at = click(c)
    out = [click(c) for c in "zz"]
    assert out == [at, at], (at, out)
    click("s")
    was = edit.undo_steps
    try:
        edit.undo_steps = 0
        assert [runtime.undo_is_blenders(C.active_object, d) for d in (-1, 1)] == [False, True]
    finally:
        edit.undo_steps = was
    for c in "OSxu":
        click(c)
    assert C.active_object.mode == "SCULPT" and bpy.ops.ed.redo.poll()
    assert not runtime.undo_is_blenders(C.active_object)


def test_once_hindsight_wrote_the_mesh_the_keys_are_its_own():
    """#579: Blender's sculpt undo doesn't know what Hindsight wrote: over it, it would tear the mesh."""
    one_undo_list()
    for c in "SxDs":
        click(c)
    assert runtime.undo_is_blenders(C.active_object)
    runtime.mark_written(C.active_object)
    assert not runtime.undo_is_blenders(C.active_object)


class Window:
    """bpy as in Blender's window for runtime: what it hands to a timer waits in `later`."""
    def __init__(self):
        self.later = []
        self.app = SimpleNamespace(background=False, timers=SimpleNamespace(register=lambda f, **k: self.later.append(f)))

    def __getattr__(self, name):
        return getattr(bpy, name)


def put_back_after(act, dyn=False):
    """#619: Blender's undo of a jump leaves the sphere with its last shape at the slider's first place, and a timer
    puts the right one back. The add-on's tick comes before it, then `act`. Gives how many steps act made. late: a
    stroke the timer meets before the tick does; dyn: Dyntopo on, its stroke not in the mesh before the flush."""
    H.fresh()
    prefs.FORCE["record_dyntopo"], prefs.FORCE["record_scope"] = dyn, "EVERYTHING"
    datarec.set_file_tracked(True)
    bpy.ops.ed.undo_push(message="Start")
    bpy.ops.mesh.primitive_uv_sphere_add("EXEC_DEFAULT", True, segments=16, ring_count=8)
    shape = lambda: meshio.read_channel(C.active_object.data, meshio.POSITION_KEY).copy()
    steps = lambda: {id(e): e.load().label for h in runtime.reg().histories.values() for e in h.entries}

    def blenders_undo():
        def write(me):
            me.vertices.foreach_set("co", last.ravel())
            me.update()
        with runtime.suspended():
            in_object_mode(C.active_object, write) if dyn else write(C.active_object.data)
        runtime._after_native_undo()
        runtime._TRACK.update(name=None, uid=None, mode=None)      # the sphere was gone: the tick meets it anew

    def stroke():
        if not dyn:
            H.fake_stroke(C.active_object, 1)
            return
        def flush(ob):
            runtime._flush_dyntopo = real
            in_object_mode(ob, move)
            return real(ob)
        runtime._flush_dyntopo = flush

    def broken(*a, **k):
        raise MemoryError("test")

    for c in "SDsss" if dyn else "Sxx":
        click(c)
    last, real, observe, marker = shape(), runtime._flush_dyntopo, runtime._observe, datarec._ops_marker
    at = click("z")[0]
    while at > 2 or at and not dyn:
        at = click("z")[0]
    first, old, window, app = shape(), steps(), Window(), runtime.bpy
    assert len(old) >= 2 and not np.array_equal(first, last)
    runtime.bpy = window
    try:
        blenders_undo()
        assert window.later and np.array_equal(shape(), last)
        runtime._tick_once()
        assert steps() == old, ("the undo's own difference is no step", steps())
        if act == "undo":
            blenders_undo()
            runtime._tick_once()
        elif act == "save":
            with tempfile.TemporaryDirectory() as d:
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"), copy=True)
                with bpy.data.libraries.load(os.path.join(d, "a.blend")) as (there, here):
                    here.meshes = there.meshes
                saved = [meshio.read_channel(m, meshio.POSITION_KEY).copy() for m in here.meshes]
                for m in here.meshes:
                    bpy.data.meshes.remove(m)
            right = last if runtime.history_of(C.active_object).cursor != at else first
            assert any(np.array_equal(co, right) for co in saved), "the file holds the mesh of the slider's place"
        elif act and act.startswith("same"):           # what is held comes back exactly
            with runtime.suspended():
                C.active_object.data.vertices.foreach_set("co", first.ravel())
                C.active_object.data.update()
            uid = runtime.obj_uid(C.active_object)
            runtime._DIRTY[uid] = 0.0
            if "stroke" in act:
                runtime._STROKE_SEEN.add(uid)
            elif "operator" in act:
                datarec._ops_marker = lambda: (99, 1)      # without a window Blender lists no operator
            window.later[-1]() if "late" in act else runtime._tick_once()
        elif act == "late":
            stroke()
            window.later[-1]()
            assert not np.array_equal(shape(), first), "the stroke is still there"
        elif act == "late save":
            stroke()
            with tempfile.TemporaryDirectory() as d:
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"), copy=True)
                with bpy.data.libraries.load(os.path.join(d, "a.blend")) as (there, here):
                    here.meshes = there.meshes
                assert any(np.array_equal(meshio.read_channel(m, meshio.POSITION_KEY), shape()) for m in here.meshes)
                for m in list(here.meshes):
                    bpy.data.meshes.remove(m)
            assert not np.array_equal(shape(), first), "the stroke is still there"
        elif act == "late fails":
            stroke()
            runtime._observe = broken
            window.later[-1]()
            runtime._observe = observe
            guard.reset()
            assert not np.array_equal(shape(), first) and not np.array_equal(shape(), last), "never written over"
            click("s" if dyn else "x")
        elif act == "operator":
            bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.object.modifier_add(type="DISPLACE")
            bpy.ops.object.modifier_apply(modifier=C.active_object.modifiers[0].name)
            click("S")
        elif act:
            click(act)
        after, made = shape(), len(steps().keys() - old.keys())
        for f in window.later:
            f()
        assert np.array_equal(shape(), after if made else last if runtime.history_of(C.active_object).cursor != at else first), (act, made, "the mesh has the shape of its place")
        click("S")
        assert len(steps().keys() - old.keys()) == made, ("made after the timer", steps())
        assert made or steps() == old
        return made
    finally:
        runtime.bpy, runtime._flush_dyntopo, runtime._observe, datarec._ops_marker = app, real, observe, marker


def test_a_stroke_the_timer_meets_first_is_a_step():
    bad = []
    for dyn in (False, True):
        for act in ("late", "late save", "late fails"):
            try:
                assert put_back_after(act, dyn) == 1, "no step"
            except AssertionError as e:
                bad.append((act, dyn, str(e)[:90]))
    assert not bad, bad


def test_a_mesh_waiting_to_be_put_back_cuts_no_step():
    for act in ("", "undo", "save"):
        assert put_back_after(act) == 0, act


def test_a_change_before_the_mesh_is_put_back_is_a_step():
    for act in ("x", "operator"):
        assert put_back_after(act) == 1, act


def test_an_act_back_to_the_held_shape_before_the_mesh_is_put_back_is_a_step():
    bad = []
    for act, want in (("same stroke", 2), ("same stroke late", 2), ("same operator", 2), ("same operator late", 2), ("same", 0)):
        try:
            made = put_back_after(act)         # what the undo showed, then the act; nobody's change is no step
            assert made == want, made
        except AssertionError as e:
            bad.append((act, str(e)[:120]))
    assert not bad, bad


def test_a_visit_that_changes_nothing_leaves_nothing():
    """#579: who only looks (a mesh of triangles, Dyntopo on and off, or everything taken back with Ctrl+Z) gets no
    step, with or without earlier ones, and an undone step stays. Blender 4.2 gives the vertices back in another
    order: steps go by vertex number, so the mesh of the last step is put back. A stroke without Dyntopo after it, then the slider
    back and forward: the mesh of every step."""
    def labels(ob):
        h = runtime.history_of(ob)
        return [e.load().label for e in h.entries] if h is not None else []

    def mesh(ob):
        s = runtime.read_mesh_snapshot(ob)
        return Snapshot(dict(s.counts), {k: np.array(v) for k, v in s.arrays.items() if not k.startswith(".sculpt_mask")})

    def same(a, b):
        return a.counts == b.counts and a.arrays.keys() == b.arrays.keys() and all(
            np.array_equal(v, b.arrays[k]) for k, v in a.arrays.items())

    out = []
    for steps, back, undo in ((0, 0, False), (0, 0, True), (2, 0, False), (2, 0, True), (2, 1, False)):
        H.fresh()
        prefs.FORCE["record_dyntopo"] = False
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3)
        ob = C.active_object
        H.enter(ob, "SCULPT")
        runtime._tick_once()
        meshes = [mesh(ob)]
        for k in range(steps):
            H.fake_stroke(ob, k + 1)
            assert runtime.commit(ob) is not None
            meshes.append(mesh(ob))
        at = steps - back
        if back:
            runtime.goto(C, at)
        had = labels(ob)
        dyntopo(ob)
        assert runtime.commit(ob) is None
        if undo:
            in_object_mode(ob, move)
            assert runtime.commit(ob) is None
            with runtime.suspended():
                bpy.ops.object.mode_set(mode="OBJECT")
                meshio.write_snapshot(ob.data, meshes[at], ob)
            runtime.on_undo()
        else:
            H.enter(ob, "OBJECT")
        runtime._tick_once()
        runtime._tick_once()
        now, row = mesh(ob), f"{steps} steps, {back} back, {'Ctrl+Z' if undo else 'looked'}: "
        renumbered = not same(now, meshes[at])
        want = had
        bad = ["renumbered"] * renumbered if labels(ob) == want and not runtime._PAUSED else [f"{labels(ob)} for {want}"]
        meshes = meshes[:at + 1]
        H.enter(ob, "SCULPT")
        dyntopo(ob, False)             # Blender 5 turns it on again with the mode
        runtime._tick_once()
        H.fake_stroke(ob, 5)
        if runtime.commit(ob) is None:
            bad.append("the stroke after it is no step")
        meshes.append(mesh(ob))
        last = len(meshes) - 1
        for pos in (*range(last, -1, -1), *range(last + 1)):
            runtime.goto(C, pos)
            if not same(mesh(ob), meshes[pos]):
                bad.append(f"wrong mesh at {pos}")
        out.append(row + ("; ".join(bad) or "ok"))
    prefs.FORCE["record_dyntopo"] = True
    print("OUTCOMES nothing changed; " + " | ".join(out))
    assert all(": ok" in o for o in out), out
    print("PASS test_a_visit_that_changes_nothing_leaves_nothing")


def test_changed_with_dyntopo_while_recording_is_off():
    """#514: recording paused by the user, the mesh changed with Dyntopo and Dyntopo left on. Resuming, a save or a
    jump makes it a step after all the others; the jump wrote over it."""
    import tempfile
    out = []
    for back in (0, 1):
        for end in ("leave", "stay", "save", "save and reopen", "resume"):
            ob = setup()
            prefs.FORCE["record_dyntopo"] = False
            for k in range(3):
                H.fake_stroke(ob, k + 1)
                assert runtime.commit(ob) is not None
            runtime.goto(C, 3 - back)
            runtime.history_of(ob).enabled = False
            dyntopo(ob)
            in_object_mode(ob, move)
            assert runtime.commit(ob) is None, "paused"
            if end == "leave":
                H.enter(ob, "OBJECT")
                runtime._tick_once()
            elif end == "resume":
                runtime.turn_on(C, ob)
            want = read(ob)
            if end.startswith("save"):
                path = os.path.join(tempfile.mkdtemp(), "paused.blend")
                bpy.ops.wm.save_as_mainfile(filepath=path)
                if end != "save":
                    bpy.ops.wm.open_mainfile(filepath=path)
                    ob = bpy.data.objects["Dyn"]
            runtime.goto(C, 0)
            labels = [e.load().label for e in runtime.history_of(ob).entries]
            runtime.goto(C, len(labels))
            ok = labels == ["Sculpt"] * 3 + ["Changes While Off"] and read(ob) == want
            out.append(f"{back} back, {end}: " + ("ok" if ok else f"LOST {labels}"))
    prefs.FORCE["record_dyntopo"] = True
    print(f"OUTCOMES {sum(o.endswith(': ok') for o in out)} of {len(out)} ok; " + " | ".join(out))
    assert all(o.endswith(": ok") for o in out), out
    print("PASS test_changed_with_dyntopo_while_recording_is_off")


if __name__ == "__main__":
    for t in (test_off_by_default_pauses_as_before, test_each_change_is_a_step_and_exact,
              test_a_change_after_going_back_replaces_the_later_steps, test_big_mesh_still_pauses,
              test_a_change_behind_many_steps_puts_dyntopo_on_and_off,
              test_dyntopo_switched_off_behind_many_steps,
              test_dyntopo_layers_are_not_recorded, test_paused_visit_becomes_one_step,
              test_a_visit_is_one_step_with_or_without_earlier_steps, test_another_object_active_during_the_visit,
              test_the_slider_only_shows_shapes_the_mesh_had, test_a_file_opened_during_a_visit,
              test_blenders_undo_stops_inside_a_visit, test_one_back_in_a_running_visit_is_one_back,
              test_a_visit_left_after_an_undo_in_it_is_a_step,
              test_ctrl_z_is_blenders_own_only_while_a_changed_visit_runs,
              test_after_a_visit_one_key_is_one_step_without_a_limit,
              test_the_keys_ask_blender_in_a_visit, test_a_mask_painted_in_a_visit_is_a_step,
              test_a_redo_out_of_a_visit_is_recognised_when_its_uv_maps_read_empty,
              test_an_undone_visit_in_another_order_is_no_step, test_an_order_is_no_change_but_a_deletion_is,
              test_only_blenders_undo_into_a_visit_may_lose_its_uv_maps,
              test_global_undo_off_in_a_running_visit_one_key_is_one_step,
              test_the_keys_at_the_edges_of_a_visit,
              test_a_visit_that_changes_nothing_leaves_nothing, test_a_stroke_in_a_visit_is_known_without_reading_the_mesh,
              test_once_hindsight_wrote_the_mesh_the_keys_are_its_own,
              test_a_mesh_waiting_to_be_put_back_cuts_no_step, test_a_change_before_the_mesh_is_put_back_is_a_step,
              test_an_act_back_to_the_held_shape_before_the_mesh_is_put_back_is_a_step,
              test_a_stroke_the_timer_meets_first_is_a_step,
              test_changed_with_dyntopo_while_recording_is_off):
        H.run(t)
    prefs.FORCE["record_dyntopo"] = None
    H.finish()
