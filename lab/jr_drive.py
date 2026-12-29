"""jr_drive.py PLAYS TREES: every play in every tree, one process each"""
import io, os, shutil, subprocess, sys, tarfile, time
R = os.path.dirname(os.path.abspath(__file__)); W = os.environ["HS_W"]; OUT = os.environ["HS_OUT"]
AT = {"wed": "e9539f81222c1fc6dd7e3229bab4e45ba172fdfa", "bytes": "459a598a17f524f05254ff676f44879f839348e3", "scenes": "60e430b2ebf90c4e67151de397c1b70ceb358814", "off": "4a2f526d25f9c8bcfbcf7ba42403e0e4e3e552e6", "clean": "e6b3a6c747dd916bcc0bc7e2f43a46fcbb2672f9"}
def put(t, src): shutil.copytree(src + "/hindsight", f"{R}/t/{t}/hindsight"); shutil.copytree(W + "/tests", f"{R}/t/{t}/tests")
def tree(t):
    if t in ("join", "noreach"): put(t, W)
    elif t == "base": put(t, os.environ["HS_BASE"])
    else:
        c = AT[t]
        subprocess.run(["git", "-C", W, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", os.environ.get("FULL_" + t, c)], check=True)
        tarfile.open(fileobj=io.BytesIO(subprocess.run(["git", "-C", W, "archive", "FETCH_HEAD", "hindsight"], capture_output=True, check=True).stdout)).extractall(f"{R}/x_{t}"); put(t, f"{R}/x_{t}")
    if t == "noreach":
        p = f"{R}/t/{t}/hindsight/bl/datarec.py"; s = open(p, encoding="utf-8").read(); n = s.replace(" and not any(map(_rt()._scene_history, moved)) else None", " else None"); assert n != s; open(p, "w", encoding="utf-8").write(n)
trees = sys.argv[2].split(","); h0 = int(os.environ.get("PYTHONHASHSEED") or 7)
for t in trees: tree(t)
for p in sys.argv[1].split(","):
    for t in trees:
        T = f"{R}/t/{t}"; t0 = time.time()
        env = {**os.environ, "PYTHONPATH": T + os.pathsep + os.environ["HS_ENG"], "PYTHONHASHSEED": str(h0), "HS_PREVIEWS": "1", "BROWSER": "true", "JU_TREE": T}
        try: r = subprocess.run([sys.executable, f"{R}/jk_play.py", t, f"{OUT}/rows.jsonl", p, "1", "on"], env=env, capture_output=True, text=True, errors="replace", timeout=400); rc, txt = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired: rc, txt = "TIMEOUT", ""
        open(f"{OUT}/said_{t}_{p}.txt", "w").write(txt[-300000:])
        l = [x for x in txt.splitlines() if x.startswith("RESULT")]; print(l[-1] if l else f"DIED {t} {p} rc {rc} {txt[-400:]!r}", f"hash {h0} {time.time() - t0:.0f} s", flush=True)
