import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#1067: people give their .blend files away. A saved file names no folder of the person (but where Blender itself does), and
the slider still finds each file: in the session, after a save, reopened, saved elsewhere, moved, and without the PC's private file."""
import base64, contextlib, glob, json, shutil, subprocess, tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from tests.test_bl_open_path import KINDS, OTHER, ents, files
from hindsight.bl import datarec, multires, paths, persistence, prefs, runtime
from hindsight.core import codec, globaltl, persist, step

D, C = bpy.data, bpy.context
WHO = b"hindsight_person_"
NO_MAP = not hasattr(D, "file_path_map")     # Blender 4.2 can't say which file a modifier uses: our table leaves it out there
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
    table = removed or not own          # (else our table of files names it, as the .blend itself does: a volume given whole stays whole)
    if ours := {x for x in raw_names(f) - own if table or x[0] != b"DATA"}:
        bad.append(f"raw bytes named {sorted(ours)[:3]}")
    if n := stored(f, table):
        bad.append(f"the file's steps or index named {n}")
    back("saved")
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    opened("reopened", f)
    bpy.ops.wm.save_as_mainfile(filepath=f"{t}/q/g.blend", compress=False)
    back("elsewhere")
    if where == "below" and table:         # (a path Blender keeps whole isn't found in a moved folder, with or without us)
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


def everything(up) -> list:
    """In memory, of every kind with a file: one with a user, one without, and libraries in every state. Their files' names."""
    names = []

    def new(n):
        names.append(n)
        return f"{up}/{n}"

    def lib(n, inner=""):
        p, me = new(n), D.meshes.new(n)
        if inner:
            with D.libraries.load(inner, link=True) as (src, dst):
                dst.meshes = src.meshes[:1]
        ob = D.objects.new(n, dst.meshes[0] if inner else me)
        D.libraries.write(p, {ob})
        D.objects.remove(ob)
        D.meshes.remove(me)
        for x in list(D.libraries):
            D.libraries.remove(x)
        return p

    def link(p, what="objects"):
        with D.libraries.load(p, link=True) as (src, dst):
            setattr(dst, what, getattr(src, what)[:1])
        return getattr(dst, what)[0]

    lone, used, gone_, inner, late, local = map(lib, ("lone.blend", "used.blend", "gone.blend", "inner.blend", "late.blend", "local.blend"))
    outer, outer2 = lib("outer.blend", inner), lib("outer2.blend", late)
    for k in ("without", "with"):
        for ext, load in (("i.png", D.images.load), ("c.png", D.movieclips.load), ("s.wav", D.sounds.load), ("t.txt", D.texts.load),
                          ("v.vdb", lambda p: D.volumes.new(p[-9:]))):
            p = new(k + "_" + ext)
            shutil.copy(f"{up}/a.{ext[2:]}", p) if os.path.exists(f"{up}/a.{ext[2:]}") else open(p, "wb").close()
            d = load(p)
            d.filepath = p
            d.use_fake_user = k == "with"
    p = shutil.copy(f"{up}/a.png", new("packed_i.png"))
    D.images.load(p).pack()
    D.images["packed_i.png"].use_fake_user = True
    for n in ("without", "with"):                               # (named by a modifier only)
        ob = D.objects.new(n, D.meshes.new(n))
        ob.modifiers.new("Cache", "MESH_CACHE").filepath = new(n + "_m.mdd")
        ob.use_fake_user = n == "with"
    m = D.materials.new("NoUser")
    m.use_nodes = True
    m.node_tree.nodes.new("ShaderNodeTexImage").image = D.images.load(shutil.copy(f"{up}/a.png", new("nousers_i.png")))
    to = C.scene.collection.objects
    link(lone)
    for p in (used, outer, outer2, gone_):
        to.link(link(p))
    D.objects.remove(next(o for o in D.objects if o.name == "gone.blend"))
    D.objects.new("NoUser", link(local, "meshes"))              # (an object Blender doesn't write)
    ob = D.objects.new("Late", link(late, "meshes"))            # used here, now only by another library
    to.link(ob)
    D.objects.remove(ob)
    return names


def test_only_what_blender_writes():
    """Blender keeps files in memory that it doesn't write: our table names whole exactly those it does write.
    In the .blend itself texts are left out: a step holds a text's own path as it was typed (#1075; before #1067 too)."""
    got = []
    for ours in (False, True):
        H.fresh(register=ours)
        t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())).replace("\\", "/")
        files(t)
        f = f"{t}/p/f.blend"
        H.make_mesh(8, name="O")
        names = everything(f"{t}/up")
        if ours:
            L.track_all()
            datarec.finish_operation("start")
            for n in names:
                paths.hide(f"{t}/up/{n}")
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False, relative_remap=False)
        there_ = [x.replace(b"\\\\", b"\\") for _c, _a, x in raw_names(f)]
        got.append({n for n in names if any(b"\\up\\" + n.encode() in x for x in there_)})
        codes = {n: {c for c, _a, x in raw_names(f) if b"\\up\\" + n.encode() in x.replace(b"\\\\", b"\\")} for n in names}
    table = {t.rpartition("/")[2] for t in runtime.reg().files_out}
    assert not NO_MAP or "with_m.mdd" not in table
    table |= {"with_m.mdd"} if NO_MAP else set()
    got[1] = {n for n in got[1] if not n.endswith(".txt")} | {n for n in got[0] if n.endswith(".txt")}
    print("RESULT", "ok " if got[0] == got[1] == table else "BAD", "Blender writes", sorted(got[0]), "with us more", sorted(got[1] - got[0]),
          [codes[n] for n in sorted(got[1] - got[0])],
          "table more", sorted(table - got[0]), "less", sorted(got[0] - table), flush=True)
    assert got[0] == got[1] == table and {"used.blend", "with_i.png", "with_m.mdd", "packed_i.png"} <= got[0] and not {"gone.blend", "without_i.png", "without_m.mdd"} & got[0]


