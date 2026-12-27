import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#578: a drag of the timeline bar that takes an added object away and makes it anew goes onto Blender's undo, once, at
its release. Without that entry the next Ctrl+Z ended the real Blender. The drag is the bar's own, the undo is real."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.test_bl_evening_rest import bar, look
from tests.t1_real_undo import RealUndo
from hindsight.bl import datarec, prefs, runtime

C = bpy.context


def ids():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def played(path, want, wide=True):
    """a cube is added and moved twice, the bar is dragged along path: want entries on Blender's undo, no step made or cut;
    Ctrl+Z puts back what stood before the drag"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = wide
    u = RealUndo()
    try:
        u.op("add cube", lambda: T.add_primitive("cube", (0, -5, 0)).run())
        for z in (1, 2):
            u.op("move cube", lambda: T.translate("Cube", (0, 0, z)).run())
        n, before, stack, scene = runtime.scrub_info(C)["len"], ids(), len(u.stack), L.snap()
        end = n if path[-1] == "end" else path[-1]
        bar([n if p == "end" else p for p in path])
        assert runtime.scrub_info(C)["pos"] == end, "the drag did not land"
        assert len(u.stack) - stack == want, f"{len(u.stack) - stack} entries on Blender's undo, not {want}"
        assert ids() == before, "the drag made or cut a step"
        if want:
            label, problems = u.move("undo")
            assert not problems, f"undo to '{label}': {problems}"
            assert L.snap() == scene and runtime.scrub_info(C)["pos"] == n, "Ctrl+Z did not put back what stood before the drag"
            label, problems = u.move("redo")
            assert not problems and runtime.scrub_info(C)["pos"] == end, f"redo to '{label}': {problems}"
            assert ids() == before, "undo and redo made or cut a step"
    finally:
        u.close()


def test_there_and_back():
    played([0, "end"], 1)


def test_to_the_start():
    played([1, 0], 1)


def test_one_step_back():
    for wide in (True, False):
        played([1], 1, wide)


def test_there_and_back_over_moves_is_no_entry():
    played([2, "end"], 0)


def leap(way, n):
    """n of Blender's undos or redos in one, as Edit > Undo History does: its handlers run once"""
    lists = [getattr(bpy.app.handlers, f"{w}_{p}") for w in ("undo", "redo") for p in ("pre", "post")]
    held = [list(x) for x in lists]
    runtime.before_undo()
    for x in lists:
        x.clear()
    try:
        for _ in range(n):
            getattr(bpy.ops.ed, way)()
    finally:
        for x, y in zip(lists, held):
            x.extend(y)
    getattr(runtime, "on_" + way)()


def landed(acts, want):
    """three moves, then acts: a number is a drag of the bar there, "move" a move, (way, n) n of Blender's undos in one. The bar
    stands at want ("end": its end) and the move after it cuts nothing the bar doesn't stand in front of"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = True
    u, x = RealUndo(), iter(range(1, 99))

    def move():
        u.op("move", lambda: T.translate("O", (next(x), 0, 0)).run())
    try:
        for _ in range(3):
            move()
        for a in acts:
            if a == "move":
                move()
            elif isinstance(a, int):
                bar([runtime.scrub_info(C)["pos"], a])
            else:
                before = ids()
                leap(*a)
                assert ids() == before, f"{a} made or cut a step"
        at = runtime.scrub_info(C)
        assert at["pos"] == (at["len"] if want == "end" else want), f"the bar is at {at['pos']} of {at['len']}, not {want}"
        kept = [s for v in ids().values() for s in v][:at["pos"]]
        move()
        assert [s for v in ids().values() for s in v][:-1] == kept, "the move after it cut a step"
    finally:
        u.close()


def test_undo_history_to_a_place_no_step_shows():
    """the bar goes to its end with the end's state: the next change cuts nothing (#578)"""
    landed([1, "move", ("undo", 2), ("redo", 2)], "end")
    landed([1, 3, "move", ("undo", 5)], "end")
    landed([("undo", 1), 1, ("undo", 2)], 1)                  # the scene is the one after move 1: the bar stands where it shows
    landed([1, ("undo", 1), ("redo", 1)], 1)
    landed([1, 2, ("undo", 1)], 1)


