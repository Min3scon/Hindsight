"""kb3_lab.py WHAT ARGS: table N/4 | acts NAME.. | file TEST.. (product) | filebase TEST.. | open N | files"""
import glob, os, random, subprocess, sys, zipfile
here = os.path.dirname(os.path.abspath(__file__)); E = os.environ
W, B = (E["HS_W"], E["HS_ENG"]), (E["HS_BASE"], E["HS_BASE_ENG"])
OLD = "e6a82480"
def go(tree, script, *a):
    seed = str(random.randint(1, 99999))
    e = dict(E, HS_T=tree[0], PYTHONPATH=os.pathsep.join(tree), PYTHONHASHSEED=seed)
    r = subprocess.run([sys.executable, os.path.join(here, script), *a], env=e, capture_output=True, text=True, errors="replace")
    out = r.stdout.splitlines()
    rows = [x for x in out if x.startswith("RESULT")]
    if not rows:        # a test file
        import re; both = r.stdout + r.stderr
        rows = ["RESULT TEST %s | %s | lines %s" % (os.path.basename(script), " ".join(x.split("FAIL", 1)[1].strip()[:60] for x in out if "FAIL" in x)[:900] or "no FAIL", re.findall(os.path.basename(script).replace(".", "[.]") + '", line ([0-9]+)', both)[:60])] + ["RESULT TEST " + x[:160] for x in both.splitlines() if x.startswith(("AssertionError", "TypeError", "KeyError"))][:14]
    print("\n".join(rows), "" if r.returncode in (0, 3221225477, -11) else "\nRESULT RED rc %s seed %s " % (r.returncode, seed) + (r.stderr[-700:]).replace("\n", " / "), flush=True)
def beta2():
    d = os.path.join(here, "beta2"); url = "https://github.com/Min3scon/Hindsight"
    subprocess.run(["git", "init", "-q", d]); subprocess.run(["git", "-C", d, "fetch", "-q", "--depth", "1", url, open(os.path.join(here, "beta2.txt")).read().strip()], check=True)
    subprocess.run(["git", "-C", d, "checkout", "-q", "FETCH_HEAD"], check=True)
    eng = d + "-eng"
    for w in glob.glob(d + "/hindsight/wheels/*manylinux*x86_64.whl"): zipfile.ZipFile(w).extractall(eng)
    return d, eng
what, *a = sys.argv[1:]
if what == "table": go(W, "kb2_table.py", a[0])
elif what == "acts":
    for n in a: go(W, "kb3_acts.py", n)
elif what == "file":
    for f in a: go(W, os.path.join(W[0], "tests", f + ".py"))
elif what == "mine":
    for f in a: go(W, f + ".py")
elif what == "filebase":
    for f in a: go(B, os.path.join(B[0], "tests", f + ".py"))
elif what == "open":
    for _ in range(5 if a[0] == "500" else 3):
        for t in (B, W): go(t, "kb2_open.py", a[0])
elif what == "files":
    O = beta2(); d = os.path.join(here, "blends"); os.makedirs(d, exist_ok=True)
    for t, n in ((B, "base"), (O, "beta2"), (W, "new")): go(t, "kb3_files.py", "make", d, n)
    for t, n, who in ((W, "base", "new"), (W, "beta2", "new"), (B, "new", "base"), (O, "new", "beta2"), (B, "base", "base"), (W, "new", "new")): go(t, "kb3_files.py", "open", d, n, who)
    go(W, "kb3_files.py", "open", d, "new-by-base", "new"); go(W, "kb3_files.py", "open", d, "new-by-beta2", "new")