def test_a_modifiers_file():
    """An outside file only a modifier of kept data names (its step holds a token). In use: found here and on another PC, no
    step made. No longer in use: Blender doesn't write it and we name none, so this PC finds it and another shows its name.
    Known limit in 4.2 (NO_MAP): in use too, another PC shows its name only, with at most one "outside" step."""
    for used in (True, False):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())).replace("\\", "/")
        files(t)
        f, p = f"{t}/p/f.blend", f"{t}/up/a.mdd"
        open(p, "wb").close()
        H.make_mesh(8, name="O")
        L.track_all()
        datarec.finish_operation("start")

        def keep():
            c, ob = D.collections.new("Kept"), D.objects.new("InKept", D.meshes.new("InKept"))
            c.use_fake_user = True
            c.objects.link(ob)
            ob.modifiers.new("Cache", "MESH_CACHE").filepath = p

        def drop():
            D.objects.remove(D.objects["InKept"])
            D.collections.remove(D.collections["Kept"])

        for g in (keep, lambda: setattr(D.objects["O"], "location", (0, 0, 4)), *(() if used else (drop,))):
            g()
            C.view_layer.update()
            bpy.ops.ed.undo_push(message="act")
            datarec.finish_operation("act")
            look()
        was = ents()
        assert any(x.endswith("/a.mdd") for x in runtime.reg().files), "no step holds a token of it"
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False, relative_remap=False)
        assert used or not raw_names(f), sorted(raw_names(f))[:2]
        for pc in (True, False):
            if not pc:
                os.remove(paths._pc())
                paths._PC.clear()
                paths._READ[0] = -1
            bpy.ops.wm.open_mainfile(filepath=f)
            look()
            for k in (0, 1):
                runtime.global_goto(C, k)
                look()
            q = bpy.path.abspath(D.collections["Kept"].objects[0].modifiers["Cache"].filepath)       # ("//" again)
            assert os.path.normcase(os.path.normpath(q)) == os.path.normcase(os.path.normpath(p)) if pc or used and not NO_MAP else os.path.basename(q) == "a.mdd" and (used or q == "a.mdd"), (used, pc, q)
            new = [e.meta["label"] for h in runtime.reg().histories.values() for e in h.entries if (h.uid, e.seq) not in was]
            assert was <= ents() and new in ([], [runtime.OUTSIDE_LABEL][:NO_MAP and used and not pc]), (used, pc, len(was - ents()), "lost", new, "made")
    print("RESULT ok  a modifier's file", flush=True)


def test_spelling():
    """A picture's path made whole, or "//" again, is the person's step, once, and the slider brings back each spelling. The
    first save, a save elsewhere and an opening spell it anew too: no step."""
    for rel, d in (("//tex/a.png", "p/tex"), ("//../up/a.png", "up")):
        t = start()
        f, full = f"{t}/p/f.blend", f"{t}/{d}/a.png".replace("/", os.sep)

        def add():
            D.images.load(full).name = "pic"
            D.images["pic"].use_fake_user = True
        act(add)
        n, was = length(), ents()
        at = lambda: D.images["pic"].filepath.replace("\\", "/")
        for _ in range(2):          # (the first save writes "//")
            bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
            look()
            assert at() == rel and ents() == was, ("a save", at(), length() - n)
        bpy.ops.wm.open_mainfile(filepath=f)
        look()
        assert at() == rel and ents() == was, ("opened", at(), length() - n)
        whole = full.replace("\\", "/")
        for k, (g, q) in enumerate(((lambda: setattr(D.images["pic"], "filepath", full), whole), (bpy.ops.file.make_paths_relative, rel),
                                    (bpy.ops.file.make_paths_absolute, whole)), 1):
            act(g)
            assert at() == q and length() == n + k, ("the person's", k, at(), length() - n)
        was = ents()
        for x, q in ((n, rel), (n + 1, whole), (n - 1, None), (n + 2, rel), (n + 3, whole), (n, rel), (n + 3, whole)):
            runtime.global_goto(C, x)
            look()
            assert (at() if q else D.images.get("pic")) == q and ents() == was, ("slider", x, at() if q else 0)
        for dest in (f, f"{t}/q/g.blend"):
            bpy.ops.wm.save_as_mainfile(filepath=dest, compress=False)
            look()
            bpy.ops.wm.open_mainfile(filepath=dest)
            look()
            assert at() == whole and ents() == was, (dest, at())
        for h in runtime.reg().histories.values():
            for e in h.entries:
                assert WHO not in (step.packed_records(e.blob) if e.step is None else step.records_to_bytes(e.step.records or [])).lower()
    print("RESULT ok  spelling", flush=True)


def test_words_and_modifiers():
    """What a snapshot brings along: a modifier's file is "//" again, and a text the person typed is no path."""
    t = start()
    bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/f.blend", compress=False)
    look()
    words = {"one": "/", "two": "//", "three": "// a note", "four": "/tmp/../x", "five": "C:\\a\\..\\b/"}

    def add():
        c = D.collections.new("Un")
        c.use_fake_user = True
        ob = D.objects.new("Sea", D.meshes.new("SeaM"))
        c.objects.link(ob)
        ob.modifiers.new("Ocean", "OCEAN").filepath = "//cache_ocean"
        g = D.node_groups.new("Words", "GeometryNodeTree")
        for k, v in words.items():
            nd = g.nodes.new("GeometryNodeStringJoin")
            nd.name, nd.inputs["Delimiter"].default_value = k, v
        ob.modifiers.new("GN", "NODES").node_group = g
    act(add)
    n = length()

    def gone():
        D.collections.remove(D.collections["Un"])
        D.objects.remove(D.objects["Sea"])
        D.node_groups.remove(D.node_groups["Words"])
    act(gone)
    shut = persistence.journal_dir
    bpy.ops.wm.save_mainfile(compress=False)
    persistence.journal_dir = lambda: t         # (another PC: no private file)
    paths._PC.clear()
    paths._READ[0] = -1
    try:
        bpy.ops.wm.open_mainfile(filepath=f"{t}/p/f.blend")
        look()
        runtime.global_goto(C, n)
        look()
        assert D.objects["Sea"].modifiers["Ocean"].filepath.replace("\\", "/") == "//cache_ocean", D.objects["Sea"].modifiers["Ocean"].filepath
        got = {x.name: x.inputs["Delimiter"].default_value for x in D.node_groups["Words"].nodes}
        assert got == words, got
        bpy.ops.wm.save_mainfile(compress=False)
        assert WHO not in open(D.filepath, "rb").read().lower()
    finally:
        persistence.journal_dir = shut
    print("RESULT ok  words and modifiers", flush=True)


