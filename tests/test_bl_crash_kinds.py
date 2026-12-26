"""#831: Blender is killed with the slider at the start, in the middle or at the end: every kind of object added since the
last save comes back with its data (nothing in the file holds it, only the crash record)."""
import os, pickle, sys, tempfile, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from tests import test_bl_crash_objects as T
from hindsight.core import globaltl
from hindsight.bl import datarec, persistence, prefs, runtime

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


def setup():
    H.fresh(); T.SETTINGS.crash_recovery = "INTERRUPTED"; prefs.FORCE["record_scope"] = "EVERYTHING"


def work(place, path):
    setup()         # its own Blender: without this Hindsight is off in it and nothing is in the crash record
    T.opened(path); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick()
    for name, (add, change) in KINDS.items():
        add(); C.object.name = name; tick(); L.tick_like("Add"); tick()
        change(C.object.data); C.object.data.update_tag(); tick(); L.tick_like("Change"); tick()
    top = length()
    with open(path + ".truth", "wb") as f:
        pickle.dump((top, look()), f)
    go({"start": 0, "middle": top // 2, "end": top}[place])
    persistence.current_journal().flush()
    T.say(path + ".ready")
    time.sleep(100)                  # killed long before; never left behind


def killed(place):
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


if __name__ == "__main__":
    if "child" in sys.argv:
        work(*sys.argv[sys.argv.index("child") + 1:][:2])
    for t in (test_killed_at_the_start, test_killed_in_the_middle, test_killed_at_the_end):
        H.run(t)
    H.finish()
