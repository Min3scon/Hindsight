"""ms6_lab.py files | next | 1107 | beta2 (the lab). Every child prints the tree it really loaded.
files: the new test file on HS_W, two hash seeds. next: a packed picture on 53dbe775, HS_BASE and HS_W, without and with previews.
1107: three plays on HS_BASE and on HS_W. beta2: a file saved by beta 2 opened by HS_W."""
import json, os, re, shutil, subprocess, sys, tempfile
ME, HERE = os.path.abspath(__file__), os.path.dirname(os.path.abspath(__file__))
W, B, ENG, BENG = (os.environ.get(k) for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG"))
T = "tests/test_bl_mid_save_texture.py"
URL = "https://github.com/Min3scon/Hindsight"


def tree(commit):
    d = tempfile.mkdtemp()
    for c in (["init", "-q", d], ["-C", d, "fetch", "-q", "--depth", "1", URL, commit], ["-C", d, "checkout", "-q", "FETCH_HEAD"]):
        subprocess.run(["git", *c], check=True)
    return d


def run(cmd, t, eng, seed):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([t, eng]), PYTHONHASHSEED=str(seed))
    q = subprocess.run([sys.executable, *cmd], env=env, cwd=tempfile.mkdtemp(), capture_output=True, text=True, errors="replace", timeout=900)
    r = [l for l in (q.stdout + q.stderr).splitlines() if l.startswith("RESULT")]
    return r or ["RESULT DIED " + str(cmd[1:]) + (q.stdout + q.stderr)[-500:].replace("\n", " ~ ")]


def packed(prev):
    import tests.test_bl_mid_save_texture as M
    import hindsight
    if prev == "quiet":
        M.pictures = lambda drawn=False: None
    for seed in (0, 7):
        for p in (True, False):
            bad = {at: sorted({f[0] for f in r}) for at in range(6) if (r := M.case(packed=p, use="fake", at=at, seed=seed))}
            print("RESULT", os.path.dirname(hindsight.__file__)[-22:], "previews" if prev != "quiet" else "no previews", "packed" if p else "from a file", "seed", seed, "RED" if bad else "green", bad, flush=True)
    M.H.finish()


