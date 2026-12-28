import os, random, subprocess, sys
for t in sys.argv[1:]:
    seed = str(random.randrange(1, 9999))
    try:
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "jf2_one.py"), t], capture_output=True, text=True, timeout=800, env=dict(os.environ, PYTHONHASHSEED=seed))
        out, rc = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        out, rc = "", "TIMEOUT"
    print("RESULT", t, "rc", rc, "seed", seed, "pass", out.count("\nPASS "), flush=True)
    for x in out.splitlines():
        if x.startswith(("FAIL", "RESULT product")) or "Error: " in x[:60]: print("  ", x[:600], flush=True)
