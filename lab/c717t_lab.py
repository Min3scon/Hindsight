"""c717t_lab.py: opening a file with 1,000 steps, both trees in turn, seven times, on one machine"""
import os, re, statistics as st, subprocess, sys
E = os.environ; here = os.path.dirname(os.path.abspath(__file__)); F = E["HS_OUT"] + "/o.blend"
T = {"line": (E["HS_BASE"], E["HS_BASE_ENG"]), "join": (E["HS_W"], E["HS_ENG"])}; got = {"line": [], "join": []}; own = {"line": [], "join": []}
def run(t, *a):
    w, e = T[t]; p = subprocess.run([sys.executable, here + "/s717_open.py", *a], cwd=w, env=dict(E, PYTHONPATH=w + os.pathsep + e), stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    ls = [l for l in (p.stdout + p.stderr).splitlines() if l.startswith("RESULT")]
    print(t, "exit", p.returncode, "ITS OWN" if ls and ls[0].count(w + "/hindsight/") == 2 else "WRONG TREE", *ls[1:], "" if ls else p.stderr[-600:], flush=True); return ls
run("line", "write", F)
for i in range(7):
    for t in ("line", "join")[::1 if i % 2 else -1]:
        x = run(t, "open", F)[1].split(); got[t].append(float(x[2])); own[t].append(float(x[6]))
m = {t: st.median(v) for t, v in got.items()}
print("RESULT median line %.0f join %.0f = %+.1f %%; of it _saved_or_dropped %.0f and %.0f" % (m["line"], m["join"], 100 * (m["join"] / m["line"] - 1), st.median(own["line"]), st.median(own["join"])), flush=True)
os.remove(F)
