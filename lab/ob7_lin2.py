"""lab: which step does opening the file saved at place 0 make on Linux? new and base."""
import os, sys, subprocess, shutil
E = os.environ
if len(sys.argv) < 3:
    for tag, tree, eng in (("new", E["HS_W"], E["HS_ENG"]), ("base", E["HS_BASE"], E["HS_BASE_ENG"])):
        for name in ("moves:plain", "moves:sleep", "moves:nojournal", "moves:twice", "moves:nocopy", "scene:plain", "scene:nojournal", "scene:sleep"):
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "go", name, tag], capture_output=True, text=True, env={**E, "PYTHONPATH": tree + os.pathsep + eng}, cwd=E["HS_OUT"])
            for l in (r.stdout + r.stderr).splitlines():
                if l.startswith(("RESULT", "  ")) or "Error" in l: print(l[:900], flush=True)
    sys.exit(0)
(name, VAR), tag = sys.argv[2].split(':'), sys.argv[3]
sys.path.insert(0, os.path.join(E["HS_W"], "tests"))
import tests.harness as H, bpy, hindsight
sys.path.insert(0, E["HS_W"])
import importlib.util, time, glob as G
from hindsight.bl import persistence as P
sp = importlib.util.spec_from_file_location("ob7_t", os.path.join(E["HS_W"], "tests", "test_bl_older_blender.py"))
T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
from hindsight.bl import runtime, prefs, idmap
print("RESULT", tag, name, bpy.app.version_string, hindsight.__file__)
def ents(): return {(h.uid, e.seq): (h, i) for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}
def new(was, what):
    for k, (h, i) in ents().items():
        if k in was: continue
        e, s = h.entries[i], h.entries[i].step or h.step(i)
        print("RESULT", tag, name, what, "NEW STEP seq", k[1], "op", getattr(e, "label", None), e.meta, "pos", h.cursor)
        for r in s.records: print("  ", r.adapter, {p: repr(v)[:260] for p, v in r.changes.items()})
import glob
for tl in ("own", "global"):
    b = os.path.join(T.TMP, name + tl + ".blend"); (os.path.exists(b) and os.remove(b)); shutil.copy(os.path.join(T.FIX, f"{name}_{tl}.blend"), b)
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.wm.open_mainfile(filepath=b); w = ents(); T.look(); new(w, tl + " first open")
    T.goto(tl, False); w = ents()
    T.look(); new(w, tl + " look at 0"); w = ents()
    pos = lambda: sorted(h.cursor for h in runtime.reg().histories.values() if h.entries)
    if VAR == "sleep": time.sleep(2.5)
    if VAR == "nocopy": b = b[:-6] + "_other.blend"
    print("RESULT", tag, name, VAR, tl, "before save", pos(), os.listdir(P.journal_dir()))
    bpy.ops.wm.save_as_mainfile(filepath=b); new(w, tl + " save")
    if VAR == "twice": bpy.ops.wm.save_as_mainfile(filepath=b)
    print("RESULT", tag, name, VAR, tl, "after save", pos(), os.listdir(os.path.dirname(b)))
    if VAR == "nojournal": [os.remove(f) for f in G.glob(os.path.join(P.journal_dir(), "*"))]; w = ents()
    bpy.ops.wm.open_mainfile(filepath=b); new(w, tl + " open itself"); w = ents(); print("RESULT", tag, name, VAR, tl, "opened", pos(), "O at", tuple(bpy.data.objects["O"].location)); T.look(); new(w, tl + " look after open")
print("RESULT", tag, name, "end"); sys.stdout.flush(); os._exit(0)
