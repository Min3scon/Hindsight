import os, random, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); E = os.environ
def go(tree, eng, script, *a, seed=None):
    e = dict(E, HS_T=E[tree], PYTHONPATH=os.pathsep.join((E[tree], E[eng])), PYTHONHASHSEED=str(seed or random.randint(1, 99999)))
    r = subprocess.run([sys.executable, os.path.join(here, script), *a], env=e, capture_output=True, text=True, errors="replace")
    rows = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    print("\n".join(rows), "" if rows and r.returncode in (0, 3221225477, -11) else "\nRESULT RED " + str(r.returncode) + (r.stderr + r.stdout)[-900:].replace("\n", " / "), flush=True)
what, *a = sys.argv[1:]; W, B = ("HS_W", "HS_ENG"), ("HS_BASE", "HS_BASE_ENG")
if what == "abc":
    for t in (B, W): go(*t, "km8_abc.py")
elif what == "table": go(*W, "kb2_table.py", a[0])
elif what == "cam":
    for t in (B, W): go(*t, "kb2_table.py", "-1/4")
elif what == "open":
    for _ in range(5):
        for t in (B, W): go(*t, "kb2_open.py", a[0])
elif what == "file":
    for f in a: go(*W, os.path.join(E["HS_W"], "tests", f + ".py"))
