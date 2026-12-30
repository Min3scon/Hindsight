"""mres-h31: real strokes on a Multires object, one case a run (case=i0|i1|ii|iii|iv; i0 = the object's own list, else Global)."""
import bpy
import common as C
from s_multires import _hash


def run(d):
    case = d.args["case"]
    glob = case != "i0"
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    ob = C.fresh_sphere(d, segments=32, rings=16)
    C.frame_view(d)
    with d.override():
        ob.modifiers.new("Multires", "MULTIRES")
        for _ in range(2):
            bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
        bpy.context.scene.hindsight.use_global = glob
        bpy.ops.ed.undo_push(message="made")
    C.mod("prefs").get_prefs().record_multires = True
    yield 0.6
    rt = C.mod("runtime")
    seen = [_hash(d)[0]]

    def steps():
        return [(e.seq, (e.meta or {}).get("label")) for h in rt.reg().histories.values() for e in h.entries]

    def say(what, shape=True):
        i = C.info(d) or {"pos": None, "len": None}
        o = bpy.data.objects["Blob"]
        x = _hash(d)[0] if shape and o.mode == "OBJECT" else None
        if x is not None and x not in seen:
            seen.append(x)
        print("H31", case, what, "| place", i["pos"], "of", i["len"], o.mode, "| shape", None if x is None else "S%d" % seen.index(x),
              "| steps", steps(), flush=True)
        return i

    def mode(m):
        if bpy.data.objects["Blob"].mode != m:
            C.set_mode(d, m)
        yield 1.0

    for k in range(3):                               # S1, S2, S3: a visit with one stroke each
        yield from mode("SCULPT")
        yield from C.real_stroke(d, k)
        yield from mode("OBJECT")
        say("visit %d" % (k + 1))
    n = C.info(d)["len"]
    first = n - 3
    if case in ("i0", "i1"):
        yield from mode("SCULPT")
        yield from C.real_stroke(d, 4)
        yield 0.6
        say("a stroke, not left")
        d.shot("stroke")
        yield from C.drag_slider_to(d, n - 1)
        yield 0.8
        now = say("slider one back")
        d.shot("back")
        yield from C.drag_slider_to(d, now["len"])
        yield 0.8
        say("slider to the end")
        d.shot("end")
    elif case in ("ctl", "ctlback"):                 # no slider while a stroke waits, no Ctrl+Z
        if case == "ctlback":
            yield from C.drag_slider_to(d, first + 1)
            yield 0.8
        for k in (4, 5):
            yield from mode("SCULPT")
            yield from C.real_stroke(d, k)
            yield from mode("OBJECT")
            say("control stroke %d left |" % k)
    elif case == "iv":
        yield from mode("SCULPT")
        for k in (4, 5):
            yield from C.real_stroke(d, k)
            yield 0.4
        d.key("Z", ctrl=True)
        yield 1.0
        say("entered by hand, two strokes, Ctrl+Z")
    else:
        yield from C.drag_slider_to(d, first + 1)
        yield 0.8
        say("slider to place 1")
        d.shot("place1")
        yield from mode("SCULPT")
        for k in ((4, 5) if case == "ii" else (4,)):
            yield from C.real_stroke(d, k)
            yield 0.4
        say("stroked")
        d.key("Z", ctrl=True)
        yield 1.0
        say("Ctrl+Z")
        d.shot("undone")
    yield from mode("OBJECT")
    i = say("left")
    d.shot("left")
    for p in range(first, i["len"] + 1):
        yield from C.drag_slider_to(d, p)
        yield 0.6
        yield from mode("OBJECT")
        say("walk to %d" % p)
    d.check("ran", True, len(seen))
