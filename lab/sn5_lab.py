"""sn_lab.py suite I N | window new|base | new"""
import glob, json, os, shutil, subprocess, sys
W, B, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
what = sys.argv[1]
T = "tests/test_bl_stroke_name.py"


def sh(*a, **k):
    r = subprocess.run(a, capture_output=True, text=True, errors="replace", **k)
    return r.returncode, r.stdout + r.stderr


def test(tree, eng, tag):
    env = dict(os.environ, PYTHONPATH=tree + ":" + eng, HINDSIGHT_VERIFY="1")
    rc, o = sh(sys.executable, "-c", "import sys; sys.path.insert(0, %r); import hindsight; print(hindsight.__file__)" % tree, cwd=tree, env=env)
    print("RESULT", tag, "loads", o.strip()[-90:], flush=True)
    rc, o = sh(sys.executable, "-X", "faulthandler", T, cwd=tree, env=env)
    open(f"{OUT}/{tag}.txt", "w").write(o)
    print("RESULT", tag, "rc", rc, [l[:300] for l in o.splitlines() if l.startswith(("FAIL", "PASS", "OK", "ok", "AssertionError"))], flush=True)
    red = rc == 1 and any(l.startswith("FAIL") for l in o.splitlines())
    print("RESULT", tag, "VERDICT", "GREEN" if rc == 0 else "RED" if red else "BROKEN", flush=True)
    if (tag == "new") != (rc == 0): print(o[-3000:], flush=True)


if what == "suite":
    os.execv(sys.executable, [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "jo_suite.py")] + sys.argv[2:])
elif what == "new":
    test(W, os.environ["HS_ENG"], "new")
    shutil.copy(f"{W}/{T}", f"{B}/{T}")
    test(B, os.environ["HS_BASE_ENG"], "base")
    faults = [(" and datarec._ops_marker() != _OPS_THEN[0]", ""),
              (" and (not stroked or ops[-1].bl_idname in _STROKE_OPS)", ""),
              ("not stroked or ops[-1].bl_idname in _STROKE_OPS", "not stroked"),
              ("        _OPS_THEN[0] = datarec._ops_marker()", "        pass")]
    for k, (a, b) in enumerate(faults):
        tree = f"{os.path.dirname(W)}/fault{k}"
        shutil.copytree(W, tree, ignore=shutil.ignore_patterns(".git"))
        p = tree + "/hindsight/bl/runtime.py"; s = open(p).read()
        assert s.count(a) == 1, a
        open(p, "w").write(s.replace(a, b))
        test(tree, os.environ["HS_ENG"], f"fault{k}")
elif __import__("bpy").app.version[:2] not in ((5, 3), (4, 2)):
    print("RESULT no window on this version")
else:
    tree = W if what == "window" and sys.argv[2] == "new" else B
    if len(sys.argv) > 3: shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), sys.argv[3]), W + "/tests_ui/scenarios/s_stroke_names.py")
    for f in ("tests_ui/scenarios/s_stroke_names.py",):
        if tree != W: shutil.copy(f"{W}/{f}", f"{tree}/{f}")
    import bpy
    ver = "%d.%d" % bpy.app.version[:2]
    print(sh("sudo", "apt-get", "install", "-y", "-q", "xvfb", "xauth", "libglx-mesa0", "imagemagick")[0])
    home = os.path.expanduser("~")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["GITHUB_OUTPUT"] = OUT + "/gh.txt"
    rc, o = sh(sys.executable, "tools/ci/install_blender.py", ver, "--dest", home + "/blender", "--cache", home + "/blender-dl", "--github-output", cwd=tree, env=env)
    print("install", rc, o[-300:])
    exe = [l.split("=", 1)[1].strip() for l in open(env["GITHUB_OUTPUT"]) if l.startswith("exe=")][-1]
    rc, o = sh(sys.executable, "tools/ci/install_deps.py", "--blender-exe", exe, cwd=tree, env=env); print("deps", rc, o[-200:])
    os.makedirs(home + "/shim", exist_ok=True)
    with open(home + "/shim/blender", "w") as f:
        f.write(f'#!/bin/sh\nif [ "${{1:-}}" = "--command" ]; then exec "{exe}" "$@"; fi\nexec "{exe}" --gpu-backend opengl "$@"\n')
    os.chmod(home + "/shim/blender", 0o755)
    env.update(PATH=home + "/shim:" + env["PATH"], LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe",
               MESA_GL_VERSION_OVERRIDE="4.5", MESA_GLSL_VERSION_OVERRIDE="450", HS_UI_XSHOT="1")
    rc, o = sh(sys.executable, "tests_ui/hs_ui.py", "build", cwd=tree, env=env); print("build", rc, o[-300:])
    rc, o = sh("xvfb-run", "-a", "-s", "-screen 0 1600x900x24 +extension GLX", sys.executable, "tests_ui/hs_ui.py", "run", "stroke_names",
               "--blender", ver, "--fresh", "--geometry", "0,0,1600,900", "--timeout", "900", cwd=tree, env=env)
    print("RESULT tree", tree, "rc", rc, o[-2500:] if rc > 1 else "")
    for p in glob.glob(tree + "/.tmp/ui/stroke_names/*/*"):
        if os.path.isfile(p): shutil.copy(p, OUT)
    r = json.load(open(OUT + "/result.json"))
    print("RESULT product", tree, sh("git", "rev-parse", "HEAD", cwd=tree)[1].strip())
    for c in r["checks"]: print("RESULT", "ok " if c["ok"] else "RED", c["name"], "" if c["ok"] else c["detail"][:230])
    for k, v in r["notes"].items(): print("RESULT note", k, str(v)[:1500])
    print("RESULT error", str(r.get("error"))[-800:])
