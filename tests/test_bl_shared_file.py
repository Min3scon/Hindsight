"""What a .blend that is given to someone else holds beside the work and its history: not the folder it was in when a
step was recorded. HS_SHARED_LIST=1 also lists where the other marked words of this session are."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import base64
import tempfile

import bpy
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import multires, runtime
from hindsight.core import codec

FOLDER = "HsClientFolder"
WORDS = (FOLDER, "HsSharedFolder", "HsGoneObj", "HsGoneText", "HsGoneImage", "HsImageFolder", "HsRenderFolder",
         "HsRedoObj", "HsClearedObj", os.path.basename(tempfile.gettempdir()) + os.sep + "hindsight_mr_", os.path.expanduser("~"))


def _inside(v, at="", deep=0):
    """(where, bytes) of every text and byte string v holds, also packed ones."""
    if deep > 14 or v is None or isinstance(v, (int, float, np.number)):
        return
    if isinstance(v, str):
        yield at, v.encode("utf-8", "surrogatepass")
        if len(v) > 40:
            try:
                raw = codec.decompress(base64.b64decode(v, validate=True))
            except Exception:
                return
            yield at + "(unpacked)", raw
    elif isinstance(v, (bytes, bytearray, memoryview, np.ndarray)):
        raw = bytes(v)
        yield at, raw
        if raw[:1] in (b"\1", b"\2", b"\3", b"\4", b"\5"):
            try:
                yield at + "(unpacked)", codec.decompress(raw)
            except Exception:
                pass
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from _inside(k, at + ".key", deep + 1)
            yield from _inside(x, f"{at}[{str(k)[:40]}]", deep + 1)
    elif isinstance(v, (list, tuple, set, frozenset)):
        for x in v:
            yield from _inside(x, at + "[]", deep + 1)
    else:
        names = [n for c in type(v).__mro__ for n in getattr(c, "__slots__", ()) if n != "__weakref__"]
        for n in [*names, *getattr(v, "__dict__", ())]:
            yield from _inside(getattr(v, n, None), f"{at}.{n}", deep + 1)


def _held(reg):
    """{word: the places the stored history holds it in}"""
    out = {}
    everything = [("registry", {k: x for k, x in vars(reg).items() if k not in ("histories", "parts")})]
    for h in reg.histories.values():
        everything.append(("history", {k: x for k, x in vars(h).items() if k != "entries"}))
        for e in h.entries:
            everything += [("meta", e.meta), ("step", e.load())]
    for name, part in everything:
        for at, raw in _inside(part, name):
            for w in WORDS:
                if w.encode() in raw:
                    out.setdefault(w, {}).setdefault(at, 0)
                    out[w][at] += 1
    return out


def _op(label, fn):
    fn()
    L.tick_like(label)


def _shared():
    """The path of a file that was worked on in one folder and saved in another to be given away."""
    D = bpy.data
    top = tempfile.mkdtemp()
    first, second = (os.path.join(top, n, "scene.blend") for n in (FOLDER, "HsSharedFolder"))
    for p in (first, second):
        os.mkdir(os.path.dirname(p))
    L.fresh_scene()
    ob = H.make_mesh(50, "HsGoneObj")
    L.track_all()
    bpy.ops.wm.save_as_mainfile(filepath=first)
    L.tick_like("baseline")
    sc = bpy.context.scene

    def image():
        im = D.images.new("HsGoneImage", 4, 4)
        im.filepath_raw = os.path.join(top, "HsImageFolder", "x.png")
        im.use_fake_user = True

    def text():
        D.texts.new("Notes").write("HsGoneText")

    _op("image", image)
    _op("palette", lambda: setattr(D.palettes.new("Pal"), "use_fake_user", True))
    _op("text", text)
    _op("output", lambda: setattr(sc.render, "filepath", os.path.join(top, "HsRenderFolder", "out")))
    _op("output back", lambda: setattr(sc.render, "filepath", "//out"))
    _op("no image", lambda: D.images.remove(D.images["HsGoneImage"]))
    _op("no text", lambda: D.texts.remove(D.texts["Notes"]))
    _op("no object", lambda: D.objects.remove(ob))
    before = L.max_seq()
    _op("undone", lambda: H.make_mesh(50, "HsRedoObj"))
    L.goto_after(before)
    _op("cleared", lambda: H.make_mesh(50, "HsClearedObj"))      # cuts the step gone back over
    ob = D.objects["HsClearedObj"]
    ob.name = "Plain"
    L.tick_like("rename")
    runtime.reset_history(bpy.context, ob)
    bpy.ops.wm.save_as_mainfile(filepath=second, compress=False)
    return second


def test_a_file_given_away_does_not_hold_the_folder_it_was_in():
    held = _held(H.stored_registry(_shared()))
    if os.environ.get("HS_SHARED_LIST") or FOLDER in held:
        for w, places in held.items():
            for at, n in sorted(places.items())[:12]:
                print("HELD", w, n, at[:150])
    assert "HsGoneImage" in held                # the walk reads the steps
    assert FOLDER not in held, held[FOLDER]


def test_a_snapshot_of_a_mesh_does_not_hold_the_folder():
    path = _shared()
    me = H.make_mesh(50, "Mesh").data
    raw = multires.snapshot_bytes(me)
    assert me.name.encode() in raw and multires.blend_blocks(raw)
    for word in (path, os.path.dirname(path), tempfile.gettempdir()):
        assert os.fsencode(word) not in raw, word


if __name__ == "__main__":
    for t in (test_a_file_given_away_does_not_hold_the_folder_it_was_in, test_a_snapshot_of_a_mesh_does_not_hold_the_folder):
        H.run(t)
    H.finish()
