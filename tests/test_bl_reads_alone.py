"""A recorded setting reads the same whatever else goes on: which object is active, the mode, the scene in the window, another
frame and back, its own value written again, a save and a load. One that doesn't would be a step nobody made, and a slider move
would drop the steps ahead for it (#832: ParticleSettings.material_slot named the ACTIVE object's slot).

All that the adapters record is compared, on the blocks of test_bl_every_setting.py: a setting recorded later is in it by itself."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests import test_bl_every_setting as E
from hindsight.bl import adapters as A, datarec

C, D = bpy.context, bpy.data
bad = {}                      # setting -> what it changed with
NO_FONT = "TextCurve.font" if bpy.app.version < (4, 5) else ""      # Blender 4.2 loses the letters of a text without a font at a save: test_a_text_without_a_font
PATHS = (".filepath", ".cache_directory")      # #916: the first save makes them relative


def leaves(v, at=""):
    if isinstance(v, (dict, list, tuple)) and v:
        for k, x in v.items() if isinstance(v, dict) else enumerate(v):
            yield from leaves(x, f"{at}.{k}")
    else:
        yield at, v


def read(*blocks):
    A.forget_materials()      # read anew, not taken from the last time
    return {x.name: datarec.capture(x) for x in blocks or [*C.scene.objects, SC[0]]}


def same(want, now, why):
    for name, new in now.items():
        old = {k: v for k, v in want[name].items() if k in new or why != "mode"}      # (a shape in Edit Mode isn't read)
        steps = datarec._diff(dict(old), new)
        for k in steps:      # (a difference that makes no step is none: a value an older recording lacks)
            a, b = (dict(leaves(x[k])) if k in x else {"": "not read"} for x in (old, new))
            for at in a.keys() | b.keys():
                if a.get(at) != b.get(at) and not (why == "load" and at.endswith(PATHS)):
                    bad.setdefault(f"{k[1]}{at}", {}).setdefault(why, (name, a.get(at), b.get(at)))


def other_values():
    """Every setting that the blocks have at another value, where Blender takes one."""
    for get in made:
        for name, path, i in list(E.walk(get)):
            if name == NO_FONT:
                continue
            try:
                E.put(get(path), i, E.others(get(path), i)[0])
            except (IndexError, KeyError, AttributeError, StopIteration):      # (another kind has other settings)
                pass


def everything():
    want = read()
    obs = [o for o in C.scene.objects if o.name in C.view_layer.objects]
    act = C.view_layer.objects.active
    for o in obs:
        C.view_layer.objects.active = o
        same(want, read(o), "owner active")
        for m in ("EDIT", "POSE"):
            try:
                bpy.ops.object.mode_set(mode=m)
            except (TypeError, RuntimeError):
                continue
            same(want, read(o), "mode")
            bpy.ops.object.mode_set(mode="OBJECT")
    for o in (*obs[:1], *obs[-1:], None):
        C.view_layer.objects.active = o
        same(want, read(), "another active" if o else "none active")
    C.view_layer.objects.active = act
    for on in (False, True):
        for o in obs:
            o.select_set(on)
        same(want, read(), "selection")
    w = C.window_manager.windows[0]
    w.scene = D.scenes["Other scene"]
    same(want, read(*SC[0].objects, SC[0]), "another scene")
    w.scene = SC[0]
    C.view_layer.update()
    same(want, read(), "update")
    C.scene.frame_set(7), C.scene.frame_set(1)
    same(want, read(), "frame")
    for x in [*C.scene.objects, C.scene]:
        for a in A.for_datablock(x):
            a.write(x, {p: v for (i, p), v in want[x.name].items() if i == a.id})
    C.view_layer.update()
    same(want, read(), "written")
    D.orphans_purge()      # (Blender leaves data without a user out of a save)
    with tempfile.TemporaryDirectory() as d:
        want = read()
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
        bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
        SC[0] = C.scene
        D.orphans_purge()      # #876: a fluid's LiquidParticleSettings has no user any more
        C.view_layer.update()
        same(want, read(), "load")


SC, made = [None], []
groups = os.environ.get("RT_GROUPS", " ".join(g for g in E.GROUPS if g != "fluid")).split()      # (a fluid ends the process: test_bl_every_setting_fluid.py)


def blocks(other):
    H.fresh()
    D.scenes.new("Other scene")
    made[:] = [E.way(*x) for g in groups for make in E.GROUPS[g] for x in make()]
    SC[0] = C.scene
    mats = [D.materials.new(n) for n in ("M1", "M2", "M3")]
    for n, o in enumerate(C.scene.objects):      # (each object has others in its slots)
        for m in mats[n % 3:] + mats[:n % 3] if hasattr(o.data, "materials") else ():
            o.data.materials.append(m)
    if other:
        other_values()
    E.settle()
    L.track_all()
    datarec.finish_operation("set up")
    everything()
    print("RESULT so far", sorted(bad), flush=True)      # (a later file may end the process)


def test_as_new():
    blocks(False)


def test_with_other_values():
    blocks(True)


def test_a_text_without_a_font():
    """Reading or writing its letters after a file load or Ctrl+Z ended Blender 4.2, which keeps none of them."""
    for how in ("load", "undo"):
        H.fresh()
        c = E.text()[0][0]
        c.font, SC[0] = None, C.scene
        E.settle()
        L.track_all()
        datarec.finish_operation("set up")
        want = read()
        with tempfile.TemporaryDirectory() as d:
            if how == "load":
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
                bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
            else:
                bpy.ops.ed.undo_push(message="a")
                D.curves["Fo"].resolution_u = 5
                bpy.ops.ed.undo_push(message="b")
                bpy.ops.ed.undo()
        o, SC[0] = C.scene.objects["Fo"], C.scene
        now = read(o)["Fo"]
        assert now.keys() == want["Fo"].keys(), how
        for a in A.for_datablock(o):
            a.write(o, {p: v for (i, p), v in want["Fo"].items() if i == a.id})
        assert o.data.body_format and o.data.body == "abc", how      # the slider brings the letters back
        print("RESULT no font", how, "ok", flush=True)


def test_nothing_differed():
    print("RESULT", bpy.app.version_string, groups, len(bad), "differ", flush=True)
    for n, how in sorted(bad.items()):
        print("RESULT", n[:90], {k: str(v)[:110] for k, v in how.items()}, flush=True)
    assert not bad, sorted(bad)


if __name__ == "__main__":
    H.run(test_as_new)
    H.run(test_with_other_values)
    H.run(test_nothing_differed)
    H.run(test_a_text_without_a_font)
    H.finish()