def no_folder():
    for h in runtime.reg().histories.values():
        for e in h.entries:
            assert WHO not in (step.packed_records(e.blob) if e.step is None else step.records_to_bytes(e.step.records or [])).lower(), "the folder in a step"


def retyped(t, f, texts, key="filepath"):
    """The picture's path typed as each of texts, all one file: a step each, the slider brings each back letter for letter;
    a save, a save elsewhere and back, and an opening make none."""
    pic, n = lambda: D.images["pic"], length()
    said = [pic().filepath]
    for k, q in enumerate(texts, 1):
        act(lambda: setattr(pic(), key, q))
        assert pic().filepath == q and length() == n + k, ("typed", q, pic().filepath, length() - n)
        said.append(q)
    was = ents()
    for k in (0, len(texts), 1, min(2, len(texts)), 0, len(texts)):
        runtime.global_goto(C, n + k)
        look()
        assert pic().filepath == said[k] and ents() == was, ("slider", said[k], pic().filepath)
    for dest in (f, f"{t}/q/g.blend", f):
        bpy.ops.wm.save_as_mainfile(filepath=dest, compress=False)
        look()
        assert ents() == was, ("a save", dest, pic().filepath, length() - n)
        bpy.ops.wm.open_mainfile(filepath=dest)
        look()
        assert ents() == was, ("opened", dest, pic().filepath, length() - n)
    for k in (1, len(texts)):
        runtime.global_goto(C, n + k)
        look()
        assert os.path.samefile(bpy.path.abspath(pic().filepath), f"{t}/p/tex/a.png") and ents() == was, ("slider, opened", k, pic().filepath)
    act(lambda: setattr(pic(), key, "//tex/./a.png"))
    assert length() == n + len(texts) + 1, "typed after the opening"
    no_folder()


def pictured(saved=True):
    t = start()
    f, full = f"{t}/p/f.blend", f"{t}/p/tex/a.png".replace("/", os.sep)
    if saved:
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
        look()

    def add():
        D.images.load(full).name = "pic"
        D.images["pic"].use_fake_user = True
    act(add)
    return t, f, full


def test_other_slashes_and_case():
    """A path typed with other slashes or in another letter case is a step, as any text the person changes."""
    t, f, full = pictured()
    retyped(t, f, ["//tex//a.png", "//tex/./a.png", *(["//tex/a.png", "//TEX\\a.png", "//tex\\a.png"] if os.name == "nt" else [])])
    t, f, full = pictured()
    more = [full.replace("\\", "/"), full.upper().replace("A.PNG", "a.png"), full.replace("tex", "Tex")] if os.name == "nt" else []
    retyped(t, f, [full.replace("tex", "tex" + os.sep), full, *more])
    t, f, full = pictured()         # (Blender for Windows turns the slashes as it opens the file)
    retyped(t, f, [full.replace("\\", "/"), "//tex//a.png", "//tex/a.png"][os.name != "nt":2 + (os.name == "nt")])
    t, f, full = pictured()
    retyped(t, f, ["//tex//a.png", *([full.replace("\\", "/")] if os.name == "nt" else [])])
    print("RESULT ok  other slashes and case", flush=True)


def test_from_the_folder_of_no_file():
    """"//x" typed before the first save: that save makes no step of it."""
    t, f, _full = pictured(False)
    n = length()
    act(lambda: setattr(D.images["pic"], "filepath", "//tex/a.png"))
    was = ents()
    assert length() == n + 1
    for dest in (f, f):
        bpy.ops.wm.save_as_mainfile(filepath=dest, compress=False)
        look()
        assert ents() == was, ("a save", D.images["pic"].filepath, length() - n)
    bpy.ops.wm.open_mainfile(filepath=f)
    look()
    assert ents() == was, ("opened", D.images["pic"].filepath, length() - n)
    for x in (n, n + 1, n - 1, n + 1):
        runtime.global_goto(C, x)
        look()
        assert ents() == was and (x < n or os.path.samefile(bpy.path.abspath(D.images["pic"].filepath), _full)), ("slider", x)
    print("RESULT ok  // before the first save", flush=True)


def test_respelled_after_the_first_save():
    """"//x" typed before the first save and spelled anew after it: the slider brings back the text as it was typed."""
    t, f, _full = pictured(False)
    act(lambda: setattr(D.images["pic"], "filepath", "//tex/a.png"))
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    look()
    act(lambda: setattr(D.objects["O"], "location", (0, 0, 1)))
    act(lambda: setattr(D.images["pic"], "filepath", "//TEX/a.png" if os.name == "nt" else "//tex//a.png"))
    n, was = length(), ents()
    runtime.global_goto(C, n - 1)
    look()
    assert D.images["pic"].filepath == "//tex/a.png" and ents() == was, D.images["pic"].filepath
    print("RESULT ok  spelled anew after the first save", flush=True)


