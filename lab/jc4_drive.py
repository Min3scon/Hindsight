"""jc4_drive.py act N | eve A-B : both trees in turn, one process per play. In the lab (HS_W) or on the PC (t/join, t/base, JC4_PY, JC4_ENG)."""
import os, shutil, subprocess, sys, time
R = os.path.dirname(os.path.abspath(__file__)); W = os.environ.get("HS_W"); OUT = os.environ.get("HS_OUT") or os.path.join(R, "out")
if W:
    for t, src in ("join", W), ("base", os.environ["HS_BASE"]):
        if not os.path.exists(f"{R}/t/{t}"): shutil.copytree(src + "/hindsight", f"{R}/t/{t}/hindsight"); shutil.copytree(W + "/tests", f"{R}/t/{t}/tests")
ENG = {"join": os.environ.get("HS_ENG") or os.environ["JC4_ENG"], "base": os.environ.get("HS_BASE_ENG") or os.environ["JC4_ENG"]}
what, who = sys.argv[1:3]; h0 = int(os.environ.get("PYTHONHASHSEED") or 7)
if what == "act": plays = [(who, 1, e, h) for h in (h0, h0 + 11, h0 + 222) for e in ("on", "off")]
else: a, b = map(int, who.split("-")); plays = [("eve", s, "on", h0 + s) for s in range(a, b + 1)]
if os.environ.get("JC4_FEW"): plays = plays[:int(os.environ["JC4_FEW"])]
for p, s, e, h in plays:
    for t in ("join", "base"):
        env = {**os.environ, "PYTHONPATH": f"{R}/t/{t}" + os.pathsep + ENG[t], "PYTHONHASHSEED": str(h % 4294967295), "HS_PREVIEWS": "1", "BROWSER": "true"}; t0 = time.time()
        try: r = subprocess.run([sys.executable, f"{R}/jc4_play.py", t, f"{OUT}/rows.jsonl", p, str(s), e], env=env, capture_output=True, text=True, errors="replace", timeout=420); rc, txt = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired as x: rc, txt = "TIMEOUT", ""
        l = [x for x in txt.splitlines() if x.startswith("RESULT")]
        print(l[-1] if l else f"DIED {t} {p} {s} {e} rc {rc} {txt[-300:]!r}", f"hash {h} {time.time() - t0:.0f} s", flush=True)
