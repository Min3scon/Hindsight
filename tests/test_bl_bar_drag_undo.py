import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#578: a drag of the timeline bar that takes an added object away and makes it anew goes onto Blender's undo, once, at
its release. Without that entry the next Ctrl+Z ended the real Blender. The drag is the bar's own, the undo is real."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.test_bl_evening_rest import bar, look
from tests.t1_real_undo import RealUndo
from hindsight.bl import datarec, prefs, runtime

C = bpy.context


def ids():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def played(path, want, wide=True):
    """a cube is added and moved twice, the bar is dragged along path: want entries on Blender's undo, no step made or cut;
    Ctrl+Z puts back what stood before the drag"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = wide
    u = RealUndo()
    try:
        u.op("add cube", lambda: T.add_primitive("cube", (0, -5, 0)).run())
        for z in (1, 2):
            u.op("move cube", lambda: T.translate("Cube", (0, 0, z)).run())
        n, before, stack, scene = runtime.scrub_info(C)["len"], ids(), len(u.stack), L.snap()
        end = n if path[-1] == "end" else path[-1]
        bar([n if p == "end" else p for p in path])
        assert runtime.scrub_info(C)["pos"] == end, "the drag did not land"
        assert len(u.stack) - stack == want, f"{len(u.stack) - stack} entries on Blender's undo, not {want}"
        assert ids() == before, "the drag made or cut a step"
        if want:
            label, problems = u.move("undo")
            assert not problems, f"undo to '{label}': {problems}"
            assert L.snap() == scene and runtime.scrub_info(C)["pos"] == n, "Ctrl+Z did not put back what stood before the drag"
            label, problems = u.move("redo")
            assert not problems and runtime.scrub_info(C)["pos"] == end, f"redo to '{label}': {problems}"
            assert ids() == before, "undo and redo made or cut a step"
    finally:
        u.close()


def test_there_and_back():
    played([0, "end"], 1)


def test_to_the_start():
    played([1, 0], 1)


def test_one_step_back():
    for wide in (True, False):
        played([1], 1, wide)


def test_there_and_back_over_moves_is_no_entry():
    played([2, "end"], 0)


def leap(way, n):
    """n of Blender's undos or redos in one, as Edit > Undo History does: its handlers run once"""
    lists = [getattr(bpy.app.handlers, f"{w}_{p}") for w in ("undo", "redo") for p in ("pre", "post")]
    held = [list(x) for x in lists]
    runtime.before_undo()
    for x in lists:
        x.clear()
    try:
        for _ in range(n):
            getattr(bpy.ops.ed, way)()
    finally:
        for x, y in zip(lists, held):
            x.extend(y)
    getattr(runtime, "on_" + way)()


def landed(acts, want):
    """three moves, then acts: a number is a drag of the bar there, "move" a move, (way, n) n of Blender's undos in one. The bar
    stands at want ("end": its end) and the move after it cuts nothing the bar doesn't stand in front of"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = True
    u, x = RealUndo(), iter(range(1, 99))

    def move():
        u.op("move", lambda: T.translate("O", (next(x), 0, 0)).run())
    try:
        for _ in range(3):
            move()
        for a in acts:
            if a == "move":
                move()
            elif isinstance(a, int):
                bar([runtime.scrub_info(C)["pos"], a])
            else:
                before = ids()
                leap(*a)
                assert ids() == before, f"{a} made or cut a step"
        at = runtime.scrub_info(C)
        assert at["pos"] == (at["len"] if want == "end" else want), f"the bar is at {at['pos']} of {at['len']}, not {want}"
        kept = [s for v in ids().values() for s in v][:at["pos"]]
        move()
        assert [s for v in ids().values() for s in v][:-1] == kept, "the move after it cut a step"
    finally:
        u.close()


def test_undo_history_to_a_place_no_step_shows():
    """the bar goes to its end with the end's state: the next change cuts nothing (#578)"""
    landed([1, "move", ("undo", 2), ("redo", 2)], "end")
    landed([1, 3, "move", ("undo", 5)], "end")
    landed([("undo", 1), 1, ("undo", 2)], 1)                  # the scene is the one after move 1: the bar stands where it shows
    landed([1, ("undo", 1), ("redo", 1)], 1)
    landed([1, 2, ("undo", 1)], 1)


