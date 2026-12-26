import os, subprocess, sys
tree, name = sys.argv[1:3]
w, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if tree == "mine" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
env = dict(os.environ, PYTHONPATH=eng + os.pathsep + w)
r = subprocess.run([sys.executable, "tests/" + name + ".py"], cwd=w, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
print(r.stdout[-6000:])
print("RESULT", tree, name, "exit", r.returncode, "PASS", r.stdout.count("PASS "), "FAIL", r.stdout.count("FAIL "), flush=True)
sys.exit(r.returncode)
