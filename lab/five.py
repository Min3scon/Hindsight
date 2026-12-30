# five.py FILE[,FILE] SEED[,SEED] : test files of HS_W and HS_BASE beside each other, each in a process of its own, hash seed fixed.
# Prints only the failures (RES tree file seed ...); the whole output goes to HS_OUT.
import os, subprocess, sys
for f in sys.argv[1].split(","):
    for seed in sys.argv[2].split(","):
        for name, t, eng in (("ours", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
            e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", PYTHONHASHSEED=seed)
            c = f"import sys, runpy; sys.path[:0] = [{t!r}, {os.path.join(t, 'tests')!r}]; import hindsight; print('TREE', hindsight.__file__); sys.argv = [{os.path.join(t, 'tests', f + '.py')!r}]; runpy.run_path(sys.argv[0], run_name='__main__')"
            try: r = subprocess.run([sys.executable, "-c", c], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=800); out, rc = r.stdout + "\n" + r.stderr, r.returncode
            except subprocess.TimeoutExpired as x: out, rc = (x.stdout or b"").decode(errors="replace"), "timeout"
            open(os.path.join(os.environ["HS_OUT"], f"{name}_{f}_{seed}.txt"), "w", encoding="utf-8").write(out)
            for l in out.splitlines():
                if l.startswith(("FAIL", "TREE", "ERROR")) or " passed" in l: print("RES", name, f, seed, "|", l[:300])
            print("ENDFILE", name, f, seed, rc, flush=True)
