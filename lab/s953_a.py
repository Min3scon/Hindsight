"""sign-953: a file opened, and an object duplicated, while a stroke waits after an error. RESULT lines only."""
import os, sys, traceback
from unittest import mock
import bpy
import numpy as np
import h953_attacks as A
from r953_attacks import H, both, guard, prefs, runtime, scene, seqs, stroke, jump

OUT = os.environ.get("HS_OUT", ".")


def say(*a):
    print("RESULT", *a, flush=True)


def marks():
    return [len(runtime._DIRTY), len(getattr(runtime, "_LEAVING", ())), runtime._PAINTING[0] is not None]


def save(name):
    p = os.path.join(OUT, name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=p, compress=False)
    return p


def reopen(first=False, stay=False, plant=True):
    """A's stroke waits (its mode left, or not), then File > Revert: only the file's steps, and the next stroke is one."""
    a, b = scene("A", "B", mode="SCULPT", everything=False)
    stroke(b, 1)
    if not first:
        stroke(a, 1)
    H.enter(a, "OBJECT")
    both()
    if not first:
        path = save("s953")
        old, shape = seqs(a), A.co(a)
    p = A.fail_only("A") if plant else mock.MagicMock()
    with p:
        try:
            stroke(a, 2)
        except RuntimeError:
            pass
        if not stay:
            H.enter(a, "OBJECT")
            both()
        if first:
            path = save("s953")        # A's id is in the file (B has a step), its stroke is in the mesh
            old, shape = [], A.co(a)
        before, second = marks(), A.co(a)
        bpy.ops.wm.open_mainfile(filepath=path)
        bpy.context.view_layer.update()
        both()
    A.heal()
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    after, got, same = marks(), seqs(a), bool(np.allclose(A.co(a), shape))
    stroke(a, 3)
    A.heal()
    new = [s for s in seqs(a) if s not in old]
    end = A.co(a)
    jump(a, len(old))
    back = bool(np.allclose(A.co(a), shape))
    jump(a, len(got))
    ahead = bool(np.allclose(A.co(a), second))
    jump(a, len(got) + 1)
    fwd = bool(np.allclose(A.co(a), end))
    return got == old and same and len(new) == 1 and back and fwd and len(seqs(b)) == 1, \
        f"marks {before}->{after} old={old} opened={got} same={same} UNSAVED STROKE AHEAD={ahead} new={new} back={back} fwd={fwd} b={seqs(b)} named={A.names()}"


def r_left(): return reopen()
def r_stay(): return reopen(stay=True)
def r_first(): return reopen(first=True)
def r_control(): return reopen(plant=False)


def r_paint():
    """A stroke painted in an Image Editor waits, then File > Revert."""
    ob, = scene("A", mode="OBJECT", everything=False)
    prefs.FORCE.update(record_texture_painting=True)
    mat = bpy.data.materials.new("Paint")
    mat.use_nodes = True
    ob.data.materials.append(mat)
    img = mat.node_tree.nodes.new("ShaderNodeTexImage").image = bpy.data.images.new("Tex", 32, 32)
    H.enter(ob, "OBJECT")

    def paint(k, bad):
        with mock.patch.object(runtime, "_paint_target", lambda: (bpy.data.objects["A"], False)):
            runtime._tick_once()
            with mock.patch.object(runtime, "_image_stroke_running", lambda: True):
                runtime._tick_once()
            im = bpy.data.images["Tex"]
            im.pixels[4 * k:4 * k + 4] = 1.0, 0.0, 0.0, 1.0
            im.update()
            if bad:
                with mock.patch.object(runtime, "commit", A.boom):
                    try:
                        runtime._tick_once()
                    except RuntimeError:
                        pass
            else:
                runtime._tick_once()
    paint(1, False)
    img.pack()
    path, old = save("s953p"), seqs(ob)
    paint(2, True)
    before = marks()
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE.update(record_texture_painting=True)
    bpy.context.view_layer.update()
    both()
    A.heal()
    got, after = seqs(bpy.data.objects["A"]), marks()
    paint(3, False)
    A.heal()
    new = [s for s in seqs(bpy.data.objects["A"]) if s not in old]
    return len(old) == 1 and got == old and len(new) == 1, f"marks {before}->{after} old={old} opened={got} new={new}"


def r_other():
    """A's first stroke waits, another file is opened and saved: nothing of A is in it."""
    b, = scene("C", mode="OBJECT", everything=False)
    H.enter(b, "OBJECT")
    path = save("s953c")
    a, = scene("A", mode="SCULPT", everything=False)
    uid = runtime.obj_uid(a)
    with A.fail_only("A"):
        try:
            stroke(a, 1)
        except RuntimeError:
            pass
        H.enter(a, "OBJECT")
        both()
        before = marks()
        bpy.ops.wm.open_mainfile(filepath=path)
        both()
    A.heal()
    p2 = save("s953d")
    data = open(p2, "rb").read()
    return uid.encode() not in data and marks() == [0, 0, False], f"marks {before}->{marks()} uid_in_file={uid.encode() in data} named={A.names()}"


def dup(plant=True, sculpt=False, saved=True, undo=False):
    """A's first stroke waits, Shift+D, Ctrl+S: A gets its step, the copy none of it."""
    a, = scene("A", mode="SCULPT", everything=False)
    start = A.co(a)
    p = A.fail_only("A") if plant else mock.MagicMock()
    with p:
        try:
            stroke(a, 1)
        except RuntimeError:
            pass
        end = A.co(a)
        H.enter(a, "OBJECT")
        both()
        bpy.ops.object.select_all(action="DESELECT")
        a.select_set(True)
        bpy.context.view_layer.objects.active = a
        bpy.ops.object.duplicate()
        c = bpy.context.view_layer.objects.active
        bpy.context.view_layer.update()
        both()
        if saved:
            save("s953dup")
        both()
        if sculpt:
            stroke(c, 5)
            H.enter(c, "OBJECT")
            both()
    A.heal()
    A.heal()
    a, c = bpy.data.objects["A"], bpy.data.objects["A.001"]
    cend, sa, sc = A.co(c), seqs(a), seqs(c)
    ok = len(sa) == 1 and len(sc) == int(sculpt) and runtime.obj_uid(a) != runtime.obj_uid(c)
    note = f"a={sa} copy={sc} ids_differ={runtime.obj_uid(a) != runtime.obj_uid(c)}"
    if sa:
        jump(a, 0)
        x = bool(np.allclose(A.co(a), start)), bool(np.allclose(A.co(c), cend))
        jump(a, 1)
        x += (bool(np.allclose(A.co(a), end)),)
        ok, note = ok and all(x), note + f" back/copy/fwd={x}"
    return ok, note + f" marks={marks()} named={A.names()}"


def d_save(): return dup()
def d_nosave(): return dup(saved=False)
def d_sculpt(): return dup(sculpt=True)
def d_control(): return dup(plant=False)
def d_control_sculpt(): return dup(plant=False, sculpt=True)


say("PRODUCT", guard.__file__, bpy.app.version_string)
for fn in (r_control,):
    try:
        held, note = fn()
        say(fn.__name__, "held" if held else "BROKEN", note)
    except BaseException as e:      # noqa: BLE001
        mock.patch.stopall()
        say(fn.__name__, "SCRIPT-ERROR", type(e).__name__, str(e)[:150], [(x.name, x.lineno) for x in traceback.extract_tb(e.__traceback__)[-2:]])
os._exit(0)
