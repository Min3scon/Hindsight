"""orders.py new|base [global]: every order of what a session made and how it ended, on one tree"""
import os, sys, subprocess
T, E = (os.environ[a] for a in (("HS_W", "HS_ENG") if sys.argv[1] == "new" else ("HS_BASE", "HS_BASE_ENG")))
sys.exit(subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tbl.py"), T, "all", *sys.argv[2:]], env=dict(os.environ, PYTHONPATH=T + os.pathsep + E)).returncode)
