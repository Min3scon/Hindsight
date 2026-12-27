"""runs ab14_acts.py on the base, the product and copies with a change (ab14_cN.txt: old text, a line ====, new text)"""
import glob, os, shutil, subprocess, sys
W, B, E, F = (os.path.abspath(os.environ[k]) for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG")); here = os.path.dirname(os.path.abspath(__file__))
def py(cmd, t, e, limit=900):
    try: r = subprocess.run([sys.executable, *cmd], capture_output=True, text=True, errors="replace", timeout=limit, cwd=t, env=dict(os.environ, HS_TREE=t, HS_NEW=W, PYTHONPATH=os.pathsep.join((t, e)))); return r.returncode, r.stdout + r.stderr[-700:]
    except subprocess.TimeoutExpired as x: return 99, str(x.stdout)
trees = [("old", B, F), ("new", W, E)]
for p in sorted(glob.glob(os.path.join(here, "ab14_c*.txt"))):
    n = os.path.basename(p)[5:-4]; d = os.path.join(os.path.dirname(W), "t_" + n); shutil.copytree(W, d, ignore=shutil.ignore_patterns(".git"))
    for block in open(p, encoding="utf-8").read().split("\n####\n"):
        f, a, b = block.split("\n====\n"); q = os.path.join(d, f.strip()); s = open(q, encoding="utf-8").read(); assert s.count(a) == 1, (n, a); open(q, "w", encoding="utf-8").write(s.replace(a, b.rstrip("\n")))
    trees.append((n, d, E))
for n, t, e in trees:
    c, x = py([os.path.join(here, "ab14_acts.py")], t, e)
    print("##", n, "exit", c, "tree ok" if "LOADED " + t in x else "TREE?", "" if "END acts" in x else "NO END " + x[-600:])
    print(*[n + " " + l for l in x.splitlines() if l.startswith(("ROW", "TRACE"))], sep="\n", flush=True)
    if n not in ("old", "new"):
        for f in ("test_bl_keyed_number.py", "test_bl_shared_slot.py"):
            c, x = py([os.path.join(t, "tests", f)], t, e); print("SUITE", n, f, "exit", c, [l.strip()[:200] for l in x.splitlines() if l.lstrip().startswith(("FAIL", "Assertion"))][:8], flush=True)
print("DONE")
