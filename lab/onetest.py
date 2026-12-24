import os, subprocess, sys
w = os.environ["HS_W"]
sys.exit(subprocess.run([sys.executable, w + "/tests/test_bl_" + sys.argv[1] + ".py"], cwd=w).returncode)
