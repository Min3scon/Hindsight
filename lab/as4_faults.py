"""as4_faults.py N: fault N planted in a copy of the product (0 = none), then the test on it. Green = exit 0 AND its PASS line; a timeout is never green."""
import os, shutil, subprocess, sys, tempfile
P, I, S = "hindsight/bl/persistence.py", "hindsight/bl/idmap.py", "hindsight/core/step.py"
F = [None,
     (I, "if lib_path(lib) == path and (hit := col.get((name, lib.filepath))) is not None:", "if lib_path(lib) == path and ((hit := col.get((name, lib.filepath))) or True):"),
     (I, "return next((x for x in col if x.name == name and x.library is not None and lib_path(x.library) == path), None)", "return None"),
     (P, 'getattr(d, "is_linked_packed", False) and idmap.ref_of(d)', "None"),
     (P, 'getattr(d, "is_linked_packed", False) and idmap.ref_of(d)', "idmap.ref_of(d)"),
     (P, "{str(i): d for i, d in enumerate(need.values())}", "need"),
     (S, "return ids.union(", "return ids or ids.union(")]
n = int(sys.argv[1])
t = tempfile.mkdtemp() + "/w"
shutil.copytree(os.environ["HS_W"], t, ignore=shutil.ignore_patterns(".git"))
if F[n]:
    f, a, b = F[n]
    s = open(t + "/" + f, encoding="utf-8").read()
    assert s.count(a) == 1, (n, s.count(a))
    open(t + "/" + f, "w", encoding="utf-8").write(s.replace(a, b))
e = dict(os.environ, PYTHONPATH=t + os.pathsep + os.environ["HS_ENG"], PYTHONHASHSEED="0", HINDSIGHT_VERIFY="1")
try:
    r = subprocess.run([sys.executable, t + "/tests/test_bl_auto_smooth.py"], env=e, capture_output=True, text=True, errors="replace", timeout=1200)
    out, rc = r.stdout + r.stderr, r.returncode
except subprocess.TimeoutExpired:
    out, rc = "", "TIMEOUT"
passed = "PASS test_group_from_another_file" in out
print("RESULT fault", n, F[n] and F[n][2][:60], "exit", rc, "PASS line" if passed else "no PASS line", "=>", "GREEN" if rc == 0 and passed else "TIMEOUT, no verdict" if rc == "TIMEOUT" else "RED")
print("\n".join(l[:260] for l in out.splitlines() if l.startswith("RESULT"))[:1500], flush=True)
