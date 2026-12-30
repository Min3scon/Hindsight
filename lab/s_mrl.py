"""Lab scenario: layers a stroke adds in a Multires visit, how light a stroke may be, the times.
args: case=TOOL[+TOOL] | light | far | big, glob=1"""
import time
import bpy
import numpy as np

import common as C

LEVELS = 3                                   # side 5: 25 points in a grid, 300 bytes of displacement, 100 of mask
TOOLS = {
    "draw": (("builtin_brush.Draw", "builtin.brush"), "Draw"),
    "mask": (("builtin_brush.Mask", "builtin_brush.mask"), None),
    "fset": (("builtin_brush.Draw Face Sets", "builtin_brush.draw_face_sets"), None),
    "fmask": (("builtin_brush.Mask", "builtin_brush.mask"), None),
    "paint": (("builtin_brush.Paint", "builtin_brush.paint"), None),
    "hide": (("builtin.box_hide",), None),
    "cloth": (("builtin_brush.Cloth", "builtin.brush"), "Grab Cloth"),
    "smooth": (("builtin_brush.Smooth", "builtin.brush"), "Smooth"),
}


def blocks(M, raw):
    from importlib import import_module
    sd = import_module(M.__name__.rsplit(".", 1)[0] + ".adapters.snapdigest")
    hs, so = sd._heads(raw)
    own, out = False, {}
    for p, code, n in M.blend_blocks(raw):
        if code != b"DATA":
            own = code in M._OWN_IDS
        elif own and not any(raw[p + so:p + so + 4]):
            b = raw[p + hs:p + n]
            out.setdefault(len(b), []).append(b)
    return out


