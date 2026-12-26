"""a: real files, the changed test, #973, both trees each; b: seven test files (4.2, 4.5, 5.3)."""
import importlib.metadata, os, re, shutil, subprocess, sys, time
W, B, HERE = os.environ["HS_W"], os.environ["HS_BASE"], os.path.dirname(os.path.abspath(__file__))
V = ".".join(importlib.metadata.version("bpy").split(".")[:2])
def one(tag, f):
    tree, eng = (W, "HS_ENG") if tag == "with" else (B, "HS_BASE_ENG")
    env = {**os.environ, "PYTHONPATH": tree + os.pathsep + os.environ[eng], "PYTHONIOENCODING": "utf-8"}; a = time.time()
    r = subprocess.run([sys.executable, (tree + "/tests/" if f.startswith("test_") else HERE + "/") + f], cwd=tree, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    o = r.stdout + r.stderr
    print("SUM", V, tag, f, "exit", r.returncode, "pass", len(re.findall(r"^PASS", o, re.M)), "fail", len(re.findall(r"^FAIL ", o, re.M)), f"{time.time() - a:.0f} s", flush=True)
    for l in re.findall(r"^(?:RESULT|FAIL |AssertionError).*", o, re.M)[:60]: print("   ", V, tag, l[:900], flush=True)
    if r.returncode: print("    TAIL", o[-500:].replace("\n", " / "), flush=True)
    return r.returncode
T, bad = "test_bl_other_slashes.py", 0
if sys.argv[1] == "a":
    shutil.copy(W + "/tests/" + T, B + "/tests")
    for f in ("l901e_open.py", T) + (("l901f_973.py",) if V in ("4.5", "5.3") else ()):
        one("without", f); bad |= one("with", f)
elif sys.argv[1] == "c":
    shutil.copy(W + "/tests/" + T, B + "/tests")
    for f in (T,) + (("l901g_973.py",) if V in ("4.5", "5.3") else ()):
        one("without", f); bad |= one("with", f)
elif V in ("4.2", "4.5", "5.3"):
    for f in "evening_rest every_setting jump_silent_change no_silent_loss quick_two reopen_reads reopen_unused".split():
        if one("with", f"test_bl_{f}.py"): bad = 1; one("without", f"test_bl_{f}.py")
sys.exit(bool(bad))
