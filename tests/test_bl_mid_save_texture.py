import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Everything that can have a preview, and a save at every place of the slider: what Blender does by itself (a preview, a picture
drawn) is no change, so the save makes no step and cuts none; the file opens at that place and every place shows what it showed.
A change made without Hindsight is one step, and nothing goes. A preview chosen by hand is a change."""
import subprocess, tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded
from hindsight.bl import datarec, persistence, prefs, runtime
from hindsight.bl.idmap import HELD

D, C = bpy.data, bpy.context
DIR = tempfile.mkdtemp(prefix="hindsight_mid_save_")
FILE, PNG = os.path.join(DIR, "a.blend"), os.path.join(DIR, "pic.png")
OTHER = ([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "--python-expr"] if bpy.app.binary_path
         else [sys.executable, "-c"])
SEEDS = (0, 7)
place = lambda: tuple(int(runtime.scrub_info(C)[k]) for k in ("pos", "len"))
mine = lambda c: [x for x in getattr(D, c) if not x.name.startswith(HELD)]


def steps():
    return {(h.uid, e.seq): repr([(r.adapter, sorted(r.changes.items(), key=repr)) for r in h.step(i).records] if h.step(i) else None)
            for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}


KINDS = {"textures": ("CLOUDS",), "images": (4, 4), "materials": (), "lights": ("POINT",), "worlds": (), "node_groups": ("ShaderNodeTree",),
         "actions": (), "linestyles": (), "collections": (), "objects": (None,)}


def pictures(drawn=False):      # as Blender makes them in a window
    for x in (C.scene, *(x for c in KINDS for x in mine(c))):
        x.preview_ensure()
        if drawn and isinstance(x, bpy.types.Texture):
            x.asset_generate_preview()      # (it reads the texture's picture, as drawing it does)


def new(kind):
    def new_thing():
        x = getattr(D, kind).new("Kind", *KINDS[kind])
        if kind == "objects":
            C.scene.collection.objects.link(x)
        elif kind == "collections":
            C.scene.collection.children.link(x)
        else:
            x.use_fake_user = True
    return new_thing


def shown():
    return {"O": round(D.objects["O"].location.x, 3), "kind": [c for c in KINDS if (x := getattr(D, c).get("Kind")) and x.users],
            "brush": [b.texture.name for b in D.brushes if b.texture],
            **{t.name: (getattr(t, "image", None) and t.image.name, round(t.contrast, 3), t.use_fake_user) for t in mine("textures")},
            **{i.name: (i.packed_file is not None, round(sum(i.pixels), 1)) for i in mine("images") if i.size[0]}}


def texture(packed, use):
    def new_texture():
        i = D.images.new("Pic", 4, 4)
        i.pixels = [0.5, 0.25, 0.75, 1.0] * 16
        if packed:
            i.pack()
        else:
            i.filepath_raw, i.file_format = PNG, "PNG"
            i.save()
            D.images.remove(i)
            i = D.images.load(PNG)
            i.name = "Pic"
        t = D.textures.new("Tex", "IMAGE")
        t.image, t.use_fake_user = i, use == "fake"
        if use == "brush":
            D.brushes["Br"].texture = t
    return new_texture


def gone():
    for c in KINDS:
        if "Kind" in getattr(D, c):
            return getattr(D, c).remove(getattr(D, c)["Kind"])
    D.textures.remove(D.textures["Tex"])
    D.images.remove(D.images["Pic"])


def walk(was, order, faults, what):
    for p in order:
        goto("global", p)
        pictures()
        look()
        if (now := shown()) != was[p]:
            faults.append((what, p, "shows", now, "not", was[p]))


def reopened():
    bpy.ops.wm.open_mainfile(filepath=FILE)
    look()
    pictures()


def case(packed=True, use="fake", kind=None, at=2, read_s=10, seed=0, real=None, old_note=False):
    """what is wrong after a save at this place. read_s 10: a save always reads all steps; 0: none"""
    H.fresh()
    seeded(seed)
    persistence.READ_S = read_s
    prefs.FORCE["record_scope"] = "EVERYTHING"
    D.objects.new("O", D.meshes.new("M"))
    C.scene.collection.objects.link(D.objects["O"])
    D.brushes.new("Br").use_fake_user = True
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    for f in (move, new(kind) if kind else texture(packed, use), move, gone, move):
        act(f)
        pictures()
    end, was, faults = place()[1], {}, []
    for p in (*range(end, -1, -1), *range(end + 1)):
        goto("global", p)
        pictures()
        was[p] = shown()
    there = lambda p: was[p]["kind"] == [kind] if kind else "Tex" in was[p]
    if not there(2) or there(end):
        return [("the play itself", end, was)]
    goto("global", at)
    pictures(drawn=True)
    had, note = steps(), runtime.saved_prints
    if old_note:        # as a file saved before has it: what a slider move had set aside
        def with_held():
            out = note()
            for u, r in out.items():
                if r and datarec._is_scene_uid(u):
                    r["values"].append(["scene", f"@lp:{HELD}0123", {"idprops": {HELD: "0123"}, "sysprops": {}}])
            return out
        runtime.saved_prints = with_held
    try:
        bpy.ops.wm.save_as_mainfile(filepath=FILE)
    finally:
        runtime.saved_prints = note
    if (now := shown()) != was[at]:
        faults.append(("the save", at, "shows", now, "not", was[at]))
    if real:            # another Blender, without Hindsight
        subprocess.run([*OTHER, f"import bpy, os; D = bpy.data; bpy.ops.wm.open_mainfile(filepath={FILE!r}); {real}; "
                        "bpy.ops.wm.save_mainfile(); os._exit(0)"], check=True)
    reopened()
    made = {k: v for k, v in steps().items() if k not in had}
    if any(steps().get(k) != v for k, v in had.items()):
        faults.append(("a step is lost or another", at, [k for k, v in had.items() if steps().get(k) != v]))
    if place() != ((end + 1, end + 1) if real else (at, end)) or bool(made) != bool(real):
        faults.append(("opens at", place(), "saved at", (at, end), "made", str(made)[:300]))
    if real:
        was[end + 1] = shown()
        if was[end + 1] == was[at]:
            faults.append(("the change made outside doesn't show", was[at]))
    had, last = steps(), max(was)
    walk(was, [at], faults, "first move")
    bpy.ops.wm.save_mainfile()          # whatever is missing now must not be gone for good
    reopened()
    if steps() != had or place() != (at, last):
        faults.append(("second opening", place(), "not", (at, last)))
    walk(was, [at, *range(last, -1, -1), *range(last + 1), at, last], faults, "walk")
    if steps() != had:
        faults.append(("the walk made or took a step", len(steps()), len(had)))
    act(move)                           # and work goes on
    if place() != (last + 1, last + 1) or not had.keys() < steps().keys():
        faults.append(("a move after it", place(), last))
    return faults


REAL = "D.textures['Tex'].contrast = 3"


def check(*cases):
    bad = [(c, f) for c in cases if (f := case(**c))]
    assert not bad, bad


def test_saved_at_every_place():
    check(*[dict(packed=p, use=u, at=at, seed=s) for s in SEEDS for p, u in ((False, "brush"), (True, "fake")) for at in range(6)])


def test_every_kind_with_a_preview():
    check(*[dict(kind=k, at=at) for k in KINDS for at in (2, 3)])


def test_saved_without_time_to_read_the_steps():
    check(*[dict(packed=False, at=at, read_s=0) for at in (1, 2, 4)])


def test_changed_without_hindsight():
    check(*[dict(at=at, real=REAL) for at in (2, 3)])


def test_a_note_from_before_holds_what_was_set_aside():
    check(*[dict(at=at, old_note=True) for at in (1, 2, 5)])


def test_a_preview_chosen_by_hand_is_a_step():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    D.objects.new("O", D.meshes.new("M"))
    C.scene.collection.objects.link(D.objects["O"])
    L.track_all()
    datarec.finish_operation("start")
    act(new("textures"))
    pictures()
    had = steps()

    def by_hand():
        p = D.textures["Kind"].preview_ensure()
        p.image_size, p.image_pixels_float = (4, 4), [0.5] * 64
    act(by_hand)
    assert had.keys() < steps().keys(), len(had)


if __name__ == "__main__":
    for t in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        H.run(t)
    H.finish()
