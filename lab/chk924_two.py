"""the test and the probe, with (HS_W) and without (HS_BASE) the lines; prints only RESULT lines"""
import os, re, shutil, subprocess, sys
W, B, HERE = os.environ["HS_W"], os.environ["HS_BASE"], os.path.dirname(os.path.abspath(__file__))
T = "test_bl_other_slashes.py"
if not os.path.exists(B + "/tests/" + T): shutil.copy(W + "/tests/" + T, B + "/tests/" + T)
for tag, tree, eng in (("without", B, "HS_BASE_ENG"), ("with", W, "HS_ENG")):
    env = {**os.environ, "PYTHONPATH": tree + os.pathsep + os.environ[eng], "PYTHONIOENCODING": "utf-8"}
    for f, x in ((T, [tree + "/tests/" + T]), ("probe", [HERE + "/chk924_probe.py"])):
        r = subprocess.run([sys.executable, *x], cwd=tree, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
        o = r.stdout + r.stderr
        lines = re.findall(r"^RESULT .*", o, re.M)
        print("RESULT", sys.platform, tag, f, "exit", r.returncode, "" if lines or f != T else " | ".join(re.findall(r"(?:FAIL|PASS|\w+Error).*", o)[:3])[:300], flush=True)
        for l in lines: print("  ", l[:900], flush=True)
        if f == "probe" and "RESULT end" not in o: print("   TAIL", o[-900:], flush=True)
