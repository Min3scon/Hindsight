"""Throwaway: tries to break Ctrl+Z in and after Dyntopo visits: with the add-on as without it."""
import bpy
import common as C
import s_dyntopo_first as F

TRIES = {
    "on off on off": "SD1D1D1D" + "u" * 8 + "r" * 8,
    "two visits": "SD11OS11O" + "u" * 9 + "r" * 9,
    "back into the visit, another stroke, out": "SD11Ouu1O" + "uuu" + "rrr",
    "second visit undone, another stroke": "SD11OS1uu1O" + "uuuu" + "rrrr",
    "half taken back, then out": "SD111uuO" + "uu" + "rr",
    "straight to Edit Mode": "SD11EO" + "u" * 6 + "r" * 6,
    "strokes on both sides": "S11D1D11" + "u" * 8 + "r" * 8,
    "moves on both sides": "mSD11Om" + "u" * 7 + "r" * 7,
    "all undone, a plain visit": "SD11uuuuS1O" + "uuu" + "rrr",
    "undone and redone, then a stroke": "SD11O" + "u" * 5 + "r" * 5 + "S1O",
    "back into the visit, redone, then a stroke": "SD11O" + "uu" + "rr" + "S1O",
    "two visits, redone, then a stroke": "SD11OS11O" + "u" * 9 + "r" * 9 + "S1O",
    "one back over the visit, then a stroke": "SD11O" + "uuu" + "1O" + "ur",
    "there and back at every key": "SD11OS11" + "urur" + "uurruurr" + "uuurrr",
}


WHY = []


def _why(new, old, st, inverse):
    """What a match compared, when it said no."""
    import numpy as np
    rt = C.mod("runtime")
    out = [new.kind, old.kind, "undo" if inverse else "redo"]
    if (new.after is not None and old.after is not None):
        def cmp(a, b):
            if a.counts != b.counts:
                return ["counts", dict(a.counts), dict(b.counts)]
            r = ["only " + k for k in set(a.arrays) ^ set(b.arrays)]
            for k in set(a.arrays) & set(b.arrays):
                x, y = a.arrays[k], b.arrays[k]
                if x.shape != y.shape or not np.array_equal(rt.view_bits(x), rt.view_bits(y)):
                    s = "size" if x.size != y.size else "order" if np.array_equal(np.sort(x, axis=None), np.sort(y, axis=None)) else "values"
                    if s == "values" and x.dtype.kind == "f":
                        s += " max %.3g" % float(np.abs(np.sort(x, axis=None) - np.sort(y, axis=None)).max())
                    r.append(k + " " + s)
            return sorted(r)
        out += [["after", cmp(new.after, old.before if inverse else old.after)], ["before", cmp(new.before, old.after if inverse else old.before)]]
    return out


def _spy():
    rt = C.mod("runtime")
    was = rt._inverse_matches
    if hasattr(was, "spy"):
        return

    def look(new, old, st, inverse):
        r = was(new, old, st, inverse)
        try:
            WHY.append([bool(r)] + (_why(new, old, st, inverse) if not r else []))
        except Exception as e:
            WHY.append(repr(e))
        return r
    look.spy = True
    rt._inverse_matches = look


def _console(d):
    t = d.console()
    i = t.find("Traceback")
    d.note("traceback", t[max(0, i - 300):i + 1500] if i >= 0 else "none")


def run(d):
    info, play = C.info, F._play

    def info2(d):
        _spy()
        return info(d)

    def play2(d, clicks, look, out):
        WHY.clear()
        def look2(ob):
            r = look(ob)
            h = C.mod("runtime").history_of(ob) if ob is not None else None
            for e in (h.entries if h else ()):
                x = e.load()
                if x.label == "Change" and x.seq not in shown:
                    shown.add(x.seq)
                    WHY.append(["CHANGE", x.kind, x.mode, [[q.adapter, q.target == ob.get("_hindsight_uid"), {k: repr(v)[:200] for k, v in q.changes.items()}] for q in (x.records or ())]])
            if WHY and r is not None:
                got.append([len(out), *WHY])
                WHY.clear()
            return r
        got, shown = [], set()
        yield from play(d, clicks, look2, out)
        if got:
            d.note(f"why {clicks} {len(d.notes)}", got)
    C.info, F._play = info2, play2
    yield 1.0
    C.dismiss_splash(d)
    half = {"1": slice(7, None), "2": slice(0, 7)}.get(d.args.get("part"))
    for k in list(TRIES)[half] if half else ():
        del TRIES[k]
    if d.args.get("part") == "late":
        for k in list(TRIES)[:-2]:
            del TRIES[k]
    if d.args.get("part") == "slider":
        prefs = C.mod("prefs").get_prefs()
        prefs.record_scope, prefs.record_dyntopo = "EVERYTHING", False
        yield from _slider(d, "SD11Om<>uuuuuurrrrrr")
        _console(d)
        return
    F.ROWS = TRIES
    F.PLAYS = [("own", False, False, tuple(TRIES))]
    yield from F._undo_rows(d)
    yield from _slider(d, "SD11OS1<>11uuurrr")
    _console(d)
    d.check("no error in the console", "Traceback" not in d.console(), d.console()[-600:])


def _slider(d, clicks):
    # after a slider jump inside the visit there is no Blender alone to compare with: what one Ctrl+Z takes
    C.fresh_sphere(d, segments=32, rings=16)
    F._push(d, "Add")
    yield 0.4
    rows = []

    def look(what):
        i = C.info(d) or {}
        rows.append((what + "".join(l[:3] for l in F._labels(bpy.context.active_object)) + bpy.context.active_object.mode[:2], bpy.context.active_object.use_dynamic_topology_sculpting, *F._shape(d), i.get("pos"), i.get("len")))
    for c in clicks:
        if c == "1":
            yield from C.real_stroke(d, len(rows))
        elif c in "<>":
            yield from C.drag_slider_to(d, 0 if c == "<" else 2)
        elif c in "ur":
            d.key("Z", ctrl=True, shift=c == "r")
        else:
            with d.override():
                if c == "D":
                    bpy.ops.sculpt.dynamic_topology_toggle("EXEC_DEFAULT", True)
                elif c == "m":
                    bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(1, 0, 0))
                else:
                    bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode={"S": "SCULPT", "O": "OBJECT"}[c])
        yield 0.8
        look(c)
    d.note(f"slider in the visit {clicks}", rows)
    if bpy.context.active_object.mode != "OBJECT":
        F._mode(d, "OBJECT")
        yield 0.6
