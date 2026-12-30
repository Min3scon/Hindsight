# mt6_real.py VARIANT : the acts of the two emulated tests with Blender's REAL Ctrl+Z and redo, then every place of the slider,
# then work goes on (a stroke after an undo). One RESULT line for each case.
import os, subprocess, sys
if os.environ.get("REAL_IN") != "1":
    import mt6_tree
    t, eng = mt6_tree.tree(sys.argv[1])
    for seed in "1 8 3".split():
        e = dict(os.environ, REAL_IN="1", PYTHONPATH=t + os.pathsep + eng, BROWSER="true", PYTHONHASHSEED=seed)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), t], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=500)
        for l in (r.stdout + "\n" + r.stderr).splitlines():
            if l.startswith(("RESULT", "FILE")) or "Error" in l or "File " in l: print("REAL", sys.argv[1], seed, "|", l[:700])
        print("END", sys.argv[1], seed, r.returncode, flush=True)
    sys.exit(0)
tree = sys.argv[1]
sys.path[:0] = [tree, os.path.join(tree, "tests")]
import hindsight; print("FILE", hindsight.__file__)
import zlib, numpy as np, bpy
from tests import t1_gate_lib as L, t1_real_undo as RU
from hindsight.bl import runtime, idmap, prefs
O = lambda n: bpy.data.objects[n]
def shape():
    out = {}
    for n in "EBC":
        me = O(n).data; a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a); out[n] = (len(me.vertices), format(zlib.crc32(a.tobytes()), "08x"))
    return out
def move(n, i, d):
    def f():
        me = O(n).data; me.vertices[i].co.z += d; me.update()
    return f
def link(n):
    def f(): O("E").data = O(n).data
    return f
def copy():
    O("E").data = O("A").data.copy(); O("E").data.name = "Copy"
def both(n):
    def f(): move("E", 0, 0.25)(); link(n)()
    return f
CASES = {
 "two": [("E=B", link("B")), ("E=C", link("C"))],
 "move,two": [("move3", move("E", 3, .5)), ("E=B", link("B")), ("E=C", link("C"))],
 "copy,edit+link": [("copy", copy), ("edit+link", both("B"))],
 "move,copy,edit+link": [("move3", move("E", 3, .5)), ("copy", copy), ("edit+link", both("B"))],
 "edit+link": [("edit+link", both("B"))],
 "edit+link,edit+link": [("edit+link B", both("B")), ("edit+link C", both("C"))],
 "edit+link,move": [("edit+link", both("B")), ("move4", move("E", 4, .5))],
}
def ids(): return {h.uid: [e.meta.get("seq", e.seq) for e in h.entries] for h in runtime.reg().histories.values() if h.entries}
for name, ops in CASES.items():
    bad = []
    try:
        L.fresh_scene(); L.track_all(); u = RU.RealUndo(); at = [shape()]
        try:
            for l, fn in ops: u.op(l, fn); at.append(shape())
            n0, i0 = RU.lengths(), ids(); k = len(ops)
            for i, d in enumerate(["undo"] * k + ["redo"] * k + ["undo", "redo"] + ["undo"] * k + ["redo"] * k):
                l, p = u.move(d); L.tick_like("tick")
                if p: bad.append((i, d, l, str(p)[:170]))
                if RU.lengths() != n0 or ids() != i0: bad.append((i, d, "steps changed", RU.lengths(), n0)); break
            h = runtime.reg().history_for(idmap.uid_of(O("E")))
            if len(h.entries) == k:
                for pos in [*range(k, -1, -1), *range(k + 1)]:
                    runtime._goto_history(h, pos, True); L.tick_like("tick")
                    if shape()["E"] != at[pos]["E"]: bad.append(("place", pos, shape()["E"], "want", at[pos]["E"]))
                    if ids() != i0: bad.append(("place", pos, "steps changed")); break
            # work goes on after one Ctrl+Z: one more step at the end or after a Back, nothing gone
            u.move("undo"); L.tick_like("tick"); before = {s for v in ids().values() for s in v}
            u.op("go on", move("E", 5, .75)); now = {s for v in ids().values() for s in v}
            if before - now or not now - before: bad.append(("go on", "gone", sorted(before - now), "new", sorted(now - before)))
            s = shape(); L.tick_like("tick")
            if {s2 for v in ids().values() for s2 in v} != now or shape() != s: bad.append(("go on", "a second tick changed something"))
        finally: u.close()
    except Exception as x:
        import traceback; bad.append(("EXC", traceback.format_exc()[-300:].replace("\n", " / ")))
    print("RESULT", name, "OK" if not bad else f"BAD {len(bad)}", bad[:3])
from tests import harness as H
sys.stdout.flush(); os._exit(0)
