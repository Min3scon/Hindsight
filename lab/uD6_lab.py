"""uD2_lab.py price N | acts | evp A B | six : see handoff.md. Only RESULT lines count."""
import glob, os, shutil, statistics, subprocess, sys, time
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
T = {"base": (E["HS_BASE"], E["HS_BASE_ENG"]), "cure": (E["HS_W"], E["HS_ENG"])}
mode, *a = sys.argv[1:]


def run(w, *cmd, prev=False, t=1500):
    env = dict(E, PYTHONPATH=os.pathsep.join((*T[w], HERE)), BROWSER="true", **({"HS_PREVIEWS": "1"} if prev else {}))
    r = subprocess.run([sys.executable, *cmd], env=env, cwd=T[w][0], capture_output=True, text=True, errors="replace", timeout=t)
    return r.returncode, r.stdout + r.stderr


if mode == "one":
    W, N = a[0], int(a[1])
    sys.path[:0] = [W]
    import bpy, hindsight, tests
    tests.__path__.append(E["HS_W"] + "/tests")     # the base has no such file
    import tests.test_bl_script_scenes as S
    from hindsight.bl import datarec
    assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(W)), hindsight.__file__
    S.start()
    D = bpy.data
    for i in range(500):
        D.scenes[0].collection.objects.link(D.objects.new("X%d" % i, D.objects["O"].data))
    for i in range(N - 1):
        D.scenes.new("S%d" % i)
    S.L.track_all(); datarec.finish_operation("many"); S.look()
    for i in range(500):
        D.objects["X%d" % i].location.x = 1.0
    datarec.finish_operation("all"); S.look()
    was, tick, undo = S.steps(), [], []
    for i in range(400):
        t = time.perf_counter(); datarec.tick(); tick.append((time.perf_counter() - t) * 1000)
    for i in range(25):
        t = time.perf_counter(); datarec.on_undo("undo"); undo.append((time.perf_counter() - t) * 1000)
    assert S.steps() == was, "steps made or cut"
    print("ONE", statistics.median(tick), statistics.median(undo), len(D.scenes), len(S.runtime.reg().histories), flush=True)
    os._exit(0)
elif mode == "price":
    for n in a:
        got = {"base": [], "cure": []}
        for i in range(5):
            for w in T:
                o = run(w, os.path.abspath(__file__), "one", T[w][0], n)[1]
                v = [l.split()[1:] for l in o.splitlines() if l.startswith("ONE")]
                if not v:
                    print("RESULT price BROKEN", w, n, o[-700:], flush=True); sys.exit(1)
                got[w].append([float(x) for x in v[0]])
        m = {w: [round(statistics.median(x[k] for x in v), 4) for k in range(4)] for w, v in got.items()}
        print("RESULT price scenes", n, "[tick ms, undo ms, scenes, histories]", m, "more: tick", round(m["cure"][0] - m["base"][0], 4),
              "undo", round(m["cure"][1] - m["base"][1], 3), flush=True)
elif mode == "acts":
    for act in ("972", "1040"):
        for i in range(5):
            for w in ("cure", "base") if i == 0 else ("cure",):
                rc, o = run(w, HERE + "/undoD_acts.py", act, prev=True)
                print("RESULT act", act, i, w, rc, [l[:200] for l in o.splitlines() if l.startswith(("PASS", "FAIL", "PRODUCT", "AssertionError"))], flush=True)
elif mode == "evp":
    r = subprocess.run([sys.executable, HERE + "/rs5_lab.py", "evp", *a], capture_output=True, text=True, errors="replace")
    print(r.stdout, r.stderr[-1500:], flush=True)
elif mode == "suite":
    sys.argv[1:] = a
    exec(open(HERE + "/undoD_lab.py").read())
elif mode == "file":
    rc, o = run("cure", T["cure"][0] + "/tests/test_bl_script_scenes.py", prev=True)
    print("RESULT file previews", __import__("importlib.metadata").metadata.version("bpy"), "rc", rc, o.count("PASS "), "PASS", [x[:200] for x in o.splitlines() if x.startswith("FAIL")], flush=True)
elif mode == "six":
    import importlib.metadata as M
    v = M.version("bpy"); v = "5.1.2" if v.startswith("5.1") else ".".join(v.split(".")[:2])
    if v not in ("5.3", "4.2", "5.1.2"):
        sys.exit()
    home = os.path.expanduser("~")
    sh = lambda c, cwd=None: subprocess.run(["bash", "-c", c], cwd=cwd, capture_output=True, text=True, errors="replace")
    P = T["cure"][0]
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
    for play, w in [(p, w) for p in a for w in T]:
        tree = T[w][0]
        open(tree + '/play.txt', 'w').write(play)
        if os.path.exists(tree + '/win.txt'): os.remove(tree + '/win.txt')
        shutil.copy(HERE + "/s_new_scene.py", tree + "/tests_ui/scenarios/")
        log = sh(f'python tools/ci/install_deps.py --blender-exe "{exe}" && python tests_ui/hs_ui.py build && xvfb-run -a -s "-screen 0 1600x900x24 +extension GLX" '
                 f"python tests_ui/hs_ui.py run new_scene --blender {v} --fresh --geometry 0,0,1600,900 --timeout 600", tree)
        p = tree + "/win.txt"
        lines = open(p, encoding="utf-8").read().splitlines() if os.path.exists(p) else []
        for l in lines:
            print("RESULT", v, w, play, l, flush=True)
        if not lines or lines[-1] != "WIN END":
            print("RESULT win BROKEN", v, w, play, (log.stdout + log.stderr)[-900:], flush=True)
            for c in glob.glob(tree + "/**/new_scene/**/console.log", recursive=True):
                print("RESULT console", open(c, errors="replace").read()[-1500:], flush=True)