def test_a_mode_seen_inside_an_undo_makes_no_step():
    runtime.before_undo()
    seen = []
    active, runtime._active = runtime._active, lambda: seen.append(1)
    try:
        runtime.check_mode_transition()
        assert not seen, "it looked at the mode before the slider followed"
        runtime._after_native_undo()
        assert not runtime._IN_UNDO[0]
    finally:
        runtime._active = active


def in_a_mode(mode, older):
    """Blender's undo ends in a mode, with the mesh of before the last mesh step (older) or the same one: no step is lost, and
    with the same mesh the bar goes back by the one step undone and nothing is made"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    o = H.make_mesh(8, name="O")
    o.data.color_attributes.new("C", "FLOAT_COLOR", "POINT")
    L.track_all()
    datarec.finish_operation("set up")
    look()
    u = RealUndo()

    def to(m):
        if C.object.mode != m:
            bpy.ops.object.mode_set(mode=m)
        look()

    def act(f):
        f()
        o.data.update()
        o.update_tag()
        C.view_layer.update()
        datarec.finish_operation("act")
        look()
    try:
        acts = [lambda: setattr(o.data.vertices[3].co, "z", 2.0), lambda: setattr(o.location, "x", 1.0)]
        if not older:
            act(acts.pop(0))
        to(mode)
        u.push("in the mode")
        to("OBJECT")
        for f in acts:
            act(f)
        to("EDIT")
        u.push("a drag")
        before, at = ids(), runtime.history_of(C.object).cursor
        bpy.ops.ed.undo()
        assert C.object.mode == mode
        look()
        if not older:
            assert runtime.history_of(C.object).cursor == at - 1, "the bar did not go back by the one step"
        to("OBJECT")
        lost = {h: set(v) - set(ids().get(h, ())) for h, v in before.items()}
        assert not any(lost.values()), f"{mode}, older mesh {older}: steps lost {lost}"
        assert older or ids() == before, f"{mode}: a step nobody made"
    finally:
        u.close()


def test_an_undo_that_ends_in_a_mode_loses_no_step():
    for mode in ("SCULPT", "WEIGHT_PAINT", "VERTEX_PAINT"):
        in_a_mode(mode, True)
        in_a_mode(mode, False)
    in_a_mode("OBJECT", True)
    in_a_mode("OBJECT", False)
    in_a_mode("EDIT", False)


def test_what_blender_makes_a_picture_of_is_set_aside_not_removed():
    """#1035: Blender's preview thread reads on in a removed datablock: one with a preview stays, hidden, without a user."""
    import os
    import tempfile
    from hindsight.bl import idmap, persistence
    from hindsight.bl.adapters import core, loose, materials
    two_objects(False)
    C.view_layer.objects.active.location.x += 1
    look()
    assert any(h.entries for h in runtime.reg().all()), "a step for the save to read"
    m, im, plain = bpy.data.materials.new("Seen"), bpy.data.images.new("Pic", 4, 4), bpy.data.materials.new("Unseen")
    m.use_nodes = True
    m.node_tree.nodes.new("ShaderNodeTexImage").image = im
    m.use_fake_user = True
    u, sid = idmap.uid_of(m, create=True), m.session_uid
    idmap.uid_of(im, create=True)
    m.preview_ensure()
    im.preview_ensure()
    rec = materials.material_record(m)
    loose._remove("materials", plain, True)
    assert "Unseen" not in bpy.data.materials, "no picture of this one: it goes"
    loose._remove("materials", m, True)
    assert m.users == 0 and im.users == 0 and "Seen" not in bpy.data.materials, "its name and what it used are free"
    loose._remove("images", im, True)
    assert "Pic" not in bpy.data.images and m not in loose._loose_mats() and im not in list(loose._ids("images"))
    path = os.path.join(tempfile.mkdtemp(), "saved.blend")
    was_s, persistence.READ_S = persistence.READ_S, 0       # a slow computer: the save has no time to read what the steps name
    persistence._READ.clear()
    persistence._NAMED.clear()
    try:
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    finally:
        persistence.READ_S = was_s
    with bpy.data.libraries.load(path) as (there, _):
        left = [n for n in (*there.materials, *there.images) if n.startswith(core.HELD)]
    assert not left, f"in the saved file: {left}"
    materials.write_material(u, rec, "materials")
    assert (m.name, m.session_uid, len(bpy.data.materials)) == ("Seen", sid, len({x.name for x in bpy.data.materials}))
    assert idmap.find(u) == m and any(n.type == "TEX_IMAGE" for n in m.node_tree.nodes), "the way forward takes the same one"


