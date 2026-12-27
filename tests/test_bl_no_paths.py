"""#1067: the steps in a saved .blend name no folder of the person that Blender doesn't write there itself; the slider
still brings back an image or sound that is found. Run: python tests/test_bl_no_paths.py"""
import base64
import os
import shutil
import sys
import tempfile
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy  # noqa: E402

import tests.harness as H  # noqa: E402
from hindsight.bl import datarec, prefs, runtime  # noqa: E402
from hindsight.core import codec, globaltl  # noqa: E402
from tests import t1_gate_lib as L  # noqa: E402

D = bpy.data
MARK = b"zz_person"
BAD: list = []


def look():
    for _ in range(4):
        bpy.context.view_layer.update()
        runtime._tick_once()
        datarec.tick()


def act(f):
    f()
    bpy.context.view_layer.update()
    bpy.ops.ed.undo_push(message="act")
    datarec.finish_operation("act")
    look()


def marked(x) -> int:
    """How many strings in x, unpacked too, name the marked folder."""
    if isinstance(x, dict):
        return marked(list(x)) + marked(list(x.values()))
    if isinstance(x, (list, tuple, set)):
        return sum(map(marked, x))
    if not isinstance(x, str):
        return 0
    try:
        raw = codec.decompress(base64.b64decode(x)) if len(x) > 60 else b""
    except Exception:
        raw = b""
    return int(MARK in x.lower().encode("utf-8", "replace") or MARK in raw.lower())


def steps():
    return [e for h in runtime.reg().histories.values() for e in h.entries]


def in_steps() -> int:
    return sum(marked(r.changes) for e in steps() for r in e.load().records) + marked(runtime.reg().saved)


def start(kind, src):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    os.makedirs(src, exist_ok=True)
    if kind == "image":
        i = D.images.new("w", 8, 8)
        i.file_format, i.filepath_raw = "PNG", f"{src}/a.png"
        i.save()
        D.images.remove(i)
    else:
        with wave.open(f"{src}/a.wav", "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(bytes(1600))
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("start")
    bpy.context.scene.hindsight.use_global = True

    def load():
        (D.images.load(f"{src}/a.png") if kind == "image" else D.sounds.load(f"{src}/a.wav")).use_fake_user = True
    act(load)
    act(lambda: setattr(D.objects["O"], "location", (0, 0, 1)))


def coll(kind):
    return D.images if kind == "image" else D.sounds


def glen() -> int:
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def slide(kind) -> list:
    """The slider to the start and back over the step that loaded the file: the file's path each time."""
    n, out = glen(), []
    for at in (0, n):
        runtime.global_goto(bpy.context, at)
        look()
        out.append([bpy.path.abspath(x.filepath) for x in coll(kind) if x.name.startswith("a.")])
    return out


def check(what, ok, got):
    print("RESULT", "ok" if ok else "RED", what, "" if ok else got, flush=True)
    BAD.extend([] if ok else [what])


def ids():
    return [(e.meta.get("seq"), e.meta.get("label")) for e in steps()]


def one(kind, where):
    t = tempfile.mkdtemp(prefix="zz_person_").replace("\\", "/")
    src = t if where == "beside" else t + "_else"
    start(kind, src)
    if where == "removed":
        act(lambda: coll(kind).remove(next(x for x in coll(kind) if x.name.startswith("a."))))
    f = f"{t}/f.blend"
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    look()
    before = ids()
    gone, back = slide(kind)
    check(f"{kind} {where}: saved, the slider finds the file", not gone and (where == "removed" or all(map(os.path.exists, back)) and back != []), (gone, back))
    if where == "beside":       # the whole folder is moved, as when somebody else gets it
        to = tempfile.mkdtemp(prefix="moved_").replace("\\", "/")
        shutil.copytree(t, to, dirs_exist_ok=True)
        f = f"{to}/f.blend"
    bpy.ops.wm.open_mainfile(filepath=f)
    look()
    check(f"{kind} {where}: opening makes no step", ids() == before, (before, ids()))
    if where != "elsewhere":    # there Blender itself writes the path into its own block
        check(f"{kind} {where}: no step in the file names the folder", in_steps() == 0, in_steps())
    if where == "removed":
        runtime.global_goto(bpy.context, glen() - 1)
        look()
        back = [x.filepath for x in coll(kind) if x.name.startswith("a.")]
        check(f"{kind} {where}: it comes back by its name alone", back in (["a.png"], ["a.wav"]), back)
    else:
        gone, back = slide(kind)
        check(f"{kind} {where}: opened, the slider finds the file", not gone and back != [] and all(map(os.path.exists, back)), (gone, back))


def test_images():
    BAD.clear()
    for w in ("beside", "elsewhere", "removed"):
        one("image", w)
    assert not BAD


def test_sounds():
    BAD.clear()
    for w in ("beside", "elsewhere", "removed"):
        one("sound", w)
    assert not BAD


if __name__ == "__main__":
    for test in (test_images, test_sounds):
        H.run(test)
    H.finish()
