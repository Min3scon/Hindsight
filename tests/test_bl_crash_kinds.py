"""#831: Blender is killed with the slider at the start, in the middle or at the end: every kind of object added since the
last save comes back with its data (nothing in the file holds it, only the crash record)."""
import contextlib, os, pickle, sys, tempfile, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from tests import test_bl_crash_objects as T
from hindsight.core import globaltl, step as S
from hindsight.bl import datarec, idmap, persistence, prefs, runtime

C, D, ops = bpy.context, bpy.data, bpy.ops
TMP = tempfile.mkdtemp(prefix="hs_crash_kinds_")


def put(coll):
    ob = D.objects.new("Put", getattr(D, coll).new("Put"))
    C.scene.collection.objects.link(ob)
    C.view_layer.objects.active = ob


def probe(kind):
    return (lambda: ops.object.lightprobe_add(type=kind), lambda d: setattr(d, "influence_distance", 4.0))


# name: how to add it, how to change its data (Grease Pencil is lost without a crash too: #809)
KINDS = {
    "armature": (ops.object.armature_add, lambda d: setattr(d, "display_type", "STICK")),
    "probe sphere": probe("SPHERE"), "probe plane": probe("PLANE"), "probe volume": probe("VOLUME"),
    "hair curves": (lambda: put("hair_curves"), lambda d: setattr(d, "surface_uv_map", "Map")),
    "point cloud": (lambda: put("pointclouds"), lambda d: d.attributes.new("mine", "FLOAT", "POINT")),
    "lattice": (lambda: ops.object.add(type="LATTICE"), lambda d: setattr(d, "points_u", 3)),
    "light": (lambda: ops.object.light_add(type="SPOT"), lambda d: setattr(d, "energy", 500.0)),
    "text": (ops.object.text_add, lambda d: setattr(d, "body", "Back")),
}


def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()


def go(n):
    runtime.goto(C, n); tick(); tick()


def length():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def look():
    return {ob.name: (O.object_state(ob), O.rna_dump(ob.data, 1),
                      [(b.name, tuple(b.head_local), tuple(b.tail_local)) for b in getattr(ob.data, "bones", ())])
            for ob in C.scene.objects if ob.name in KINDS}


BIG = 5000      # attributes of over 4,096 elements stand in the step as arrays, not as a list of numbers
SORTS = {"INT": ("value", 1, np.int32), "BOOLEAN": ("value", 1, np.int32), "BYTE_COLOR": ("color", 4, np.float32),
         "FLOAT_VECTOR": ("vector", 3, np.float32)}


