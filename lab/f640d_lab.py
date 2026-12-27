"""usage: f640d_lab.py fault N | whole PART PARTS (red files again on the base)"""
import os, runpy, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1] == "fault":
    sys.argv = ["x", sys.argv[2]]
    runpy.run_path(os.path.join(here, "f640d_faults.py"), run_name="__main__")
else:
    r = subprocess.run([sys.executable, os.path.join(here, "f640d_whole.py"), *sys.argv[2:]], capture_output=True, text=True, errors="replace")
    print(r.stdout[-6000:], r.stderr[-500:])
    last = [x for x in r.stdout.splitlines() if x.startswith("PART")][-1]
    print("RESULT whole", last)
    b = os.environ.get("HS_BASE")
    for n in eval(last.split("RED ", 1)[1]):
        p = subprocess.run([sys.executable, os.path.join(b, "tests", n)], cwd=b, capture_output=True, env={**os.environ, "PYTHONPATH": os.environ["PYTHONPATH"].replace(os.environ["HS_W"], b)}) if b else None
        print("RESULT base", n, p and p.returncode)
