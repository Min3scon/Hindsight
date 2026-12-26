"""uc3_lab.py N OF: the named test files, every OF-th from N; a red one runs on the base's tree too. Reads nothing back but RESULT lines."""
import glob, os, re, subprocess, sys, time
n, of = int(sys.argv[1]), int(sys.argv[2])
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
PAT = r"undo|drag|jump|slider|evening_rest|no_silent_loss|quick_two|object_back|pose_back|unused_kept|reopen_unused|crash|t1_anim|adapters|driver_walk"
names = sorted(os.path.relpath(p, W) for p in glob.glob(W + "/tests/**/test_*.py", recursive=True) if re.search(PAT, os.path.basename(p)))


def one(tree, eng, f):
    e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng)
    who = "import sys; sys.path.insert(0, %r); import hindsight; print(hindsight.__file__)" % (tree + "/tests")
    at = subprocess.run([sys.executable, "-c", who], env=e, cwd=tree, capture_output=True, text=True).stdout.strip().splitlines()[-1:]
    t = time.time()
    try:
        r = subprocess.run([sys.executable, os.path.join(tree, f)], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=700)
        rc, x = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as err:
        rc, x = "TIMEOUT", ((err.stdout or b"").decode(errors="replace"))
    bad = [l[:200] for l in x.splitlines() if re.search(r"FAIL|Error|SKIP", l)][:8]
    return rc, round(time.time() - t), at, bad, x


for f in names[n::of]:
    if not os.path.exists(os.path.join(W, f)):
        continue
    rc, s, at, bad, x = one(W, os.environ["HS_ENG"], f)
    print("RESULT", "green" if rc == 0 else "RED", f, "rc", rc, s, "s", at, bad if rc else [b for b in bad if "SKIP" in b][:1], flush=True)
    if rc != 0:
        open(os.environ["HS_OUT"] + "/" + os.path.basename(f) + ".new.txt", "w").write(x)
        if os.path.exists(os.path.join(B, f)):
            rc, s, at, bad, x = one(B, os.environ["HS_BASE_ENG"], f)
            print("RESULT   base", "green" if rc == 0 else "RED", f, "rc", rc, s, "s", at, bad if rc else "", flush=True)
            open(os.environ["HS_OUT"] + "/" + os.path.basename(f) + ".base.txt", "w").write(x)
print("RESULT END part", n, "of", of, "files", len(names[n::of]), "of", len(names))
