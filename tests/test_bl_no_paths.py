import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#1067: people give their .blend files away. A saved file names no folder of the person (but where Blender itself does), and
the slider still finds each file: in the session, after a save, reopened, saved elsewhere, moved, and without the PC's private file."""
import base64, json, shutil, tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from tests.test_bl_open_path import KINDS, ents, files
from hindsight.bl import datarec, multires, paths, persistence, prefs, runtime
from hindsight.core import codec, globaltl, persist, step

D, C = bpy.data, bpy.context
WHO = b"hindsight_person_"
COLL = {"image": "images", "sound": "sounds", "clip": "movieclips", "volume": "volumes", "library": "libraries"}


def library(p):
    p = p[:-3] + "blend"
    me = D.meshes.new("Far")
    ob = D.objects.new("Far", me)
    D.libraries.write(p, {ob})
    D.objects.remove(ob)
    D.meshes.remove(me)
    with D.libraries.load(p, link=True, relative=bool(D.filepath)) as (src, dst):
        dst.objects = ["Far"]
    C.scene.collection.objects.link(dst.objects[0])
    D.objects["O"].modifiers.new("Shrink", "SHRINKWRAP").target = dst.objects[0]


def add(kind, p):
    library(p) if kind == "library" else setattr(D.images.load(p), "use_fake_user", True) if kind == "image" else KINDS[kind](p)


def gone(kind):
    if kind == "library":
        D.objects["O"].modifiers.remove(D.objects["O"].modifiers["Shrink"])
    else:
        for d in [d for d in getattr(D, COLL[kind]) if d.filepath]:
            getattr(D, COLL[kind]).remove(d)


def raw_names(f) -> set:
    """Every text in the .blend at f that holds the person's folder: (its block's code, where in the block, the text)."""
    raw, got = open(f, "rb").read(), set()
    blocks = multires.blend_blocks(raw)
    assert blocks, "a .blend this test can't read"
    for p, c, n in blocks:
        b = raw[p:p + n]
        i = b.lower().find(WHO)
        while i >= 0:
            a, z = b.rfind(b"\0", 0, i) + 1, (b + b"\0").index(b"\0", i)
            got.add((c, a, b[a:z].replace(b"/", b"\\").lower()))
            i = b.lower().find(WHO, z)
    return got


def blenders_own(kind, p, f, removed, first) -> set:
    """What this Blender leaves in the same file without Hindsight (the rest of a path behind the shorter one
    written over it, and a library's whole path)."""
    H.fresh(register=False)
    H.make_mesh(8, name="O")
    if first:
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    add(kind, bpy.path.relpath(p) if first and kind not in ("library", "volume") else p)
    if removed:
        gone(kind)
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    assert persistence.TEXT_NAME not in D.texts
    got = raw_names(f)
    os.remove(f)
    return got


def named(x) -> int:
    """How often the person's folder is in x, also in the packed snapshots in it."""
    if isinstance(x, dict):
        return sum(named(k) + named(v) for k, v in x.items())
    if isinstance(x, (list, tuple, set)):
        return sum(map(named, x))
    if isinstance(x, str):
        n = x.lower().count(WHO.decode())
        try:
            return n + codec.decompress(base64.b64decode(x)).lower().count(WHO)
        except Exception:
            return n
    return 0


def held() -> int:
    hs = runtime.reg().histories.values()
    return named([r.changes for h in hs for e in h.entries for r in e.load().records]) + named(runtime.reg().saved)


