"""lb6_lab.py five W|BASE FILE : the test file five times; lb6_lab.py diag TEST...; lb6_lab.py once FILE...; lb6_lab.py att CASE..."""
import os, re, shutil, subprocess, sys
H, OUT = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_OUT"]
what, *rest = sys.argv[1:]


def go(name, args, tree):
    env = dict(os.environ, HS_W=tree, LB4_OUT=OUT, NOFIN="1", SHOWN="2")
    if tree == os.environ.get("HS_BASE"):
        env["PYTHONPATH"] = os.pathsep.join((tree, os.environ["HS_BASE_ENG"]))
    r = subprocess.run([sys.executable, *args], cwd=tree, env=env, capture_output=True, text=True, errors="replace")
    o = r.stdout + r.stderr
    open(f"{OUT}/{name}.txt", "w", encoding="utf-8").write(o[-400000:])
    return r.returncode, o.splitlines()


W = os.environ["HS_W"]
if what == "five":
    tree = os.environ["HS_" + rest[0]]
    for f in rest[1:]:
        for i in range(5):
            rc, L = go(f"five-{rest[0]}-{f}-{i}", [f"{tree}/tests/{f}.py"], tree)
            red = [re.sub(r"^FAIL\s+", "", x)[:60] for x in L if x.startswith("FAIL ")]
            print("RESULT five", rest[0], f, i, "rc", rc, "pass", sum(x.startswith("PASS") for x in L), "red", red, flush=True)
elif what == "diag":
    for t in rest:
        rc, L = go("diag-" + t, [H + "/lb6_diag.py", t], W)
        print(*[x[:520] for x in L if x.startswith(("RESULT", "PASS", "FAIL"))], sep="\n", flush=True)
elif what == "att":
    if os.path.exists(H + "/test_bl_group_copied.py"):
        shutil.copy(H + "/test_bl_group_copied.py", W + "/tests/")
    for c in rest:
        rc, L = go("att-" + c, [H + "/lb4_att.py", W, c], W)
        print(*[x[:420] for x in L if x.startswith(("RESULT", "     ", "AssertionError"))][:40], sep="\n", flush=True)
else:
    for f in rest:
        rc, L = go("once-" + f, [f"{W}/tests/{f}.py"], W)
        print("RESULT once", f, "rc", rc, "pass", sum(x.startswith("PASS") for x in L), [x[:200] for x in L if x.startswith(("FAIL ", "AssertionError"))][:6], flush=True)
