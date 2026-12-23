"""#577: a jump over a step that makes or removes a vertex group, shape key, UV map or attribute, while the mesh is in
a mode with its own copy of it, and a jump in which an adapter fails: no recorded step goes, none nobody made comes."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import bmesh
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import adapters, datarec, guard, runtime
from hindsight.bl.adapters import objects as object_adapter

C = bpy.context


def _mode(ob, mode):
    C.view_layer.objects.active = ob
    if ob.mode != mode:
        bpy.ops.object.mode_set(mode=mode)
    runtime.check_mode_transition()
    L.tick_like("Toggle Mode")


def _start():
    if C.object is not None and C.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    L.fresh_scene()
    bpy.ops.object.armature_add()
    arm = C.object
    bpy.ops.mesh.primitive_cube_add()
    ob = C.object
    L.track_all()
    return ob, arm


def _parent(ob, arm):
    ob.select_set(True)
    arm.select_set(True)
    C.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    L.tick_like("Parent")
    ob.location.x = 2.0
    C.view_layer.update()
    L.tick_like("Move")


def _shape_key(ob, arm):
    ob.shape_key_add(name="Basis")
    kb = ob.shape_key_add(name="Up")
    kb.data[0].co.z += 3.0
    ob.data.update()
    L.tick_like("Add Shape Key")


def _uv(ob, arm):
    lay = ob.data.uv_layers.new(name="Second")
    lay.data[0].uv = (0.25, 0.75)
    ob.data.update()
    L.tick_like("Add UV Map")


def _attribute(ob, arm):
    a = ob.data.attributes.new("mine", "FLOAT", "POINT")
    a.data[0].value = 7.0
    ob.data.update()
    L.tick_like("Add Attribute")


def _scene(ob):
    """What a person sees of ob (read in Object Mode)."""
    me = ob.data
    keys = me.shape_keys.key_blocks if me.shape_keys else ()
    a = me.attributes.get("mine")
    return {"at": tuple(ob.location), "co": [tuple(v.co) for v in me.vertices], "parent": ob.parent.name if ob.parent else None, "mods": [m.type for m in ob.modifiers],
            "weights": {g.name: [round(e.weight, 5) for v in me.vertices for e in v.groups if e.group == g.index]
                        for g in ob.vertex_groups},
            "keys": {k.name: [tuple(p.co) for p in k.data] for k in keys},
            "uv": {u.name: [tuple(d.uv) for d in u.data] for u in me.uv_layers},
            "mine": [d.value for d in a.data] if a else None}


def _steps():
    return sum(L.lengths().values())


def _seqs():
    return sorted({e.seq for h in runtime.reg().histories.values() for e in h.entries})


def _jump_there_and_back(mode, make):
    ob, arm = _start()
    _mode(ob, "OBJECT")
    start = _scene(ob)
    first = L.max_seq()
    make(ob, arm)
    C.view_layer.objects.active = ob
    end, last, seqs = _scene(ob), L.max_seq(), _seqs()
    assert last > first and end != start, "nothing was recorded"
    for back_in_object_mode in (False, True):
        _mode(ob, mode)
        n, seqs = _steps(), _seqs()     # a visit of the mode may be a step of its own, by design
        for at in (first, last):
            L.goto_after(at)
            L.tick_like("Change")
            assert _steps() == n and _seqs() == seqs, (mode, make.__name__, at, n, _steps())
        if back_in_object_mode:
            _mode(ob, "OBJECT")
            for at, want in ((first, start), (last, end)):
                L.goto_after(at)
                L.tick_like("Change")
                assert _seqs() == seqs, (mode, make.__name__, "Object Mode", at)
                assert _scene(ob) == want, (mode, make.__name__, at, _scene(ob), want)


def _planted(owner, name, make):
    """The write raises during one jump back; the steps stay, and the next jumps are right again."""
    ob, arm = _start()
    start, first = _scene(ob), L.max_seq()
    make(ob, arm)
    end, last, seqs = _scene(ob), L.max_seq(), _seqs()
    real = getattr(owner, name)

    def broken(*a, **k):
        raise RuntimeError("planted")
    setattr(owner, name, broken)
    try:
        for at in (first, last, first):
            L.goto_after(at)
            L.tick_like("Change")
            assert _seqs() == seqs, (name, at, seqs, _seqs())
    finally:
        setattr(owner, name, real)
    for at, want in ((last, end), (first, start), (last, end)):
        L.goto_after(at)
        L.tick_like("Change")
        assert _seqs() == seqs, (name, "after", at)
        assert _scene(ob) == want, (name, "after", at, _scene(ob), want)


def _a_vertex(ob):
    ob.data.vertices[0].co.z += 1.0
    ob.data.update()
    L.tick_like("Change")


def _a_value(ob):
    guard.reset()       # Check Hindsight: what failed is recorded again
    ob.location.z = 4.0
    C.view_layer.update()
    L.tick_like("Move")


def _nothing(ob):
    pass


def _a_visit(ob):
    _mode(ob, "EDIT")
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.z += 1.0
    bmesh.update_edit_mesh(ob.data)
    _mode(ob, "OBJECT")


def _a_jump_undone(ob):
    """Ctrl+Z right after the next jump."""
    name, was = ob.name, _scene(ob)
    datarec.PUSH_IN_BACKGROUND[0] = True
    try:
        bpy.ops.ed.undo_push(message="Change")
        L.goto_after(0)
        bpy.ops.ed.undo_push(message="Hindsight jump")
        bpy.ops.ed.undo()
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False
    L.tick_like("Undo")
    ob = bpy.data.objects[name]
    assert _scene(ob) == was, ("undone", _scene(ob), was)
    return ob


def _saved_and_opened(ob):
    name = ob.name
    path = os.path.join(tempfile.mkdtemp(), "lists.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    L.tick_like("Change")
    return bpy.data.objects[name]


def _edit_after(owner, name, edit):
    """A jump that couldn't write, then the person edits, then goes further back than that jump: every position has
    its own scene, and what the person did after it is one step."""
    ob, arm = _start()
    start, first = _scene(ob), L.max_seq()
    ob.location.y = 3.0
    C.view_layer.update()
    L.tick_like("Move")
    moved, mid = _scene(ob), L.max_seq()
    _parent(ob, arm)
    C.view_layer.objects.active = ob
    last, end = L.max_seq(), _scene(ob)
    real = getattr(owner, name)

    def broken(*a, **k):
        raise RuntimeError("planted")
    setattr(owner, name, broken)
    try:
        L.goto_after(mid)
        L.tick_like("Change")
    finally:
        setattr(owner, name, real)
    before = _seqs()
    ob = edit(ob) or ob
    seen, seqs = _scene(ob), _seqs()
    mine = [q for q in seqs if q not in before]
    assert len(mine) == (edit in (_a_vertex, _a_value, _a_visit)), (name, edit.__name__, before, seqs)
    ahead, there = (mine[0], seen) if mine else (last, end)
    for at, want in ((first, start), (ahead, there), (mid, moved), (first, start), (ahead, there)):
        L.goto_after(at)
        L.tick_like("Change")
        assert _seqs() == seqs, (name, edit.__name__, "steps", at, seqs, _seqs())
        assert _scene(ob) == want, (name, edit.__name__, at, _scene(ob), want)


def _case(name, fn, *args):
    def test():
        fn(*args)
        print("PASS", name)
    test.__name__ = name
    return test


if __name__ == "__main__":
    for mode in ("EDIT", "SCULPT", "WEIGHT_PAINT", "TEXTURE_PAINT", "OBJECT"):
        for make in (_parent, _shape_key, _uv, _attribute):
            H.run(_case(f"test_{mode.lower()}{make.__name__}", _jump_there_and_back, mode, make))
    H.run(_case("test_planted_rna", _planted, type(adapters.ADAPTERS["rna"]), "write", _parent))
    H.run(_case("test_planted_modifiers", _planted, object_adapter, "write_modifiers", _parent))
    H.run(_case("test_planted_lists", _planted, object_adapter, "write_mesh_lists", _parent))
    for owner, name in ((type(adapters.ADAPTERS["rna"]), "write"), (object_adapter, "write_modifiers"),
                        (object_adapter, "write_mesh_lists")):
        for edit in (_nothing, _a_vertex, _a_value, _a_visit, _a_jump_undone, _saved_and_opened):
            H.run(_case(f"test_after_{name}{edit.__name__}", _edit_after, owner, name, edit))
    H.finish()