def test_a_cache_files_layer_and_a_brushes_icon():
    """Their paths are "//" again after the slider too: no whole path in the file, no step at the next opening."""
    t = start()
    f = f"{t}/p/f.blend"
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    bpy.ops.wm.alembic_export(filepath=f"{t}/p/tex/c.abc")
    open(f"{t}/p/tex/l.abc", "wb").close()
    look()

    def add():
        bpy.ops.cachefile.open(filepath=f"{t}/p/tex/c.abc")
        c, b = D.cache_files[0], D.brushes.new("Br", mode="SCULPT")
        c.name, c.filepath, c.use_fake_user, b.use_fake_user = "Cache", "//tex/c.abc", True, True
        c.layers.new(filepath="//tex/l.abc")
        if hasattr(b, "icon_filepath"):         # (until 4.2)
            b.use_custom_icon, b.icon_filepath = True, "//tex/a.png"

    def gone():
        D.batch_remove([D.cache_files["Cache"], D.brushes["Br"]])

    def seen():
        c = D.cache_files["Cache"]
        return [q.replace("\\", "/") for q in (c.filepath, c.layers[0].filepath, getattr(D.brushes["Br"], "icon_filepath", "//tex/a.png"))]

    act(add)
    n, want = length(), ["//tex/c.abc", "//tex/l.abc", "//tex/a.png"]
    assert seen() == want, seen()
    act(gone)
    was = ents()
    for k in (n, n + 1, n):
        runtime.global_goto(C, k)
        look()
        assert ents() == was, ("slider", k)
    assert seen() == want, seen()
    bpy.ops.wm.save_mainfile(compress=False)
    assert WHO not in open(f, "rb").read().lower(), "the folder in the file"
    bpy.ops.wm.open_mainfile(filepath=f)
    look()
    assert ents() == was and seen() == want, ("opened", len(ents() - was), "made", seen())
    act(lambda: setattr(D.objects["O"], "location", (0, 0, 3)))
    assert was < ents() and length() == n + 2 and seen() == want, ("worked on", length() - n, seen())
    was = ents()
    for dest in (f"{t}/q/g.blend",):          # (Blender itself never remaps a layer)
        bpy.ops.wm.save_as_mainfile(filepath=dest, compress=False)
        look()
        assert ents() == was, ("a save", dest, seen())
        bpy.ops.wm.open_mainfile(filepath=dest)
        look()
        assert ents() == was, ("opened", dest, seen())
        assert WHO not in open(dest, "rb").read().lower(), ("the folder in the file", dest)
        for k in (n + 1, n):
            runtime.global_goto(C, k)
            look()
            assert ents() == was, ("slider", dest, k)
        assert all(os.path.samefile(bpy.path.abspath(q), t + "/p" + w[1:]) for q, w in zip(seen()[:2 + hasattr(D.brushes["Br"], "icon_filepath")], want)), ("slider", dest, seen())
    no_folder()
    print("RESULT ok  a layer and an icon", flush=True)


def test_another_drive():
    """Saved on another drive than the picture's Blender writes it whole, and back again "//" or whole: no step."""
    here = os.path.splitdrive(tempfile.gettempdir())[0].lower()
    far = next((d for d in "DCE" if os.name == "nt" and d.lower() + ":" != here and os.path.isdir(d + ":/")), None)
    if not far:
        print("RESULT not played: no second drive", flush=True)
        return
    t, f, full = pictured()
    n, was = length(), ents()
    away = tempfile.mkdtemp(prefix=WHO.decode(), dir=far + ":/").replace("\\", "/")
    try:
        for dest in (f"{away}/g.blend", f, f"{away}/h.blend"):
            bpy.ops.wm.save_as_mainfile(filepath=dest, compress=False)
            look()
            assert ents() == was, ("a save", dest, D.images["pic"].filepath, length() - n)
            bpy.ops.wm.open_mainfile(filepath=dest)
            look()
            assert ents() == was, ("opened", dest, D.images["pic"].filepath, length() - n)
            for x in (n - 1, n):
                runtime.global_goto(C, x)
                look()
                assert ents() == was and (x < n or os.path.samefile(bpy.path.abspath(D.images["pic"].filepath), full)), ("slider", dest, x)
        act(lambda: setattr(D.images["pic"], "filepath", full.replace("\\", "/")))
        assert length() == n + 1, "typed"
        no_folder()
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)
        shutil.rmtree(away, ignore_errors=True)
    print("RESULT ok  another drive", flush=True)


def test_a_recorded_modifiers_path():
    """The person's "//" to whole, and back, in a modifier of a recorded object."""
    t, _f, _full = pictured()
    whole = f"{t}/p/tex/a.mdd".replace("/", os.sep)
    act(lambda: setattr(D.objects["O"].modifiers.new("MC", "MESH_CACHE"), "filepath", "//tex/a.mdd"))
    n = length()
    for k, q in enumerate((whole, "//tex/a.mdd", whole), 1):
        act(lambda: setattr(D.objects["O"].modifiers["MC"], "filepath", q))
        assert length() == n + k, ("typed", q, length() - n)
    was = ents()
    for k, q in ((1, whole), (2, "//tex/a.mdd"), (0, "//tex/a.mdd"), (3, whole)):
        runtime.global_goto(C, n + k)
        look()
        assert D.objects["O"].modifiers["MC"].filepath == q and ents() == was, ("slider", k, D.objects["O"].modifiers["MC"].filepath)
    print("RESULT ok  a recorded modifier's path", flush=True)