def stored(f, table) -> int:
    """The same in the .blend at f: its index (labels, notes, and with table the table of files) and every step, unpacked."""
    c = tempfile.mkdtemp() + "/c.blend"        # (Blender appends nothing from the open file)
    shutil.copy(f, c)
    with D.libraries.load(c) as (_src, dst):
        dst.texts = [persistence.TEXT_NAME]
    t = dst.texts[0]
    g = t[persistence.PARTS_PROP]
    index = bytes(g["index"])
    doc = persist.index_doc(index, None)
    if not table:
        del doc["files"]
    reg = persist.registry_from_format5(index, None, lambda uid, i: bytes(g[uid][str(i)]))
    es = [e for h in reg.histories.values() for e in h.entries]
    assert es, "no steps read from the file"
    n = named(doc) + sum(named([e.meta, s.before, s.after, s.extra, [vars(r) if hasattr(r, "__dict__") else r.changes for r in s.records or ()]])
                         for e in es for s in (e.load(),))
    n += named([str(v.to_dict() if hasattr(v, "to_dict") else v) for k, v in t.items() if k != persistence.PARTS_PROP])
    D.texts.remove(t)
    return n


def there(kind) -> bool:
    if kind == "library":
        m = D.objects["O"].modifiers.get("Shrink")
        return m is not None and m.target is not None and m.target.library is not None
    return any(d.filepath and os.path.isfile(bpy.path.abspath(d.filepath)) for d in getattr(D, COLL[kind]))


def case(kind, where, removed, first):
    """where: below or outside the .blend's folder; removed: before the save; first: the .blend was saved before, so Blender names it "//"."""
    t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())).replace("\\", "/")
    files(t)
    f, p = f"{t}/p/f.blend", f"{t}/p/tex/a.png" if where == "below" else f"{t}/up/a.png"
    own = blenders_own(kind, p, f, removed, first)
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True

    def act(g):
        g()
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="act")
        datarec.finish_operation("act")
        look()

    def move(z):
        act(lambda: setattr(D.objects["O"], "location", (0, 0, z)))

    if first:
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    move(1)
    act(lambda: add(kind, bpy.path.relpath(p) if first and kind not in ("library", "volume") else p))
    move(2)
    if removed:
        act(lambda: gone(kind))
    bad = []

    def back(what):
        n, was = globaltl.global_length(runtime.reg(), runtime._visible_uids()), ents()
        for k in (n - 1,) if removed else (1, n):
            runtime.global_goto(C, k)
            look()
        found = there(kind)
        runtime.global_goto(C, n)
        look()
        bad.extend([what + " not found"] * (not found) + [what + " steps changed"] * (ents() != was))

    def opened(what, g):
        was = ents()
        bpy.ops.wm.open_mainfile(filepath=g)
        look()
        bad.extend([what + " made or lost a step"] * (ents() != was) + [f"{what} named {held()}"] * bool(held()))
        back(what)

    back("session")
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    table = where == "below" or removed         # (else our table of files names it, as the .blend itself does)
    if ours := {x for x in raw_names(f) - own if table or x[0] != b"DATA"}:
        bad.append(f"raw bytes named {sorted(ours)[:3]}")
    if n := stored(f, table):
        bad.append(f"the file's steps or index named {n}")
    back("saved")
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    opened("reopened", f)
    bpy.ops.wm.save_as_mainfile(filepath=f"{t}/q/g.blend", compress=False)
    back("elsewhere")
    if where == "below":
        shutil.move(f"{t}/p", f"{t}/moved")
        opened("moved", f"{t}/moved/f.blend")
    print("RESULT", "BAD" if bad else "ok ", kind, where, "removed" if removed else "kept", "saved first" if first else "unsaved", bad or "", flush=True)
    return not bad


def all_of(kind):
    assert all([case(kind, w, r, s) for w in ("below", "outside") for r in (False, True) for s in (False, True)])


def places():
    """What is there at every place of the slider."""
    n, got = globaltl.global_length(runtime.reg(), runtime._visible_uids()), []
    for k in (*range(n + 1), n):
        runtime.global_goto(C, k)
        look()
        got.append((there("library"), there("image"), round(D.objects["O"].location.z, 3)))
    return got