def run(d):
    case, glob = d.args.get("case", "mask"), d.args.get("glob") == "1"
    M, R, prefs = C.mod("multires"), C.mod("runtime"), C.mod("prefs").get_prefs()
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    prefs.record_multires = True
    ob = lambda: bpy.data.objects["Blob"]
    new = hasattr(M, "differs")

    def make(levels, segments=32, rings=16, radius=1.2, off=0.0):
        o = C.fresh_sphere(d, segments=segments, rings=rings, radius=radius)
        if off:
            co = np.empty(len(o.data.vertices) * 3, np.float32)
            o.data.vertices.foreach_get("co", co)
            co[0::3] += off
            o.data.vertices.foreach_set("co", co)
            o.location.x = -off
            o.data.update()
        C.frame_view(d)
        with d.override():
            o.modifiers.new("Multires", "MULTIRES")
            for _ in range(levels):
                bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
            bpy.context.scene.hindsight.use_global = glob
            bpy.ops.ed.undo_push(message="made")
        yield 1.0

    def mode(m):
        if ob().mode != m:
            with d.override():
                bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode=m)
        yield 1.2

    def tool(name):
        names, brush = TOOLS[name]
        got = None
        for n in names:
            try:
                with d.override():
                    if bpy.ops.wm.tool_set_by_id(name=n) == {"FINISHED"}:
                        got = n
                        break
            except Exception as e:
                got = "error %s" % str(e)[:80]
        if brush and got == "builtin.brush":
            for _ in range(20):
                try:
                    with d.override():
                        r = bpy.ops.brush.asset_activate(asset_library_type="ESSENTIALS", asset_library_identifier="",
                                                         relative_asset_identifier="brushes/essentials_brushes-mesh_sculpt.blend/Brush/" + brush)
                    if r == {"FINISHED"}:
                        break
                except Exception as e:
                    got = "asset %s" % str(e)[:80]
                yield 0.5
        yield 0.3
        b = bpy.context.scene.tool_settings.sculpt.brush
        return got, b and b.name

    def stroke(name, k):
        if name == "hide":
            win, area, reg, ui, space = d.view3d()
            w, h = reg.width, reg.height
            yield from d.drag(reg, [(w * (0.40 + 0.01 * i), h * (0.42 + 0.01 * i)) for i in range(17)], step_wait=0.02)
        else:
            yield from C.real_stroke(d, k)
            if name == "fmask":
                yield 0.4
                with d.override():
                    bpy.ops.sculpt.face_sets_create("EXEC_DEFAULT", True, mode="MASKED")
        yield 0.8

    def key():
        d.key("Z", ctrl=True)
        yield 1.2

    def raw(flush=True):
        with d.override():
            if flush and ob().mode == "SCULPT":
                R._flush_dyntopo(ob())
            return M._mesh_bytes(ob())

    def sig():
        """Object Mode only: the displacement, the mask, the face sets, what is hidden, the colours."""
        b = blocks(M, raw())
        me = ob().data
        cat = lambda n: np.frombuffer(b"".join(b.get(n, ())), np.float32)
        at = lambda n, v: (np.array([x.value for x in me.attributes[n].data]) if n in me.attributes else np.full(len(me.polygons), v)).astype(int)
        return {"disp": cat(300), "mask": cat(100), "fset": at(".sculpt_face_set", 1), "hide": at(".hide_poly", 0),
                "bits": np.frombuffer(b"".join(b.get(4, ())) + b"".join(b.get(8, ())), np.uint8), "col": np.array([len(me.color_attributes)]),
                "layers": [a.name for a in me.attributes if a.name.startswith(".") or a.name in me.color_attributes]}

    def off(a, b):
        """What of the shape and the layers is another in b; a layer that isn't there counts as its default."""
        r = {}
        for k in ("disp", "mask", "fset", "hide", "bits", "col"):
            x, y = a[k].astype(float), b[k].astype(float)
            if len(x) != len(y):
                x, y = (np.zeros(max(len(x), len(y))) if not len(v) else v for v in (x, y))
            m = float(np.abs(x - y).max(initial=0)) if len(x) == len(y) else 9e9
            if m > (2e-6 if k == "disp" else 1e-6):
                r[k] = round(m, 5)
        return r

    def place():
        i = C.info(d) or {"pos": None, "len": None}
        return i["pos"], i["len"]

    def strength(v):
        ts = bpy.context.scene.tool_settings
        for h in (ts, ts.sculpt):
            u = getattr(h, "unified_paint_settings", None)
            if u:
                u.use_unified_strength = False
        ts.sculpt.brush.strength = v

    if case in ("light", "far"):
        yield from (make(5, 32, 12, 1.0) if case == "light" else make(3, 32, 16, 1.0, 1000.0))
        yield from mode("SCULPT")
        t = yield from tool("draw")
        co = np.empty(len(ob().data.vertices) * 3, np.float32)
        ob().data.vertices.foreach_get("co", co)
        flat = lambda r: {n: np.frombuffer(b"".join(v), np.float32) for n, v in blocks(M, r).items() if n % 12 == 0 and len(v) > 100}
        far = lambda a, b: max(float(np.nanmax(np.abs(a[n].astype(float) - b[n]))) for n in a if n in b and len(a[n]) == len(b[n]))
        r0 = raw()
        f0 = flat(r0)
        print("PB", case, "tool", t, "tolerance %.2e" % (1e-6 * np.abs(co).max()), "largest", np.abs(co).max(), flush=True)
        for v in (0.5, 0.1, 0.03, 0.01, 0.003, 0.001):
            strength(v)
            yield from C.real_stroke(d, 1)
            yield 1.5
            r1 = raw()
            with d.override():
                same = M.hash_of(r1) == M.hash_of(r0)
                di = M.differs(ob(), r1, (M.hash_of(r0), M.pack(r0))) if new else None
            h = far(f0, flat(r1))
            with d.override():
                bpy.ops.ed.undo()
            yield 1.5
            r2 = raw()
            print("PB", case, "strength", v, "moves by %.2e" % h, "same bytes", same, "differs", di, "| after undo off by %.2e" % far(f0, flat(r2)),
                  "differs", M.differs(ob(), r2, (M.hash_of(r0), M.pack(r0))) if new else None, ob().mode, flush=True)
        d.check(case + " ran", True)
        return
    if case == "big":
        n = {"_mesh_bytes": 0, "_flush_dyntopo": 0}
        for mo, fn in ((M, "_mesh_bytes"), (R, "_flush_dyntopo")):
            def wrap(*a, _f=getattr(mo, fn), _n=fn, **k):
                n[_n] += 1
                return _f(*a, **k)
            setattr(mo, fn, wrap)
        spent = [0.0]

        def end(*a, _f=M.end_visit, **k):
            t = time.perf_counter()
            try:
                return _f(*a, **k)
            finally:
                spent[0] += time.perf_counter() - t
        M.end_visit = end
        yield from make(5, 32, 12)
        yield 3.0
        for v in (0, 1):
            yield from mode("SCULPT")
            yield 3.0
            yield from C.real_stroke(d, v)
            yield 2.0
            t = time.perf_counter()
            yield from mode("OBJECT")
            t = time.perf_counter() - t - 1.2
            yield 4.0
            print("PB big leave %.3f of it end_visit %.3f place" % (t, spent[0]), place(), flush=True)
            spent[0] = 0.0
        yield from mode("SCULPT")
        yield 3.0
        a = dict(n)
        yield 10.0
        print("PB big idle 10 s calls", {k: n[k] - a[k] for k in n}, flush=True)
        a = dict(n)
        for k in range(5):
            yield from C.real_stroke(d, k)
            yield 0.5
        print("PB big 5 strokes calls", {k: n[k] - a[k] for k in n}, flush=True)
        yield 2.0
        for k in range(3):
            t = time.perf_counter()
            with d.override():
                r = bpy.ops.hindsight.step_back("INVOKE_DEFAULT")
            print("PB big Ctrl+Z %.3f" % (time.perf_counter() - t), r, place(), flush=True)
            yield 2.0
        yield from C.real_stroke(d, 2)
        yield 2.0
        t = time.perf_counter()
        with d.override():
            bpy.ops.hindsight.goto(position=1)
        print("PB big slider with strokes %.3f" % (time.perf_counter() - t), place(), flush=True)
        yield 3.0
        t = time.perf_counter()
        with d.override():
            bpy.ops.hindsight.goto(position=2)
        print("PB big slider without strokes %.3f" % (time.perf_counter() - t), place(), flush=True)
        yield 3.0
        d.check("big ran", True)
        return

    for name in case.split("+"):
        if glob and C.info(d):
            with d.override():
                bpy.ops.hindsight.goto(position=C.info(d)["len"])
            yield 0.8
        yield from make(LEVELS)
        S = [sig()]
        for k in (0, 1):
            yield from mode("SCULPT")
            if not k:
                yield from tool("draw")
            yield from C.real_stroke(d, k)
            yield 0.4
            yield from mode("OBJECT")
            S.append(sig())
        n0 = place()[1] - 2
        at = lambda: tuple(x - n0 for x in place())
        yield from mode("SCULPT")
        t = yield from tool(name)
        times = 2 if name == "fmask" else 1
        print("PB", name, "tool", t, "place", at(), flush=True)
        # one stroke, Ctrl+Z, a second Ctrl+Z
        yield from stroke(name, 3)
        d.shot("mrl_" + name)
        for k in range(times):
            yield from key()
        one = at(), ob().mode
        yield from key()
        two = at(), ob().mode
        yield from mode("OBJECT")
        s, p = sig(), at()
        d.check(name + ": the first Ctrl+Z moves nothing in the list", one[0] == (2, 2), one)
        d.check(name + ": the second moves it one place, no step made", two[0] == (1, 2) and p == (1, 2), (two, p))
        d.check(name + ": the shape and the layers are step 1", not off(S[1], s), (off(S[1], s), "to step 2", off(S[2], s), s["layers"]))
        with d.override():
            bpy.ops.hindsight.goto(position=n0 + p[1])
        yield 0.8
        s = sig()
        d.check(name + ": the slider to the end is step 2", not off(S[2], s), off(S[2], s))
        # one stroke, leave: one step
        yield from mode("SCULPT")
        yield from tool(name)
        yield from stroke(name, 3)
        yield from mode("OBJECT")
        s, p = sig(), at()
        k = off(S[2], s)
        print("PB", name, "the stroke changes", k, "layers", s["layers"], flush=True)
        d.check(name + ": the stroke did something", bool(k), k)
        d.check(name + ": leaving makes one step", p == (3, 3), p)
        for to, want in ((2, S[2]), (3, s), (2, S[2])):
            with d.override():
                bpy.ops.hindsight.goto(position=n0 + to)
            yield 0.8
            now = sig()
            d.check("%s: the slider at %d shows it" % (name, to), not off(want, now), (off(want, now), at()))
        # one stroke, Ctrl+Z, leave: no step
        yield from mode("SCULPT")
        yield from tool(name)
        yield from stroke(name, 3)
        for k in range(times):
            yield from key()
        yield from mode("OBJECT")
        s, p = sig(), at()
        d.check(name + ": an undone stroke is no step", p == (2, 3) and not off(S[2], s), (p, off(S[2], s), s["layers"]))