def test_a_library_no_longer_used():
    """A linked object a modifier used: the modifier removed, the object deleted. Blender writes no library, and we name none."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())).replace("\\", "/")
    files(t)
    f = f"{t}/p/f.blend"
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("start")
    for g in (lambda: add("library", f"{t}/up/a.png"), lambda: gone("library"),
              lambda: D.objects.remove(next(o for o in D.objects if o.library))):
        g()
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="act")
        datarec.finish_operation("act")
        look()
    was = ents()
    assert paths._BY[2] and runtime.reg().files, "no step names the library"
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    assert not any(c == b"LI\0\0" for _p, c, _n in multires.blend_blocks(open(f, "rb").read())), "Blender itself writes the library"
    assert not raw_names(f) and not stored(f, True), (sorted(raw_names(f))[:2], stored(f, True))
    want = places()
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    bpy.ops.wm.open_mainfile(filepath=f)
    look()
    assert places() == want and ents() == was, (places(), want, len(ents() ^ was))
    print("RESULT ok  a library no longer used", want, flush=True)


def test_a_damaged_table():
    """The table of files damaged in any way costs at most the names: the file opens, its steps play, none is lost and none made.
    Only where the PC's private file is gone too (another PC) nobody knows which library a step meant: one "outside" step."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())).replace("\\", "/")
    files(t)
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("start")
    for g in (lambda: add("library", f"{t}/up/a.png"), lambda: add("image", f"{t}/up/a.png"), lambda: gone("library"),
              lambda: setattr(D.objects["O"], "location", (0, 0, 4))):
        g()
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="act")
        datarec.finish_operation("act")
        look()
    want, was, for_file, doc_of = places(), ents(), paths.for_file, persist._registry_doc
    fails, fail = [], persistence.guard.fail
    persistence.guard.fail = lambda *a, **k: (fails.append(a), fail(*a, **k))
    assert any(x[0] for x in want) and any(x[1] for x in want), want
    w = f"{t}/up/a.png"
    bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/good.blend", compress=False)
    shutil.copy(paths._pc(), f"{t}/files.txt")
    bad = {"list": [["hs:1", w]], "flat list": [1, 2], "string": "hs:", "number": 7, "null": None, "true": True, "wrong keys": {"": w, w: w, "hs:": w}, "paths as keys": lambda d: {paths.show(k): paths.show(k) for k in d},
           "wrong values": lambda d: dict(zip(d, (5, None, [w], {}))), "a list and an id": lambda d: dict(zip(d, ([w], "bpy.data.images['a.png']"))), "zero bytes": lambda d: dict.fromkeys(d, "C:/\0x"), "missing": ...}
    for what, x in bad.items():
        bpy.ops.wm.open_mainfile(filepath=f"{t}/p/good.blend")
        look()
        assert ents() == was, (what, "the good file made or lost a step")
        paths.for_file = lambda *a: x(for_file(*a) or runtime.reg().files) if callable(x) else x
        if x is ...:
            paths.for_file = for_file
            persist._registry_doc = lambda *a: json.dumps({k: v for k, v in json.loads(doc_of(*a)).items() if k != "files"}).encode()
        try:
            bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/f.blend", compress=False)
        finally:
            paths.for_file, persist._registry_doc = for_file, doc_of
        for pc in (True, False):                # this PC, and one that never saw these files
            if not pc:
                os.remove(paths._pc())
                paths._PC.clear()
                paths._READ[0] = -1
            bpy.ops.wm.open_mainfile(filepath=f"{t}/p/f.blend")
            look()
            got = places()
            new = [e.meta["label"] for h in runtime.reg().histories.values() for e in h.entries if (h.uid, e.seq) not in was]
            assert was <= ents() and new in ([], [runtime.OUTSIDE_LABEL][:not pc]), (what, pc, len(was - ents()), "lost", new, "made")
            z = [g[2] for g in want]
            assert got == want if pc else [g[2] for g in got] == z + z[-1:] * len(new), (what, pc, got, want)
            assert not held(), (what, pc, "a whole path in a step")
        shutil.copy(f"{t}/files.txt", paths._pc())          # (this PC again, with the tokens the steps hold)
        paths._PC.clear()
        paths._READ[0] = -1
        assert not fails, (what, fails)
        print("RESULT ok  damaged table:", what, flush=True)
    persistence.guard.fail = fail


def start():
    """A new file with one object, everything recorded; gives the folder."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())).replace("\\", "/")
    files(t)
    return t


def act(g):
    g()
    C.view_layer.update()
    bpy.ops.ed.undo_push(message="act")
    datarec.finish_operation("act")
    look()


def back(k, kind):
    """The slider before the file's first step and at place k: is the file there?"""
    for x in (1, k):
        runtime.global_goto(C, x)
        look()
    return there(kind)


def length():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def test_save_as_elsewhere():
    """Save As into another folder, with Blender's Remap Relative on and off: no path in our table but the very one Blender
    writes, no step made or lost, and the slider finds the file: in the session, reopened, and moved to another PC as far as Blender does.
    With Remap Relative off Blender itself breaks the path of a file still in the .blend: found again once the slider brings it back."""
    bad = []
    for kind in COLL:
        for to in ("other/g.blend", "g.blend"):             # beside the person's folder, and above it
            for remap in (True, False):
                t, me = start(), WHO.decode() + "sub"
                shutil.copytree(f"{t}/p", f"{t}/{me}")
                f, g = f"{t}/{me}/f.blend", f"{t}/{to}"
                os.makedirs(os.path.dirname(g), exist_ok=True)
                bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)

                def named_rel():
                    add(kind, f"{t}/{me}/tex/a.png")
                    for d in getattr(D, COLL[kind]):
                        if d.filepath and kind != "library":
                            d.filepath = bpy.path.relpath(bpy.path.abspath(d.filepath))
                act(named_rel)
                act(lambda: setattr(D.objects["O"], "location", (0, 0, 2)))
                bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
                was, n = ents(), length()
                what = (kind, to, "remap" if remap else "no remap")
                bpy.ops.wm.save_as_mainfile(filepath=g, compress=False, relative_remap=remap)
                bad += [(*what, "ours", q) for q in runtime.reg().files_out.values() if me in q]
                bad += [(*what, "session not found")] * (back(n, kind) < remap) + [(*what, "session steps changed")] * (ents() != was)
                bpy.ops.wm.save_mainfile(compress=False)
                for again in ("reopened", "reopened twice"):
                    bpy.ops.wm.open_mainfile(filepath=g)
                    look()
                    bad += [(*what, again, "not found")] * (back(n, kind) < remap) + [(*what, again, "steps changed")] * (ents() != was)
                    bpy.ops.wm.save_mainfile(compress=False)
                shutil.move(paths._pc(), f"{t}/files.txt")          # another PC: only the .blend and its files
                paths._PC.clear()
                paths._READ[0] = -1
                bpy.ops.wm.open_mainfile(filepath=g)
                look()
                bad += [(*what, "another PC not found")] * (remap and not back(n, kind)) + [(*what, "steps changed there")] * (ents() != was)
                shutil.move(f"{t}/files.txt", paths._pc())
                paths._READ[0] = -1
                bpy.ops.wm.open_mainfile(filepath=g)
                look()
                act(lambda: gone(kind))
                bad += [(*what, "removed not found")] * (not back(n, kind) and (remap or kind != "library"))      # (a library stays in the file, broken)
    print("RESULT", "BAD" if bad else "ok ", "save as elsewhere", bad, flush=True)
    assert not bad


