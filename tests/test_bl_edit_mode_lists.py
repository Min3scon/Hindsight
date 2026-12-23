"""#577: a jump over a step that makes or removes a vertex group, shape key, UV map or attribute, while the mesh is in
a mode with its own copy of it: no recorded step goes, none nobody made comes."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import bmesh
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime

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


def _vertex_moved(ob):
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.z += 1.0
    bmesh.update_edit_mesh(ob.data)


def _picked(ob):
    bm = bmesh.from_edit_mesh(ob.data)
    return [v.index for v in bm.verts if v.select], [v.index for v in bm.select_history]


def _selection_and_open_edit():
    """In Edit Mode a jump keeps the mode, the selection and the active vertex; an edit nobody stored is a step first."""
    ob, arm = _start()
    first = L.max_seq()
    _parent(ob, arm)
    last = L.max_seq()
    _mode(ob, "EDIT")
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    for v in bm.verts:
        v.select = v.index in (2, 5)
    bm.select_flush_mode()
    bm.select_history.clear()
    for i in (2, 5):
        bm.select_history.add(bm.verts[i])
    bmesh.update_edit_mesh(ob.data)
    want, seqs = _picked(ob), _seqs()
    assert want == ([2, 5], [2, 5]), want
    for at in (first, last):
        L.goto_after(at)
        L.tick_like("Change")
        assert (ob.mode, _picked(ob), _seqs()) == ("EDIT", want, seqs), (at, ob.mode, _picked(ob), want, seqs, _seqs())
    _vertex_moved(ob)
    L.goto_after(first)
    L.tick_like("Change")
    mine = [q for q in _seqs() if q not in seqs]
    assert len(mine) == 1 and mine[0] > last and ob.parent is None, (seqs, _seqs())
    L.goto_after(mine[0])
    _mode(ob, "OBJECT")
    assert ob.data.vertices[0].co.z == 0.0 and ob.parent is arm and len(_seqs()) == len(seqs) + 1


def _linked_duplicate():
    """The mesh is in Edit Mode through another object that uses it."""
    ob, arm = _start()
    other = ob.copy()
    C.collection.objects.link(other)
    L.tick_like("Duplicate Linked")
    start, first = _scene(ob), L.max_seq()
    _parent(ob, arm)
    end, last, seqs = _scene(ob), L.max_seq(), _seqs()
    C.scene.hindsight.preserve_modes = False       # or the jump goes to the object of the step, by design
    _mode(other, "EDIT")
    for at in (first, last):
        L.goto_after(at)
        L.tick_like("Change")
        assert (other.mode, _seqs()) == ("EDIT", seqs), (at, other.mode, seqs, _seqs())
    _mode(other, "OBJECT")
    for at, want in ((first, start), (last, end)):
        L.goto_after(at)
        L.tick_like("Change")
        assert _seqs() == seqs and _scene(ob) == want, (at, seqs, _seqs(), _scene(ob), want)


def _no_mesh(add):
    """A curve or an armature in Edit Mode: nothing of this changes for it."""
    _start()
    add()
    ob = C.object
    L.track_all()
    first = L.max_seq()
    ob.location.x = 2.0
    C.view_layer.update()
    L.tick_like("Move")
    last, seqs = L.max_seq(), _seqs()
    C.scene.hindsight.preserve_modes = False
    _mode(ob, "EDIT")
    for at, x in ((first, 0.0), (last, 2.0)):
        L.goto_after(at)
        L.tick_like("Change")
        assert (ob.mode, ob.location.x, _seqs()) == ("EDIT", x, seqs), (at, ob.mode, ob.location.x, seqs, _seqs())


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
    H.run(_case("test_selection_and_open_edit", _selection_and_open_edit))
    H.run(_case("test_linked_duplicate", _linked_duplicate))
    H.run(_case("test_curve", _no_mesh, bpy.ops.curve.primitive_bezier_curve_add))
    H.run(_case("test_armature", _no_mesh, bpy.ops.object.armature_add))
    H.finish()
