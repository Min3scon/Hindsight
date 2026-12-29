"""ms5_lab.py all: the test file (2 hash seeds), files saved by HS_BASE and beta 2, a change by a script without an undo push seen by the save"""
import json, os, shutil, subprocess, sys, tempfile
ME, HERE = os.path.abspath(__file__), os.path.dirname(os.path.abspath(__file__))
W, B, ENG = (os.environ.get(k) for k in ("HS_W", "HS_BASE", "HS_ENG"))
T = "tests/test_bl_mid_save_texture.py"
EDITS = ("colour", "alpha", "source", "path", "fake", "preview", "contrast")


def child(edit, at):
    import tests.test_bl_mid_save_texture as M
    import bpy, hindsight
    H, D, C = M.H, bpy.data, bpy.context
    H.fresh(); M.seeded(0)
    M.persistence.READ_S = 10
    M.prefs.FORCE["record_scope"] = "EVERYTHING"
    D.objects.new("O", D.meshes.new("M")); C.scene.collection.objects.link(D.objects["O"])
    D.brushes.new("Br").use_fake_user = True
    M.L.track_all(); M.datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    for f in (M.move, M.texture(True, "fake"), M.move, M.move): M.act(f)

    def val():
        i, t = D.images["Pic"], D.textures["Tex"]
        p = t.preview
        return (i.colorspace_settings.name, i.alpha_mode, i.source, os.path.basename(i.filepath), i.use_fake_user, round(t.contrast, 2),
                bool(p and p.is_image_custom))
    if at == "mid": M.goto("global", 3)
    M.look()
    was, had, order = val(), M.steps(), M.place()
    i, t = D.images["Pic"], D.textures["Tex"]
    if edit == "colour": i.colorspace_settings.name = "Non-Color"
    if edit == "alpha": i.alpha_mode = "CHANNEL_PACKED"
    if edit == "source": i.source = "GENERATED"
    if edit == "path": i.filepath = "//other.png"
    if edit == "fake": i.use_fake_user = True
    if edit == "contrast": t.contrast = 3
    if edit == "preview":
        p = t.preview_ensure(); p.image_size, p.image_pixels_float = (4, 4), [0.5] * 64
    now = val()
    bpy.ops.wm.save_as_mainfile(filepath=M.FILE); M.look()
    a, pa = M.steps(), M.place()
    M.reopened()
    b, pb, kept = M.steps(), M.place(), val() == now
    M.goto("global", pb[0] - 1); M.look(); back = val()
    M.goto("global", pb[0]); M.look(); fwd = val()
    M.act(M.move)
    print("RESULT hand", edit, at, "| changed", was != now, "| place", order, pa, pb, "| made", len(a.keys() - had.keys()), "gone", len(had.keys() - a.keys()),
          "| the opening made", len(b.keys() - a.keys()), "gone", len(a.keys() - b.keys()), "| kept", kept, "| one back is before", back == was, "| forward", fwd == now,
          "| then a move", M.place(), "|", "base" if "base" in hindsight.__file__ else "product", flush=True)
    H.finish()


def run(cmd, tree, seed, cwd):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([tree, ENG]), PYTHONHASHSEED=seed)
    q = subprocess.run([sys.executable, *cmd], env=env, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=900)
    return q.stdout + q.stderr


if sys.argv[1] == "child":
    child(*sys.argv[2:4])
else:
    os.environ["HS_ONLY"] = "1"
    print(run([HERE + "/ms4_lab.py", "full"], W, "5", HERE), flush=True)
    print(run([HERE + "/ms4_lab.py", "old"], W, "5", HERE), flush=True)
    os.makedirs(B + "/tests", exist_ok=True); shutil.copy(f"{W}/{T}", f"{B}/{T}")
    n = 100
    for edit in EDITS:
        for at in ("end", "mid"):
            for tree in (W, B):
                n += 1
                d = tempfile.mkdtemp()
                shutil.copy(ME, d + "/ms5_lab.py")
                o = run([d + "/ms5_lab.py", "child", edit, at], tree, str(n), d)
                r = [l for l in o.splitlines() if l.startswith("RESULT")]
                print(*(r or ["RESULT hand DIED " + edit + at + o[-500:].replace("\n", " ~ ")]), sep="\n", flush=True)
    b2 = tempfile.mkdtemp()
    for c in (["init", "-q", b2], ["-C", b2, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", "e6a8248079c736a24017e444e4302c1b051ae57d"], ["-C", b2, "checkout", "-q", "FETCH_HEAD"]):
        print(subprocess.run(["git", *c], capture_output=True, text=True).stderr[-200:])
    os.environ["HS_BASE"] = b2
    print("RESULT beta 2 below", flush=True)
    print(run([HERE + "/ms4_lab.py", "old"], W, "6", HERE), flush=True)
