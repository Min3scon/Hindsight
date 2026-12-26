"""of1_lab.py KIND...: files by a1eb9452, beta.2 and HS_BASE, opened by HS_W (me) and HS_BASE (base)"""
import os, subprocess, sys
E, here = os.environ, os.path.dirname(os.path.abspath(__file__))
T = {"me": (E["HS_W"], E["HS_ENG"]), "base": (E["HS_BASE"], E["HS_BASE_ENG"])}
for k, sha in (("a1", "a1eb94526ef441df8c8700c7f24f2649997455e8"), ("b2", "e6a8248079c736a24017e444e4302c1b051ae57d")):
    t = os.path.abspath("old_" + k); T[k] = (t, E["HS_BASE_ENG"])
    for c in (["init", "-q", t], ["-C", t, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", sha], ["-C", t, "checkout", "-q", "FETCH_HEAD"]):
        subprocess.run(["git", *c], check=True)


def run(t, *a):
    r = subprocess.run([sys.executable, here + "/of1.py", *a], env=dict(E, PYTHONPATH=os.pathsep.join(T[t])), capture_output=True, text=True, errors="replace", timeout=300)
    l = [x[7:900] for x in r.stdout.splitlines() if x.startswith("RESULT ")] or ["exit %d " % r.returncode + (r.stdout + r.stderr)[-500:]]
    assert l[0].startswith("exit") or os.path.realpath(l[0].split()[1]).startswith(os.path.realpath(T[t][0])), l[0]
    return l[1:] or l


for k in sys.argv[1:]:
    for m in ("a1", "b2", "base"):
        f = os.path.abspath("%s_%s.blend" % (m, k)); r = run(m, "make", k, f); bad = [x for x in r if not x.startswith("made")]
        if bad: print("ROW", k, m, "MAKER", bad, flush=True); continue
        for o in ("me", "base"):
            r = run(o, "open", f); print("ROW", k, "by", m, "in", o, r[-1][:160].replace(os.path.basename(f), ""), flush=True)
            for x in r[:-1]:
                if x.split()[0] in ("CUT", "ADDED", "SHAPE", "ERROR", "exit") or "OTHER" in x or x.startswith("maker ["): print("    ", x[:420], flush=True)
print("END")
