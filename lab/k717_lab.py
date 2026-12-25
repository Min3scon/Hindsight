import os, sys, subprocess
a = sys.argv[1]; w = os.environ["HS_W"]
s = os.path.join(os.path.dirname(os.path.abspath(__file__)), "k717_trace.py") if a == "trace" else f"{w}/tests/{a}.py"
sys.exit(subprocess.run([sys.executable, s], cwd=w, env=dict(os.environ, HINDSIGHT_VERIFY="1")).returncode)