def add_big():
    hair = D.hair_curves.new("big hair"); hair.add_curves([5] * (BIG // 5))
    both = [hair]
    if "resize" in bpy.types.PointCloud.bl_rna.functions:         # before it a script can't give a cloud points
        both.append(D.pointclouds.new("big cloud")); both[1].resize(BIG)
    for d in both:
        for t, (key, width, _) in SORTS.items():
            v = np.arange(BIG * width) * 7 - 9000       # whole numbers below 0 too
            v = v / 3 if t == "FLOAT_VECTOR" else v % 2 if t == "BOOLEAN" else v % 256 / 255 if width == 4 else v
            for name in ("mine " + t, "position")[:1 + (t == "FLOAT_VECTOR")]:
                a = d.attributes.get(name) or d.attributes.new(name, t, "POINT")
                a.data.foreach_set(key, v.tolist())
        C.scene.collection.objects.link(D.objects.new(d.name, d)); tick(); L.tick_like("Add"); tick()


def numbers():
    out = {}
    for ob in C.scene.objects:
        for a in ob.data.attributes if ob.name.startswith("big") else ():
            if a.data_type in SORTS:
                key, width, sort = SORTS[a.data_type]
                v = np.zeros(len(a.data) * width, sort); a.data.foreach_get(key, v)
                out[ob.name, a.name] = (a.domain, a.data_type, v.tobytes())
    return out


def bent():
    ob = D.objects.get("Rig")
    return ob and [(p.rotation_mode, p.bone.color.palette, [round(x, 4) + 0.0 for r in p.matrix for x in r]) for p in ob.pose.bones]


def keyed():
    """A bone animated in one rotation mode, then turned in another: Blender converts the animated numbers too."""
    def rig(): ops.object.armature_add(); C.object.name = "Rig"
    def color(): D.objects["Rig"].data.bones[0].color.palette = "THEME03"
    def keys():
        p = D.objects["Rig"].pose.bones[0]; p.rotation_mode = "XYZ"
        for f, x in ((20, 1), (1, 0.5)):
            p.rotation_euler = (x, 0, 0); p.keyframe_insert("rotation_euler", frame=f)
    def turn():
        p = D.objects["Rig"].pose.bones[0]; p.rotation_mode = "QUATERNION"; p.rotation_quaternion = (.95, .2, .1, 0); D.objects["Rig"].update_tag()
    seen = [bent()]
    for f in (rig, color, keys, turn):
        f(); tick(); L.tick_like(f.__name__); tick(); seen.append(bent())
    return seen


def setup():
    H.fresh(); T.SETTINGS.crash_recovery = "INTERRUPTED"; prefs.FORCE["record_scope"] = "EVERYTHING"


def work(place, path):
    setup()         # its own Blender: without this Hindsight is off in it and nothing is in the crash record
    T.opened(path); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick()
    if place == "big":
        add_big()
    seen = keyed() if place == "keyed" else None
    for name, (add, change) in KINDS.items() if place not in ("big", "keyed", "again") else ():
        add(); C.object.name = name; tick(); L.tick_like("Add"); tick()
        change(C.object.data); C.object.data.update_tag(); tick(); L.tick_like("Change"); tick()
    if place == "again":
        seen = []
    for name, (add, change) in AGAIN.items() if place == "again" else ():
        add(); ob = C.object; tick(); L.tick_like("Add"); tick(); seen.append((name, length()))
        change(ob); ob.update_tag(); (ob.data or ob).update_tag(); tick(); L.tick_like("Change"); tick(); seen.append((name, length()))
        bpy.data.objects.remove(ob); tick(); L.tick_like("Delete"); tick(); seen.append((name, length()))
    top = length()
    with open(path + ".truth", "wb") as f:
        pickle.dump((top, seen or (numbers() if place == "big" else look())), f)
    go({"start": 0, "big": 0, "keyed": top, "middle": top // 2, "end": top, "again": top}[place])
    persistence.current_journal().flush()
    T.say(path + ".ready")
    time.sleep(100)                  # killed long before; never left behind


def after_the_kill(place):
    setup()
    path = os.path.join(TMP, place + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    p = T.python(os.path.abspath(__file__), "child", place, path)
    T.wait_for(path + ".ready", p)
    T.kill(p)
    with open(path + ".truth", "rb") as f:
        top, was = pickle.load(f)
    T.opened(path); runtime.set_global(C, True); tick()
    assert length() == top, f"steps {top} -> {length()}"
    return path, top, was


def killed(place):
    path, top, was = after_the_kill(place)
    for turn in range(2):
        go(0)
        assert not look(), sorted(look())
        go(top)
        got = look()
        assert length() == top, f"{place}, slider round {turn + 1}: steps {top} -> {length()}"
        wrong = {k: "GONE" if k not in got else str(O.diff(was[k], got[k])[:2])[-170:] for k in was if got.get(k) != was[k]}
        assert len(was) == len(KINDS) and not wrong, f"{place}: {wrong}"


def test_killed_at_the_start(): killed("start")
def test_killed_in_the_middle(): killed("middle")
def test_killed_at_the_end(): killed("end")


def rolled():
    """Bones at angles whose matrices Blender rounds when they are made again."""
    bpy.ops.object.armature_add(); bpy.ops.object.mode_set(mode="EDIT"); bones = C.object.data.edit_bones
    for i in range(1, 12):
        b = bones.new(f"b{i}"); b.head = bones[-2].tail; b.tail = (.05 * i % .13, .02 * i, 1 + .1 * i); b.roll = i * .1; b.parent = bones[-2]
    bpy.ops.object.mode_set(mode="OBJECT")


def under():
    bpy.ops.object.empty_add(rotation=(.3, .5, .7)); up = C.object
    bpy.ops.object.empty_add(location=(1, 2, 3)); C.object.parent = up; C.object.matrix_parent_inverse = up.matrix_world.inverted()


OPS = bpy.ops
AGAIN = {"bones": (rolled, lambda o: setattr(o.data.bones["b5"], "bbone_segments", 6)),
         "handles": (lambda: OPS.curve.primitive_bezier_circle_add(rotation=(.3, .5, .7)), lambda o: (setattr(o.data.splines[0].bezier_points[1], "handle_left_type", "FREE"), setattr(o.data.splines[0].bezier_points[1], "handle_left", (.1, .7, .3)))),
         "weights": (lambda: OPS.curve.primitive_nurbs_circle_add(), lambda o: setattr(o.data.splines[0].points[1], "weight", .3)),
         "surface": (lambda: OPS.surface.primitive_nurbs_surface_torus_add(), lambda o: setattr(o.data.splines[0].points[1], "weight", .3)),
         "parent": (under, lambda o: (setattr(o, "rotation_mode", "QUATERNION"), setattr(o, "rotation_quaternion", (.9, .3, .1, .2))))}


def steps():
    """Which steps there are: their number stays when one nobody made takes the place of a recorded one."""
    return sorted((h.uid, e.seq) for h in runtime.reg().all() for e in h.entries)


def look_again():
    """What the timer finds once the changes have settled, however soon the slider goes on."""
    datarec.commit(uids=list(datarec.tracked_uids())); tick()


def test_what_a_jump_makes_again_is_no_step_and_what_a_person_types_is():
    for far in (1e-3, 3e-8):        # the first change after the crash, each after a crash of its own
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(TMP, "again.blend.ready"))
        path, top, made = after_the_kill("again")
        assert [n for _k, n in made] == [*range(1, 3 * len(AGAIN) + 1)], made
        all_, wrong = steps(), {}
        for i in (*range(top, -1, -1), *range(top + 1), 1):
            go(i); look_again()
            if (now := steps()) != all_:
                wrong.setdefault([*AGAIN][max(i - 1, 0) // 3], (i, "cut", len({*all_} - {*now}), "made", len({*now} - {*all_}))); all_ = now
        assert not wrong and length() == top, (top, length(), wrong)
        arm = next(o for o in C.scene.objects if o.type == "ARMATURE"); C.view_layer.objects.active = arm
        head, h = (lambda: arm.data.bones["b5"].head_local.x), runtime.reg().history_for(idmap.uid_of(arm))
        was = head(); bpy.ops.object.mode_set(mode="EDIT"); arm.data.edit_bones["b5"].head.x += far; bpy.ops.object.mode_set(mode="OBJECT")
        typed = head(); tick(); look_again()
        # it takes the place of the one step ahead of it in the bones' own history (the number of all steps stays): so look at the step
        new = [r.changes[k][1]["bones"][5]["head"][0] for r in h.step(h.cursor - 1).records for k in r.changes if k == "data.bones"] if h.cursor else []
        assert typed != was and new == [typed] and (h.cursor, len(h.entries), length()) == (1, 1, top), (far, was, typed, new, h.cursor, len(h.entries), length())
        runtime.set_global(C, False); tick(); go(0); look_again(); back = head(); go(1); look_again()
        print("RESULT", far, "back off by", back - was, "there off by", head() - typed, "steps", len(h.entries), flush=True)
        assert abs(back - was) < 5e-7 and abs(head() - typed) < 5e-7 and (h.cursor, len(h.entries)) == (1, 1), (far, back - was, head() - typed, h.cursor, len(h.entries))


def test_a_bone_animated_in_one_rotation_mode_and_turned_in_another():
    path, top, was = after_the_kill("keyed")
    assert top == len(was) - 1 == 4 and was[4] != was[3] != was[2] != was[1], (top, was)
    for i in (4, 3, 4, 2, 1, 0, 4, 3, 2, 3):
        go(i)
        assert bent() == was[i] and length() == top, f"place {i}, steps {length()}: {was[i]} -> {bent()}"


def test_big_ones_after_a_kill_repacked_and_saved():
    path, top, was = after_the_kill("big")

    def played(when):
        go(0); assert not numbers(), when
        go(top); got = numbers()
        assert length() == top and got == was, (when, length(), top, [k for k in was if got.get(k) != was[k]])
    played("after the kill")
    big = [e for h in runtime.reg().all() for e in h.entries if S.has_lists(e.blob or S.step_to_bytes(e.step))]
    assert len(big) == len({name for name, _ in was}) and len(was) >= 5, (len(big), list(was))
    for e in big:
        step = e.step or S.step_from_bytes(e.blob)
        new = S.recompress(S.step_to_bytes(step, effort=S.QUICK))       # what the packer does with a step at rest
        assert new and S.has_lists(new) and S.same_step(step, S.step_from_bytes(new)), "packed again"
        e.blob = new; e.step = None
    played("packed again")
    bpy.ops.wm.save_mainfile(); T.opened(path); runtime.set_global(C, True); tick()
    played("saved and opened")


def test_a_cloud_is_never_brought_back_empty():
    """Blender 4.2 can't give a cloud points: there it isn't made again (and that is said)."""
    from hindsight.bl.adapters import objects as O
    can = "resize" in bpy.types.PointCloud.bl_rna.functions
    for n in (0, 5):
        d = O._remake_data({"data_type": "PointCloud", "name": "c", "data_geom": {"n": n, "attrs": {}}})
        assert len(d.points) == n if can or not n else d is None, (n, d)


if __name__ == "__main__":
    if "child" in sys.argv:
        work(*sys.argv[sys.argv.index("child") + 1:][:2])
    for t in (test_killed_at_the_start, test_killed_in_the_middle, test_killed_at_the_end, test_what_a_jump_makes_again_is_no_step_and_what_a_person_types_is,
              test_a_bone_animated_in_one_rotation_mode_and_turned_in_another,
              test_big_ones_after_a_kill_repacked_and_saved, test_a_cloud_is_never_brought_back_empty):
        H.run(t)
    H.finish()
