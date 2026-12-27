"""A keyframe changed without an operator (a field in the Graph Editor's sidebar, an add-on, a script): Blender names only the
action then, not the object that plays it. Each such change is one step and comes back; frame changes make none."""
import faulthandler, os, sys, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import hindsight
import tests.harness as H
from hindsight.bl import adapters, datarec, idmap, prefs, runtime

C, D = bpy.context, bpy.data


def timer():
    """What Blender's timer does, until nothing waits to settle."""
    C.view_layer.update()
    for _ in range(100):
        runtime._tick_once()
        datarec.tick()
        if not datarec._DIRTY:
            return
        time.sleep(0.03)
    raise AssertionError("still waiting")


def steps():
    return [e.seq for h in runtime.reg().histories.values() for e in h.entries]


def curves(idb):
    ad = idb.animation_data
    return list(adapters._fcurves(ad.action, getattr(ad, "action_slot", None))) if ad and ad.action else []


def keys(idb):
    return [(f.data_path, f.array_index, [(tuple(k.co), k.interpolation) for k in f.keyframe_points]) for f in curves(idb)]


def last(idb):
    return curves(idb)[0].keyframe_points[1]


def move_key(idb, axis, x):
    last(idb).co[axis] = x
    curves(idb)[0].update()


ACTS = {"second key": lambda i, p: (C.scene.frame_set(40), i.keyframe_insert(p)),
        "key deleted": lambda i, p: curves(i)[0].keyframe_points.remove(last(i)),
        "key moved in time": lambda i, p: move_key(i, 0, 30),
        "key's value": lambda i, p: move_key(i, 1, 8),
        "interpolation": lambda i, p: setattr(last(i), "interpolation", "CONSTANT")}


def scene(kind):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    if kind == "light":
        bpy.ops.object.light_add(type="POINT")
        get, path = lambda: D.objects["Point"].data, "energy"
    elif kind == "camera":
        bpy.ops.object.camera_add()
        get, path = lambda: D.objects["Camera"].data, "lens"
    elif kind == "material":
        bpy.ops.mesh.primitive_cube_add()
        m = D.materials.new("M")
        m.use_nodes = True
        m.node_tree.nodes.new("ShaderNodeMath").name = "X"
        C.object.data.materials.append(m)
        get, path = lambda: D.materials["M"].node_tree, 'nodes["X"].inputs[0].default_value'
    elif kind == "shape key":
        bpy.ops.mesh.primitive_cube_add()
        C.object.shape_key_add(name="Basis")
        C.object.shape_key_add(name="A").slider_max = 10
        get, path = lambda: D.objects["Cube"].data.shape_keys, 'key_blocks["A"].value'
    else:
        bpy.ops.mesh.primitive_cube_add()
        C.object["p"] = 1.0
        get, path = lambda: D.objects["Cube"], "location" if kind == "location" else '["p"]'
    for frame in (1, 20):
        C.scene.frame_set(frame)
        get().keyframe_insert(path)
    datarec.set_file_tracked(True)
    timer()
    datarec.finish_operation("Start")
    return get, path


def test_a_changed_key_is_one_step():
    bad = []
    for kind in ("location", "property", "light", "camera", "material", "shape key"):
        for name, act in ACTS.items():
            get, path = scene(kind)
            before, old = steps(), keys(get())
            act(get(), path)
            new = keys(get())
            assert new != old, (kind, name)
            timer()
            made = steps()
            if made[:len(before)] != before or len(made) != len(before) + 1:
                bad.append((kind, name, "steps made", len(made) - len(before)))
                continue
            n = len(runtime._groups(frozenset(runtime._visible_uids())))
            runtime.global_goto(C, n - 1)
            timer()
            if keys(get()) != old:
                bad.append((kind, name, "back"))
            runtime.global_goto(C, n)
            timer()
            if keys(get()) != new or steps() != made:
                bad.append((kind, name, "forward", steps() == made))
            for f in (5, 25, 60, 1):        # frame changes: no step, none cut
                C.scene.frame_set(f)
                timer()
            if steps() != made:
                bad.append((kind, name, "a frame change made or cut a step"))
    print("product", hindsight.__file__, bpy.app.version_string)
    for b in bad:
        print("BAD", *b)
    assert not bad, len(bad)


def test_only_what_plays_the_action_is_compared():
    get, path = scene("property")
    child = D.objects.new("P", None)
    C.collection.objects.link(child)
    child.parent = get()
    C.view_layer.update()
    datarec.finish_operation("Child")
    timer()
    cube, p = idmap.uid_of(get()), idmap.uid_of(child)
    assert {cube, p} <= set(datarec.tracked_uids())
    move_key(get(), 1, 8)
    C.view_layer.update()
    assert cube in datarec._DIRTY and p not in datarec._DIRTY, (cube, p, list(datarec._DIRTY))


def test_two_lights_that_read_each_other():
    """Their drivers make each a user of the other: the way up to the objects must end."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    lights = [D.lights.new(n, "POINT") for n in ("La", "Lb")]
    for li in lights:
        C.collection.objects.link(D.objects.new(li.name, li))
    for li, other in (lights, lights[::-1]):
        d = li.driver_add("specular_factor").driver
        v = d.variables.new()
        d.expression = v.name
        v.targets[0].id_type = "LIGHT"
        v.targets[0].id = other
        v.targets[0].data_path = "energy"
    for frame in (1, 20):
        C.scene.frame_set(frame)
        lights[0].keyframe_insert("energy")
    datarec.set_file_tracked(True)
    timer()
    datarec.finish_operation("Start")
    before = steps()
    faulthandler.dump_traceback_later(60, exit=True)      # without an end: red after a minute, not never
    move_key(D.lights["La"], 1, 8)
    C.view_layer.update()
    faulthandler.cancel_dump_traceback_later()
    assert {idmap.uid_of(D.objects[n]) for n in ("La", "Lb")} <= set(datarec._DIRTY)
    timer()
    assert steps()[:len(before)] == before and len(steps()) == len(before) + 1, (before, steps())


if __name__ == "__main__":
    H.run(test_a_changed_key_is_one_step)
    H.run(test_only_what_plays_the_action_is_compared)
    H.run(test_two_lights_that_read_each_other)
    H.finish()
