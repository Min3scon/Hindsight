"""md2_lab.py win [cure base ...]: the real window. HERE/md2_datarec*.py is the cured file. Only RESULT lines count."""
import glob, os, shutil, subprocess, sys
import importlib.metadata as M
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
P, home = E["HS_W"], os.path.expanduser("~")
v = M.version("bpy")
v = "5.1.2" if v.startswith("5.1") else ".".join(v.split(".")[:2])
sh = lambda c, cwd=None: subprocess.run(["bash", "-c", c], cwd=cwd, capture_output=True, text=True, errors="replace")
sh("sudo apt-get install -y -q xvfb xauth libglx-mesa0 mesa-utils imagemagick")
E["GITHUB_OUTPUT"] = home + "/gh.txt"
r = sh(f"python tools/ci/install_blender.py {v} --dest ~/blender --cache ~/blender-dl --github-output", P)
exe = [l[4:] for l in open(home + "/gh.txt") if l.startswith("exe=")] if os.path.exists(home + "/gh.txt") else []
if not exe:
    print("RESULT win BROKEN no Blender", (r.stdout + r.stderr)[-600:], flush=True); sys.exit(1)
exe = exe[0].strip()
os.makedirs(home + "/shim", exist_ok=True)
with open(home + "/shim/blender", "w") as f:
    f.write('#!/bin/sh\nif [ "$1" = "--command" ]; then exec "%s" "$@"; fi\nexec "%s" --gpu-backend opengl "$@"\n' % (exe, exe))
os.chmod(home + "/shim/blender", 0o755)
E.update(PATH=home + "/shim:" + E["PATH"], LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe", MESA_GL_VERSION_OVERRIDE="4.5",
         MESA_GLSL_VERSION_OVERRIDE="450", HS_UI_XSHOT="1", BROWSER="true")
E.pop("PYTHONPATH", None)
plain = open(P + "/hindsight/bl/datarec.py", "rb").read()
for w in sys.argv[2:]:
    f = HERE + f"/md2_datarec_{w}.py"
    open(P + "/hindsight/bl/datarec.py", "wb").write(open(f, "rb").read() if os.path.exists(f) else plain)
    p = P + "/win.txt"
    if os.path.exists(p): os.remove(p)
    shutil.copy(HERE + "/s_addon_modal.py", P + "/tests_ui/scenarios/")
    log = sh(f'python tools/ci/install_deps.py --blender-exe "{exe}" && python tests_ui/hs_ui.py build && xvfb-run -a -s "-screen 0 1600x900x24 +extension GLX" '
             f"python tests_ui/hs_ui.py run addon_modal --blender {v} --fresh --geometry 0,0,1600,900 --timeout 700", P)
    lines = open(p, encoding="utf-8").read().splitlines() if os.path.exists(p) else []
    for l in lines:
        print("RESULT", v, w, l, flush=True)
    if not lines or lines[-1] != "WIN END":
        print("RESULT win BROKEN", v, w, (log.stdout + log.stderr)[-900:], flush=True)
        for c in glob.glob(P + "/**/addon_modal/**/console.log", recursive=True):
            print("RESULT console", open(c, errors="replace").read()[-1500:], flush=True)
