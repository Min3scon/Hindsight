"""hw_win.py n|l TIMES: crash_more object, own history (make, dies, check) again and again in Blender 5.0.1's window; what each check ended with."""
import glob, os, shutil, subprocess, sys
W, OUT, V = os.environ["HS_BASE" if sys.argv[1] == "l" else "HS_W"], os.environ["HS_OUT"], "5.0.1"
E = dict(os.environ, LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe", MESA_GL_VERSION_OVERRIDE="4.5", MESA_GLSL_VERSION_OVERRIDE="450", HS_UI_XSHOT="1", HINDSIGHT_VERIFY="1")
E.pop("PYTHONPATH", None)
home = os.path.expanduser("~")
def sh(c, **k):
    r = subprocess.run(["bash", "-c", c], cwd=W, env=E, capture_output=True, text=True, errors="replace", **k); return r.returncode, r.stdout + r.stderr
for c in ("sudo apt-get install -y -q xvfb xauth mesa-utils imagemagick libglx-mesa0", f"python tools/ci/install_blender.py {V} --dest ~/blender --cache ~/blender-dl"):
    print("RESULT setup", (r := sh(c))[0], r[1][-200:] if r[0] else "", flush=True)
exe = next(p for p in glob.glob(home + "/blender/**/blender", recursive=True) if os.path.isfile(p))
os.makedirs(home + "/shim", exist_ok=True)
with open(home + "/shim/blender", "w") as f: f.write(f'#!/bin/sh\nif [ "$1" = "--command" ]; then exec "{exe}" "$@"; fi\nexec "{exe}" --gpu-backend opengl "$@"\n')
os.chmod(home + "/shim/blender", 0o755); E["PATH"] = home + "/shim:" + E["PATH"]
for c in (f"python tools/ci/install_deps.py --blender-exe {exe}", "python tests_ui/hs_ui.py build"):
    print("RESULT setup", (r := sh(c))[0], r[1][-300:] if r[0] else "", flush=True)
CR = "/tmp/object.crash.txt"
for i in range(int(sys.argv[2])):
    for p in ("make", "dies", "check"):
        if os.path.exists(CR): os.remove(CR)
        d = f".tmp/cs{i}"; how = "--fresh" if p == "make" else f"--no-install --arg blend={d}/object.blend"
        rc, o = sh(f'xvfb-run -a -s "-screen 0 1600x900x24 +extension GLX" python tests_ui/hs_ui.py run crash_more --blender {V} --out-tag t{i}{p} {how} --geometry 0,0,1600,900 --timeout 300 --arg case=object --arg glob=0 --arg phase={p} --arg dir={d}')
        line = [l for l in o.splitlines() if "crash_more on" in l or "error" in l.lower()][:2]
        print("RESULT", i, p, "exit", rc, line, flush=True)
        if rc or p == "check" and os.path.exists(CR):
            shutil.copytree(f"{W}/.tmp/ui/crash_more/t{i}{p}", f"{OUT}/t{i}{p}", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.png")) if os.path.isdir(f"{W}/.tmp/ui/crash_more/t{i}{p}") else print(o[-600:])
            if os.path.exists(CR): shutil.copy(CR, f"{OUT}/crash{i}{p}.txt")
print("RESULT done", flush=True)
