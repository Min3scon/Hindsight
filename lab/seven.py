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
import runpy
sys.argv = [os.path.join(tree, "tests", f + ".py")]
runpy.run_path(sys.argv[0], run_name="__main__")
