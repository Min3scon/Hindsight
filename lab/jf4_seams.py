"""jf4_seams.py N: the four seam test files, whole, each in its own process"""
import os, random, subprocess, sys
W, red = os.environ["HS_W"], 0
for t in ("addon_modal", "script_scenes", "update_open", "kept_record"):
    seed = str(random.randrange(1, 99999))
    r = subprocess.run([sys.executable, f"{W}/tests/test_bl_{t}.py"], env=dict(os.environ, PYTHONHASHSEED=seed), capture_output=True, text=True, errors="replace", timeout=700)
    out = (r.stdout + r.stderr).splitlines()
    red |= r.returncode
    print("RESULT", t, "seed", seed, "rc", r.returncode, "PASS", sum("PASS" in l for l in out), flush=True)
    for l in out:
        if "FAIL" in l or "AssertionError" in l: print("RESULT  ", l[:300], flush=True)
    print("RESULT   last:", [l[:120] for l in out if "assed" in l or "PASS" in l][-2:], flush=True)
sys.exit(red)
