"""rt4_lab.py main|fluid|twice|both : the test (from beside this file) in the tree HS_W, on GitHub's machine; found files and the output to HS_OUT."""
import os, shutil, subprocess, sys, time
W, O, HERE = os.environ["HS_W"], os.environ["HS_OUT"], os.path.dirname(os.path.abspath(__file__))
G = {"main": "data modifiers constraints animation nodes scene compositor", "fluid": "fluid"}
def run(what):
    if what == "twice":
        cmd, env = [sys.executable, os.path.join(HERE, "rt4_twice.py")], {}
    else:
        cmd, env = [sys.executable, W + "/tests/test_bl_every_setting.py"], {"RT_OUT": f"{O}/found_{what}.tsv", "RT_GROUPS": G[what]}
    t = time.time()
    p = subprocess.run(cmd, cwd=W, env={**os.environ, "HINDSIGHT_VERIFY": "1", **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    with open(f"{O}/{what}.txt", "w") as f: f.write(p.stdout)
    print("PART", what, "exit", p.returncode, round(time.time() - t), "s")
    for l in p.stdout.splitlines():
        if l.startswith(("RESULT", "PASS", "FAIL", "AssertionError", "Error")): print(l[:300])
shutil.copy(os.path.join(HERE, "test_bl_every_setting.py"), W + "/tests/")
for a in sys.argv[1:]: run(a)
