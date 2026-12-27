"""lb4_lab.py tests NAME... : test files; lb4_lab.py att CASE... : the acts, only the slider (NOFIN). RESULT lines"""
import os, shutil, subprocess, sys
H, W, OUT = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_W"], os.environ["HS_OUT"]
shutil.copy(H + "/test_bl_group_copied.py", W + "/tests/")
for c in sys.argv[2:]:
    a = [H + "/lb4_att.py", W, c] if sys.argv[1] == "att" else [f"{W}/tests/{c}.py"]
    r = subprocess.run([sys.executable, *a], cwd=W, env=dict(os.environ, LB4_OUT=OUT, NOFIN="1", SHOWN="2"), capture_output=True, text=True, errors="replace")
    o = r.stdout + r.stderr; open(f"{OUT}/{sys.argv[1]}-{c}.txt", "w", encoding="utf-8").write(o[-60000:]); L = o.splitlines()
    if sys.argv[1] == "att": print(*[x[:420] for x in L if x.startswith(("RESULT", "     ", "AssertionError"))][:40], sep="\n", flush=True)
    else: print("RESULT", c, "rc", r.returncode, "pass", sum(x.startswith("PASS") for x in L), [x[:300] for x in L if x.startswith(("FAIL ", "AssertionError", "WRONG"))][:8], flush=True)
