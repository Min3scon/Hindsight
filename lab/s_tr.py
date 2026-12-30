"""Lab trace: what an undone first mask, face set or colour stroke leaves in the mesh of a Multires object.
args: case=off (the add-on switched off) | on"""
import collections
import contextlib
import io
import os
import tempfile

import bpy
import numpy as np

import common as C

TOOLS = {"mask": ("builtin_brush.Mask", "builtin_brush.mask"), "fset": ("builtin_brush.Draw Face Sets", "builtin_brush.draw_face_sets"),
         "paint": ("builtin_brush.Paint", "builtin_brush.paint")}


def P(*a):
    print("PB", *a, flush=True)


def run(d):
    case = d.args.get("case", "off")
    M, R = C.mod("multires"), C.mod("runtime")
    from importlib import import_module
    sd = import_module(M.__name__.rsplit(".", 1)[0] + ".adapters.snapdigest")
    heads, split, OWN = sd._heads, M.blend_blocks, M._OWN_IDS
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.mod("prefs").get_prefs().record_multires = True
    pkg = R.__name__.split(".bl.")[0]
    if case == "off":
        import addon_utils
        with d.override():
            addon_utils.disable(pkg)
        yield 1.0
    P(case, "add-on on:", hasattr(bpy.types.Scene, "hindsight"))
    ob = lambda: bpy.data.objects["Blob"]

    def raw():
        p = os.path.join(tempfile.gettempdir(), "tr.blend")
        bpy.data.libraries.write(p, {ob().data}, compress=False)
        with open(p, "rb") as f:
            return f.read()

    def blocks(r):
        hs, so = heads(r)
        own, out = False, []
        for p, code, n in split(r):
            if code != b"DATA":
                own = code in OWN
            elif own:
                out.append((int.from_bytes(r[p + so:p + so + 4], "little"), r[p + hs:p + n]))
        return out

    def flush():
        with d.override():
            try:
                with (R.suspended() if case == "on" else contextlib.nullcontext()):
                    bpy.ops.ed.flush_edits()
            except Exception as e:
                P("flush", str(e)[:100])

    def tell(b):
        s, k = b
        txt = bytes(k).rstrip(b"\0")
        if txt and len(txt) > 3 and all(31 < c < 127 for c in txt):
            return "%s'%s'" % ("struct " if s else "", txt.decode())
        if s:
            return "struct%d len %d" % (s, len(k))
        if len(k) % 4 or not len(k):
            u = np.frombuffer(k, np.uint8)
            return "len %d bytes %s..%s" % (len(k), u.min(initial=0), u.max(initial=0))
        f, i = np.frombuffer(k, np.float32), np.frombuffer(k, np.int32)
        return "len %d float %.3g..%.3g int %d..%d" % (len(k), np.nanmin(f), np.nanmax(f), i.min(), i.max())

    def state(what, r0=None):
        me = ob().data
        r = raw()
        b = blocks(r)
        g = [np.frombuffer(k, np.float32) for s, k in b if not s and len(k) == 100]
        out = {"gridmask": "%d of %.3g..%.3g" % (len(g), min(x.min() for x in g), max(x.max() for x in g)) if g else "none"}
        for a in me.attributes:
            if a.name.startswith(".sculpt") or a.name.startswith(".hide") or a.name in me.color_attributes:
                if a.data_type in ("FLOAT_COLOR", "BYTE_COLOR"):
                    v = np.empty(len(a.data) * 4, np.float32)
                    a.data.foreach_get("color", v)
                else:
                    v = np.array([x.value for x in a.data], np.float32)
                out[a.name] = "%.3g..%.3g" % (v.min(initial=9), v.max(initial=-9)) if len(v) else "empty"
        out["infile"] = [n.decode() for n in (b".sculpt_face_set", b".sculpt_mask", b"Color") if any(n in k for _s, k in b)]
        P(what, ob().mode, out)
        if r0 is not None:
            a, z = collections.Counter(blocks(r0)), collections.Counter(b)
            for sign, m in (("+", z - a), ("-", a - z)):
                c = collections.Counter(tell(k) if not k[0] or b"." in k[1] else "struct%d len %d" % (k[0], len(k[1])) for k in m.elements())
                P("   ", sign, sum(c.values()), "blocks", [(x, n) for x, n in c.most_common(9)])
        return r

    def steps(what):
        out = io.StringIO()
        with d.override(), contextlib.redirect_stdout(out):
            bpy.context.window_manager.print_undo_steps()
        P("    undo list,", what, [x.strip()[:44] for x in out.getvalue().splitlines()[-4:]])

    def place():
        if case == "off":
            return ""
        i = C.info(d) or {}
        return (i.get("pos"), i.get("len"))

    for name in TOOLS:
        for flushed in ((True, False) if case == "off" else (False,)):
            C.fresh_sphere(d, segments=32, rings=16)
            C.frame_view(d)
            with d.override():
                ob().modifiers.new("Multires", "MULTIRES")
                for _ in range(3):
                    bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
                bpy.ops.ed.undo_push(message="made")
            yield 1.0
            with d.override():
                bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="SCULPT")
            yield 1.2
            for n in TOOLS[name]:
                try:
                    with d.override():
                        if bpy.ops.wm.tool_set_by_id(name=n) == {"FINISHED"}:
                            break
                except Exception:
                    pass
            yield 0.5
            w = "%s %s %s:" % (case, name, "flush before the undo" if flushed else "no flush")
            r0 = state(w + " start")
            yield from C.real_stroke(d, 3)
            yield 0.8
            if flushed:
                flush()
                state(w + " stroke, flushed", r0)
            steps("stroke")
            d.key("Z", ctrl=True)
            yield 1.2
            steps("Ctrl+Z")
            P(w, "place", place())
            state(w + " Ctrl+Z")
            flush()
            yield 0.3
            r = state(w + " Ctrl+Z, flushed", r0)
            if case == "on":
                with d.override():
                    base = M._BASE.get(R.obj_uid(ob()))
                    P(w, "differs", base and M.differs(ob(), M._mesh_bytes(ob()), base, True))
            d.key("Z", ctrl=True)
            yield 1.2
            steps("second Ctrl+Z")
            P(w, "place", place())
            state(w + " second Ctrl+Z")
            if ob().mode != "OBJECT":
                with d.override():
                    bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="OBJECT")
                yield 1.0
            P(w, "place", place())
            state(w + " in Object Mode")
            # stroke, Ctrl+Z, leave
            with d.override():
                bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="SCULPT")
            yield 1.2
            yield from C.real_stroke(d, 3)
            yield 0.8
            if flushed:
                flush()
            d.key("Z", ctrl=True)
            yield 1.2
            with d.override():
                bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="OBJECT")
            yield 1.0
            P(w, "place", place())
            state(w + " stroke, Ctrl+Z, leave", r0)
    d.check("trace ran", True)
