"""Day 5: impatient, on an old laptop. Everything twice, wrong moment, wrong mode, no saving, copies, two windows."""
import glob
import os
import shutil
import bpy
from person import Person


def run(d):
    p = Person(d, "day5", 5)
    yield from p.start()
    yield from p.op("object.select_all", action="SELECT")
    yield from p.op("object.delete", "delete everything")
    yield from p.op("object.delete", "delete everything again")
    for _ in range(2):
        yield from p.op("mesh.primitive_uv_sphere_add", segments=48, ring_count=24)
    yield from p.undo(1)
    yield from p.field("name Thing", lambda o: setattr(o, "name", "Thing"))
    with d.override():
        bpy.ops.view3d.view_selected()
    for r in range(4):                                   # strokes that don't wait, mode changes in the middle
        yield from p.mode("SCULPT")
        yield from p.stroke(6, quick=True)
        yield from p.keys("ctrl+Z ctrl+Z", "go: Ctrl+Z twice, fast")
        yield from p.keys("TAB", "TAB in the middle")
        yield from p.keys("TAB ctrl+Z ctrl+shift+Z", "go: TAB, undo, redo")
        yield from p.mode("OBJECT")
        yield from p.mode("OBJECT")
        yield from p.keys("G X 0.2 RET G X 0.2 RET", "moved twice")
        yield from p.keys("G X 5 ESC", "move, cancelled")
        yield from p.slide(share=0.5)
        yield from p.slide(share=1)
    yield from p.walk("hurry")
    yield from p.save(None)
    for r in range(5):                                   # works on in the past, twice from the same place
        yield from p.slide(share=0.6)
        yield from p.mode("SCULPT")
        yield from p.stroke(3)
        yield from p.undo(1)
        yield from p.mode("OBJECT")
        yield from p.keys("S 1.1 RET")
        yield from p.keys("shift+D X 2 RET" if r % 2 else "R Z 20 RET")
    yield from p.walk("from_the_past")
    d.shot("day5_before_closing_without_saving")
    yield from p.open(label="close without saving, open again")
    yield from p.walk("closed_without_saving")
    yield from p.op("object.select_all", action="DESELECT")
    yield from p.pick("Thing")
    yield from p.mode("SCULPT")
    yield from p.stroke(5)
    yield from p.mode("OBJECT")
    yield from p.save()
    yield from p.save()
    # the file is copied in the Explorer, with everything next to it that has its name
    there = os.path.join(d.out, "Copy of day5")
    os.makedirs(there, exist_ok=True)
    for f in glob.glob(os.path.splitext(p.path)[0] + "*"):
        (shutil.copytree if os.path.isdir(f) else shutil.copy2)(f, os.path.join(there, os.path.basename(f)))
    first = p.path
    yield from p.open(os.path.join(there, "day5.blend"), "open the copy")
    yield from p.walk("the_copy")
    yield from p.field("name Other", lambda o: setattr(o, "name", "Other \U0001F369 'one'"))
    yield from p.mode("SCULPT")
    yield from p.stroke(6)
    yield from p.mode("OBJECT")
    p.path = bpy.data.filepath
    yield from p.save()
    yield from p.walk("renamed")
    p.path = first
    alone = os.path.join(d.out, "alone.blend")           # only the .blend, to a stick
    shutil.copy2(first, alone)
    p.saved = {}
    yield from p.open(alone, "open the .blend copied alone")
    yield from p.act("look", lambda: None)
    d.check("a .blend copied alone: says what became of the history", True, p.where())
    # two windows
    yield from p.op("wm.window_new")
    yield 1.0
    d.check("two windows", len(bpy.context.window_manager.windows) == 2)
    names = [o.name for o in bpy.context.scene.objects if o.type == "MESH"]
    yield from p.pick(names[0])
    for r in range(3):
        yield from p.mode("SCULPT")
        yield from p.stroke(5, quick=r == 1)
        yield from p.slide(share=0.4)
        yield from p.slide(share=1)
        yield from p.undo(2)
        yield from p.mode("OBJECT")
        yield from p.keys("S 0.95 RET")
        yield from p.op("object.delete")
        yield from p.undo(1)
        yield from p.pick(names[0])
    yield from p.walk("two_windows")
    for i in range(12):
        yield from p.keys("G Z 0.1 RET")
        yield from p.keys("ctrl+Z ctrl+Z" if i % 3 == 0 else "R X 5 RET", "go: Ctrl+Z twice, fast" if i % 3 == 0 else None)
    yield from p.walk("whole_day", 40)
    yield from p.end()
