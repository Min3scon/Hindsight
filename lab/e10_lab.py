"""e10_lab.py ARGS: 'dbg MODES TEST:FUNC..' runs e10_dbg.py; else test files, each in its own process with faulthandler"""
import os, re, subprocess, sys
here, wt = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_W"]
env = dict(os.environ, HINDSIGHT_VERIFY="1", PYTHONFAULTHANDLER="1", BLENDER_USER_RESOURCES=os.path.join(os.environ["HS_OUT"], "..", "user"))
if sys.argv[1] == "dbg":
    sys.exit(subprocess.run([sys.executable, "-u", f"{here}/e10_dbg.py", *sys.argv[2:]], cwd=wt, env=env).returncode)
for t in sys.argv[1:]:
    p = subprocess.run([sys.executable, "-u", f"tests/{t}.py"], cwd=wt, env=env, capture_output=True, text=True, errors="replace")
    o = p.stdout + p.stderr
    open(os.path.join(os.environ["HS_OUT"], t + ".log"), "w").write(o)
    print("ROW", t, "rc", p.returncode, "pass", len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M)), [l.strip()[:300] for l in o.splitlines() if re.search(r"FAILED:|Error(?!: Not freed)|Fatal", l)][:6], flush=True)
    if p.returncode < 0 or p.returncode > 1:
        i = o.find("Fatal Python error"); print("ROW", o[i:i + 2500] if i >= 0 else o[-1500:], flush=True)
