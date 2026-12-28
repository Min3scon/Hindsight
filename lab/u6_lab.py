# u6_lab.py MODE ARG: suite k/n | suitep k/n | open x | plays a,b | win old-new-way,...
import subprocess, sys, os
mode, arg = sys.argv[1:3]
here = os.path.dirname(os.path.abspath(__file__))
if mode.startswith("suite"):
    sys.exit(subprocess.run([sys.executable, here + "/upda_suite_" + ("p" if mode == "suitep" else "n") + ".py", arg]).returncode)
if mode == "open":
    for tree, eng in (("HS_W", "HS_ENG"), ("HS_BASE", "HS_BASE_ENG")):
        T = os.environ[tree]
        if tree == "HS_BASE":
            import shutil
            shutil.copy(os.environ["HS_W"] + "/tests/test_bl_update_open.py", T + "/tests/")
        r = subprocess.run([sys.executable, T + "/tests/test_bl_update_open.py"], cwd=T, env=dict(os.environ, PYTHONPATH=T + ":" + os.environ[eng], HINDSIGHT_VERIFY="1"), capture_output=True, text=True, errors="replace")
        o = (r.stdout + r.stderr).splitlines()
        print("RESULT open", tree, "rc", r.returncode, "pass", sum("PASS " in x for x in o), "fail", [x[:140] for x in o if "FAIL " in x], flush=True)
    sys.exit(0)
# upd5_lab.py : the update in a real window (tests_ui s_update_open): two old versions, the cure and the base as the new one
import glob, importlib.metadata as M, os, shutil, subprocess, sys
E, HERE, P, home = os.environ, os.path.dirname(os.path.abspath(__file__)), os.environ["HS_W"], os.path.expanduser("~")
v = M.version("bpy"); v = v if v.startswith("5.1.") else ".".join(v.split(".")[:2])
OLD = {"beta2": "e6a8248079c736a24017e444e4302c1b051ae57d", "base": "bd63d2a904b12e1a22dbe6c9263dc3b62904e39d"}
sh = lambda c: subprocess.run(["bash", "-c", c], cwd=P, capture_output=True, text=True, errors="replace")
sh("sudo apt-get install -y -q xvfb xauth libglx-mesa0 mesa-utils imagemagick")
E["GITHUB_OUTPUT"] = home + "/gh.txt"
r = sh(f"python tools/ci/install_blender.py {v} --dest ~/blender --cache ~/blender-dl --github-output")
exe = [l[4:].strip() for l in open(home + "/gh.txt") if l.startswith("exe=")] if os.path.exists(home + "/gh.txt") else []
if not exe: sys.exit("RESULT BROKEN no Blender " + (r.stdout + r.stderr)[-600:])
os.makedirs(home + "/shim", exist_ok=True)
with open(home + "/shim/blender", "w") as f:
    f.write('#!/bin/sh\nif [ "$1" = "--command" ]; then exec "%s" "$@"; fi\nexec "%s" --gpu-backend opengl "$@"\n' % (exe[0], exe[0]))
os.chmod(home + "/shim/blender", 0o755)
E.update(PATH=home + "/shim:" + E["PATH"], LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe", MESA_GL_VERSION_OVERRIDE="4.5",
         MESA_GLSL_VERSION_OVERRIDE="450", HS_UI_XSHOT="1", BROWSER="true")
E.pop("PYTHONPATH", None)
if mode == "win" and v not in ("4.2", "5.1.2", "5.3"): sys.exit("RESULT not on this version")
shutil.copy(HERE + "/s_update_open.py", P + "/tests_ui/scenarios/")
print(sh(f'python tools/ci/install_deps.py --blender-exe "{exe[0]}"').returncode, flush=True)
Z = {k: f"{home}/{k}.zip" for k in ("beta2", "base", "cure")}
for k, c in {**OLD, "cure": "HEAD"}.items():
    r = sh(("" if c == "HEAD" else f"git fetch -q --depth 1 origin {c} && ") + f"python tests_ui/hs_ui.py build-ref {c} {Z[k]}")
    print("RESULT zip", k, c, os.path.exists(Z[k]), "" if os.path.exists(Z[k]) else (r.stdout + r.stderr)[-500:], flush=True)
if mode == "plays":
    for k in Z: shutil.copy(Z[k], HERE)
    for f in ("u3_in.py", "u3_dr.py", "uatk_in.py", "upd4_inb.py", "upd2_inb.py"):
        x = open(HERE + "/" + f, encoding="utf-8").read()
        open(HERE + "/" + f, "w", encoding="utf-8").write(x.replace("LABDIR", HERE).replace("LABEXE", exe[0]))
    subprocess.run([sys.executable, HERE + "/u3_dr.py", v, arg], stderr=subprocess.STDOUT)
    sys.exit(print("RESULT END plays", flush=True))
red = 0
for old, new, way in [x.split("-") for x in arg.split(",")]:
    tag = f"{old}-{new}-{way}"
    log = sh(f'xvfb-run -a -s "-screen 0 1600x900x24 +extension GLX" python tests_ui/hs_ui.py run update_open --blender {v} --fresh --zip {Z[old]} '
             f"--arg new={Z.get(new, new)} --arg way={way} --geometry 0,0,1600,900 --timeout 420 --out-tag {tag}")
    d = P + "/.tmp/ui/update_open/" + tag       # ** never enters a folder with a dot
    d = d if os.path.isdir(d) else ""
    print("RESULT", v, tag, (log.stdout + log.stderr)[-1500:].strip(), flush=True)
    if d:
        shutil.copytree(d, E["HS_OUT"] + "/" + tag)
        text = open(d + "/console.log", errors="replace").read()
        print(*["RESULT " + l[:900] for l in text.splitlines() if "UPDATE OUTCOME" in l] or ["RESULT console " + text[-1200:]], sep="\n", flush=True)
    red += log.returncode != 0
print("RESULT END red runs", red, flush=True)