def test_a_mode_seen_inside_an_undo_makes_no_step():
    runtime.before_undo()
    seen = []
    active, runtime._active = runtime._active, lambda: seen.append(1)
    try:
        runtime.check_mode_transition()
        assert not seen, "it looked at the mode before the slider followed"
        runtime._after_native_undo()
        assert not runtime._IN_UNDO[0]
    finally:
        runtime._active = active


def in_a_mode(mode, older):
    """Blender's undo ends in a mode, with the mesh of before the last mesh step (older) or the same one: no step is lost, and
    with the same mesh the bar goes back by the one step undone and nothing is made"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    o = H.make_mesh(8, name="O")
    o.data.color_attributes.new("C", "FLOAT_COLOR", "POINT")
    L.track_all()
    datarec.finish_operation("set up")
    look()
    u = RealUndo()

    def to(m):
        if C.object.mode != m:
            bpy.ops.object.mode_set(mode=m)
        look()

    def act(f):
        f()
        o.data.update()
        o.update_tag()
        C.view_layer.update()
        datarec.finish_operation("act")
        look()
    try:
        acts = [lambda: setattr(o.data.vertices[3].co, "z", 2.0), lambda: setattr(o.location, "x", 1.0)]
        if not older:
            act(acts.pop(0))
        to(mode)
        u.push("in the mode")
        to("OBJECT")
        for f in acts:
            act(f)
        to("EDIT")
        u.push("a drag")
        before, at = ids(), runtime.history_of(C.object).cursor
        bpy.ops.ed.undo()
        assert C.object.mode == mode
        look()
        if not older:
            assert runtime.history_of(C.object).cursor == at - 1, "the bar did not go back by the one step"
        to("OBJECT")
        lost = {h: set(v) - set(ids().get(h, ())) for h, v in before.items()}
        assert not any(lost.values()), f"{mode}, older mesh {older}: steps lost {lost}"
        assert older or ids() == before, f"{mode}: a step nobody made"
    finally:
        u.close()


def test_an_undo_that_ends_in_a_mode_loses_no_step():
    for mode in ("SCULPT", "WEIGHT_PAINT", "VERTEX_PAINT"):
        in_a_mode(mode, True)
        in_a_mode(mode, False)
    in_a_mode("OBJECT", True)
    in_a_mode("OBJECT", False)
    in_a_mode("EDIT", False)


def test_what_blender_makes_a_picture_of_is_set_aside_not_removed():
    """#1035: Blender's preview thread reads on in a removed datablock: one with a preview stays, hidden, without a user."""
    import os
    import tempfile
    from hindsight.bl import idmap
    from hindsight.bl.adapters import core, loose, materials
    m, im, plain = bpy.data.materials.new("Seen"), bpy.data.images.new("Pic", 4, 4), bpy.data.materials.new("Unseen")
    m.use_nodes = True
    m.node_tree.nodes.new("ShaderNodeTexImage").image = im
    m.use_fake_user = True
    u, sid = idmap.uid_of(m, create=True), m.session_uid
    idmap.uid_of(im, create=True)
    m.preview_ensure()
    im.preview_ensure()
    rec = materials.material_record(m)
    loose._remove("materials", plain, True)
    assert "Unseen" not in bpy.data.materials, "no picture of this one: it goes"
    loose._remove("materials", m, True)
    assert m.users == 0 and im.users == 0 and "Seen" not in bpy.data.materials, "its name and what it used are free"
    loose._remove("images", im, True)
    assert "Pic" not in bpy.data.images and m not in loose._loose_mats() and im not in list(loose._ids("images"))
    path = os.path.join(tempfile.mkdtemp(), "saved.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    with bpy.data.libraries.load(path) as (there, _):
        left = [n for n in (*there.materials, *there.images) if n.startswith(core.HELD)]
    assert not left, f"in the saved file: {left}"
    materials.write_material(u, rec, "materials")
    assert (m.name, m.session_uid, len(bpy.data.materials)) == ("Seen", sid, len({x.name for x in bpy.data.materials}))
    assert idmap.find(u) == m and any(n.type == "TEX_IMAGE" for n in m.node_tree.nodes), "the way forward takes the same one"


if __name__ == "__main__":
    for t in (test_what_blender_makes_a_picture_of_is_set_aside_not_removed, test_an_undo_that_ends_in_a_mode_loses_no_step, test_undo_history_to_a_place_no_step_shows, test_a_mode_seen_inside_an_undo_makes_no_step, test_there_and_back, test_to_the_start, test_one_step_back, test_there_and_back_over_moves_is_no_entry):
        H.run(t)
    H.finish()
