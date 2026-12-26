"""Price of #886 in the lab: branch and base in turn in one part, five times; middle of five per value."""
import ast, os, statistics, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
C = "import hindsight, runpy; print('LOADED', hindsight.__file__, flush=True); runpy.run_path(%r, run_name='__main__')" % os.path.join(here, "f716b_price.py")
got = {"base": [], "branch": []}
for i in range(5):
    for name, w, e in (("base", "HS_BASE", "HS_BASE_ENG"), ("branch", "HS_W", "HS_ENG")):
        env = dict(os.environ, PYTHONHASHSEED="0", PYTHONPATH=os.pathsep.join((os.environ[w], os.environ[e])))
        p = subprocess.run([sys.executable, "-c", C], cwd=os.environ[w], env=env, capture_output=True, text=True, errors="replace")
        rows = [l for l in p.stdout.splitlines() if l.startswith(("LOADED", "RESULT"))]
        print(name, i, p.returncode, " ".join(rows)[:300], "" if len(rows) > 1 else p.stderr[-600:], flush=True)
        got[name] += [ast.literal_eval(l[7:]) for l in rows if l.startswith("RESULT {")]
for k in got["base"][0] if got["base"] and got["branch"] else ():
    a, b = (statistics.median(r[k] for r in got[n]) for n in ("base", "branch"))
    print("MIDDLE", k, "base", a, "branch", b, "%+.1f %%" % ((b / a - 1) * 100 if a else 0), "%+.2f ms" % (b - a), flush=True)
