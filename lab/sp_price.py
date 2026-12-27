"""8 pairs in turn: the slider to the middle, 1,000 keyed materials"""
import os, re, subprocess, sys, statistics as st
H = os.path.dirname(os.path.abspath(__file__))
if len(sys.argv) > 1 and sys.argv[1] == "one":
    s = open(H + "/rev4_price.py", encoding="utf-8").read()
    a = s.index("for _ in range(7):\n    t(\"end-1\""); b = s.index("for _ in range(3):\n    t(\"all\"")
    s = s[:a] + "for _ in range(25):\n    t(\"mid\", go, -9); done(); t(\"mid\", go, -10); done()\n" + "print(\"PRICE mid=%.3f\" % st.median(T[\"mid\"])); sys.stdout.flush(); os._exit(0)\n"
    exec(compile(s, "price", "exec"), {"__name__": "p", "__file__": H + "/x.py"}); sys.exit()
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
T = {"mine": (W, os.environ["HS_ENG"]), "base": (B, os.environ["HS_BASE_ENG"])}
r = {"mine": [], "base": []}
for i in range(8):
    for k in (("mine", "base"), ("base", "mine"))[i % 2]:
        t, e = T[k]
        o = subprocess.run([sys.executable, __file__, "one"], capture_output=True, text=True, env=dict(os.environ, HS_TREE=t, HS_NEW=W, PYTHONPATH=t + os.pathsep + e))
        o = o.stdout + o.stderr
        if i == 0: print("RESULT", k, [l for l in o.splitlines() if "LOADED" in l], o[-300:] if "PRICE" not in o else "")
        r[k] += [float(x) for x in re.findall(r"mid=([\d.]+)", o)]
m, b = st.median(r["mine"]), st.median(r["base"])
print("RESULT mid base %.2f mine %.2f %+.1f %% least %+.1f %%" % (b, m, 100 * (m / b - 1), 100 * (min(r["mine"]) / min(r["base"]) - 1)), r)
