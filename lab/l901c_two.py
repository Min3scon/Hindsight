"""The test with (HS_W) and without (HS_BASE) the cure; l901c_cross.py writes this system's files and opens the ones beside it."""
import os, re, shutil, subprocess, sys
W, B, HERE = os.environ["HS_W"], os.environ["HS_BASE"], os.path.dirname(os.path.abspath(__file__))
T = "test_bl_other_slashes.py"
shutil.copy(W + "/tests/" + T, B + "/tests/" + T)
for tag, tree, eng in (("without", B, "HS_BASE_ENG"), ("with", W, "HS_ENG")):
    env = {**os.environ, "PYTHONPATH": tree + os.pathsep + os.environ[eng], "PYTHONIOENCODING": "utf-8", "HS_TAG": tag}
    for f in (tree + "/tests/" + T, HERE + "/l901c_cross.py"):
        r = subprocess.run([sys.executable, f], cwd=tree, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1500)
        o = r.stdout + r.stderr
        print("RESULT", sys.platform, tag, os.path.basename(f), "exit", r.returncode, flush=True)
        for l in re.findall(r"^(?:RESULT|PASS|FAIL|ok |not ok|\w*Error).*", o, re.M)[:24]: print("  ", l[:260], flush=True)
        if r.returncode: print("   TAIL", o[-400:].replace("\n", " / "), flush=True)
