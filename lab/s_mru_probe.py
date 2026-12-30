"""Probe (not for the product): what a Multires stroke is in the mesh data, before and after a flush, undo and jumps.
args: case=undo|jump|big"""
import time
import bpy
import numpy as np

import common as C


def floats(M, raw):
    """The own raw-data blocks as one float32 array."""
    from importlib import import_module
    sd = import_module(M.__name__.rsplit(".", 1)[0] + ".adapters.snapdigest")
    hs, so = sd._heads(raw)
    own, out = False, []
    for p, code, n in M.blend_blocks(raw):
        if code != b"DATA":
            own = code in M._OWN_IDS
        elif own and not any(raw[p + so:p + so + 4]):
            b = raw[p + hs:p + n]
            out.append(np.frombuffer(b[:len(b) // 4 * 4], np.float32))
    return out


def run(d):
    case = d.args.get("case", "undo")
    M, R, prefs = C.mod("multires"), C.mod("runtime"), C.mod("prefs").get_prefs()
    ups = [0]

    def on(scene, deps):
        ups[0] += any(isinstance(u.id, bpy.types.Mesh) or isinstance(u.id, bpy.types.Object) and u.is_updated_geometry for u in deps.updates)
    bpy.app.handlers.depsgraph_update_post.append(on)
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    prefs.record_multires = True
    ob = lambda: bpy.data.objects["Blob"]
    uid = lambda: R.obj_uid(ob())

    def raw(flush):
        with d.override():
            if flush:
                R._flush_dyntopo(ob())
            t = time.perf_counter()
            r = M._mesh_bytes(ob())
            t1 = time.perf_counter()
            h = M.hash_of(r)
            t2 = time.perf_counter()
        return r, h, t1 - t, t2 - t1

    def dif(a, b):
        fa, fb = floats(M, a), floats(M, b)
        if [len(x) for x in fa] != [len(x) for x in fb]:
            return "blocks %d %d sizes differ" % (len(fa), len(fb))
        m, k = 0.0, 0
        for x, y in zip(fa, fb):
            if x.tobytes() != y.tobytes():
                k += 1
                e = np.abs(np.nan_to_num(x.astype(np.float64) - y))
                m = max(m, float(e[e < 1e6].max(initial=0)))
        return "blocks off %d/%d max %.2e" % (k, len(fa), m)

    def say(what, ref=()):
        u0 = ups[0]
        a = raw(False)
        b = raw(True)
        u1 = ups[0]
        base = M._BASE.get(uid())
        i = C.info(d) or {"pos": None, "len": None}
        print("PB", what, "| noflush==base", bool(base) and a[1] == base[0], "| flush==base", bool(base) and b[1] == base[0],
              "| vs base", dif(M.unpack(base[1]), b[0]) if base else None, *("| vs %s %s" % (k, dif(v, b[0])) for k, v in ref),
              "| ups", u0, u1, "| place", i["pos"], i["len"], ob().mode, "wrote", uid() in R._WROTE, "dirty", uid() in R._DIRTY, flush=True)
        return b[0]

    def steps(what):
        print("PB STEPS", what, flush=True)
        import contextlib, io
        out = io.StringIO()
        with d.override(), contextlib.redirect_stdout(out):
            bpy.context.window_manager.print_undo_steps()
        for x in out.getvalue().splitlines()[-10:]:
            print("PB   ", x[:110], flush=True)

    def undo(redo=False):
        with d.override():
            try:
                print("PB", "redo" if redo else "undo", (bpy.ops.ed.redo if redo else bpy.ops.ed.undo)(), flush=True)
            except RuntimeError as e:
                print("PB undo error", e, flush=True)

    def make(segments, rings, levels):
        o = C.fresh_sphere(d, segments=segments, rings=rings)
        C.frame_view(d)
        with d.override():
            o.modifiers.new("Multires", "MULTIRES")
            for _ in range(levels):
                bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
            bpy.context.scene.hindsight.use_global = False
            bpy.ops.ed.undo_push(message="made")

    make(32, 16 if case != "big" else 12, 2 if case != "big" else 5)
    yield 1.0
    if case == "undo":
        for visit in (1, 2):
            C.set_mode(d, "SCULPT")
            yield 1.5
            r0 = say("v%d entered" % visit)
            yield from C.real_stroke(d, 0 + visit)
            r1 = say("v%d stroke at once" % visit, [("start", r0)])
            yield 1.0
            r1b = say("v%d stroke later" % visit, [("at once", r1)])
            yield from C.real_stroke(d, 2 + visit)
            yield 0.6
            r2 = say("v%d stroke two" % visit)
            steps("v%d two strokes" % visit)
            undo()
            say("v%d undo at once" % visit, [("one", r1)])
            yield 0.8
            say("v%d undo later" % visit, [("one", r1)])
            undo(True)
            yield 0.8
            say("v%d redo" % visit, [("two", r2)])
            undo()
            yield 0.5
            undo()
            yield 0.8
            say("v%d undone both" % visit, [("start", r0)])
            undo()
            yield 0.8
            print("PB one more undo:", ob().mode, C.info(d), flush=True)
            undo(True)
            yield 0.8
            if ob().mode != "SCULPT":
                C.set_mode(d, "SCULPT")
                yield 1.5
            say("v%d redo of it" % visit, [("start", r0)])
            yield from C.real_stroke(d, 5)
            yield 0.8
            C.set_mode(d, "OBJECT")
            yield 1.5
            print("PB left", C.info(d), flush=True)
    elif case == "jump":
        S = {}
        for k in range(3):
            C.set_mode(d, "SCULPT")
            yield 1.5
            yield from C.real_stroke(d, k)
            yield 0.5
            C.set_mode(d, "OBJECT")
            yield 1.5
            S["S%d" % (k + 1)] = raw(True)[0]
        n = C.info(d)["len"]
        C.set_mode(d, "SCULPT")
        yield 1.5
        steps("before the jump")
        yield from C.drag_slider_to(d, n - 2)
        yield 1.2
        steps("after the jump")
        r0 = say("jumped", list(S.items()))
        yield from C.real_stroke(d, 4)
        yield 0.6
        r1 = say("stroke 4", [("jumped", r0)])
        yield from C.real_stroke(d, 5)
        yield 0.6
        say("stroke 5", [("jumped", r0)])
        steps("after two strokes")
        for k in (1, 2, 3, 4):
            undo()
            yield 1.0
            if ob().mode == "SCULPT":
                say("undo %d" % k, [("jumped", r0), ("one", r1), *S.items()])
            else:
                print("PB undo", k, ob().mode, C.info(d), *(kk + " " + dif(v, raw(True)[0]) for kk, v in S.items()), flush=True)
        steps("after four undos")
    else:
        C.set_mode(d, "SCULPT")
        yield 6.0
        for k in (1, 2):
            yield from C.real_stroke(d, k)
            yield 3.0
            with d.override():
                t = time.perf_counter()
                R._flush_dyntopo(ob())
                tf = time.perf_counter() - t
            a = raw(False)
            print("PB big flush %.3f read %.3f hash %.3f bytes %d" % (tf, a[2], a[3], len(a[0])), flush=True)
        t = time.perf_counter()
        with d.override():
            bpy.ops.ed.undo()
        print("PB big blender undo %.3f" % (time.perf_counter() - t), flush=True)
        yield 3.0
    print("PB END", flush=True)
    d.check("probe ran", True)
