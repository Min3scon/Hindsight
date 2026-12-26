import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#538: a file recorded in Blender 4.2 and opened in this one, which has other settings. No slider cuts a step or makes
one, through save and open, and a new change is one step. The files are really 4.2's
(tests/fixtures/older-blender/make_older_blender.py)."""
import shutil
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "older-blender")
TMP = tempfile.mkdtemp(prefix="hindsight_older_blender_")


def steps():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def look():
    datarec.tick(flush=True)
    for x in (*bpy.data.objects, *bpy.data.scenes, *bpy.data.materials):
        x.update_tag()
    bpy.context.view_layer.update()
    datarec.tick(flush=True)


def values():
    o, sc = bpy.data.objects["O"], bpy.data.scenes[0]
    la, red = bpy.data.lights.get("Lamp"), bpy.data.materials.get("Red")
    return (tuple(o.location), [(m.name, getattr(m, "width", None), getattr(m, "levels", None)) for m in o.modifiers],
            [m and m.name for m in o.data.materials], sc.render.resolution_x, sc.view_settings.exposure, sc.render.engine,
            sc.view_layers[0].use_pass_z, "Lamp" in sc.objects and (la.energy, tuple(la.color)),
            red and red.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value,
            [round(v.co.z, 5) for v in o.data.vertices])


def goto(tl, end, want=None):
    """end: after the steps of want (all there are)."""
    want = want or steps()
    if tl == "global":
        more = sum(map(len, steps().values())) - sum(map(len, want.values()))
        runtime.global_goto(bpy.context, len(runtime._groups(runtime._visible_uids())) - more if end else 0)
    else:
        for h in list(runtime.reg().histories.values()):
            if h.entries:
                runtime._goto_history(h, len(want.get(h.uid, ())) if end else 0, True)
                look()
    look()


def change(f):
    was = steps()
    f()
    look()
    datarec.finish_operation("mine")
    now = steps()
    assert all(now[u][:len(v)] == v for u, v in was.items()), ("a new change cut steps", was, now)
    assert sum(map(len, now.values())) == sum(map(len, was.values())) + 1, ("the change isn't one step", was, now)


def run(name):
    for tl in ("own", "global"):
        blend = os.path.join(TMP, f"{name}_{tl}.blend")
        shutil.copy(os.path.join(FIX, f"{name}_{tl}.blend"), blend)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        for r in range(2):
            bpy.ops.wm.open_mainfile(filepath=blend)
            look()
            want, end = steps(), values()
            goto(tl, False)
            assert steps() == want, (name, tl, r, "slider to 0", want, steps())
            zero = values()
            assert zero != end, (name, tl, r, "nothing went back")
            bpy.ops.wm.save_as_mainfile(filepath=blend)
            assert steps() == want, (name, tl, r, "save", want, steps())
            bpy.ops.wm.open_mainfile(filepath=blend)
            look()
            now = steps()
            new = [(h.uid, e.meta.get("kind"), e.meta.get("label")) for h in runtime.reg().histories.values()
                   for e in h.entries if e.seq not in want.get(h.uid, ())]
            # (#901, not on Windows: one step a history and kind, the way back once more)
            assert len({*new}) == len(new) and {x[2] for x in new} <= {runtime.OUTSIDE_LABEL}, (name, tl, r, "open", new, want, now)
            assert not new or sys.platform != "win32", (name, tl, r, "open", new)
            assert sum(map(len, now.values())) == sum(map(len, want.values())) + len(new), (name, tl, r, "open", want, now)
            assert all(now[u][:len(v)] == v for u, v in want.items()), (name, tl, r, "open", want, now)
            if new:      # Linux and macOS: the opening makes steps of its own; everything after it is checked the same
                print("KNOWN #901:", name, tl, r, new)
            assert values() == zero, (name, tl, r, "0 after save and open", zero, values())
            goto(tl, True, want)
            assert steps() == now, (name, tl, r, "slider to the end", now, steps())
            assert values() == end, (name, tl, r, "the end", end, values())
            if new:
                goto(tl, True)
            change(lambda: setattr(bpy.data.objects["O"], "location", (9, 9, r)))
            if name == "light" and hasattr(bpy.types.Light, "exposure"):    # a setting 4.2 doesn't have
                goto(tl, False)
                goto(tl, True)
                change(lambda: setattr(bpy.data.lights["Lamp"], "exposure", 1.0 + r))
            bpy.ops.wm.save_as_mainfile(filepath=blend)


def test_moves():
    run("moves")


def test_materials():
    run("materials")


def test_modifiers():
    run("modifiers")


def test_light():
    run("light")


def test_scene():
    run("scene")


def test_sculpt():
    run("sculpt")


def test_made_anew():
    """The jump renames an object, deletes it and brings it back, with Blender's undo in between: what is settled after it
    are the datablocks that are there then (one id frame opened before the jump still names the ones from before)."""
    blend = os.path.join(TMP, "anew.blend")
    shutil.copy(os.path.join(FIX, "modifiers_global.blend"), blend)
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    after, idmap._IDX_AFTER, push, datarec.PUSH_IN_BACKGROUND[0] = idmap._IDX_AFTER, 0, datarec.PUSH_IN_BACKGROUND[0], True
    try:
        bpy.ops.wm.open_mainfile(filepath=blend)
        look()
        bpy.ops.ed.undo_push(message="opened")
        mods = [m.name for m in bpy.data.objects["O"].modifiers]
        change(lambda: setattr(bpy.data.objects["O"], "name", "P"))
        change(lambda: bpy.data.objects.remove(bpy.data.objects["P"]))
        want, n = steps(), len(runtime._groups(runtime._visible_uids()))
        assert mods and n > 3, (mods, n)

        def at(g, what):
            look()
            names = [o.name for o in bpy.data.objects if o.name in ("O", "P")]
            assert steps() == want, (what, g, "cut or made a step", want, steps())
            assert g < n - 2 or names == [["O"], ["P"], []][g - n + 2], (what, g, names)
            assert g not in (n - 2, n - 1) or [m.name for m in bpy.data.objects[names[0]].modifiers] == mods, (what, g)
        for g in (n - 1, 0, n, n - 2, n, 0, n - 1):
            runtime.global_goto(bpy.context, g)
            at(g, "jump")
        for g in (n - 1, n):
            runtime.global_goto(bpy.context, g)
            at(g, "jump")
            bpy.ops.ed.undo_push(message=f"at {g}")
        bpy.ops.ed.undo()
        look()
        assert steps() == want, ("undo", want, steps())
        for g in (0, n - 1, n):
            runtime.global_goto(bpy.context, g)
            at(g, "after an undo")
    finally:
        idmap._IDX_AFTER, datarec.PUSH_IN_BACKGROUND[0] = after, push


if __name__ == "__main__":
    try:
        for t in (test_moves, test_materials, test_modifiers, test_light, test_scene, test_sculpt, test_made_anew):
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
