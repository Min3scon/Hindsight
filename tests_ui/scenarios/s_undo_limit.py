"""Throwaway: Ctrl+Z with real keys past what Blender's undo holds, then redo: Undo Steps 32, 3, 0 and Global Undo off."""
import addon_utils
import bpy
import common as C
import s_dyntopo_first as F

ALL = {
    "1": [(32, True, "SD11O" + "m" * 35 + "S" + "u" * 42 + "r" * 6), (32, True, "SD11O" + "m" * 35 + "u" * 40)],
    "2": [(32, True, "SD" + "1" * 35 + "u" * 40 + "r" * 4)],
    "3": [(3, True, "SD11111" + "u" * 9 + "r" * 9), (3, True, "SD11OmmmmmS" + "u" * 13 + "r" * 13), (3, True, "SD1111OS" + "u" * 10 + "r" * 10),
          (0, True, "SD111" + "u" * 7 + "r" * 7), (0, True, "SD11OmmS" + "u" * 8 + "r" * 8)],
    "4": [(32, False, "SD111" + "u" * 8 + "r" * 8), (32, False, "SD11OmmS" + "u" * 11 + "r" * 11), (32, False, "SD11OS1" + "u" * 10 + "r" * 10),
          (3, True, "S1111D1111" + "u" * 12 + "r" * 12)],
    "5": [(32, False, "S11D111" + "u" * 10 + "r" * 10), (3, True, "S1111D1111" + "uuu" + "rrr"), (3, True, "S1111D1111O" + "u" * 12 + "r" * 12)],
}


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    e = bpy.context.preferences.edit
    rows = ALL[str(d.args.get("part"))]
    prefs = C.mod("prefs").get_prefs()

    def look(ob):
        i = C.info(d) or {}
        return i.get("pos", 0), "".join(l[:2] for l in F._labels(ob)) if ob is not None else "NONE"
    for alone in (True, False):
        if alone and not d.args.get("alone"):
            continue
        if alone:
            addon_utils.disable(C.PKG)
        elif d.args.get("alone"):
            addon_utils.enable(C.PKG)
            yield 1.0
        if not alone:
            prefs = C.mod("prefs").get_prefs()
            prefs.record_scope, prefs.record_dyntopo = "EVERYTHING", False
        for steps, glob, clicks in rows:
            got = []
            e.undo_steps, e.use_global_undo = steps, glob
            yield from F._play(d, clicks, (lambda ob: ("", "")) if alone else look, got)
            n = clicks.index("u")
            d.note(f"{'alone' if alone else 'addon'} {steps} {glob} {clicks}", [f"{a[0][0]}{'d' if a[1] else ''}{a[2]}x{a[3]}:{b[0]}/{b[1]}" for a, b in got[n - 1:]])
            e.undo_steps, e.use_global_undo = 32, True
    t = d.console()
    i = t.find("Traceback")
    d.check("no error in the console", i < 0, t[max(0, i - 300):i + 1200])
