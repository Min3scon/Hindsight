"""#820: a Grease Pencil material's settings (stroke, fill, line type, texture mix ...) are steps, own history and Global."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime
from hindsight.core import globaltl
clock = [100.0]
hist = lambda: runtime.reg().history_for(idmap.uid_of(bpy.data.objects["Gp"]))
own = lambda i: hist() and runtime._goto_history(hist(), i, True)
steps = lambda: len(hist().entries) if hist() else 0
ink = lambda name="Ink": bpy.data.materials[name].grease_pencil
settings = lambda: [p for p in ink().bl_rna.properties if not p.is_readonly and p.identifier != "rna_type"]

def material(name):
    bpy.data.materials.create_gpencil_data(m := bpy.data.materials.new(name))
    return m

def scene():
    L.fresh_scene()
    ob = bpy.data.objects.new("Gp", getattr(bpy.data, "grease_pencils_v3", bpy.data.grease_pencils).new("Gp"))
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(material("Ink"))
    bpy.data.images.new("Paper", 4, 4).use_fake_user = True
    L.track_all(), L.tick_like("baseline")
    return ob

def end(label=None, ticks=60):      # an operator ends, or Blender's timer runs on
    bpy.context.view_layer.update()
    for _ in range(0 if label else ticks):
        clock[0] += 0.05
        runtime._tick_once(), datarec.tick()
    if label:
        L.tick_like(label)

def look(name="Ink"):
    s = bpy.data.materials.get(name) and ink(name)
    return s and {p.identifier: tuple(v) if getattr(p, "is_array", 0) else v.name if isinstance(v, bpy.types.ID) else v
                  for p in settings() for v in [getattr(s, p.identifier)]}

def other(p, v):
    if p.type in ("POINTER", "BOOLEAN"):
        return bpy.data.images["Paper"] if p.type == "POINTER" else not v
    if p.type == "ENUM":
        return next(i.identifier for i in p.enum_items if i.identifier != v)
    return [x * 0.5 + 0.25 for x in v] if p.is_array else v + 1 if p.type == "INT" else v * 0.5 + 0.2

def test_every_setting():
    for count, go in ((steps, own), (lambda: globaltl.global_length(runtime.reg()), lambda g: runtime.global_goto(bpy.context, g))):
        scene()
        seen, names = [(count(), look())], [p.identifier for p in settings()]
        for p in settings():
            setattr(ink(), p.identifier, other(p, getattr(ink(), p.identifier)))
            end(p.identifier)
            seen.append((count(), look()))
        lost = [n for n, a, b in zip(names, seen, seen[1:]) if b[0] != a[0] + 1]
        wrong = [i for i in [*range(len(seen))][::-1] + [*range(len(seen))] if (go(seen[i][0]), look())[1] != seen[i][1]]
        print("RESULT", len(names) - len(lost), "of", len(names), "settings; no step:", lost, "wrong places:", len(wrong), flush=True)
        assert not lost and not wrong

def test_drag_and_playback():
    scene()
    datarec._now = lambda: clock[0]
    end()
    for i in range(10):
        ink().color[0] = i / 10
        end(ticks=1)
    end()
    assert steps() == 1, steps()                # one drag, one step
    for f in (1, 20):
        ink().color[2] = f / 20
        bpy.data.materials["Ink"].keyframe_insert("grease_pencil.color", index=2, frame=f)
    end("Insert Keyframe")
    n = steps()
    for f in range(2, 12):
        bpy.context.scene.frame_set(f)
        end()
    assert steps() == n, (n, steps())

def test_new_material_saved():      # its Add gone over, saved, opened, and forward again: with its settings
    ob, path = scene(), os.path.join(tempfile.mkdtemp(), "gp.blend")
    ob.data.materials.append(material("New"))
    end("Add")
    ink("New").fill_color = (0, 1, 0, 1)
    end("Fill")
    was, n = look("New"), steps()
    own(0)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    end("opened")
    own(n)
    assert steps() == n == 2 and look("New") == was, (steps(), look("New"))

if __name__ == "__main__":
    print("RESULT", bpy.app.version_string, hindsight.__file__)
    for t in (test_every_setting, test_drag_and_playback, test_new_material_saved):
        H.run(t)
    H.finish()
