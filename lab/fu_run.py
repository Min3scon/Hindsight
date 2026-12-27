"""fu_run.py K N: every act of part K of N, each in its own process, on both trees."""
import os, re, shutil, subprocess, sys
here, k, n = os.path.dirname(os.path.abspath(__file__)), int(sys.argv[1]), int(sys.argv[2])
F = "test_bl_undo_family.py"
acts = re.findall(r"^def (test_\w+)", open(f"{here}/{F}").read(), re.M)[k::n]
trees = (("NEW", os.environ["HS_W"], os.environ["HS_ENG"]), ("OLD", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]))
for t, w, e in trees:
    shutil.copy(f"{here}/{F}", f"{w}/tests/{F}")
    env = dict(os.environ, PYTHONPATH=f"{w}{os.pathsep}{e}")
    p = subprocess.run([sys.executable, "-c", "import hindsight; print(hindsight.__file__)"], env=env, cwd=w, capture_output=True, text=True)
    print("RESULT", t, "product", p.stdout.strip()[-60:], flush=True)
    for a in acts:
        try:
            r = subprocess.run([sys.executable, f"tests/{F}", a], env=env, cwd=w, capture_output=True, text=True, timeout=240)
            out, rc = r.stdout + r.stderr, r.returncode
        except subprocess.TimeoutExpired:
            out, rc = "TIMEOUT", -999
        open(f"{os.environ['HS_OUT']}/{t}-{a}.txt", "w").write(out)
        why = [l.strip() for l in out.splitlines() if re.match(r"\s*(\w+Error|AssertionError)\b", l)]
        ok = rc == 0 and not why
        print("RESULT", t, a, "GREEN" if ok else "RED", rc, "" if ok else (why[-1] if why else out.strip()[-160:].replace("\n", " / "))[:420], flush=True)