def notes(path):
    """The private notes of the saves of the .blend at path."""
    return glob.glob(glob.escape(persistence.journal_path(path, False)[:-4]) + "-*.files")


def test_changed_after_a_save_elsewhere():
    """After a first save, a Save As or a copy into another folder our table names only the id. Another Blender points it to a
    file of the same name elsewhere: a step. Nothing changed, saved on another PC, a damaged private note: none."""
    cases, changes, bad, pc = [], [], [], persistence.journal_dir
    for kind in ("image", "sound", "library"):
        for how in ("first", "first, no remap", "save as", "save as, no remap", "copy", "copy, no remap", "another PC"):
            t = start()
            ext = {"image": "png", "sound": "wav", "library": "blend"}[kind]
            g, remap = f"{t}/r/g.blend", "no remap" not in how
            if not how.startswith("first"):
                bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/f.blend", compress=False)
            act(lambda: add(kind, f"{t}/p/a.png"))
            act(lambda: setattr(D.objects["O"], "location", (0, 0, 2)))
            for d in ("r/tex", "z"):
                os.makedirs(f"{t}/{d}")
                shutil.copy(f"{t}/p/a.{ext}", f"{t}/{d}/a.{ext}")
            if not how.startswith("first"):
                bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/f.blend", compress=False)
            if how == "another PC":             # there with Hindsight, and brought back
                os.makedirs(f"{t}/pc2")
                persistence.journal_dir = lambda: f"{t}/pc2"
                paths._PC.clear()
                paths._READ[0] = -1
                bpy.ops.wm.open_mainfile(filepath=f"{t}/p/f.blend")
                look()
            was = ents()
            try:
                for _ in range(3):              # (the newest note of a file only)
                    bpy.ops.wm.save_as_mainfile(filepath=g, compress=False, relative_remap=remap, copy=how.startswith("copy"))
                    if how.startswith("save as"):
                        bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/f.blend", compress=False, relative_remap=remap)
                bad += [(kind, how, "notes", len(notes(g)))] * (len(notes(g)) != 1)
            finally:
                persistence.journal_dir = pc
                paths._PC.clear()
                paths._READ[0] = -1
            cases.append((kind, how, "", g, was))
            for i, new in enumerate(("//../z/a.", "//tex/a.") if how != "another PC" else ()):
                shutil.copy(g, h := f"{t}/r/g{i}.blend")
                cases.append((kind, how, new, h, was))
                changes.append((h, COLL[kind], new + ext))
    out = subprocess.run([*OTHER, "import bpy, os\nfor f, c, q in " + repr(changes) + ":\n bpy.ops.wm.open_mainfile(filepath=f); i = [i for i in getattr(bpy.data, c) if i.filepath][0]\n"
                          " i.filepath = q; bpy.ops.wm.save_mainfile()\nprint('SAVED', flush=True); os._exit(0)"], capture_output=True, text=True)
    assert "SAVED" in out.stdout, out.stderr
    for kind, how, new, g, was in cases:
        bpy.ops.wm.open_mainfile(filepath=g)
        look()
        now = ents()
        if not (was <= now and (now != was) == bool(new)):
            bad.append((kind, how, new, "gone", len(was - now), "new", len(now - was)))
    kind, how, new, g, was = cases[0]
    whole = json.load(open(notes(g)[0], encoding="utf-8"))
    t = next(iter(whole))
    for x in ("", "[1]", "7", "{", "[" * 100000, {t: 5}, {t: []}, {t: [None]}, {t: ["C:/\0x"]}, {t: ["//tex/b.png"]}, {t: {"a": 1}}, {"": [""]}):
        with open(notes(g)[0], "w", encoding="utf-8") as fh:
            fh.write(x if isinstance(x, str) else json.dumps(x))
        bpy.ops.wm.open_mainfile(filepath=g)
        look()
        bad += [("damaged note", str(x)[:30])] * (ents() != was)
    print("RESULT", "BAD" if bad else "ok ", "changed after a save elsewhere", len(cases), bad, flush=True)
    assert not bad


def test_named_whole_in_the_next_file():
    """A picture named "//" in one file and whole in the next one of the session comes back whole there."""
    t = start()
    bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/f.blend")
    act(lambda: add("image", "//../up/a.png"))
    start()
    bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/h.blend")
    w = os.path.normpath(f"{t}/up/a.png")
    act(lambda: add("image", w))
    n = length()
    act(lambda: gone("image"))
    assert back(n, "image")
    got = [i.filepath for i in D.images if i.filepath]
    print("RESULT", "ok " if got == [w] else "BAD", "next file", got == [w], flush=True)
    assert got == [w], got


def test_another_systems_path():
    """A path as another system writes it: our step names no folder of it, and the slider brings it back as it was."""
    for p in ("/Users/" + WHO.decode() + "/pic.png",):
        t = start()
        bpy.ops.wm.save_as_mainfile(filepath=f"{t}/f.blend", compress=False)

        def typed():
            i = D.images.new("pic.png", 4, 4)
            i.source, i.filepath_raw, i.use_fake_user = "FILE", p, True
        act(typed)
        n = length()
        act(lambda: D.images.remove(D.images["pic.png"]))
        assert not held(), "a whole path in a step"
        bpy.ops.wm.save_as_mainfile(filepath=f"{t}/f.blend", compress=False)
        assert not stored(f"{t}/f.blend", True), "a whole path in the file"
        runtime.global_goto(C, n)
        look()
        assert D.images["pic.png"].filepath == p, D.images["pic.png"].filepath
        print("RESULT ok  another system's path", p[:3], flush=True)


