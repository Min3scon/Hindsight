# seven.py FILE[,FILE] : test files of our tree (HS_W) and the base (HS_BASE) beside each other, each in a process of its own.
# Our tree: every step that holds shape and is pushed without a mesh id is printed with who made it (NO-ID).
import os, subprocess, sys
if len(sys.argv) == 2:
    for f in sys.argv[1].split(","):
        for name, t, eng in (("ours", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
            e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true")
            try: r = subprocess.run([sys.executable, os.path.abspath(__file__), name, t, f], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=780); out, rc = r.stdout + "\n" + r.stderr, r.returncode
            except subprocess.TimeoutExpired as x: out, rc = (x.stdout or b"").decode(errors="replace"), "timeout"
            for l in out.splitlines(): print(name, f, "|", l[:400])
            print("ENDFILE", name, f, rc, flush=True)
    sys.exit(0)
name, tree, f = sys.argv[1:]
sys.path[:0] = [tree, os.path.join(tree, "tests")]
if name == "ours":
    import traceback, collections
    from hindsight.core import history
    seen, real = collections.Counter(), history.History.push
    def push(self, step):
        n = len(self.entries); r = real(self, step)
        for e in self.entries[n:]:
            m = e.meta
            if e.of is None and (e.kind != "DATA" or "switch" in str((m.get("extra") or {}).get("mesh"))):
                who = " < ".join(f"{z.name}:{z.lineno}" for z in reversed(traceback.extract_stack()[:-1]) if "hindsight" in z.filename or "test_" in z.name)[:330]
                seen[who] += 1
                if seen[who] == 1: print("NO-ID", repr(m.get("label")), e.kind, m.get("mode"), "|", who, flush=True)
        return r
    history.History.push = push
    # what Blender's undo is compared with, where a step doesn't match it
    from hindsight.bl import datarec as DR
    sm = DR._step_matches
    def matches(step, uid, diff, mesh_step, st, inverse):
        r = sm(step, uid, diff, mesh_step, st, inverse)
        if not r:
            f, t = sys._getframe(), "?"
            while f:
                if f.f_code.co_name.startswith("test_"): t = f.f_code.co_name
                f = f.f_back
            print("NOMATCH", t[:45], "inv", inverse, step.kind, repr(step.label)[:30], "of", str((step.extra or {}).get("of"))[-6:], "want", [(x.adapter, list(x.changes)) for x in step.records if x.target == uid], "diff", list(diff), "mesh", mesh_step and (mesh_step.kind, str(mesh_step.extra.get("of"))[-6:], [(d.key, len(getattr(d, "idx", ()) if getattr(d, "idx", None) is not None else ())) for d in mesh_step.deltas or ()][:4]), "st", str(st.mesh)[-6:], flush=True)
        return r
    DR._step_matches = matches
import runpy
sys.argv = [os.path.join(tree, "tests", f + ".py")]
runpy.run_path(sys.argv[0], run_name="__main__")
