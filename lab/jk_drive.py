"""jk_drive.py act N | eve S | end CASES, then an offset for the hash seed: three trees in turn, one process per play. Runs in the lab (HS_W, HS_BASE; the third tree is fetched)."""
import io, os, shutil, subprocess, sys, tarfile, time
R = os.path.dirname(os.path.abspath(__file__)); W = os.environ["HS_W"]; OUT = os.environ["HS_OUT"]
WED = "e9539f81222c1fc6dd7e3229bab4e45ba172fdfa"
def put(t, src):
    if not os.path.exists(f"{R}/t/{t}"): shutil.copytree(src + "/hindsight", f"{R}/t/{t}/hindsight"); shutil.copytree(W + "/tests", f"{R}/t/{t}/tests")
put("join", W); put("base", os.environ["HS_BASE"])
if not os.path.exists(f"{R}/t/wed"):
    subprocess.run(["git", "-C", W, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", WED], check=True)
    tarfile.open(fileobj=io.BytesIO(subprocess.run(["git", "-C", W, "archive", WED, "hindsight"], capture_output=True, check=True).stdout)).extractall(f"{R}/x")
    put("wed", f"{R}/x")
what, who, off = sys.argv[1], sys.argv[2], int(sys.argv[3]); h0 = int(os.environ.get("PYTHONHASHSEED") or 7) + off
if what == "act": plays = [(who, 1, "on", h0), (who, 1, "on", h0 + 222)] + ([(who, 1, "off", h0)] if not off else [])
elif what == "eve": plays = [("eve", int(who), "on", h0)]
else: plays = [(c, w, "", h) for c in who.split(",") for w in ("o1", "end", "back") for h in (h0, h0 + 222)]
for p, s, e, h in plays:
    for t in ("join", "wed", "base"):
        T = f"{R}/t/{t}"
        env = {**os.environ, "PYTHONPATH": T + os.pathsep + os.environ["HS_ENG"], "PYTHONHASHSEED": str(h % 4294967295), "HS_PREVIEWS": "1", "BROWSER": "true", "JU_TREE": T}; t0 = time.time()
        a = [f"{R}/ju2_play.py", "one", t, p, s] if what == "end" else [f"{R}/{'ws_play.py' if what == 'eve' else 'jk_play.py'}", t, f"{OUT}/rows.jsonl", p, str(s), e]
        try: r = subprocess.run([sys.executable, *a], env=env, capture_output=True, text=True, errors="replace", timeout=560); rc, txt = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired as x: rc, txt = "TIMEOUT", ""
        open(f"{OUT}/said_{t}_{p}_{s}_{e}_{h}.txt", "w").write(txt[-200000:])
        l = [x for x in txt.splitlines() if x.startswith("RESULT")]
        if what == "end": l = l and [f"RESULT END {t} {p} {s} rows {len(l)} bad {sum(x.startswith('RESULT BAD') for x in l)}"]
        print(l[-1] if l else f"DIED {t} {p} {s} {e} rc {rc} {txt[-300:]!r}", f"hash {h} {time.time() - t0:.0f} s", flush=True)
