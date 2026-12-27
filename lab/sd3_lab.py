"""sd3_lab.py COPIES: every act on both trees (HS_W, HS_BASE), Record everything off and on; a RESULT row for each"""
import json, os, subprocess, sys
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
TREES = {"ours": (E["HS_W"], E["HS_ENG"]), "base": (E["HS_BASE"], E["HS_BASE_ENG"])}
KEYS, tot = ("nostep", "extra", "cut", "jumpchanged", "doubled", "stuck", "errors", "wrong"), {}


def play(tree, eng, a):
    e = dict(E, HS_T=tree, PYTHONPATH=tree + os.pathsep + eng)
    def go(*more):
        try: r = subprocess.run([sys.executable, HERE + "/sd3_act.py", *a, *more], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=300)
        except subprocess.TimeoutExpired: return None, "TIMEOUT"
        return r, r.stdout + r.stderr
    r, o = go()
    c = [l[6:] for l in o.splitlines() if l.startswith("CRASH ")]
    if c: r, o = go("2", c[0])
    l = [x for x in o.splitlines() if x.startswith("RESULT")]
    return json.loads(l[-1][7:]) if l else {"none": [r and r.returncode, o[-300:]]}


for act in "undo undo2 undo3 slider unlink single scenes reopen crash crash2".split():
    for on in "01":
        d = {n: play(*t, (act, on, sys.argv[1])) for n, t in TREES.items()}
        o, b = d["ours"], d["base"]
        if "none" in o or "none" in b: print("RESULT", act, on, "NO RESULT", {n: x.get("none") for n, x in d.items()}, flush=True); continue
        worse = [k for k in KEYS if len(o[k]) > len(b[k])]
        better = [k for k in KEYS if len(o[k]) < len(b[k])]
        tot[bool(worse)] = tot.get(bool(worse), 0) + 1
        print("RESULT", act, on, "WORSE" if worse else "ok", "more:", worse, "fewer:", better, "| right", o["right"], "/", o["places"], "base", b["right"], "/", b["places"], flush=True)
        for n, x in d.items(): print("  DETAIL", n, str({k: (x[k][:4], len(x[k])) for k in (*KEYS, "note") if x[k]})[:900], flush=True)
print("RESULT TOTAL worse", tot.get(True, 0), "ok", tot.get(False, 0), flush=True)
