"""#987: going back from an Edit Mode step over an added shape key: the key goes, no step is made and none is cut. In the
Global history and in the object's own one, just made and saved and opened, also with the mesh open in a linked copy."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

C, D, O = bpy.context, bpy.data, bpy.ops


def tick():
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()
    C.view_layer.update()


def shape():
    o = D.objects.get("O")
    if o is None:
        return None
    if o.data.is_editmode:
        for e in D.objects:
            if e.mode == "EDIT":
                e.update_from_editmode()
    out = []
    for kb in o.data.shape_keys.key_blocks if o.data.shape_keys else ():
        co = np.empty(len(kb.data) * 3, np.float32)
        kb.data.foreach_get("co", co)
        out.append((kb.name, round(kb.value, 3), co.round(4).tolist()))
    return out


def steps():
    return [(h.uid, e.seq, e.kind, (e.meta or {}).get("label")) for h in runtime.reg().histories.values() for e in h.entries]


def key():
    O.object.shape_key_add(from_mix=False)


def value():
    D.objects["O"].active_shape_key_index = 1
    D.objects["O"].data.shape_keys.key_blocks[1].value = 0.5


def push():
    O.object.mode_set(mode="EDIT")
    O.mesh.select_all(action="SELECT")
    O.transform.translate(value=(0, 0, 1))
    O.object.mode_set(mode="OBJECT")


def rename():
    D.objects["O"].data.shape_keys.key_blocks[1].name = "Smile"


def up():
    D.objects["O"].active_shape_key_index = 2
    O.object.shape_key_move(type="UP")


def remove():
    O.object.shape_key_remove(all=False)


def move():
    D.objects["O"].location.x += 1


def check(acts, glob=True, saved=False, edit=None):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    runtime.set_global(C, glob)
    datarec.set_file_tracked(True)
    O.mesh.primitive_cube_add()
    C.object.name = "O"
    if edit == "P":
        C.scene.collection.objects.link(D.objects.new("P", C.object.data))
    size = lambda: (runtime.scrub_info(C) or {"len": 0})["len"]
    for f in (lambda: None, *acts):
        f()
        C.view_layer.update()
        datarec.finish_operation("Did")
        tick()
        seen = {**(seen if f in acts else {}), size(): shape()}
    if saved:
        path = os.path.join(tempfile.mkdtemp(prefix="hs_987_"), "a.blend")
        O.wm.save_as_mainfile(filepath=path)
        O.wm.open_mainfile(filepath=path)
        tick()
    was, n, first = steps(), size(), min(seen)
    assert n == max(seen) and len(seen) > len(acts) - 1, (n, sorted(seen))
    for k in [*range(n, first - 1, -1), *range(first, n + 1)]:
        if edit and not D.objects["O"].data.is_editmode:      # the person is in Edit Mode, in O or in its linked copy
            C.view_layer.objects.active = D.objects[edit]
            O.object.mode_set(mode="EDIT")
        runtime.goto(C, k)
        tick()
        assert steps() == was, (k, "gone", [s for s in was if s not in steps()], "made", [s for s in steps() if s not in was])
        assert k not in seen or shape() == seen[k], (k, [x[:2] for x in shape() or ()], [x[:2] for x in seen[k] or ()])


def test_global():
    check([key, key, value, push, move])


def test_saved_and_opened():
    check([key, key, value, push, move], saved=True)


def test_own_history_in_edit_mode():
    check([key, key, value, push, move], glob=False, edit="O")


def test_in_edit_mode_through_a_linked_copy():
    check([key, key, value, push, move], glob=False, edit="P")


def test_renamed_moved_up_and_removed():
    check([key, key, key, push, rename, push, up, push, remove, push, move])


if __name__ == "__main__":
    for test in (test_global, test_saved_and_opened, test_own_history_in_edit_mode,
                 test_in_edit_mode_through_a_linked_copy, test_renamed_moved_up_and_removed):
        H.run(test)
    H.finish()
