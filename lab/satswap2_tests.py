"""satswap2_tests.py SEED TEST ... : each test file on both trees, always OUR version of the file (put into a copy of the base's). RESULT lines."""
import os, shutil, subprocess, sys, tempfile
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
d = os.path.join(tempfile.mkdtemp(), "b")
for k in ("hindsight", "tests"): shutil.copytree(os.path.join(B, k), os.path.join(d, k))
for t in sys.argv[2:]:
    if t == "test_bl_first_scene": shutil.copy(os.path.join(W, "tests", t + ".py"), os.path.join(d, "tests"))
    for name, w, eng in (("ours", W, os.environ["HS_ENG"]), ("base", d, os.environ["HS_BASE_ENG"])):
        e = dict(os.environ, PYTHONPATH=w + os.pathsep + eng, PYTHONHASHSEED=sys.argv[1], BROWSER="true", BLENDER_USER_RESOURCES=os.path.abspath("r" + name))
        try:
            r = subprocess.run([sys.executable, "-u", os.path.join(w, "tests", t + ".py")], env=e, cwd=w, capture_output=True, text=True, errors="replace", timeout=900)
            out, rc = r.stdout + r.stderr, r.returncode
        except subprocess.TimeoutExpired:
            out, rc = "", "TIMEOUT"
        l = [x.strip()[:170] for x in out.splitlines() if x.startswith(("FAIL", "[FAIL", "  FAIL")) or "AssertionError" in x or "passed" in x or "failed" in x]
        print(f"RESULT {'GREEN' if rc == 0 else 'RED'} {t} rc {rc} | {' / '.join(l[:8])} [{name} seed {sys.argv[1]}]", flush=True)
os._exit(0)
