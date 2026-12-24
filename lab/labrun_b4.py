"""labrun_b4.py perf | many ARM:SET:PART:PARTS ...: several parts of labrun_b3 after each other, or the timings in turns"""
import os, re, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ["HS_OUT"]
if sys.argv[1] == "perf":
    arms = {"base": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]), "new": (os.environ["HS_W"], os.environ["HS_ENG"])}
    for k in range(3):
        for arm, (W, E) in arms.items():
            for a in ([W + "/tests/test_bl_t1_perf.py"], [here + "/speed_b4.py", W]):
                try:
                    r = subprocess.run([sys.executable, "-u", *a], cwd=W, capture_output=True, text=True, timeout=400,
                                       env=dict(os.environ, PYTHONPATH=W + os.pathsep + E, HS_TEST_TMP_OWNER=f"p{k}{arm}"))
                    t = r.stdout + r.stderr
                except subprocess.TimeoutExpired as e: t = "FAIL TIME " + str(e.stdout)[-300:]
                print(k, arm, *[l[:900] for l in t.splitlines() if re.match("PERF|FAIL|SPEED|Error|Assert|MESH|FILE|Trace", l)], sep="\n  ", flush=True)
else:
    for s in sys.argv[2:]:
        d = os.path.join(OUT, s.replace(":", "_").replace("+", "-")); os.makedirs(d, exist_ok=True)
        subprocess.run([sys.executable, here + "/labrun_b3.py", *s.split(":")], env=dict(os.environ, HS_OUT=d))