def test_an_image_a_texture_and_a_light_are_taken_again_as_they_were():
    """#1035: made anew from its snapshot an image could differ from the recorded one: a step nobody made. The same ones come
    back, and a picture painted on has at each place the pixels it had there."""
    H.fresh()
    prefs.FORCE["record_scope"], prefs.FORCE["record_texture_painting"] = "EVERYTHING", True
    ob = H.make_mesh(8, name="O")
    H.enter(ob, "TEXTURE_PAINT")        # (4.2 makes its brush now, not in between)
    H.enter(ob, "OBJECT")
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = True

    def make():
        im, t, li = bpy.data.images.new("Photo", 4, 4), bpy.data.textures.new("Tex", "IMAGE"), bpy.data.lights.new("Li", "SPOT")
        m = bpy.data.materials.new("Mat")
        m.use_nodes = True
        m.node_tree.nodes.new("ShaderNodeTexImage").image = t.image = im
        ob.data.materials.append(m)
        t.use_fake_user = li.use_fake_user = True
        for x in (im, t, li, m):
            x.preview_ensure()

    def them():
        return [(x.name, x.session_uid, x.users, x.use_fake_user) for x in (
            bpy.data.images["Photo"], bpy.data.textures["Tex"], bpy.data.lights["Li"], bpy.data.materials["Mat"])]
    u = RealUndo()
    try:
        u.op("make", make)
        made, one = them(), runtime.scrub_info(C)["len"]
        assert bpy.data.textures["Tex"].image == bpy.data.images["Photo"]
        u.op("move", lambda: T.translate("O", (0, 0, 1)).run())
        before, n = ids(), runtime.scrub_info(C)["len"]
        bar([0, n])
        assert ids() == before and them() == made, f"{them()}, not {made}"
        assert bpy.data.textures["Tex"].image == bpy.data.images["Photo"]
        for way in ("undo", "redo"):
            label, problems = u.move(way)
            assert not problems and ids() == before, f"{way} to '{label}': {problems}"
        u.op("move", lambda: T.translate("O", (0, 0, 1)).run())
        assert sum(map(len, ids().values())) == sum(map(len, before.values())) + 1, "one move, one step"
    finally:
        u.close()
    im, ob = bpy.data.images["Photo"], bpy.data.objects["O"]      # (new after an undo)
    H.enter(ob, "TEXTURE_PAINT")
    look()
    n, seen = runtime.scrub_info(C)["len"], {}
    seen[n] = seen[one] = list(im.pixels)
    for k in (1, 2):
        im.pixels = [k / 4] * 64
        im.update()
        assert H.commit(ob) is not None, "the stroke made no step"
        look()
        seen[runtime.scrub_info(C)["len"]] = list(im.pixels)
    H.enter(ob, "OBJECT")
    look()
    before = ids()
    for path in ([0, one], [n + 1], [0, n + 2], [0, n], [n + 2], [0, n + 1]):
        bar(path)
        assert runtime.scrub_info(C)["pos"] == path[-1] and ids() == before, f"{path}: at {runtime.scrub_info(C)['pos']}, {ids()}, not {before}"
        assert list(bpy.data.images["Photo"].pixels) == seen[path[-1]], f"{path}: other pixels"
    assert len(seen) == 4 and len({str(v) for v in seen.values()}) == 3


def aside():
    from hindsight.bl.adapters.core import HELD
    return [f"{c} {x.name}" for c in ("images", "textures", "lights", "materials") for x in getattr(bpy.data, c) if x.name.startswith(HELD)]


def two_objects(wide):
    H.fresh()
    prefs.FORCE["record_scope"], prefs.FORCE["record_texture_painting"] = "EVERYTHING", False
    for name in "AB":
        H.make_mesh(8, name=name)
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = wide
    C.view_layer.objects.active = bpy.data.objects["A"]
    look()


