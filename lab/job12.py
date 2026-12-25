"""job12.py TESTFILE | seeds LO,HI: runs it on the lab machine; the last line says RC"""
import os, subprocess, sys
W = os.environ["HS_W"]; e = dict(os.environ); f = sys.argv[1]
if f == "seeds":
    e["HS_SEEDS"] = sys.argv[2]; f = "test_bl_undone_delete.py"
p = subprocess.run([sys.executable, os.path.join(W, "tests", f)], cwd=W, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
print(p.stdout.decode("utf-8", "replace")); print("RC", *sys.argv[1:], p.returncode, flush=True); sys.exit(p.returncode != 0)
