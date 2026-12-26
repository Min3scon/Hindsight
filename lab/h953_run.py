"""Runs h953_attacks on the product, then on the base."""
import os
import subprocess
import sys
for w, e in ((os.environ["HS_W"], os.environ["HS_ENG"]), (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((w, e)))
    print("RESULT ==", w, flush=True)
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "h953_attacks.py"), *sys.argv[1:]], env=env, timeout=780)
