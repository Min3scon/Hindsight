"""window new|base | six SEED ; last line END"""
import glob, json, os, shutil, subprocess, sys
E = os.environ; W, B, OUT = E["HS_W"], E["HS_BASE"], E["HS_OUT"]; HERE = os.path.dirname(os.path.abspath(__file__))
import bpy
ver3 = "%d.%d.%d" % bpy.app.version; ver = ver3.rsplit(".", 1)[0]


def sh(*a, **k):
    r = subprocess.run(a, capture_output=True, text=True, errors="replace", timeout=1500, **k)
    return r.returncode, r.stdout + r.stderr


if sys.argv[1] == "six":
    for f in ("test_bl_typed_idle.py", "test_bl_evening_rest.py", "test_bl_group_copied.py", "test_bl_slider_rule.py"):
        rc, o = sh(sys.executable, "tests/" + f, cwd=W, env=dict(E, PYTHONPATH=W + os.pathsep + E["HS_ENG"], PYTHONHASHSEED=sys.argv[2]))
        print("RESULT six", ver3, sys.argv[2], f, rc, [x[:300] for x in o.splitlines() if x.startswith("FAIL") or "Assertion" in x][:3], flush=True)
elif sys.argv[1] == "suite" and ver not in ("5.3", "4.2"): pass
elif sys.argv[1] == "suite":
    for f in sorted(glob.glob(W + "/tests/test_bl_*.py"))[int(sys.argv[2])::6]:
        try: rc, o = sh(sys.executable, f, cwd=W, env=dict(E, PYTHONPATH=W + os.pathsep + E["HS_ENG"]))
        except subprocess.TimeoutExpired: rc, o = "TIMEOUT", ""
        if rc: print("RESULT suite", ver3, os.path.basename(f), rc, [x[:300] for x in o.splitlines() if x.startswith("FAIL") or "Error" in x][:4], flush=True)
elif sys.argv[1] == "price" and ver != "5.3": pass
elif sys.argv[1] == "price":
    trees = [(B, "HS_BASE_ENG"), (W, "HS_ENG")]
    for sha in ("f60af44dcaa5dfe30c848bb8f73cd24ee05d9c28", "c8fdaf070aa384c47a71a3e17d2c4d43e65d3fff"):
        t = os.path.abspath("t" + sha[:8]); print(sh("git", "fetch", "-q", "--depth", "1", "origin", sha, cwd=W), sh("git", "worktree", "add", "--detach", t, sha, cwd=W)[0]); trees.append((t, "HS_ENG"))
    for k in range(5):
        for n in (("5000", "hidden"), ("200", "seen")):
            for t, e in trees:
                rc, o = sh(sys.executable, HERE + "/typed11_price.py", *n, cwd=t, env=dict(E, PYTHONPATH=t + os.pathsep + E[e]))
                print(*[x for x in o.splitlines() if x.startswith("RESULT")] or [o[-500:]], sep="\n", flush=True)
elif ver in ("5.3", "4.2", "5.1"):
    tree = W if sys.argv[2] == "new" else B
    shutil.copy(HERE + "/s_typed_hidden.py", tree + "/tests_ui/scenarios/s_typed_hidden.py")
    sh("sudo", "apt-get", "install", "-y", "-q", "xvfb", "xauth", "libglx-mesa0", "imagemagick")
    home = os.path.expanduser("~")
    env = {k: v for k, v in E.items() if k != "PYTHONPATH"}
    env["GITHUB_OUTPUT"] = OUT + "/gh.txt"
    for want in ((ver3, ver) if ver == "5.1" else (ver,)):
        rc, o = sh(sys.executable, "tools/ci/install_blender.py", want, "--dest", home + "/blender", "--cache", home + "/blender-dl", "--github-output", cwd=tree, env=env)
        print("install", want, rc, o[-200:])
        if rc == 0: break
    exe = [l.split("=", 1)[1].strip() for l in open(env["GITHUB_OUTPUT"]) if l.startswith("exe=")][-1]
    print("RESULT program", sh(exe, "--version")[1].splitlines()[0])
    rc, o = sh(sys.executable, "tools/ci/install_deps.py", "--blender-exe", exe, cwd=tree, env=env); print("deps", rc, o[-200:])
    os.makedirs(home + "/shim", exist_ok=True)
    with open(home + "/shim/blender", "w") as f:
        f.write(f'#!/bin/sh\nif [ "${{1:-}}" = "--command" ]; then exec "{exe}" "$@"; fi\nexec "{exe}" --gpu-backend opengl "$@"\n')
    os.chmod(home + "/shim/blender", 0o755)
    env.update(PATH=home + "/shim:" + env["PATH"], LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe",
               MESA_GL_VERSION_OVERRIDE="4.5", MESA_GLSL_VERSION_OVERRIDE="450", HS_UI_XSHOT="1")
    rc, o = sh(sys.executable, "tests_ui/hs_ui.py", "build", cwd=tree, env=env); print("build", rc, o[-300:])
    rc, o = sh("xvfb-run", "-a", "-s", "-screen 0 1600x900x24 +extension GLX", sys.executable, "tests_ui/hs_ui.py", "run", "typed_hidden",
               "--blender", want, "--fresh", "--geometry", "0,0,1600,900", "--timeout", "900", cwd=tree, env=env)
    print("RESULT tree", sys.argv[2], sh("git", "rev-parse", "HEAD", cwd=tree)[1].strip(), "rc", rc, o[-1500:] if rc > 1 else "")
    for p in glob.glob(tree + "/.tmp/ui/typed_hidden/*/*") + glob.glob(tree + "/.tmp/ui/typed_hidden/*/shots/*"):
        if os.path.isfile(p): shutil.copy(p, OUT)
    r = json.load(open(OUT + "/result.json"))
    for c in r["checks"]: print("RESULT", "ok " if c["ok"] else "RED", c["name"], "" if c["ok"] else c["detail"][:330])
    for k, v in r["notes"].items(): print("RESULT note", k, str(v)[:2500])
    print("RESULT error", str(r.get("error"))[-600:])
print("END", flush=True)
