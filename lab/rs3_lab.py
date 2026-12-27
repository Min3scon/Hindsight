"""rs3_lab.py test | diag : both trees"""
import os, shutil, subprocess, sys
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
T = {"cure": (E["HS_W"], E["HS_ENG"]), "base": (E["HS_BASE"], E["HS_BASE_ENG"])}
for t in ("test_bl_slider_rule.py", "test_bl_group_copied.py"):
    shutil.copy(T["cure"][0] + "/tests/" + t, T["base"][0] + "/tests/")
for w, (tree, eng) in T.items():
    cmd = [HERE + "/rs3_diag.py", tree] if sys.argv[1] == "diag" else [tree + "/tests/test_bl_slider_rule.py"]
    r = subprocess.run([sys.executable, *cmd], env=dict(E, PYTHONPATH=os.pathsep.join((tree, eng)), BROWSER="true"), cwd=tree, capture_output=True, text=True, errors="replace", timeout=800)
    print(w, "RESULT rc", r.returncode, flush=True)
    print("\n".join(w + " " + l[:420] for l in (r.stdout + r.stderr).splitlines() if l.startswith(("RESULT", "FAILED:", "AssertionError", "AttributeError", "TypeError", "KeyError"))), flush=True)