def old_file():
    """A file from before #1067: its steps and notes hold whole paths. (where it is, its places)"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())).replace("\\", "/")
    files(t)
    f, hide, doc = f"{t}/p/f.blend", paths.hide, persist._registry_doc
    paths.hide = lambda p: p            # as builds before #1067 recorded, and their files have no table
    persist._registry_doc = lambda *a: json.dumps({k: v for k, v in json.loads(doc(*a)).items() if k != "files"}).encode()
    try:
        H.make_mesh(8, name="O")
        L.track_all()
        datarec.finish_operation("start")
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
        for g in (lambda: add("library", f"{t}/up/a.png"), lambda: add("image", f"{t}/up/a.png")):
            g()
            C.view_layer.update()
            bpy.ops.ed.undo_push(message="act")
            datarec.finish_operation("act")
            look()
        assert held(), "the test's file isn't an old one"
        want = places()
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    finally:
        paths.hide, persist._registry_doc = hide, doc
    return f, want


def undone(f):
    """The old file at f opened and worked on, then Ctrl+Z back to right after opening and Ctrl+Shift+Z forward again:
    the slider, the picture and the steps go with it, and no whole path comes back."""
    bpy.ops.wm.open_mainfile(filepath=f)
    bpy.ops.ed.undo_push(message="Original")    # as Blender's window does after opening
    look()

    def seen():
        return runtime.scrub_info(C)["pos"], there("library"), there("image"), round(D.objects["O"].location.z, 3)

    first, was = seen(), ents()
    for z in (7, 8):
        D.objects["O"].location.z = z
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="act")
        datarec.finish_operation("act")
        look()
    now = ents()
    assert was < now and len(now - was) == 2, (len(was - now), len(now - was))
    n, *files_there, _z = first
    at = [first] + [(n + i, *files_there, 6.0 + i) for i in (1, 2)]
    for go, want in ((None, 2), ("undo", 1), ("undo", 0), ("redo", 1), ("redo", 2), ("undo", 1), ("undo", 0)):
        go and getattr(bpy.ops.ed, go)()
        C.view_layer.update()
        look()
        assert seen() == at[want], (go, seen(), at[want])
        assert ents() == now, (go, len(now - ents()), "lost", len(ents() - now), "made")
        assert not held(), (go, held(), "whole paths came back")
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    assert not stored(f, False), "whole paths in the saved file"
    print("RESULT ok  old file undone", at, flush=True)


def test_old_file_worked_on_and_undone(): undone(old_file()[0])


def test_old_file():
    """Opening an old file makes no step, cleans its steps, and its places are as before; so does the next save's file."""
    f, want = old_file()
    was = ents()
    for turn in (1, 2):
        bpy.ops.wm.open_mainfile(filepath=f)
        look()
        assert ents() == was, (turn, len(was - ents()), "lost", len(ents() - was), "made")
        assert not held(), (turn, held(), "whole paths left")
        got = places()
        assert got == want and got[-1][:2] == (True, True) and ents() == was, (turn, got, want)
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
        assert not stored(f, False), (turn, "whole paths in the saved file")
    e = next(e for h in runtime.reg().histories.values() for e in h.entries if e.load().records)
    e.pack()
    good = e.blob
    for bad in (good[:len(good) // 2], step.with_encoding(good, step.WALL), step.with_encoding(good, 200)):
        e.blob = bad
        paths.clean_old(runtime.reg())
        assert e.blob == bad, "a step that can't be read was changed"
    print("RESULT ok  old file", flush=True)


def test_a_line_cut_short():
    """A crash can cut the last line of the private file: half a path is no path, the file's own name is shown."""
    with open(paths._pc(), "a", encoding="utf-8") as fh:
        fh.write("\nhs:00/a.png\tC:\\x\\so\n")
    assert paths.show("hs:00/a.png") == "a.png", paths.show("hs:00/a.png")
    print("RESULT ok  a line cut short", flush=True)


def test_image(): all_of("image")
def test_sound(): all_of("sound")
def test_clip(): all_of("clip")
def test_volume(): all_of("volume")
def test_library(): all_of("library")


if __name__ == "__main__":
    print("RESULT product", runtime.__file__)
    for t in (test_old_file, test_old_file_worked_on_and_undone, test_a_line_cut_short, test_image, test_sound, test_clip, test_volume, test_library):
        H.run(t)
    H.finish()
