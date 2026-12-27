"""fx_lab.py PART: suite N M PREV | repeat | red | fault | price | raise. RESULT lines only; whole output in HS_OUT."""
import os, sys, subprocess, glob, time
W, BASE, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
HERE = os.path.dirname(os.path.abspath(__file__)); part = sys.argv[1]
def run(args, tree=W, eng="HS_ENG", tests=W, t=1500, tag="x", **env):
    e = {**os.environ, "HS_W": tree, "HS_T": tests, "BROWSER": "true", "PYTHONPATH": tree + os.pathsep + os.environ[eng], **env}
    try: p = subprocess.run([sys.executable, *args], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=t); rc, o = p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired: rc, o = "TIMEOUT", ""
    open(os.path.join(OUT, tag + ".txt"), "w").write(o); return rc, o
def reds(o): return [l[:110] for l in o.splitlines() if l.startswith(("FAIL ", "FAILED"))][:12]
T = os.path.join(HERE, "fx_run.py")
if part == "suite":
    n, m, prev = int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    fs = sorted(glob.glob(os.path.join(W, "tests", "test_bl_*.py")) + glob.glob(os.path.join(W, "tests", "t1_*.py")))
    fs = [f for f in fs if "__main__" in open(f, encoding="utf-8").read()][n::m]; ok = 0
    for f in fs:
        b = os.path.basename(f)[:-3]; rc, o = run([f], t=600, tag=b, **({"HS_PREVIEWS": "1"} if prev == "1" else {}))
        ok += rc == 0
        if rc: print("RESULT RED", b, "rc", rc, reds(o), flush=True)
    print("RESULT suite", n, "previews", prev, "green", ok, "of", len(fs))
elif part == "repeat":
    rcs = [run([os.path.join(W, "tests", "test_bl_comeback_data.py")], tag=f"rep{i}", t=600)[0] for i in range(14)]
    print("RESULT repeats clean", rcs.count(0), "of 14", rcs)
elif part == "red":
    print("RESULT new tests on the old product", reds(run([T, "e"], BASE, "HS_BASE_ENG", W, tag="red")[1]))
elif part == "fault":
    d, a = os.path.join(W, "hindsight/bl/datarec.py"), os.path.join(W, "hindsight/bl/adapters/objects.py")
    for name, f, x, y in (("held not written", d, 'if mu and not body.get("mesh"):', "if False:"),
                          ("not the other's", d, "return {**out, **{p: v for", "return {**{p: v for"),
                          ("not read", a, 'if body.get("held"):', "if False:"),
                          ("own only empty", d, "if first not in own else None", "if False else None")):
        s = open(f, encoding="utf-8", newline="").read(); assert s.count(x) == 1, name
        open(f, "w", encoding="utf-8", newline="").write(s.replace(x, y))
        print("RESULT fault", name, reds(run([T, "deleted"], tag="fault " + name)[1]) or "NOT SEEN", flush=True)
        open(f, "w", encoding="utf-8", newline="").write(s)
elif part == "price":
    for i in range(5):
        for tree, eng in ((W, "HS_ENG"), (BASE, "HS_BASE_ENG")):
            print("RESULT", "new" if tree == W else "old", [l for l in run([os.path.join(HERE, "fx_price.py")], tree, eng, tag=f"price{i}")[1].splitlines() if l.startswith(("PRICE", "PRODUCT", "Err"))], flush=True)
elif part == "raise":      # against the merged line, before the branch
    for c in (["fetch", "-q", "--depth", "1", "origin", "bd63d2a9" + sys.argv[2]], ["checkout", "-q", "FETCH_HEAD"]): subprocess.run(["git", "-C", BASE, *c], check=True)
    subprocess.run([sys.executable, os.path.join(HERE, "fx_play.py"), "raise"])