def test_there_and_back_over_a_change_sets_one_copy_aside():
    """#1035: every trip over a change of an image, texture or light with a preview left two more copies set aside."""
    two_objects(True)
    D = bpy.data

    def make():
        for x in (D.lights.new("Li", "SPOT"), D.images.new("Im", 4, 4), D.textures.new("Te", "CLOUDS")):
            x.use_fake_user = True
            x.preview_ensure()

    def change(k):
        D.lights["Li"].energy, D.images["Im"].alpha_mode, D.textures["Te"].noise_scale = 70 + k, ("PREMUL", "NONE")[k], 1.5 + k

    def them():
        return [D.lights["Li"].energy, D.images["Im"].alpha_mode, D.textures["Te"].noise_scale] + [
            (x.name, x.use_fake_user, x.users) for c in (D.lights, D.images, D.textures) for x in c if not x.name.startswith(".")]
    u, seen = RealUndo(), {}
    try:
        for name, fn in (("make", make), ("change", lambda: change(0)), ("change again", lambda: change(1))):
            u.op(name, fn)
            seen[runtime.scrub_info(C)["len"]] = them()
        before, (one, two, n) = ids(), seen
        for _ in range(4):
            for path in ([n, two], [two, n]):
                bar(path)
                assert them() == seen[path[-1]] and ids() == before, f"{path}: {them()}, not {seen[path[-1]]}"
        assert len(aside()) == 3, f"one change, one copy of each: {aside()}"
        for _ in range(4):
            for path in ([n, two, one], [one, n], [n, 0], [0, one], [one, 0], [0, n]):
                bar(path)
                assert ids() == before and (not path[-1] or them() == seen[path[-1]]), f"{path}: {them()}"
        assert len(aside()) <= 6, f"no more than the states there were: {aside()}"
        D.images["Im"].pixels = [0.5] * 64          # painted, no stroke recorded: back over the making it is as it was made
        D.images["Im"].update()
        im = D.images["Im"].session_uid
        bar([n, 0, n])                              # (to the same state: the painted one itself is taken again)
        assert D.images["Im"].session_uid == im and list(D.images["Im"].pixels)[:4] == [0, 0, 0, 1], list(D.images["Im"].pixels)[:4]
    finally:
        u.close()


def test_a_persons_action_is_left_alone():
    """#1035: a light with a preview is set aside, its action isn't: it keeps its name, keys and fake user, and is in the saved file."""
    import os
    import tempfile
    D = bpy.data
    KEYS = [(1, 10), (50, 500)]

    def light(name="Li"):
        li = D.lights.new(name, "SPOT")
        li.use_fake_user = True
        li.preview_ensure()

    def keys(shield):
        li = D.lights["Li"]
        for f, v in KEYS:
            li.energy = v
            li.keyframe_insert("energy", frame=f)
        li.animation_data.action.use_fake_user = shield

    def colour():
        D.lights["Li"].color = (1, .5, .25)

    def of(a):
        curves = a.layers[0].strips[0].channelbags[0].fcurves if hasattr(a, "layers") else a.fcurves
        return [tuple(k.co) for c in curves for k in c.keyframe_points]

    def pick():
        light("Li2")
        a = D.actions["LiAction"]
        ad = D.lights["Li2"].animation_data_create()
        ad.action = a
        if hasattr(a, "slots"):
            ad.action_slot = a.slots[0]

    def saved():
        """the actions in the saved file: name -> keys"""
        path = os.path.join(tempfile.mkdtemp(), "saved.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
        with D.libraries.load(path) as (there, here):
            names = list(there.actions)
            here.actions = list(names)
        got = {n: of(a) for n, a in zip(names, here.actions)}
        for a in here.actions:
            D.actions.remove(a)
        return got
    for shield in (True, False):
        two_objects(True)
        u = RealUndo()
        try:
            u.op("make", light)
            none = runtime.scrub_info(C)["len"]
            u.op("keys", lambda: keys(shield))
            one = runtime.scrub_info(C)["len"]
            if shield:                              # back before the keys, something else done there
                bar([one, none])
                a = D.actions["LiAction"]
                assert a.use_fake_user and of(a) == KEYS, f"{a} {a.use_fake_user} {of(a)}"
                u.op("colour", colour)
                assert D.actions["LiAction"].use_fake_user and saved() == {"LiAction": KEYS}, f"in the file: {saved()}"
                continue
            u.op("colour", colour)
            before, n = ids(), runtime.scrub_info(C)["len"]
            for path in ([n, one], [one, n], [n, none], [none, n], [n, one]):
                bar(path)
                li = D.lights["Li"]
                a = li.animation_data and li.animation_data.action
                assert ids() == before and (of(a) if a else []) == (KEYS if path[-1] != none else []), f"{path}: {ids()} {a}"
            D.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=False)
            look()
            for path in ([one, n], [n, none], [none, one]):
                bar(path)
                assert ids() == before, f"purged, {path}: {ids()}, not {before}"
            u.op("pick", pick)
            assert of(D.lights["Li2"].animation_data.action) == KEYS
            there = saved()
            assert D.lights["Li2"].animation_data.action.name in there and all(k == KEYS for k in there.values()), f"in the file: {there}"
        finally:
            u.close()


