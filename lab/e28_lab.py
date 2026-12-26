"""parts: 'price OBJECTS GROUPS' both trees in turn five times; 'red FILE' a test file on both trees"""
import os, subprocess, statistics as st, sys
here = os.path.dirname(os.path.abspath(__file__)); W, B = os.environ["HS_W"], os.environ["HS_BASE"]; EW, EB = os.environ["HS_ENG"], os.environ["HS_BASE_ENG"]
def run(t, eng, *a, **k):
    e = {**os.environ, "PYTHONPATH": t + os.pathsep + eng, "HSX": t, "HST": W, **k}
    p = subprocess.run([sys.executable, *a], env=e, capture_output=True, text=True, errors="replace"); return (p.stdout + p.stderr).splitlines(), p.returncode
if sys.argv[1] == "price":
    n, g, H = sys.argv[2:5]; got = {}
    for r in range(5):
        for k, t, eng in (("now", B, EB), ("new", W, EW)):
            for l in run(t, eng, here + "/" + H + ".py", n, "x", E27G=g)[0]:
                if l.startswith("RESULT ms"): _, _, tl, what, v = l.split(); got.setdefault((tl, what), {}).setdefault(k, []).append(float(v))
                elif ("RESULT" in l or "Error" in l and "freed" not in l) and r == 0: print("RESULT", k, l[:200], flush=True)
    for q, d in got.items():
        a, b = st.median(d["now"]), st.median(d["new"]); print("RESULT PRICE", H, n, g, *q, f"now {a:.2f} new {b:.2f} more {b - a:+.2f} ms {100 * (b - a) / a:+.0f} %", {k: len(v) for k, v in d.items()}, flush=True)
elif sys.argv[1] == "few":
    for k, t, eng in (("now", B, EB), ("new", W, EW)): print("RESULT", k, *[l[:200] for l in run(t, eng, here + "/e27_few.py")[0] if "RESULT" in l or "Error" in l and "freed" not in l], sep="\n", flush=True)
else:
    for k, t, eng in (("now", B, EB), ("new", W, EW)):
        o, c = run(t, eng, f"{t}/tests/{sys.argv[2]}.py")
        print("RESULT", k, sys.argv[2], "exit", c, *[l[:260] for l in o if "FAILED" in l or "AssertionError" in l or "passed" in l][-6:], sep="\nRESULT   ", flush=True)
