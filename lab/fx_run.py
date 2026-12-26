import os, subprocess, sys
W = os.environ["HS_W"]
for f in sys.argv[1:]:
    r = subprocess.run([sys.executable, f"{W}/tests/{f}.py"], cwd=W, capture_output=True, text=True, errors="replace")
    out = (r.stdout + r.stderr).splitlines()
    print("RESULT", f, "exit", r.returncode, flush=True)
    for l in out:
        if "FAIL" in l or "Error" in l or "passed" in l:
            print("RESULT  ", l[:900], flush=True)
