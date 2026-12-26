"""args: GROUP; runs the repo's own test files of that group in HS_W with this bpy, through tools/ci/run_suite.py"""
import os, subprocess, sys, bpy
G = {"steps": ["test_bl_movie_off_steps.py", "test_bl_movie.py"],
     "two": ["test_bl_quick_two.py", "test_bl_jump_silent_change.py", "test_bl_no_silent_loss.py", "test_bl_t1_scenes.py", "lapse"],
     "cam": ["camrig"], "render": ["render"], "name": ["name"]}
w, g, v = os.environ["HS_W"], sys.argv[1], bpy.app.version
print("RESULT bpy", bpy.app.version_string, g, w, flush=True)
if g != "steps" and v[:2] not in ((4, 2), (4, 5), (5, 3)):
    print("RESULT not asked on this version"); sys.stdout.flush(); os._exit(0)
rc = 0
for f in G[g]:
    env = dict(os.environ, HINDSIGHT_VERIFY="1", PYTHONPATH=os.environ["HS_ENG"])
    p = subprocess.run([sys.executable, "tools/ci/run_suite.py", f, "--python", sys.executable], cwd=w, env=env, capture_output=True, text=True, errors="replace")
    o = p.stdout + p.stderr
    print("RESULT", f, "exit", p.returncode, flush=True)
    print("\n".join("RESULT " + l[:220] for l in o.splitlines() if "pass=" in l or "files passed" in l or l.lstrip().startswith("FAIL")) or o[-1500:], flush=True)
    rc = rc or p.returncode
print("RESULT END", rc, flush=True); os._exit(1 if rc else 0)
