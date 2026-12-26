"""g886_files.py WHICH TEST ... : whole test files of the product's (or base's) own tree, one process each."""
import os, re, subprocess, sys
W, E = (os.environ[k] for k in (("HS_W", "HS_ENG") if sys.argv[1] == "product" else ("HS_BASE", "HS_BASE_ENG")))
env = dict(os.environ, PYTHONPATH=W + os.pathsep + E, HINDSIGHT_VERIFY="1", PYTHONHASHSEED="0")
for t in sys.argv[2:]:
    p = subprocess.run([sys.executable, "tests/%s.py" % t], cwd=W, env=env, capture_output=True, text=True, errors="replace")
    o = p.stdout + p.stderr
    open(os.path.join(os.environ["HS_OUT"], "%s-%s.txt" % (sys.argv[1], t)), "w", encoding="utf8").write(o)
    print("RESULT", sys.argv[1], t, "exit", p.returncode, "passed", len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M)), "failed", len(re.findall(r"^\s*FAIL", o, re.M)), flush=True)
    if p.returncode:
        print("\n".join("   " + l[:300] for l in o.splitlines() if re.search("FAIL|Error", l))[:2500], flush=True)
