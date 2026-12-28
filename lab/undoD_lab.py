"""undoD_lab.py I N (lab): share I of N of the whole suite, normal and with HS_PREVIEWS=1; what is red runs on the base too.
RESULT lines: file, previews, rc here, rc on the base ("-": not run)."""
import glob, os, subprocess, sys
i, n = map(int, sys.argv[1:3])
W, B = os.environ["HS_W"], os.environ["HS_BASE"]


def one(tree, f, prev):
    e = dict(os.environ, HINDSIGHT_VERIFY="1", HS_TREE=tree, PYTHONPATH=tree + os.pathsep + os.environ["HS_ENG" if tree == W else "HS_BASE_ENG"])
    e.pop("HS_PREVIEWS", None)
    if prev:
        e["HS_PREVIEWS"] = "1"
    try:
        p = subprocess.run([sys.executable, os.path.join(tree, f)], cwd=tree, env=e, capture_output=True, text=True, errors="replace", timeout=1500)
        return p.returncode, " | ".join(l[:200] for l in (p.stdout + p.stderr).splitlines() if l.startswith(("FAIL", "AssertionError")))[:500]
    except subprocess.TimeoutExpired:
        return "TIMEOUT", ""


files = sorted(os.path.relpath(f, W) for f in glob.glob(os.path.join(W, "tests", "test_*.py")))
ran = 0
for f in files[i::n]:
    for prev in (0, 1):
        rc, why = one(W, f, prev)
        ran += 1
        if rc != 0:
            base = one(B, f, prev) if os.path.exists(os.path.join(B, f)) else ("no file", "")
            print("RESULT RED", f, "previews", prev, "here", rc, why, "BASE", *base, flush=True)
print("RESULT SHARE", i, n, "ran", ran, "of", 2 * len(files[i::n]), flush=True)
