"""jp_suite.py k/n | pk/n (HS_PREVIEWS=1) | six: whole suite of the product, a red file again on the base; or four files, imports, probe"""
import os, subprocess, sys
E, HERE, a = os.environ, os.path.dirname(os.path.abspath(__file__)), sys.argv[1]
W = E["HS_W"]
if a != "six":
    if a[0] == "p": E["HS_PREVIEWS"] = "1"; sys.argv[1] = a[1:]
    print("RESULT previews", E.get("HS_PREVIEWS"), flush=True)
    exec(compile(open(HERE + "/k13_suite.py").read(), "k13_suite.py", "exec")); sys.exit()
PKG = "import tests.harness, pkgutil, importlib, hindsight\nfor m in pkgutil.walk_packages(hindsight.__path__, 'hindsight.'): importlib.import_module(m.name)\nprint('RESULT PKG GREEN', hindsight.__file__, flush=True)\nimport os; os._exit(0)"
PROBE = """
import os
from tests.test_bl_open_path import *
from hindsight.core import step
ok = case("cache", "//a.png", "p/f.blend", "q/f.blend"); print("RESULT cache, Save As elsewhere: no step", ok)
case("cache", "{t}/up/a.png", "", "p/f.blend")
recs = [step.records_to_bytes((e.step or step.step_from_bytes(e.blob)).records or []) for h in runtime.reg().histories.values() for e in h.entries]
print("RESULT steps that name the folder of a Mesh Cache", sum(b"hindsight_path_" in r for r in recs), "of", len(recs), flush=True); os._exit(0)
"""
for what, cmd in (("PKG", ["-c", PKG]), ("PROBE", ["-c", PROBE]), *((t, [f"tests/test_bl_{t}.py"]) for t in ("no_paths", "open_path", "bar_drag_undo", "steps_stay"))):
    r = subprocess.run([sys.executable, *cmd], cwd=W, env=E, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    L = r.stdout.splitlines(); bad = [x[:250] for x in L if "FAIL" in x or "BAD" in x or x.startswith("LOST")]
    print("RESULT ##", what, "exit", r.returncode, "passed", sum(x.startswith("PASS") for x in L), "bad", bad[:4], *([] if r.returncode == 0 else L[-4:]), flush=True)
    if not what.islower(): print(*[x for x in L if x.startswith("RESULT")], sep="\n", flush=True)
print("RESULT LAB END", flush=True)
