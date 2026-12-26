"""T names: test files; X script args: a script; else scenarios on the module, trees; or: REAL version scenarios trees"""
import os, sys, subprocess
os.environ["GPC_ALL"] = "1"; h = os.path.dirname(os.path.abspath(__file__)); a = sys.argv[1:]; py = sys.executable
c = {"T": [h + "/gpc2_t.py", *a[1:]], "X": [h + "/" + a[1], *a[2:]] if len(a) > 1 else [], "REAL": [h + "/c862b_lab.py", a[1], "real", *a[2:]]}.get(a[0]) or [h + "/c862b_lab.py", "x", "mod", a[0], a[1]]
sys.exit(subprocess.run([py, *c]).returncode)
