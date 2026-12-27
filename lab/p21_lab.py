"""p21_lab.py files | open: the two path test files, or 300 snapshots opened by both trees in turn. RESULT lines"""
import os, subprocess, sys
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__)); W, B, OUT = E["HS_W"], E.get("HS_BASE", ""), E["HS_OUT"]
def run(cmd, tree, eng, cwd):
    r = subprocess.run([sys.executable, *cmd], cwd=cwd, env=dict(E, PYTHONPATH=tree + os.pathsep + eng, P21_TREE=tree, USERNAME="runnerx"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    L = r.stdout.decode("utf-8", "replace").splitlines(); R = [l for l in L if l.startswith("RESULT")]
    print("RESULT ##", *cmd, os.path.basename(tree), "exit", r.returncode, flush=True)
    print("\n".join("RESULT " + l[:300] for l in (R[-4:] if cmd[-1] != "x" and r.returncode == 0 else L[-12:])), flush=True)
if sys.argv[1] == "files":
    for t in ("test_bl_no_paths", "test_bl_open_path"): run([f"tests/{t}.py"], W, E["HS_ENG"], W)
else:
    T = ((W, E["HS_ENG"], "ours"), (B, E["HS_BASE_ENG"], "base"))
    for t, e, n in T: run([HERE + "/p21_new.py", "make", f"{OUT}/{n}.blend"], t, e, HERE)
    for _ in range(3):
        for t, e, n in T: run([HERE + "/p21_new.py", "open", f"{OUT}/{n}.blend"], t, e, HERE)
print("RESULT LAB END", flush=True)
