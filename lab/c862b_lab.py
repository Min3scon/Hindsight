"""c862b_lab.py VERSION real|mod SCENARIO,... [W,N,B]: every scenario on three trees, each its own process, three beside each other"""
import os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
v, how, scen = sys.argv[1:4]
want = (sys.argv[4] if len(sys.argv) > 4 else "W,N,B").split(",")
here = os.path.dirname(os.path.abspath(__file__))
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
N, Neng = tempfile.mkdtemp() + "/n", tempfile.mkdtemp()
NEXT = "2013a30cf537f5fa5ea0449c03f9eccd233b35ae"
if "N" in want:
    subprocess.run(["git", "init", "-q", N], check=True)
    subprocess.run(["git", "-C", N, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", NEXT], check=True)
    subprocess.run(["git", "-C", N, "checkout", "-q", NEXT], check=True)
    subprocess.run("unzip -q " + N + "/hindsight/wheels/*manylinux*x86_64.whl -d " + Neng, shell=True, check=True)
TREES = {"W": (W, os.environ["HS_ENG"]), "N": (N, Neng), "B": (B, os.environ["HS_BASE_ENG"])}
exe = sys.executable
if "X" in want:
    X = tempfile.mkdtemp() + "/x"; shutil.copytree(W, X, ignore=shutil.ignore_patterns(".git")); p = X + "/hindsight/bl/idmap.py"; q = open(p).read()
    assert q.count('"grease_pencils_v3")') == 1; open(p, "w").write(q.replace('"grease_pencils_v3")', ")")); TREES["X"] = (X, os.environ["HS_ENG"])
if how == "real":
    for again in range(3):
        r = subprocess.run([sys.executable, W + "/tools/ci/install_blender.py", v, "--dest", tempfile.mkdtemp(), "--cache", tempfile.mkdtemp()], capture_output=True, text=True)
        got = [l[4:] for l in r.stdout.splitlines() if l.startswith("exe=")]
        if got: break
        print("DOWNLOAD", v, (r.stdout + r.stderr)[-300:], flush=True); time.sleep(200)
    if not got: sys.exit("NO REAL PROGRAM")
    exe = tempfile.mkdtemp() + "/bl"
    open(exe, "w").write(f'#!/bin/sh\nexec "{got[0]}" -b --factory-startup --python-use-system-env --python "{here}/c862b_in.py" -- "$@"\n'); os.chmod(exe, 0o755)
print("PROGRAM", how, got[0] if how == "real" else "module", flush=True)
def one(j):
    t, s = j; tree, eng = TREES[t]
    if s.endswith("+"): os.environ["GPC_TRACE"] = "1"; s = s[:-1]
    e = dict(os.environ, HS_W=tree, HS_ENG=eng, PYTHONPATH=tree + os.pathsep + eng, C862_EXE=exe, BLENDER_USER_RESOURCES=tempfile.mkdtemp(), HS_OUT=tempfile.mkdtemp())
    f, a = ("/c862b_atk.py", ["W", s]) if ":" not in s else ("/" + s.split(":")[0] + ".py", s.split(":")[1:])
    try:
        p = subprocess.run([exe, here + f, *a], env=e, capture_output=True, text=True, errors="replace", timeout=1200)
        ls = [l[:700] for l in p.stdout.splitlines() if l.startswith("RESULT")]
        if not ls or "ENDED" not in ls[-1]: ls += [f"RESULT NOT ENDED code {p.returncode} " + " / ".join((p.stdout + p.stderr).splitlines()[-4:])[-500:]]
    except subprocess.TimeoutExpired: ls = ["RESULT NOT ENDED: TIMEOUT"]
    return [f"{t} {l}" for l in ls]
with ThreadPoolExecutor(3) as ex:
    for ls in ex.map(one, [(t, s) for s in scen.split(",") for t in want]): print("\n".join(ls), flush=True)
print("ALL ENDED", flush=True)
