"""s1lab.py CASE...: cases of audit-500's s1.py on both trees; speed and big three times, by turns"""
import os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
sides = (("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]), ("product", os.environ["HS_W"], os.environ["HS_ENG"]))
for case in sys.argv[1:]:
    for turn in range(3 if case in ("speed", "big") else 1):
        for who, w, e in sides:
            r = subprocess.run([sys.executable, here + "/s1.py", w, case], cwd=w, env=dict(os.environ, HS_W=w, PYTHONPATH=os.pathsep.join((e, w))),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
            o = r.stdout.decode("utf-8", "replace")
            lines = [x.split(case, 1)[1].strip()[:420] for x in o.splitlines() if x.startswith("RESULT")]
            print("RESULT", who, case, turn, "exit", r.returncode, " / ".join(lines) or o[-600:].replace("\n", " "), flush=True)
