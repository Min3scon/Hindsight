"""Make the files tests/test_bl_two_lists.py opens: saved by older builds, one stroke on a shared mesh stands in the lists
of two objects. Run once for each case, with the older build's own code, in Blender 4.2 or its bpy module:

    python make_two_lists_files.py TREE CASE OUT       (TREE and its engine on PYTHONPATH)

CASE: strokes, deleted, duplicated, dup_moved (TREE at bd63d2a9), guessed (TREE at the tag v1.0.0-beta.2; it writes a history folder too).
expect.json: the steps by id, and each object's points at each place as they were on screen when the step was made; a
place is named by the newest step under it.
"""
import base64
import json
import os
import sys

TREE, CASE, OUT = sys.argv[-3:]
sys.path.insert(0, TREE)
import bpy
import numpy as np
import tests.harness as H          # the older build's own test helpers
from hindsight.bl import datarec, prefs, runtime

# s:X a stroke on X, t:X:Y X gets Y's mesh, x:X X is deleted, d:X X is a linked duplicate of E, m:X X is moved (in the next row)
PLAY = {"strokes": "t:B:E s:B s:E", "deleted": "s:B s:E t:B:E s:B x:E", "guessed": "s:B t:B:E s:E",
        "duplicated": "s:E d:C s:C", "dup_moved": "s:E d:C m:C s:C"}[CASE]
C, D = bpy.context, bpy.data


def look():
    out = {}
    for o in C.scene.objects:
        a = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", a)
        out[o.name] = base64.b64encode(a.tobytes()).decode()
    return out


def entries():
    return [(h, e) for h in runtime.reg().all() for e in h.entries]


def note(label, o):
    C.view_layer.objects.active = o
    for x in C.view_layer.objects:
        x.select_set(x == o)
    C.view_layer.update()
    datarec.finish_operation(label)
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()
    C.view_layer.update()
    bpy.ops.ed.undo_push(message=label)
    pics[str(max([e.seq for h in runtime.reg().all() for e in h.entries[:h.cursor]], default=0))] = look()


H.fresh()
if hasattr(datarec, "FORCE_SCOPE"):
    datarec.FORCE_SCOPE[0] = "EVERYTHING"
if not hasattr(prefs, "FORCE"):
    prefs.FORCE = {}
prefs.FORCE["record_scope"] = "EVERYTHING"
C.scene.hindsight.use_global = True
pics = {}
H.make_mesh(80, name="B", location=(3, 0, 0))
E = H.make_mesh(30, name="E")
for o in D.objects:
    datarec.set_tracked(o, True)
datarec.set_tracked(C.scene, True)
note("Add", E)
pics.setdefault("0", look())
for n, op in enumerate(PLAY.split()):
    k, a, *b = op.split(":")
    o = D.objects.get(a)
    if k == "s":
        C.view_layer.objects.active = o
        H.enter(o, "SCULPT")
        H.fake_stroke(o, n + 3, n=9)
        H.commit(o)
        H.enter(o, "OBJECT")
        note("Stroke", o)
    elif k == "t":
        o.data = D.objects[b[0]].data
        note("Link", o)
    elif k == "d":
        c = D.objects["E"].copy()
        c.name = a
        C.collection.objects.link(c)
        note("Duplicate Linked", c)
    elif k == "m":
        o.location.x += 0.5
    else:
        D.objects.remove(o)
        note("Delete", D.objects["B"])
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "scene.blend"), compress=True)
rows = sorted([h.uid, e.seq, str(e.target), str(e.kind), str(e.meta.get("label"))] for h, e in entries())
with open(os.path.join(OUT, "expect.json"), "w", encoding="utf-8") as fh:
    json.dump({"steps": rows, "places": pics}, fh, indent=0)
print("MADE", CASE, len(rows), sorted(pics), flush=True)
os._exit(0)
