"""lab40.py SCRIPT ARGS.. : one of the scripts beside this one, in HS_OUT"""
import os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.exit(subprocess.run([sys.executable, os.path.join(here, sys.argv[1]), *sys.argv[2:]], cwd=os.environ["HS_OUT"]).returncode)