def beta(phase, folder):
    import bpy, hindsight
    import tests.harness as H
    from tests import t1_gate_lib as L
    from hindsight.bl import datarec, persistence, prefs, runtime
    D, C = bpy.data, bpy.context

    def look():
        for _ in range(4):
            C.view_layer.update(); runtime._tick_once(); datarec.tick()

    def pictures():
        for c in (D.textures, D.images, D.materials):
            for x in c:
                if not x.name.startswith("."): x.preview_ensure()
        for x in D.textures:
            if not x.name.startswith("."): x.asset_generate_preview()

    def steps():
        return {f"{h.uid}/{e.seq}": str(e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}

    def shown():
        return [round(D.objects["O"].location.x, 3), sorted((t.name, t.image.name if t.image else None, round(t.contrast, 2)) for t in D.textures if not t.name.startswith(".")),
                sorted((i.name, i.packed_file is not None, round(sum(i.pixels), 1)) for i in D.images if i.size[0] and not i.name.startswith("."))]

    def places():
        n, out = runtime.scrub_info(C)["len"], {}
        for p in (*range(n, -1, -1), *range(n + 1)):
            runtime.global_goto(C, p); look(); pictures(); look(); out[p] = shown()
        return out
    H.fresh()
    if hasattr(persistence, "READ_S"): persistence.READ_S = 10
    if hasattr(prefs, "FORCE"): prefs.FORCE["record_scope"] = "EVERYTHING"
    if phase.startswith("build"):
        D.objects.new("O", D.meshes.new("M")); C.scene.collection.objects.link(D.objects["O"])
        PL = os.environ.get("HS_PLAIN")
        if not PL: t = D.textures.new("Tex", "IMAGE"); i = D.images.new("Pic", 4, 4); i.pixels = [.5, .25, .75, 1] * 16; i.pack()
        if not PL: t.image = i; t.use_fake_user = True
        L.track_all(); datarec.finish_operation("start"); look(); pictures(); look()
        C.scene.hindsight.use_global = True

        def move(): D.objects["O"].location.x += 1
        def contrast(): t.contrast = 3
        for f in (move, move, move) if PL else (move, contrast, move, move):
            f(); D.objects["O"].update_tag(); C.view_layer.update(); datarec.finish_operation("act"); look(); pictures(); look()
        was = places()
        if phase == "build-mid":
            runtime.global_goto(C, 2); look(); pictures(); look()
        a = steps()
        bpy.ops.wm.save_as_mainfile(filepath=folder + "/a.blend"); look()
        json.dump([a, steps(), was, [runtime.scrub_info(C)[k] for k in ("pos", "len")]], open(folder + "/b.json", "w"))
        print("RESULT built by", hindsight.__file__[-60:], "steps", len(a), "after the save", len(steps()), flush=True)
    else:
        before, a, was, pl = json.load(open(folder + "/b.json"))
        bpy.ops.wm.open_mainfile(filepath=folder + "/a.blend"); look(); pictures(); look()
        b, at = steps(), [runtime.scrub_info(C)[k] for k in ("pos", "len")]
        now = {str(k): json.loads(json.dumps(v)) for k, v in places().items()}
        c = steps()
        rec = [(e.meta.get("label"), [(x.adapter, [str(k)[:34] for k in x.changes][:5], len(x.changes)) for x in h.step(n).records]) for h in runtime.reg().histories.values() for n, e in enumerate(h.entries) if f"{h.uid}/{e.seq}" not in a and h.step(n)]
        D.objects["O"].location.x += 1; D.objects["O"].update_tag(); C.view_layer.update(); datarec.finish_operation("act"); look()
        print("RESULT beta 2's file opened by", hindsight.__file__[-60:], "| place", pl, at, "| made", rec, "gone", {k: v for k, v in a.items() if k not in b},
              "| the walk made or took", sorted({*b} ^ {*c}), "| wrong places", {k: (v, now.get(k)) for k, v in was.items() if now.get(k) != v}, "| then a move", len(c), len(steps()), flush=True)
    H.finish()


import bpy
mode, V = sys.argv[1], bpy.app.version_string
if mode == "child-packed": packed(sys.argv[2])
elif mode == "child-beta": beta(*sys.argv[2:4])
else:
    if mode == "files":
        for seed in (987, 4242):
            env = dict(os.environ, PYTHONPATH=os.pathsep.join([W, ENG]), PYTHONHASHSEED=str(seed))
            q = subprocess.run([sys.executable, W + "/" + T], env=env, cwd=W, capture_output=True, text=True, errors="replace")
            o = q.stdout + q.stderr
            open(f"{os.environ['HS_OUT']}/files-{seed}.txt", "w", encoding="utf-8").write(o)
            print("RESULT test file, hash seed", seed, [l.strip()[:170] for l in o.splitlines() if re.match(r"\s*(ok|FAIL|PASS|passed|\d+ passed)", l)] or o[-400:], flush=True)
    if mode == "rest" and 0:
        N = tree("53dbe7758e1bde1c26d935edae972b619155e485")
        for t, e in ((N, ENG), (B, BENG), (W, ENG)):
            if t != W: shutil.copy(f"{W}/{T}", f"{t}/{T}")
            if not os.path.exists(t + "/tests/test_bl_evening_rest.py"): shutil.copy(f"{W}/tests/test_bl_evening_rest.py", t + "/tests/")
            for prev in ("quiet", "drawn"):
                print("RESULT tree", {N: "53dbe775", B: "bd63d2a9", W: "the cure"}[t], *run([ME, "child-packed", prev], t, e, 611), sep="\n", flush=True)
    if mode == "rest" and 0:
        for k in range(3):
            for t, e in ((B, BENG), (W, ENG)):
                print(*run([HERE + "/ms5_1107.py", "drawn"], t, e, 101 + 37 * k), sep="\n", flush=True)
                print(*run([HERE + "/ms5_1107.py", "plain"], t, e, 101 + 37 * k), sep="\n", flush=True)
    if mode == "rest":
        b2, eng2 = tree("e6a8248079c736a24017e444e4302c1b051ae57d"), tempfile.mkdtemp()     # (beta 2 has no engine of its own)
        N = tree("53dbe7758e1bde1c26d935edae972b619155e485")
        for plain in ("", "1"):
            os.environ["HS_PLAIN"] = plain
            f = tempfile.mkdtemp()
            print("RESULT == plain" if plain else "RESULT == texture", *run([ME, "child-beta", "build-mid", f], b2, eng2, 71)[-1:], sep="\n", flush=True)
            for name, t, e in (("bd63d2a9", B, BENG), ("53dbe775", N, ENG), ("cure", W, ENG)):
                print("RESULT", name, *(l[l.find("| place"):] for l in run([ME, "child-beta", "open", f], t, e, 72)), flush=True)
