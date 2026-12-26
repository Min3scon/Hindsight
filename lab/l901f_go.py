"""go.py MODE: cross (both trees), hand, price ..., test NAME (the other tree too when red)."""
import os, re, shutil, subprocess, sys, time
W, B, HERE = os.environ["HS_W"], os.environ["HS_BASE"], os.path.dirname(os.path.abspath(__file__))
def one(tag, f, *args):
    tree, eng = (W, "HS_ENG") if tag == "with" else (B, "HS_BASE_ENG")
    env = {**os.environ, "PYTHONPATH": tree + os.pathsep + os.environ[eng], "PYTHONIOENCODING": "utf-8"}; a = time.time()
    r = subprocess.run([sys.executable, tree + "/tests/" + f if f.startswith("test_") else HERE + "/" + f, *args], cwd=tree, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    o = r.stdout + r.stderr; ls = re.findall(r"^(?:RESULT|FAIL|not ok|\w*Error).*", o, re.M)
    print("RESULT", sys.platform, tag, f, *args, "exit", r.returncode, "pass", len(re.findall(r"^PASS", o, re.M)), "fail", len(re.findall(r"^FAIL ", o, re.M)), f"{time.time() - a:.0f} s", flush=True)
    for l in ls[:20]: print("  ", l[:420], flush=True)
    if r.returncode: print("   TAIL", o[-500:].replace("\n", " / "), flush=True)
    return r.returncode
mode, *rest = sys.argv[1:]
if mode == "cross":
    shutil.copy(W + "/tests/test_bl_other_slashes.py", B + "/tests"); one("without", "l901f_open.py", *rest); sys.exit(one("with", "l901f_open.py", *rest))
T = W + "/tests/test_bl_other_slashes.py"
if mode != "test": shutil.copy(T, B + "/tests")
if mode == "one":       # the test on both trees, the files for the others, the price, the core counts
    bad = one("with", "test_bl_other_slashes.py"); one("without", "test_bl_other_slashes.py"); bad |= one("with", "l901f_make.py")
    if sys.platform == "linux":
        one("without", "l901f_cores.py"); bad |= one("with", "l901f_cores.py")
        for _ in range(2): one("with", "l901f_price.py", "path")
    sys.exit(bool(bad))
if mode == "price":
    for _ in range(2):
        for a in (["path"], ["path", "set"], ["plain"], ["modifier"]): one("with", "l901f_price.py", *a)
    sys.exit(0)
if mode == "test":
    red = [f for f in rest if one("with", f + ".py")]
    for f in red: one("without", f + ".py")
    sys.exit(bool(red))
sys.exit(one("with", f"l901f_{mode}.py", *rest))