def test_our_temporary_file():
    """The slider loads what it makes again from a temporary file of ours: nothing saved after that names it."""
    def seen(name):
        f = f"{t}/p/{name}.blend"
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
        low = open(f, "rb").read().lower()
        return [low.count("hindsight_mr_".encode(how)) for how in ("utf-8", "utf-16-le")]
    t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode()))
    os.makedirs(t + "/p")
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    ob = H.make_mesh(8, name="O")
    L.track_all()
    for act in (lambda: setattr(D.images.new("Pic", 4, 4), "use_fake_user", True), lambda: D.images.remove(D.images["Pic"])):
        act()
        C.view_layer.update()
        datarec.finish_operation("act")
        look()
    runtime.global_goto(C, globaltl.global_length(runtime.reg(), runtime._visible_uids()) - 1)
    look()
    w = D.images["Pic"].library_weak_reference
    assert w is not None and w.id_name == "IMPic", "the slider loaded no snapshot: this test tests nothing"
    assert seen("image") == [0, 0]
    assert b"hindsight_mr_" not in multires.snapshot_bytes(D.images["Pic"])
    ob.data.materials.append(D.materials.new("Skin"))
    ob.shape_key_add(name="Basis")
    multires.restore(ob, multires.pack(multires.snapshot_bytes(ob.data)))
    assert ob.data.library_weak_reference is not None and seen("mesh") == [0, 0]
    whole = os.path.join(tempfile.gettempdir(), "hindsight_mr_old.blend")
    D.images["Pic"].library_weak_reference.filepath = whole              # as a file from before has it
    ob.data.library_weak_reference.filepath = t + "/own.blend"           # the person's own append
    was = ents()
    assert seen("old")[0] >= 1
    paths.clean_old(runtime.reg())
    assert seen("cleaned") == [0, 0] and ents() == was
    assert ob.data.library_weak_reference.filepath == t + "/own.blend"


def test_our_temporary_file_multires():
    """The real slider over steps of "Record Multires": nothing of our temporary file in the .blend, no datablock nobody made."""
    from tests import test_bl_multires as M
    plain = M.setup

    def with_group(*a):
        ob = plain(*a)
        g = D.node_groups.new("Grp", "ShaderNodeTree")
        g.use_fake_user = True
        m = ob.data.materials[0]
        m.use_nodes = True
        m.node_tree.nodes.new("ShaderNodeGroup").node_tree = g
        m.node_tree.nodes.new("ShaderNodeTexCoord").object = e = D.objects.new("Aim", D.lights.new("Aim", "POINT"))
        C.scene.collection.objects.link(e)
        return ob

    def every():            # (a library any append leaves in memory is never written)
        return sorted((k, d.name) for k in dir(D) if isinstance(getattr(D, k), bpy.types.bpy_prop_collection) for d in getattr(D, k)
                      if not isinstance(d, bpy.types.Library))
    M.setup = with_group
    try:
        ob, states = M.three_visits()
    finally:
        M.setup = plain
    f, was = os.path.join(os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())), "m.blend"), every()
    M.check_positions(ob, states, [2, 1, 0, 1, 3, 0, 3])
    assert ob.data.library_weak_reference is not None, "the slider loaded nothing: this test tests nothing"
    now = every()
    bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
    low = open(f, "rb").read().lower()
    got = [low.count("hindsight_mr_".encode(how)) for how in ("utf-8", "utf-16-le")]
    print("RESULT", "ok " if got == [0, 0] and now == was else "BAD", "Multires by the slider", got, sorted(set(now) ^ set(was)), flush=True)
    prefs.FORCE["record_multires"] = None
    assert got == [0, 0] and now == was


@contextlib.contextmanager
def disk_asked():
    """Every file named srv*.png the block asks the disk about (Blender's own C code isn't seen): a server that is gone takes seconds to answer."""
    asked, mods = [], [(m, n, getattr(m, n)) for m, n in ((os.path, "exists"), (os.path, "isfile"), (os.path, "isdir"), (os.path, "getsize"), (os, "stat"), (os, "lstat"))]

    def stand_in(f):
        def g(p, *a, **k):
            if isinstance(p, str) and "srv" in os.path.basename(p):
                asked.append(p)
                return False
            return f(p, *a, **k)
        return g
    for m, n, f in mods:
        setattr(m, n, stand_in(f))
    try:
        yield asked
    finally:
        for m, n, f in mods:
            setattr(m, n, f)


def test_no_question_to_the_disk():
    """A save and an opening never ask whether a file is there, on a server, a network drive or this PC's disk: no step made or lost."""
    bad = []
    for remap in (True, False):
        t = start()

        def pictures():
            for i, p in enumerate(("\\\\hs-no-such-nas\\share\\tex\\srv0.png", "Q:\\tex\\srv1.png", f"{t}/p/srv2.png")):
                im = D.images.new(f"P{i}", 4, 4)
                im.source, im.use_fake_user, im.filepath_raw = "FILE", True, p
        act(pictures)
        was, n = ents(), length()
        a, b, c = f"{t}/p/a.blend", f"{t}/r/s/b.blend", f"{t}/z/c.blend"
        for x in (b, c):
            os.makedirs(os.path.dirname(x))
        for what, g in (("first save", lambda: bpy.ops.wm.save_as_mainfile(filepath=a, relative_remap=remap)),
                        ("save as", lambda: bpy.ops.wm.save_as_mainfile(filepath=b, relative_remap=remap)),
                        ("save copy", lambda: bpy.ops.wm.save_as_mainfile(filepath=c, relative_remap=remap, copy=True)),
                        *((f"opening {x[-7:]}", lambda x=x: bpy.ops.wm.open_mainfile(filepath=x)) for x in (a, b, c))):
            with disk_asked() as asked:
                g()
                look()
            bad += [(remap, what, sorted(set(asked)))] * bool(asked) + [(remap, what, "steps changed")] * (ents() != was)
        act(lambda: [D.images.remove(i) for i in list(D.images) if "srv" in i.filepath])
        runtime.global_goto(C, n)
        look()
        got = sorted(bpy.path.abspath(i.filepath).replace("\\", "/").rpartition("/")[2] for i in D.images if "srv" in i.filepath)
        bad += [(remap, "not back", got)] * (got != ["srv0.png", "srv1.png", "srv2.png"])
    print("RESULT", "BAD" if bad else "ok ", "no question to the disk", bad, flush=True)
    assert not bad


