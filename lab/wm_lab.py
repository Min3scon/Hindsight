"""wm_lab.py ours|modal|base strokes|drags N: the traced play addon_modal in the real window, N times in one Blender. Only RESULT lines count."""
import glob, os, subprocess, sys
import importlib.metadata as M
E, HERE, home = os.environ, os.path.dirname(os.path.abspath(__file__)), os.path.expanduser("~")
tree, play, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
MODAL = "54f8def232ed489c575199c262370064339f5cf2"
P = E["HS_BASE"] if tree == "base" else E["HS_W"]
v = M.version("bpy")
v = "5.1.2" if v.startswith("5.1") else ".".join(v.split(".")[:2])
if v == "5.3":
    n = max(1, n // 2)
sh = lambda c, cwd=None: subprocess.run(["bash", "-c", c], cwd=cwd, capture_output=True, text=True, errors="replace")
if tree == "modal":
    r = sh(f"git fetch -q --depth 1 https://github.com/Min3scon/Hindsight.git {MODAL} && git checkout -q -f {MODAL}", P)
    if r.returncode:
        print("RESULT win BROKEN no tree", r.stderr[-300:], flush=True); sys.exit(1)
head = sh("git rev-parse --short=8 HEAD; python -c 'import hashlib;print(hashlib.sha1(open(\"hindsight/bl/datarec.py\",\"rb\").read()).hexdigest()[:10])'", P).stdout.split()
print("RESULT", v, tree, "TREE", head, flush=True)
r = subprocess.run([sys.executable, HERE + "/wm_patch.py", P], capture_output=True, text=True)
print("RESULT", v, tree, "PATCH", (r.stdout + r.stderr)[-300:].strip(), flush=True)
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
         MESA_GLSL_VERSION_OVERRIDE="450", HS_UI_XSHOT="1", BROWSER="true", HINDSIGHT_VERIFY="1")
E.pop("PYTHONPATH", None)
word = " ".join(["none"] * n)
E.update(HS_MODAL_KINDS=word if play == "strokes" else "none", HS_MODAL_TOOLS="drag_undo drag_calls", WM_DRAGS="" if play == "strokes" else word)
log = sh(f'python tools/ci/install_deps.py --blender-exe "{exe}" && python tests_ui/hs_ui.py build && xvfb-run -a -s "-screen 0 1600x900x24 +extension GLX" '
         f"python tests_ui/hs_ui.py run addon_modal --blender {v} --fresh --geometry 0,0,1600,900 --timeout 1400", P)
ps = glob.glob(P + "/.tmp/**/lines.txt", recursive=True)
lines = open(ps[0], encoding="utf-8").read().splitlines() if ps else []
print("RESULT", v, tree, "FAILS", [l.strip()[:200] for l in log.stdout.splitlines() if "FAIL" in l or l.strip().startswith("x ")][:20], flush=True)
for l in lines:
    print("RESULT", v, tree, l, flush=True)
if not lines or lines[-1] != "WIN END":
    print("RESULT win BROKEN", v, tree, (log.stdout + log.stderr)[-900:], flush=True)
    for c in glob.glob(P + "/.tmp/**/addon_modal/**/console.log", recursive=True):
        print("RESULT console", open(c, errors="replace").read()[-1500:], flush=True)
