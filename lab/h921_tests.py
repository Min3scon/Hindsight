"""runs whole test files of a tree; one line each"""
import os, re, subprocess, sys
w = os.environ["HS_W"] if sys.argv[1] == "cure" else os.environ["HS_BASE"]
eng = os.environ["HS_ENG"] if sys.argv[1] == "cure" else os.environ["HS_BASE_ENG"]
for t in sys.argv[2:]:
    env = dict(os.environ, PYTHONPATH=w + os.pathsep + eng, HINDSIGHT_VERIFY="1")
    p = subprocess.run([sys.executable, os.path.join(w, "tests", t + ".py")], capture_output=True, text=True, errors="replace", env=env, cwd=w)
    o = p.stdout + p.stderr
    print("RESULT", sys.argv[1], t, "exit", p.returncode, re.findall(r"\d+ passed|\d+ failed|passed \d+|failed \d+|FAIL[^\n]{0,150}", o)[-6:], "" if p.returncode == 0 else o[-600:].replace("\n", " | "), flush=True)
