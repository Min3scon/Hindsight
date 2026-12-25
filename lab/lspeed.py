"""lspeed.py: speed.py and micro.py on both trees, alternating, three runs each; the middle one"""
import os, re, statistics as S, subprocess, sys
d = os.path.dirname(os.path.abspath(__file__)); e = os.environ
got = {"tree": {}, "base": {}}
for i in range(3):
    for t, root, eng in (("tree", e["HS_W"], e["HS_ENG"]), ("base", e["HS_BASE"], e["HS_BASE_ENG"])):
        for f in "speed.py", "micro.py":
            r = subprocess.run([sys.executable, os.path.join(d, f), root], env={**e, "PYTHONPATH": eng}, capture_output=True, text=True, errors="replace")
            L = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
            if not L: print("NONE", f, t, (r.stdout + r.stderr)[-800:]); continue
            print(t, i, L[-1], flush=True)
            for k, v in re.findall(r"(\w+)[= ]([\d.]+)", L[-1]): got[t].setdefault(k, []).append(float(v))
for k in got["tree"]:
    a, b = S.median(got["tree"][k]), S.median(got["base"][k])
    print("RESULT %-16s tree %.2f base %.2f  %+.1f %%" % (k, a, b, 100 * (a / b - 1) if b else 0), flush=True)
