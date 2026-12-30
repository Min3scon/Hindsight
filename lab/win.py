"""Window scenarios of HS_W in a real Blender under Xvfb. args: ours|main CASE[,CASE]"""
import os, shutil, subprocess, sys
WHO, CASES = sys.argv[1], sys.argv[2].split(",")      # CASE = kind:case+case[:glob]
W, OUT = os.environ["HS_W" if WHO == "ours" else "HS_BASE"], os.environ["HS_OUT"]
FAULT = ""
V = os.environ["HS_VERSION"] if "HS_VERSION" in os.environ else ".".join(__import__("bpy").app.version_string.split(".")[:2])
env = dict(os.environ, LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe", MESA_GL_VERSION_OVERRIDE="4.5",
           MESA_GLSL_VERSION_OVERRIDE="450", HS_UI_XSHOT="1")
env.pop("PYTHONPATH", None)
HOME = os.path.expanduser("~")


def sh(*a, must=True, **k):
    r = subprocess.run(a, cwd=W, env=env, **k)
    if must and r.returncode: sys.exit(f"{a[:4]} ended with {r.returncode}")
    return r.returncode


sh("sudo", "apt-get", "install", "-y", "-q", "xvfb", "xauth", "libglx-mesa0", "mesa-utils", "imagemagick", stdout=subprocess.DEVNULL)
sh(sys.executable, "tools/ci/install_blender.py", V, "--dest", HOME + "/blender", "--cache", HOME + "/blender-dl")
exe = subprocess.run(["find", HOME + "/blender", "-type", "f", "-name", "blender", "-perm", "-u+x"], capture_output=True, text=True).stdout.split()[0]
print("EXE", V, exe)
sh(sys.executable, "tools/ci/install_deps.py", "--blender-exe", exe)
os.makedirs(HOME + "/shim", exist_ok=True)
with open(HOME + "/shim/blender", "w") as f:
    f.write(f'#!/bin/sh\nif [ "${{1:-}}" = "--command" ]; then exec "{exe}" "$@"; fi\nexec "{exe}" --gpu-backend opengl "$@"\n')
os.chmod(HOME + "/shim/blender", 0o755)
env["PATH"] = HOME + "/shim:" + env["PATH"]
if FAULT:
    import faults
    faults.put(W, FAULT)
import glob
for q in glob.glob(os.path.dirname(os.path.abspath(__file__)) + "/s_*.py"): shutil.copy(q, W + "/tests_ui/scenarios/")
sh(sys.executable, "tests_ui/hs_ui.py", "build")
import glob, re
TAG = lambda c: re.sub("[^a-z0-9]", "", c)
for case in CASES:
    sh("xvfb-run", "-a", "-s", "-screen 0 1600x900x24 +extension GLX", sys.executable, "tests_ui/hs_ui.py", "run", case.split(":")[1] if case.startswith("x:") else "multires_undo"      # "x:NAME[:case]"
       , "--blender", V,
       "--fresh", "--geometry", "0,0,1600,900", "--timeout", "900", "--out-tag", V + "_" + TAG(case), "--arg", "kind=" + case.split(":")[0], "--arg", "case=" + case.split(":")[2 if case.startswith("x:") and case.count(":") > 1 else 1], "--arg", "glob=" + (case.split(":") + ["0", "0"])[3 if case.startswith("x:") else 2], must=False)
    for f in glob.glob(W + "/.tmp/ui/**/console.log", recursive=True):
        if TAG(case) not in re.split("[_/]", f.replace("\\", "/")): continue
        t = open(f, encoding="utf-8", errors="replace").read()
        print("WIN", WHO, case, "broadcast", len(re.findall("operands could not", t)), "off", len(re.findall("switched off for this", t)), "tracebacks", t.count("Traceback"))
        print("\n".join("WIN " + WHO + " " + x for x in t.splitlines() if x.startswith(("MU ", "PB")) or "type=" in x and "name=" in x or "PASS" in x or "FAIL" in x))
        if "Traceback" in t or "PASS" not in t: print("WIN END", t[t.find("Traceback"):][:900] if "Traceback" in t else t[-700:])
shutil.copytree(W + "/.tmp/ui", OUT + "/ui", dirs_exist_ok=True)
