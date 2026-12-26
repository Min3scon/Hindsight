"""T names: tests; else a list of scenarios on the module, W and B"""
import os, sys, subprocess
h = os.path.dirname(os.path.abspath(__file__))
a = sys.argv[1:]
sys.exit(subprocess.run([sys.executable, h + "/gpc2_t.py", *a[1:]] if a[0] == "T" else [sys.executable, h + "/c862b_lab.py", "x", "mod", a[0], a[1]]).returncode)
