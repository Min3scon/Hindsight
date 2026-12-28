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
for word in sys.argv[2:]:
    w, kinds, tools = word.split(":")
    E.update(HS_MODAL_KINDS=kinds.replace("+", " "), HS_MODAL_TOOLS=tools.replace("+", " "))
    f = HERE + f"/md5_datarec_{w.replace('auto', '') or 'cure'}.py"
    open(P + "/hindsight/bl/datarec.py", "wb").write(open(f, "rb").read() if os.path.exists(f) else plain)
    for f in glob.glob(P + "/**/lines.txt", recursive=True) + glob.glob(P + "/.tmp/**/lines.txt", recursive=True): os.remove(f)
    auto = w.startswith('auto')
    E.update(SH_AUTO='1' if auto else '')
    how = '' if auto else '--fresh'
    put = (f'python tests_ui/hs_ui.py install --blender {v} --fresh && for p in .tmp/profiles/*/; do mkdir -p $p/scripts/startup && cp {HERE}/session_helper.py $p/scripts/startup/; done') if auto else 'true'
    log = sh(f'python tools/ci/install_deps.py --blender-exe "{exe}" && python tests_ui/hs_ui.py build && {put} && xvfb-run -a -s "-screen 0 1600x900x24 +extension GLX" '
             f"python tests_ui/hs_ui.py run addon_modal --blender {v} {how} --geometry 0,0,1600,900 --timeout 850", P)
    ps = [f for f in glob.glob(P + "/.tmp/**/lines.txt", recursive=True) + glob.glob(P + "/**/lines.txt", recursive=True)]
    lines = open(ps[0], encoding="utf-8").read().splitlines() if ps else []
    print("RESULT", v, w, "FAILS", [l.strip()[:200] for l in log.stdout.splitlines() if "FAIL" in l][:12], flush=True)
    for l in lines:
        print("RESULT", v, w, l, flush=True)
    if not lines or lines[-1] != "WIN END":
        print("RESULT win BROKEN", v, w, (log.stdout + log.stderr)[-900:], flush=True)
        for c in glob.glob(P + "/**/addon_modal/**/console.log", recursive=True):
            print("RESULT console", open(c, errors="replace").read()[-1500:], flush=True)
