# mb_suite.py K/N : every Nth test file from K, on the base (its own tests) and on ours, with the stamp check counting. Lines: FILE tree file rc | RED ... | OF-MESH ...
import glob, os, re, subprocess, sys
k, n = map(int, sys.argv[1].split("/"))
W, B, seed = os.environ["HS_W"], os.environ["HS_BASE"], str(100 + k)
print("SUITE", sys.argv[1], "hash", seed, flush=True)
files = sorted(os.path.basename(p) for p in glob.glob(W + "/tests/test_bl_*.py"))[k::n]
for f in files:
    for name, tree, eng in (("base", B, os.environ["HS_BASE_ENG"]), ("ours", W, os.environ["HS_ENG"])):
        if not os.path.exists(f"{tree}/tests/{f}"): continue
        log = os.path.abspath(f"of_{k}.txt")
        if os.path.exists(log): os.remove(log)
        e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true", HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=os.path.abspath("r"), HS_OF_LOG=log)
        try:
            r = subprocess.run([sys.executable, "-u", f"{tree}/tests/{f}"], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=1200)
            rc, out = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired: rc, out = "TIMEOUT", ""
        print("FILE", name, f, rc, flush=True)
        for l in out.splitlines():
            if re.match(r"\s*(\[?FAIL|ERROR|RED|CRASH)", l): print("RED", name, f, l.strip()[:160], flush=True)
        if os.path.exists(log): print(open(log, encoding="utf-8").read().rstrip(), flush=True)
print("END", sys.argv[1], flush=True)
