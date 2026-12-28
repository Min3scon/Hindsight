import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#1064: a save writes a file's path anew (C:\\x\\a.png becomes //a.png). The same file under another path is no step on
opening; another file is one, also one of the same name in another folder."""
import shutil, subprocess, tempfile, wave

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from hindsight.bl import datarec, prefs, runtime
from hindsight.bl.adapters import loose

D, C = bpy.data, bpy.context
OTHER = ([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "--python-expr"] if bpy.app.binary_path
         else [sys.executable, "-c"])       # inside the program sys.executable is a Python without bpy
ents = lambda: {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def files(t):
    i = D.images.new("w", 8, 8)
    i.file_format = "PNG"
    for d in ("p", "p/tex", "q", "up"):
        os.makedirs(f"{t}/{d}")
        i.filepath_raw = f"{t}/{d}/a.png"
        i.save()
        shutil.copy(i.filepath_raw, f"{t}/{d}/b.png")
        with wave.open(f"{t}/{d}/a.wav", "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(bytes(1600))
    D.images.remove(i)


def image(p):
    m = D.materials.new("M")
    m.use_nodes = True
    D.objects["O"].data.materials.append(m)
    m.node_tree.nodes.new("ShaderNodeTexImage").image = i = D.images.load(p) if os.path.exists(bpy.path.abspath(p)) else D.images.new("no", 4, 4)
    if i.source != "FILE":
        i.source, i.filepath_raw = "FILE", p
    return i


def texture(p):
    t = D.textures.new("T", "IMAGE")
    t.image = image(p)
    D.objects["O"].modifiers.new("Di", "DISPLACE").texture = t


def volume(p):
    v = D.volumes.new("V")
    v.filepath, v.use_fake_user = p, True


KINDS = {"image": image, "packed": lambda p: image(p).pack(), "texture": texture, "volume": volume,
         "sound": lambda p: setattr(D.sounds.load(p[:-3] + "wav"), "use_fake_user", True),
         "clip": lambda p: setattr(D.movieclips.load(p), "use_fake_user", True),
         "cache": lambda p: setattr(D.objects["O"].modifiers.new("Ca", "MESH_CACHE"), "filepath", p[:-3] + "mdd")}


def case(kind, path, first, last, change="", seen=False):
    """path: loaded by it ({t}: the folder); first: the file it is saved to before that (or none); last: after; change: outside."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    t = tempfile.mkdtemp(prefix="hindsight_path_").replace("\\", "/")
    files(t)
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    if first:
        bpy.ops.wm.save_as_mainfile(filepath=f"{t}/{first}")
    for f in (lambda: KINDS[kind](path.format(t=t)), lambda: setattr(D.objects["O"], "location", (0, 0, 1))):
        f()
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="act")
        datarec.finish_operation("act")
        look()
    was, n = ents(), runtime.scrub_info(C)["len"]
    f = f"{t}/{last}"
    bpy.ops.wm.save_as_mainfile(filepath=f)
    if change:              # another Blender, without Hindsight
        out = subprocess.run([*OTHER, f"import bpy, os; bpy.ops.wm.open_mainfile(filepath={f!r}); i = [i for k in ('images', 'sounds', 'movieclips', 'volumes') for i in getattr(bpy.data, k) if i.filepath][0]; "
                        f"i.filepath = {change.format(t=t)!r}; bpy.ops.wm.save_mainfile(); print('SAVED', flush=True); os._exit(0)"], capture_output=True, text=True)
        assert 'SAVED' in out.stdout, out.stderr       # (the exit code: the 4.2 and 5.0 modules crash while closing)
    bpy.ops.wm.open_mainfile(filepath=f)
    look()
    now = ents()
    print("RESULT", "ok " if was <= now and (now != was) == seen else "BAD", kind, path, first, last, change, "| gone", len(was - now), "new", len(now - was), flush=True)
    return was <= now and (now != was) == seen and (seen or runtime.scrub_info(C)["len"] == n)


SAME = [("image", "{t}/p/a.png", "", "p/f.blend"), ("image", "//a.png", "p/f.blend", "q/f.blend"), ("image", "{t}/p\\tex/a.png" if os.name == "nt" else "{t}/p/tex/a.png", "", "p/f.blend"),
        ("image", "//tex\\a.png" if os.name == "nt" else "//tex/a.png", "p/f.blend", "q/f.blend"), ("image", "{t}/up/a.png", "", "p/f.blend"),
        ("image", "//../up/a.png", "p/f.blend", "f.blend"), ("image", "{t}/p/none.png", "", "p/f.blend"), ("image", "//none.png", "p/f.blend", "q/f.blend"),
        ("packed", "{t}/p/a.png", "", "p/f.blend"), ("packed", "//a.png", "p/f.blend", "q/f.blend"), ("image", "//a.png", "p/f.blend", "p/f.blend")] + [("image", "Z:" + "/none/a.png", "", "p/f.blend")] * (os.name == "nt")
OTHERS = [(k, p, a, b) for k in ("texture", "sound", "clip", "volume") for p, a, b in (("{t}/p/a.png", "", "p/f.blend"), ("//a.png", "p/f.blend", "q/f.blend"))]
# (the last: the save made "//a.png" of it, a person wrote it whole again)
CHANGED = [("texture", "{t}/p/a.png", "", "p/f.blend", "//b.png"), ("image", "{t}/p/a.png", "", "p/f.blend", "//b.png"), ("image", "{t}/p/a.png", "", "p/f.blend", "//tex/a.png"), ("image", "//a.png", "p/f.blend", "q/f.blend", "//b.png"),
           ("image", "//a.png", "p/f.blend", "p/f.blend", "//../q/a.png"), ("sound", "{t}/p/a.png", "", "p/f.blend", "//tex/a.wav"), ("clip", "{t}/p/a.png", "", "p/f.blend", "//tex/a.png"), ("image", "{t}/p/a.png", "", "p/f.blend", "{t}/p/a.png")]


def test_the_same_file_is_no_step():
    assert all([case(*c) for c in SAME])


def test_the_same_file_of_other_kinds():
    assert all([case(*c) for c in OTHERS])


def test_a_modifiers_file_the_first_save_names_from_its_folder():
    """#1064: Blender turns the whole path into "//a.mdd" as it saves; another file there is still a change"""
    assert all([case("cache", p, "", "p/f.blend") for p in ("{t}/p/a.png", "{t}/p/tex/a.png", "{t}/up/a.png")])
    here = os.path.dirname(D.filepath)
    assert runtime.turned({"filepath": here + "/a.mdd"}, {"filepath": "//b.mdd"}) == {"filepath": here + "/a.mdd"}


def test_another_file_is_a_step():
    assert all([case(*c, seen=True) for c in CHANGED])


def test_the_file_names_no_folder_of_the_person():
    assert case("image", "//a.png", "p/f.blend", "p/f.blend")
    recs = [v for h in runtime.reg().histories.values() for e in h.entries for r in e.load().records for k, pair in r.changes.items()
            if k.startswith("@ls:") for v in pair if isinstance(v, list) and v[0] == "images"]
    print("RESULT marks", [r[5:] for r in recs])
    assert recs and all(len(r) == 5 for r in recs)
    for held in [loose._unb64(r[2]) for r in recs] + [open(D.filepath, "rb").read()]:
        assert b"hindsight_path_" not in held


if __name__ == "__main__":
    for t in (test_the_same_file_is_no_step, test_the_same_file_of_other_kinds, test_another_file_is_a_step, test_the_file_names_no_folder_of_the_person):
        H.run(t)
    H.finish()