def test_a_material_set_aside_is_in_no_other_objects_slot():
    """#1035: A's slider back over the making of a material B used too: B's slot got the empty one set aside."""
    two_objects(False)
    D = bpy.data

    def act(name):
        C.view_layer.objects.active = D.objects[name]
        look()

    def make():
        m = D.materials.new("Red")
        m.use_nodes, m.diffuse_color = True, (1, 0, 0, 1)
        m.preview_ensure()
        D.objects["A"].data.materials.append(m)

    def blue():
        D.objects["B"].data.materials[0] = D.materials.new("Blue")
    u = RealUndo()
    try:
        u.op("make", make)
        act("B")
        u.op("give", lambda: D.objects["B"].data.materials.append(D.materials["Red"]))
        u.op("other", blue)
        before, n = ids(), runtime.scrub_info(C)["len"]
        act("A")
        a = runtime.scrub_info(C)["len"]
        bar([a, 0])
        act("B")
        bar([n, n - 1])
        assert any(a.startswith("materials") for a in aside()) and D.objects["B"].data.materials[0] is None, D.objects["B"].data.materials[0]
        act("A")
        bar([0, a])
        red = D.materials["Red"]
        assert D.objects["A"].data.materials[0] == red == D.objects["B"].data.materials[0], "both have it again"
        assert tuple(red.diffuse_color) == (1, 0, 0, 1) and len(red.node_tree.nodes) == 2 and ids() == before
    finally:
        u.close()


def test_the_nodes_of_a_material_set_aside_stay_where_they_stood():
    """The slider before the material and back: its nodes lay on top of each other in the Shader Editor, all at (0, 0)."""
    H.fresh()
    H.make_mesh(8, name="O")
    C.view_layer.update()
    L.track_all()
    look()
    u = RealUndo()
    try:
        def make():
            _painted()
            tree = bpy.data.materials["Shown"].node_tree
            tree.nodes["Principled BSDF"].location = (-450, 60)
            tree.nodes.new("ShaderNodeTexImage").image = bpy.data.images.new("Pic", 4, 4)
        u.op("material", make)
        places = lambda: {n.name: tuple(n.location) for n in bpy.data.materials["Shown"].node_tree.nodes if n.bl_idname != "ShaderNodeTexImage"}
        was, n = places(), runtime.scrub_info(C)["len"]
        bar([0])
        assert "Shown" not in bpy.data.materials and not bpy.data.materials[0].node_tree.nodes.get("Image Texture"), "aside, and its picture free"
        bar([n])
        assert places() == was and len(bpy.data.materials["Shown"].node_tree.nodes) == 3, (was, places())
    finally:
        u.close()


def _data(coll, *args):
    ob = bpy.data.objects.new("Gone", getattr(bpy.data, coll).new("Gone", *args))
    C.collection.objects.link(ob)


# every kind of thing that is added and deleted again: how it is made (None: the collection or the scene itself)
KINDS = {"mesh": lambda: _data("meshes"), "curve": lambda: _data("curves", "CURVE"), "text": lambda: _data("curves", "FONT"),
         "light": lambda: _data("lights", "POINT"), "camera": lambda: _data("cameras"), "armature": lambda: _data("armatures"),
         "empty": lambda: C.collection.objects.link(bpy.data.objects.new("Gone", None)), "volume": lambda: _data("volumes"),
         "hair": lambda: _data("hair_curves"), "cloud": lambda: _data("pointclouds"),
         "pencil": lambda: _data("grease_pencils_v3" if hasattr(bpy.data, "grease_pencils_v3") else "grease_pencils"),
         "collection": lambda: C.scene.collection.children.link(bpy.data.collections.new("Gone")),
         "scene": lambda: bpy.data.scenes.new("Gone")}


