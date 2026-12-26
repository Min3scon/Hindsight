"""r868c_lab.py P|B own|gn|link ; old: files of the base, opened by the product and by the base; new: the product's own files"""
import os, sys, subprocess
E = os.environ; S = os.path.join(os.path.dirname(os.path.abspath(__file__)), "r868c_att.py"); OUT = E["HS_OUT"]
def run(t, *a):
    env = dict(E, HS_T=E["HS_W"] if t == "P" else E["HS_BASE"], PYTHONPATH=E["HS_ENG"] if t == "P" else E["HS_BASE_ENG"])
    r = subprocess.run([sys.executable, S, *a], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    l = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    print(t, *a, "exit", r.returncode); print("\n".join(l) if l else r.stdout[-1500:], flush=True)
if sys.argv[1] in "PB": run(*sys.argv[1:])
else:
    m = "B" if sys.argv[1] == "old" else "P"
    run(m, "mk", OUT + "/f")
    run("P", "op", OUT + "/f"); run("B", "op", OUT + "/f")
