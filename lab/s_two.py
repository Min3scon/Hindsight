"""Lab trace before the build. args: case=a (two mask strokes, add-on off) | b (undo and redo across "Sculpt Mode", add-on off, big)
| c (a jump inside a visit, add-on on); glob=1 the scene's list"""
import contextlib
import io
import time

import bpy
import numpy as np

import common as C


def P(*a):
    print("PB", *a, flush=True)


def run(d):
    case, glob = d.args.get("case", "a"), d.args.get("glob") == "1"
    M, R = C.mod("multires"), C.mod("runtime")
    from importlib import import_module
    root = M.__name__.rsplit(".", 1)[0]
    sd, D = import_module(root + ".adapters.snapdigest"), import_module(root + ".datarec")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.mod("prefs").get_prefs().record_multires = True
    if case in ("a", "b"):
        import addon_utils
        with d.override():
            addon_utils.disable(R.__name__.split(".bl.")[0])
        yield 1.0
    ob = lambda: bpy.data.objects["Blob"]

    def blocks(size):
        size = size * (289 if case == "b" else 25) // 25
        raw = M._mesh_bytes(ob())
        hs, so = sd._heads(raw)
        own, out = False, []
        for p, code, n in M.blend_blocks(raw):
            if code != b"DATA":
                own = code in M._OWN_IDS
            elif own and n - hs == size and not any(raw[p + so:p + so + 4]):
                out.append(raw[p + hs:p + n])
        return np.frombuffer(b"".join(out), np.float32)

    def state(what, short=False):
        me, g = ob().data, blocks(100)
        v = blocks(300)
        P(what, ob().mode, "mask blocks %d: %s of %d points above 0" % (len(g), int((g > 1e-6).sum()), len(g)),
          "disp sum %.5f max %.4f" % (np.abs(v.astype(float)).sum(), np.abs(v).max(initial=0)), "layers", [a.name for a in me.attributes if a.name.startswith(".sculpt")],
          "mark", D.jump_mark() if case == "c" else "")
        return v, g

    def steps(what):
        out = io.StringIO()
        with d.override(), contextlib.redirect_stdout(out):
            bpy.context.window_manager.print_undo_steps()
        L = [x.strip() for x in out.getvalue().splitlines() if "name=" in x]
        P("   stack,", what, [("*" if x.startswith("[*") else "") + x.split("type='")[1].split("'")[0][:6] + ":" + x.split("name='")[1].split("'")[0] for x in L[-7:]])

    def native(op):
        t = time.perf_counter()
        with d.override():
            try:
                r = getattr(bpy.ops.ed, op)()
            except RuntimeError as e:
                r = str(e)[:60]
        return "%s %s %.3f s" % (op, r, time.perf_counter() - t)

    def mode(m):
        with d.override():
            bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode=m)

    def tool(*names):
        for n in names:
            try:
                with d.override():
                    if bpy.ops.wm.tool_set_by_id(name=n) == {"FINISHED"}:
                        break
            except Exception:
                pass

    def make(levels, *s):
        C.fresh_sphere(d, segments=s[0], rings=s[1])
        C.frame_view(d)
        with d.override():
            ob().modifiers.new("Multires", "MULTIRES")
            for _ in range(levels):
                bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
            if case == "c":
                bpy.context.scene.hindsight.use_global = glob
            bpy.ops.ed.undo_push(message="made")
        yield 1.0

    if case == "a":
        for undos in (1, 2):
            yield from make(3, 32, 16)
            mode("SCULPT")
            yield 1.2
            tool("builtin_brush.Mask", "builtin_brush.mask")
            yield 0.5
            for k in (1, 3):
                yield from C.real_stroke(d, k)
                yield 0.8
            steps("two mask strokes")
            for _ in range(undos):
                d.key("Z", ctrl=True)
                yield 1.2
            steps("undone %d" % undos)
            w = "a two masks, %d undone:" % undos
            state(w)
            mode("OBJECT")
            yield 1.0
            state(w + " left")
    if case == "b":
        yield from make(5, 32, 12)
        yield 2.0
        P("b vertices", len(blocks(300)) // 3, (len(ob().data.polygons) * 0))
        mode("SCULPT")
        yield 2.0
        v0, _g = state("b start")
        yield from C.real_stroke(d, 1)
        yield 2.0
        for turn in range(2):
            P("b", native("undo"))                           # the stroke
            yield 1.0
            P("b past:", native("undo"), ob().mode)
            P("b back:", native("redo"), ob().mode)
            yield 1.0
            v1, _g = state("b after undo and redo across")
            P("b off by", float(np.abs(v0 - v1).max(initial=0)) if len(v0) == len(v1) else "another size")
            steps("b")
            P("b", native("redo"))                           # the stroke again
            yield 1.0
            state("b stroke redone")
        t = time.perf_counter()
        with d.override():
            bpy.ops.ed.undo_push(message="entry")
        P("b an entry in Sculpt Mode %.3f s" % (time.perf_counter() - t), ob().mode)
        yield 1.0
        yield from C.real_stroke(d, 2)
        yield 1.0
        for _ in range(2):
            P("b", native("undo"), ob().mode)
            yield 0.5
        P("b", native("redo"), ob().mode)
        steps("b end")
        state("b end")
    if case == "c":
        for push in (True,):
            yield from make(3, 32, 16)
            for k in (1, 2):
                mode("SCULPT")
                yield 1.0
                yield from C.real_stroke(d, k)
                yield 0.8
                mode("OBJECT")
                yield 1.2
            i = C.info(d) or {}
            w = "c %s %s:" % ("scene" if glob else "own", "with an entry" if push else "as it is")
            P(w, "place", i.get("pos"), i.get("len"))
            mode("SCULPT")
            yield 1.2
            yield from C.real_stroke(d, 4)
            yield 0.8
            steps("before the jump")
            state(w + " before the jump")
            with d.override():
                R.goto(bpy.context, (C.info(d) or {}).get("len", 3) - 1)
            yield 1.0
            if push:
                sc = bpy.context.scene
                sc["hs_flag"] = 0
                t = time.perf_counter()
                with d.override():
                    D.push_jump(), D.push_jump()
                bpy.context.scene["hs_flag"] = 1
            i = C.info(d) or {}
            P(w, "place", i.get("pos"), i.get("len"))
            steps("after the jump")
            v0, _g = state(w + " after the jump")
            tool("builtin_brush.Mask", "builtin_brush.mask")
            yield 0.5
            base = D.jump_mark()

            def tell(what):
                v1, g = blocks(300), blocks(100)
                P("two", what, ob().mode, "mark", D.jump_mark() - base, "flag", bpy.context.scene.get("hs_flag"),
                  "off", "%.1e" % np.abs(v0 - v1).max() if len(v0) == len(v1) else "size", "mask", int((g > 1e-6).sum()),
                  "place", (C.info(d) or {}).get("pos"), (C.info(d) or {}).get("len"))
            tell("jumped")
            for k in (1, 3):
                yield from C.real_stroke(d, k)
                yield 0.8
            for op in ("undo", "undo", "undo", "redo", "redo", "undo"):
                r = native(op)
                yield 0.8
                tell(r)
            with d.override():
                bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="OBJECT")
            yield 1.2
            tell("left")
    d.check("trace ran", True)