def _delete(kind):
    coll = getattr(bpy.data, {"collection": "collections", "scene": "scenes"}.get(kind, "objects"))
    coll.remove(coll["Gone"])


KEYED = 'nodes["Principled BSDF"].inputs["Metallic"].default_value'

KEYS = [("Shown", [0.6, 0.1])] if bpy.app.version >= (5, 1, 0) else []      # (before 5.1 the marker stays after Ctrl+Shift+Z: #1086)


def _painted():
    """a material Blender has made a picture of, as every material shown in a window (in the background nothing makes one)"""
    m = bpy.data.materials.new("Shown")
    m.use_nodes = True
    m.preview_ensure()
    bpy.data.objects["O"].data.materials.append(m)
    for frame, value in ((1, 0.6), (40, 0.1)) if KEYS else ():
        m.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = value
        m.node_tree.keyframe_insert(KEYED, frame=frame)


def _keys():
    """(material, its keys) of every material"""
    acts = {m.name: m.node_tree.animation_data.action for m in bpy.data.materials if m.node_tree.animation_data}
    return [(n, [round(k.co.y, 3) for k in (getattr(a, "fcurves", None) or a.layers[0].strips[0].channelbags[0].fcurves)[0].keyframe_points]) for n, a in acts.items()]


def test_ctrl_z_after_a_drag_over_a_material_and_a_deletion():
    """The material the drag set aside is itself again after Ctrl+Z, not under its set-aside id: the drag's own entry was not
    known again then, and the marker stood before the step that deleted a thing, whatever its kind; the next move made a step."""
    wrong = []
    for kind, make in KINDS.items():
        if kind == "cloud" and not hasattr(bpy.data.pointclouds, "new") or kind == "pencil" and (bpy.app.version < (4, 3) or bpy.app.version[:2] == (5, 0)):     # (5.0: #1086)
            continue        # (4.2 has no way to make them here)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        C.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        C.scene.hindsight.use_global = True
        u = RealUndo()
        try:
            u.op("add", make)
            u.op("delete", lambda: _delete(kind))
            u.op("material", _painted)
            u.op("move", lambda: T.translate("O", (0, 0, 1)).run())
            n, before, scene, seen = runtime.scrub_info(C)["len"], ids(), L.snap(), []
            bar([0])
            for do, pos in (("undo", n), ("redo", 0), ("undo", n), (None, 1), (None, n)):
                u.move(do) if do else bar([pos])
                at = runtime.scrub_info(C)["pos"]
                seen.append((do or "bar", at, n, ids() == before, pos != n or L.snap() == scene))
                if at != pos or not all(seen[-1][3:]):
                    wrong.append(kind)
            for i in range(4):
                u.op("move", lambda: T.translate("O", (0, 0, 1)).run())
            i = runtime.scrub_info(C)
            seen.append(("four moves", i["pos"], i["len"], sum(map(len, ids().values())) - sum(map(len, before.values())), all(ids().get(h, [])[:len(e)] == e for h, e in before.items()), _keys()))
            if seen[-1][1:] != (n + 4, n + 4, 4, True, KEYS):
                wrong.append(kind)
            print("RESULT", kind, "wrong" if kind in wrong else "right", seen)
        finally:
            u.close()
    assert not wrong, f"marker, steps or scene wrong after {sorted(set(wrong))}"


if __name__ == "__main__":
    for t in (test_the_nodes_of_a_material_set_aside_stay_where_they_stood, test_ctrl_z_after_a_drag_over_a_material_and_a_deletion, test_a_persons_action_is_left_alone, test_there_and_back_over_a_change_sets_one_copy_aside, test_a_material_set_aside_is_in_no_other_objects_slot, test_an_image_a_texture_and_a_light_are_taken_again_as_they_were, test_what_blender_makes_a_picture_of_is_set_aside_not_removed, test_an_undo_that_ends_in_a_mode_loses_no_step, test_undo_history_to_a_place_no_step_shows, test_a_mode_seen_inside_an_undo_makes_no_step, test_there_and_back, test_to_the_start, test_one_step_back, test_there_and_back_over_moves_is_no_entry):
        H.run(t)
    H.finish()
