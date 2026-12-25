"""tbl.py TREE [global] [all] [only=ORDER:W/W]: the table of tests/test_bl_crash_left.py on any tree, with the real show_recovered.
One line per opening in a window: what is there, what is on screen. cmp.py puts two trees side by side."""
import os, sys
TREE = os.path.abspath(sys.argv[1]); sys.path.insert(0, TREE)
import itertools, shutil, json
import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
from tests import test_bl_first_crash as F
from tests import test_bl_recovery as R

GLOBAL, FULL = "global" in sys.argv, "all" in sys.argv
ONLY = [a[5:] for a in sys.argv if a.startswith("only=")]
NAMES = "A", "B"
TIMERS, NOTES = [], []


class Sub:
    def __init__(self, of, **kw):
        self.__dict__.update(kw, _of=of)

    def __getattr__(self, k):
        return getattr(self._of, k)


class Any:
    def __enter__(self): return self
    def __exit__(self, *a): return False


timers = Sub(bpy.app.timers, register=lambda f, **k: TIMERS.append(f), is_registered=lambda f: f in TIMERS or bpy.app.timers.is_registered(f))
WM = Sub(bpy.context.window_manager)
class Ctx:
    def __getattr__(self, k):
        if k == "window_manager":
            wm = bpy.context.window_manager
            return wm if len(wm.windows) else Sub(wm, windows=[Sub(None, screen=None)])
        if k == "temp_override" and not len(bpy.context.window_manager.windows):
            return lambda **kw: Any()
        return getattr(bpy.context, k)


WIN = Sub(bpy, app=Sub(bpy.app, background=False, timers=timers), context=Ctx())
real_tell = runtime._tell
def tell(sev, text, *a, **k):
    NOTES.append(text[:90]); return real_tell(sev, text, *a, **k)
runtime._tell = tell


def begin(path, script):
    persistence.bpy = bpy if script else WIN
    TIMERS.clear(); NOTES.clear()
    if script:
        bpy.ops.wm.open_mainfile(filepath=path)
        return
    runtime.bpy = WIN
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
        while TIMERS:
            f = TIMERS.pop(0)
            if f.__name__ == "later":
                assert f() is None, "no window"
    finally:
        runtime.bpy = bpy


def now():
    """steps, step on screen, of each object; a branch that waits: its steps"""
    out = {}
    for n in NAMES:
        h = runtime.history_of(bpy.data.objects[n])
        b = getattr(h, "branch", None)
        seqs = [e.seq for e in (b or (0, h.entries))[1]]
        out[n] = [seqs, h.entries[h.cursor - 1].seq if h.cursor else 0]
    return out


def work(what, known):
    for name in what:
        ob = bpy.data.objects[name]
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.context.view_layer.objects.active = ob
        H.enter(ob, "SCULPT")
        h = runtime.history_of(ob)
        if name == "A" and not h.waits:
            runtime.goto(bpy.context, 1)
        R.stroke(ob, 10 + len(known) * 7, known)


def end(path, how):
    if how == "V":
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.wm.save_mainfile()
    seen, record = now(), persistence.current_journal()
    record.flush()
    kept = None
    if how == "C":
        with open(record.path, "rb") as fh:
            kept = fh.read()
    bpy.ops.wm.read_homefile(use_empty=True)
    if kept is not None:
        with open(record.path, "wb") as fh:
            fh.write(kept)
    return seen


def play(first, order, works, known):
    path = f"{first[:-6]}_{''.join(order)}_{'_'.join(works)}.blend"
    shutil.copyfile(first, path)
    known, out = dict(known), []
    for how, what in zip((*order, ""), (*works, "")):
        begin(path, how == "S")
        row = {"how": how or "end", "open": now(), "notes": list(NOTES)}
        if how != "S":
            for name in NAMES:
                ob = bpy.data.objects[name]
                seq = row["open"][name][1]
                try:
                    H.assert_same(H.snapshot(ob), known[seq], "x")
                except (AssertionError, KeyError):
                    row.setdefault("shape", []).append(name)
        if how:
            work(what, known)
            row["did"] = end(path, how)
        out.append(row)
    return out


def main():
    R.setup()
    path, known = F.new("tbl" + ("g" if GLOBAL else "")), {}
    for name, n in zip(NAMES, (3, 1)):
        ob = H.make_mesh(400, name=name)
        H.enter(ob, "SCULPT")
        known.setdefault(0, H.snapshot(ob))
        for i in range(n):
            R.stroke(ob, 10 + 10 * len(known), known)
        bpy.ops.object.mode_set(mode="OBJECT")
    if GLOBAL:
        runtime._scene_props(bpy.context).use_global = True
        assert runtime.use_global(bpy.context)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    for length in (2, 3):
        for order in itertools.product("CLSV", repeat=length):
            for works in itertools.product(("A", "B", "", "AB"), repeat=length) if FULL else [("A", "B", "B")[:length], ("B", "A", "A")[:length], ("A", "A", "B")[:length]]:
                tag = f"{''.join(order)}:{'/'.join(works)}"
                if ONLY and tag not in ONLY:
                    continue
                try:
                    out = play(path, order, works, known)
                except Exception as e:
                    out = f"ERROR {type(e).__name__}: {e}"[:300]
                print("CASE", json.dumps([tag, out]), flush=True)
    print("RESULT done", bpy.app.version_string)


main()
