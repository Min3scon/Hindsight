"""c501_loop.py w|l ARM: crash_more object, the file of the killed Blender 5.0.1 opened again and again until the time is up.
ARM plain = as the job; fast = Python hands its lock over every 10 us (makes the race likelier, changes no step);
nopack = fast, and the packer thread is never started (the step is packed at once on the main thread)."""
import glob, os, re, shutil, subprocess, sys, time
T0 = time.time()
W, OUT, V = os.environ["HS_BASE" if sys.argv[1] == "l" else "HS_W"], os.environ["HS_OUT"], "5.0.1"; ARM = sys.argv[2]
E = dict(os.environ, LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe", MESA_GL_VERSION_OVERRIDE="4.5", MESA_GLSL_VERSION_OVERRIDE="450", HS_UI_XSHOT="1", HINDSIGHT_VERIFY="1")
E.pop("PYTHONPATH", None); home = os.path.expanduser("~")
def sh(c):
    r = subprocess.run(["bash", "-c", c], cwd=W, env=E, capture_output=True, text=True, errors="replace"); return r.returncode, r.stdout + r.stderr
def setup(c):
    rc, o = sh(c); print("RESULT setup", rc, o[-300:] if rc else "", flush=True)
drv = W + "/tests_ui/bl_driver.py"; s = open(drv, encoding="utf-8").read()
fut = s.rfind("from __future__"); at = s.index("\nimport ", max(fut, 0)) + 1
add = "import faulthandler, sys as _s; faulthandler.enable(all_threads=True)\n" + ("" if ARM == "plain" else "_s.setswitchinterval(1e-5)\n")
open(drv, "w", encoding="utf-8").write(s[:at] + add + s[at:])
if ARM == "nopack":
    p = W + "/hindsight/core/store.py"; s = open(p, encoding="utf-8").read(); n = s.count("        self._thread.start()\n")
    open(p, "w", encoding="utf-8").write(s.replace("        self._thread.start()\n", "")); print("RESULT packer starts removed", n, flush=True)
print("RESULT tree", sys.argv[1], ARM, sh("git rev-parse HEAD")[1].strip(), flush=True)
setup("sudo apt-get install -y -q xvfb xauth mesa-utils imagemagick libglx-mesa0")
setup(f"python tools/ci/install_blender.py {V} --dest ~/blender --cache ~/blender-dl")
exe = next(p for p in glob.glob(home + "/blender/**/blender", recursive=True) if os.path.isfile(p))
os.makedirs(home + "/shim", exist_ok=True)
with open(home + "/shim/blender", "w") as f: f.write(f'#!/bin/sh\nif [ "$1" = "--command" ]; then exec "{exe}" "$@"; fi\nexec "{exe}" --gpu-backend opengl "$@"\n')
os.chmod(home + "/shim/blender", 0o755); E["PATH"] = home + "/shim:" + E["PATH"]
setup(f"python tools/ci/install_deps.py --blender-exe {exe}"); setup("python tests_ui/hs_ui.py build")
def run(p, tag):
    how = "--fresh" if p == "make" else "--no-install --arg blend=.tmp/cs/object.blend"
    return sh(f'xvfb-run -a -s "-screen 0 1600x900x24 +extension GLX" python tests_ui/hs_ui.py run crash_more --blender {V} --out-tag {tag} {how} --geometry 0,0,1600,900 --timeout 300 --arg case=object --arg glob=0 --arg phase={p} --arg dir=.tmp/cs')
for p in ("make", "dies"): print("RESULT", p, run(p, p)[0], flush=True)
keep = [".tmp/cs", ".tmp/profiles"]
for k in keep: shutil.copytree(f"{W}/{k}", f"{home}/keep/{k}", symlinks=True)
n = died = 0
while time.time() - T0 < 25 * 60:
    for k in keep: shutil.rmtree(f"{W}/{k}"); shutil.copytree(f"{home}/keep/{k}", f"{W}/{k}", symlinks=True)
    if os.path.exists("/tmp/object.crash.txt"): os.remove("/tmp/object.crash.txt")
    rc, o = run("check", f"c{n}"); d = f"{W}/.tmp/ui/crash_more/c{n}"; n += 1
    m = re.search(r"exit (\S+)\)", o); code = m[1] if m else "?"
    if rc:
        died += code.startswith("-"); print("RESULT check", n - 1, "exit", code, flush=True)
        if os.path.isdir(d): shutil.copytree(d, f"{OUT}/c{n - 1}", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.png"))
    shutil.rmtree(d, ignore_errors=True)
print("RESULT done", sys.argv[1], ARM, "opened", n, "died", died, flush=True)
