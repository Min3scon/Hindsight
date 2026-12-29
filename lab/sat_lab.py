# sat_lab.py SEED : the new test with and without the lines, then every case and the timings on both trees
import os, shutil, subprocess, sys
s, W, B, here = sys.argv[1], os.environ["HS_W"], os.environ["HS_BASE"], os.path.dirname(os.path.abspath(__file__))
t = "tests/test_bl_first_scene.py"; shutil.copy(f"{W}/{t}", f"{B}/{t}"); os.makedirs("r", exist_ok=True)
for n, w, g in (("ours", W, "HS_ENG"), ("base", B, "HS_BASE_ENG")):
    r = subprocess.run([sys.executable, "-u", f"{w}/{t}"], cwd=w, env=dict(os.environ, PYTHONPATH=w + os.pathsep + os.environ[g], PYTHONHASHSEED=s, HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=os.path.abspath("r")), capture_output=True, text=True, errors="replace", timeout=300)
    print("RESULT TEST", n, "seed", s, "rc", r.returncode, *[l[:160] for l in (r.stdout + r.stderr).splitlines() if l.startswith(("PASS", "FAIL", "AssertionError"))], flush=True)
import importlib.metadata as m
if m.version("bpy").startswith(("5.3", "4.2")): subprocess.run([sys.executable, "-u", here + "/sat_play.py", "all", s], timeout=1400)
