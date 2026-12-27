"""us5_lab.py dup | rest: test_bl_linked_dup on every version; on 5.3 and 4.2 the evenings, the stroke's price, the faults"""
import os, subprocess, sys
import bpy
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
TREES, V = (("base", E["HS_BASE"], E["HS_BASE_ENG"]), ("ours", E["HS_W"], E["HS_ENG"])), bpy.app.version_string[:3]
def py(T, eng, *a, prev="1"):
    env = dict(E, HS_T=T, HS_PREVIEWS=prev, BROWSER="true", PYTHONPATH=T + os.pathsep + eng)
    try: r = subprocess.run([sys.executable, *a], cwd=T, env=env, capture_output=True, text=True, errors="replace", timeout=700)
    except subprocess.TimeoutExpired: return "TIMEOUT", ["RESULT TIMEOUT"]
    return r.returncode, (r.stdout + r.stderr).splitlines()
if sys.argv[1] == "dup":
    rc, o = py(*TREES[1][1:], "-c", "import pkgutil, importlib, hindsight\nfor m in pkgutil.walk_packages(hindsight.__path__, 'hindsight.'): importlib.import_module(m.name)\nprint('PKG GREEN', hindsight.__file__); import os, sys; sys.stdout.flush(); os._exit(0)")
    print("RESULT", V, [x for x in o if "PKG" in x] or ["PKG RED", o[-3:]], flush=True)
    for prev in ("0", "1"):
        rc, o = py(*TREES[1][1:], "tests/test_bl_linked_dup.py", prev=prev)
        print("RESULT DUP", V, "previews", prev, "exit", rc, "pass", sum(x.startswith("PASS") for x in o), [x[:120] for x in o if x.startswith("FAIL")], flush=True)
elif V in ("5.3", "4.2"):
    F = {t: open(os.path.join(E["HS_OUT"], t + ".txt"), "w", encoding="utf-8") for t, *_ in TREES}
    for seed in range(101, 113):
        for t, T, eng in TREES:
            rc, o = py(T, eng, HERE + "/us2_one.py", "even", str(seed))
            pr = [x for x in o if x.startswith("PRODUCT")]
            assert pr and os.path.realpath(pr[0].split()[1]).startswith(os.path.realpath(T)), pr
            data = [x for x in o if x.startswith("DATA ")]
            F[t].write("\n".join(data) + "\n"); F[t].flush()
            print("RESULT", V, t, *([x[7:150] for x in o if x.startswith("RESULT")] or ["NOTHING", o[-3:]]), flush=True)
    for f in F.values(): f.close()
    print(subprocess.run([sys.executable, HERE + "/us5_join.py", *(os.path.join(E["HS_OUT"], t + ".txt") for t in ("base", "ours"))], capture_output=True, text=True).stdout, flush=True)
    for i in range(5):
        for t, T, eng in TREES:
            rc, o = py(T, eng, HERE + "/us5_time.py")
            print("RESULT", V, t, *([x[7:] for x in o if x.startswith("RESULT")] or ["NOTHING", o[-3:]]), flush=True)
    r = subprocess.run([sys.executable, HERE + "/us5_fault.py"], capture_output=True, text=True, errors="replace")
    print(r.stdout[-3000:], r.stderr[-600:], flush=True)
print("RESULT LAB END", V, sys.argv[1], flush=True)
