"""#804: keyframes are what they were at every place of the slider, on every Blender (4.4 and 4.5 have slots, but not the
helper that makes a slot's channels). An object's own history and the Global one, two objects in one action, a deleted
keyframe and another action."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, movie, prefs, runtime

C, D = bpy.context, bpy.data


def keys(ob):
    ad = ob.animation_data
    if ad is None or ad.action is None:
        return None
    return ad.action.name, sorted((f.data_path, f.array_index, [tuple(k.co) for k in f.keyframe_points])
                                  for f in adapters._fcurves(ad.action, getattr(ad, "action_slot", None)))


def done(label):
    C.view_layer.update()
    runtime._tick_once()
    datarec.finish_operation(label)
    C.view_layer.update()


def walk(glob):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = glob
    for n in "BA":
        bpy.ops.mesh.primitive_cube_add()
        C.object.name = n
    a, b = D.objects["A"], D.objects["B"]
    datarec.set_file_tracked(True)
    done("Start")
    state = lambda: (keys(a), keys(b)) if glob else keys(a)
    size = lambda: (runtime.scrub_info(C) or {"len": 0})["len"]
    places = {size(): state()}

    def op(label, fn):
        before = state()
        fn()
        done(label)
        assert state() != before or not glob, label
        places[size()] = state()

    def key(ob, path, x, frame):
        getattr(ob, path)[0] = x
        ob.keyframe_insert(path, frame=frame)

    def share():
        b.animation_data_create().action = a.animation_data.action
        key(b, "scale", 2, 1)

    def exchange():
        a.animation_data.action = D.actions.new("Other")
        key(a, "location", 7, 3)
    op("Key 1", lambda: key(a, "location", 1, 1))
    op("Key 10", lambda: key(a, "location", 2, 10))
    op("Key 5", lambda: key(a, "location", 5, 5))
    op("Two in one action", share)
    op("Delete a key", lambda: a.keyframe_delete("location", index=0, frame=5))
    op("Another action", exchange)
    assert len(places) >= 6, sorted(places)
    kept, wrong = keys(b), []
    for k in sorted(places, reverse=True) + sorted(places):
        runtime.goto(C, k)
        if state() != places[k]:
            wrong.append((k, state(), places[k]))
    assert not wrong, wrong[:2]
    assert keys(b) == kept, (keys(b), kept)


def test_own_history():
    walk(False)


def test_global_history():
    walk(True)


def test_an_action_gone_from_the_file_is_made_again():
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    ob = C.object
    ob.keyframe_insert("location", index=0, frame=1)
    (key, rec), = adapters.owned_action(ob).items()
    D.actions.remove(ob.animation_data.action)
    adapters.write_action(key, rec)
    a, = D.actions
    ob.animation_data.action = a
    if hasattr(a, "slots"):
        ob.animation_data.action_slot = a.slots[0]
    assert keys(ob) == (rec["name"], [("location", 0, [(1.0, 0.0)])]), keys(ob)


def test_movie_mode_finds_its_key_in_a_shared_action():
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    C.object.keyframe_insert("location", frame=1)
    sc = C.scene
    sc.animation_data_create().action = C.object.animation_data.action
    if sc.animation_data.action is None or not sc.keyframe_insert(movie.DATA_PATH, frame=1):
        return              # 4.2: an action is for one type of data
    fc = movie._step_fcurve(sc)
    assert fc is not None and fc.data_path == movie.DATA_PATH, fc


if __name__ == "__main__":
    for test in (test_own_history, test_global_history, test_an_action_gone_from_the_file_is_made_again,
                 test_movie_mode_finds_its_key_in_a_shared_action):
        H.run(test)
    H.finish()