def test_folder_whose_lower_case_is_longer():
    """The table names a file nothing uses any more from the .blend's folder, whole, whatever letters that folder has."""
    t = start()
    d = f"{t}/Stra\u00dfe \u0130\u0130 \u1e9e"
    shutil.copytree(f"{t}/p", f"{d}/tex")
    act(lambda: add("image", f"{d}/tex/a.png"))
    n = length()
    act(lambda: gone("image"))
    was, lower = ents(), os.path.normcase
    os.path.normcase = lambda p: lower(p).lower()       # (Windows keeps the length; Python's own lower() doesn't)
    try:
        bpy.ops.wm.save_as_mainfile(filepath=f"{d}/f.blend", compress=False)
        got = list(runtime.reg().files_out.values())
    finally:
        os.path.normcase = lower
    bpy.ops.wm.open_mainfile(filepath=f"{d}/f.blend")
    look()
    print("RESULT", "ok " if got == ["//tex/a.png"] else "BAD", "lower case", ascii(got), flush=True)
    assert got == ["//tex/a.png"] and ents() == was and back(n, "image")


def test_no_private_note():
    """A .blend1 and a copy made by hand have no private note of their own save: no step made or lost, the picture is found."""
    bad, versions = [], C.preferences.filepaths.save_version
    C.preferences.filepaths.save_version = 1
    try:
        for remap in (True, False):
            t = start()
            g = f"{t}/r/g.blend"
            os.makedirs(f"{t}/r/copy")
            bpy.ops.wm.save_as_mainfile(filepath=f"{t}/p/f.blend")
            act(lambda: add("image", f"{t}/p/a.png"))
            act(lambda: setattr(D.objects["O"], "location", (0, 0, 2)))
            was, n = ents(), length()
            bpy.ops.wm.save_as_mainfile(filepath=g, relative_remap=remap)
            shutil.copy(g, f"{t}/r/copy/hand.blend")
            bpy.ops.wm.save_mainfile()
            [os.remove(x) for x in notes(g)]
            for x in (f"{t}/r/copy/hand.blend", g + "1"):
                os.replace(x, y := x.replace(".blend", "_.blend").removesuffix("1"))
                bpy.ops.wm.open_mainfile(filepath=y)
                look()
                bad += [(remap, y[-14:], "steps changed")] * (ents() != was)
                act(lambda: gone("image"))
                bad += [(remap, y[-14:], "not found")] * (not back(n, "image"))
    finally:
        C.preferences.filepaths.save_version = versions
    print("RESULT", "BAD" if bad else "ok ", "no private note", bad, flush=True)
    assert not bad


def test_no_private_folder():
    """Where the PC's private folder can't be made the slider still finds the file in this session."""
    was = persistence.journal_dir

    def none():
        raise FileExistsError("a file stands there")
    persistence.journal_dir = none
    try:
        t = start()
        n = length() + 1
        act(lambda: add("image", f"{t}/up/a.png"))
        act(lambda: gone("image"))
        assert length() == n + 1 and not held(), (length(), n)
        assert back(n, "image")
        print("RESULT ok  no private folder", flush=True)
    finally:
        persistence.journal_dir = was


def test_two_blenders():
    """Two Blenders note new files at the same moment: every line is whole in the private file."""
    d = tempfile.mkdtemp().replace("\\", "/")
    code = """if 1:
        import sys, os, time
        sys.path.insert(0, %r)
        import bpy, tests.harness as H
        from hindsight.bl import paths, persistence
        persistence.journal_dir = lambda: %r
        H.fresh()
        open(%r + str(os.getpid()), "w").close()
        while len([x for x in os.listdir(%r) if x.startswith("ready")]) < 2: time.sleep(.001)
        for r in range(400): paths.hide(%r + "/two/%%d/%%d.png" %% (os.getpid(), r))
        sys.stdout.flush(); os._exit(0)""" % (os.path.dirname(os.path.dirname(os.path.abspath(__file__))), d, d + "/ready", d, d)
    ps = [subprocess.Popen([*OTHER, code], stdout=subprocess.DEVNULL) for _ in range(2)]
    [p.wait(120) for p in ps]       # (not how they end: 5.0's module crashes while closing, after an import alone too)
    ls = [x.partition("\t") for x in open(d + "/files.txt", encoding="utf-8").read().split("\n") if x]
    whole = {w for t, _, w in ls if t.startswith("hs:") and t.endswith("/" + os.path.basename(w)) and "two" in w}
    print("RESULT", "ok " if len(whole) == len(ls) == 800 else "BAD", "two Blenders", len(whole), "of 800 whole, lines", len(ls), flush=True)
    assert len(whole) == len(ls) == 800


def test_image(): all_of("image")
def test_sound(): all_of("sound")
def test_clip(): all_of("clip")
def test_volume(): all_of("volume")
def test_library(): all_of("library")


if __name__ == "__main__":
    print("RESULT product", runtime.__file__)
    for t in (test_old_file, test_old_file_worked_on_and_undone, test_a_line_cut_short, test_only_what_blender_writes, test_a_library_no_longer_used, test_spelling, test_words_and_modifiers,
              test_other_slashes_and_case, test_from_the_folder_of_no_file, test_respelled_after_the_first_save,
              test_a_cache_files_layer_and_a_brushes_icon, test_another_drive, test_a_recorded_modifiers_path,
              test_a_modifiers_file, test_a_damaged_table, test_save_as_elsewhere, test_changed_after_a_save_elsewhere, test_named_whole_in_the_next_file,
              test_another_systems_path, test_no_private_folder, test_our_temporary_file, test_our_temporary_file_multires,
              test_no_question_to_the_disk, test_folder_whose_lower_case_is_longer, test_no_private_note, test_two_blenders, test_image, test_sound, test_clip, test_volume, test_library):
        H.run(t)
    H.finish()
