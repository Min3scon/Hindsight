"""what exactly differs: the leaves (with the keys that lead there) of every step made or cut"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if "HS_TREE" not in os.environ:
    import subprocess
    for tag, t, e in (("without", "HS_BASE", "HS_BASE_ENG"), ("with", "HS_W", "HS_ENG")):
        r = subprocess.run([sys.executable, __file__], cwd=os.environ[t], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env={**os.environ, "HS_TREE": "1", "PYTHONIOENCODING": "utf-8", "PYTHONPATH": os.environ[t] + os.pathsep + os.environ[e]})
        o = [l for l in (r.stdout + r.stderr).splitlines() if l.startswith("RESULT")]
        print("RESULT", sys.platform, tag, r.returncode, *(["\n  " + l[:500] for l in o] or [(r.stdout + r.stderr)[-600:]]), flush=True)
    sys.exit()
src = open(HERE + "/chk924_probe.py", encoding="utf-8").read()
exec(src[:src.index("for kind, (make")])
def leaves(a, b, at=()):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in a.keys() | b.keys(): yield from leaves(a.get(k, "LACKS"), b.get(k, "LACKS"), at + (k,))
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)): yield from leaves(x, y, at + (i, a[0]) if i and isinstance(a[0], str) else at + (i,))
    elif a != b: yield at, str(a)[:50], str(b)[:50]
def full(): return {(h.uid, e.meta.get("seq"), i): (e.meta.get("label"), h, i) for h in rt.reg().histories.values() for i, e in enumerate(h.entries)}
def say(what, old, new):
    print("RESULT ", what, "cut", [old[k][0] for k in old.keys() - new.keys()], "made", [new[k][0] for k in new.keys() - old.keys()])
    for k in new.keys() - old.keys():
        for r in getattr(new[k][1].step(new[k][2]), "records", ()):
            for p, (a, b) in getattr(r, "changes", {}).items(): print("RESULT    ", r.adapter, p, list(leaves(a, b))[:3])
for kind, name in (("mesh_cache", "abs"), ("fluid", "abs"), ("point_cache", "abs"), ("render", "unc")):
    fresh(); make, attr = KINDS[kind]; d = make(); setattr(d, attr, PATHS[name]); tick(); bpy.context.scene.frame_end = 77; tick()
    rt.global_goto(bpy.context, 1); tick(); a = full(); reopen(); b = full(); say(f"{kind}/{name} opened at 1:", a, b)
    rt.global_goto(bpy.context, 10 ** 6); tick(); reopen(); a = full(); at = state()
    rt.global_goto(bpy.context, 0); tick(); b = full(); say("   slider to 0:", a, b)
    rt.global_goto(bpy.context, 10 ** 6); tick(); say("   slider to the end:", b, full())
print("RESULT end", flush=True); H.finish()
