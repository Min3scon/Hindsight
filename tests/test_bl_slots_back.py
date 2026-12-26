"""#810: objects that share an action play the slot they had at every place of the slider, none when they had none yet, and
going back and forward cuts no step. A record from 4.2 says nothing about slots and stops no animation."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, prefs, runtime
from hindsight.bl.adapters import animation

C, D = bpy.context, bpy.data
SLOTS = bpy.app.version >= (4, 4, 0)


def ob(n):
    return D.objects[n]


def keys(x):
    ad = getattr(x, "animation_data", None)
    if ad is None:
        return None
    play = lambda p: p.action and sorted((f.data_path, f.array_index, [tuple(k.co) for k in f.keyframe_points])
                                         for f in adapters._fcurves(p.action, getattr(p, "action_slot", None)))
    slot = lambda p: getattr(getattr(p, "action_slot", None), "identifier", None)
    return play(ad), slot(ad), [(play(s), slot(s)) for t in ad.nla_tracks for s in t.strips]


def k(x, path, v, f):
    if path == "value":
        x.value = v
    else:
        getattr(x, path)[0] = v
    x.keyframe_insert(path, frame=f)


def share(n):
    ob(n).animation_data_create().action = ob("A").animation_data.action


def done(label):
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()
    datarec.finish_operation(label)
    C.view_layer.update()


def walk(ops, glob=True):
    H.fresh()
    for n in "CBA":
        bpy.ops.mesh.primitive_cube_add()
        C.object.name = n
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = glob
    datarec.set_file_tracked(True)
    done("Start")
    state = lambda: [(n, keys(ob(n)), keys(ob(n).data.shape_keys)) for n in ("ABC" if glob else "A")]
    size = lambda: (runtime.scrub_info(C) or {"len": 0})["len"]
    places = {size(): state()}
    for i, op in enumerate(ops):
        op()
        done("Op %d" % i)
        places[size()] = state()
    n = size()
    for p in sorted(places, reverse=True) + sorted(places):
        runtime.goto(C, p)
        done("Look")
        assert size() == n, ("the slider changed the steps", p, size(), n)
        assert state() == places[p], (p, state(), places[p])
    return n


TWO = [lambda: k(ob("A"), "location", 1, 1), lambda: share("B"), lambda: k(ob("B"), "scale", 2, 1),
       lambda: k(ob("A"), "location", 4, 9), lambda: k(ob("B"), "scale", 5, 9)]


def test_two_slots():
    if SLOTS:               # 4.2: #815
        walk(TWO)


def test_three_slots_and_a_keyframe_deleted():
    if SLOTS:               # 4.2: #815. The last curve: another one comes back in another order (#814)
        walk(TWO + [lambda: share("C"), lambda: k(ob("C"), "rotation_euler", 1, 4), lambda: k(ob("A"), "scale", 3, 4),
                    lambda: ob("C").keyframe_delete("rotation_euler", index=2, frame=4)])


def test_a_slot_removed():
    def gone():
        ad = ob("B").animation_data
        ad.action.slots.remove(ad.action_slot)
    if SLOTS:
        walk(TWO + [gone, lambda: k(ob("A"), "location", 8, 12)])


def test_a_shape_key_and_its_object():
    def make():
        ob("A").shape_key_add(name="Basis")
        ob("A").shape_key_add(name="K")
    kb = lambda: ob("A").data.shape_keys.key_blocks["K"]
    for glob in (False, True):
        walk([make, lambda: k(kb(), "value", 0.5, 1), lambda: k(kb(), "value", 1.0, 9),
              lambda: k(ob("A"), "location", 2, 2), lambda: k(kb(), "value", 0.1, 5)], glob)


def test_an_nla_strip():
    def push():
        ad = ob("A").animation_data
        act = ad.action
        ad.nla_tracks.new().strips.new("S", 1, act)
        ad.action = None

    def slot(on):
        s = ob("A").animation_data.nla_tracks[0].strips[0]
        if SLOTS:
            s.action_slot = s.action.slots[0] if on else None
    ops = [lambda: k(ob("A"), "location", 1, 1), lambda: k(ob("A"), "location", 3, 10), push,
           lambda: slot(False), lambda: slot(True), lambda: k(ob("A"), "scale", 2, 3)]
    for glob in (False, True):      # taking the strip's slot away and giving it back are a step each
        steps = walk(ops, glob)
        assert steps == (6 if SLOTS else 4), (glob, steps)


def test_a_record_from_4_2_stops_no_animation():
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    x = C.object
    k(x, "location", 1, 1)
    was, rec = keys(x), animation.anim_values(x)
    old = dict(rec, slot=None)
    animation.write_anim(x, old)
    assert keys(x) == was, keys(x)
    if SLOTS:
        x.animation_data.action_slot = None
        now = animation.anim_values(x)
        assert now["slot"] == "" and adapters.same(old, now, "anim") and not adapters.same(rec, now, "anim"), now
        animation.write_anim(x, rec)
        assert keys(x) == was, keys(x)
        animation.write_anim(x, now)
        assert x.animation_data.action_slot is None


def test_a_property_named_slot_is_the_persons():
    """Only an animation's slot can be empty in two ways: a person's own value 0 that becomes 0.0, False or "" is a step."""
    for glob in (False, True):
        for a, b in ((0, 0.0), (0, False), (0, ""), ("", 0), (None, "")):
            H.fresh()
            bpy.ops.mesh.primitive_cube_add()
            m = D.materials.new("M")
            C.object.data.materials.append(m)
            prefs.FORCE["record_scope"] = "EVERYTHING"
            C.scene.hindsight.use_global = glob
            datarec.set_file_tracked(True)
            size = lambda: (runtime.scrub_info(C) or {"len": 0})["len"]
            for put in (lambda v: C.object.__setitem__("slot", v), lambda v: C.object["g"].__setitem__("slot", v),
                        lambda v: m.__setitem__("slot", v)):
                gone = D.meshes.new("Gone") if a is None else None      # a property whose datablock is deleted reads None
                C.object["g"] = C.object.get("g") or {"other": 1}
                put(gone or a)
                if gone:
                    D.meshes.remove(gone)
                done("Made")
                n = size()
                put(b)
                done("Changed")
                assert size() == n + 1, (glob, a, b, n, size())


def test_an_old_records_empty_slot_is_no_change_beside_another():
    """None in a record from before #810 and "" read now are the same: not a change of the step beside it, and undo finds its step."""
    from types import SimpleNamespace as NS
    old, now = {"action": None, "slot": None}, {"action": None, "slot": ""}
    other = ({"action": None, "slot": "OBA"}, {"action": None, "slot": "OBB"})
    a, b = ("object", "anim"), ("object", "data.anim")
    assert set(datarec._diff({a: old, b: other[0]}, {a: now, b: other[1]})) == {b}
    step = NS(records=[NS(target="u", adapter="object", changes={"anim": (other[0], old)})])
    assert datarec._records_match(step, "u", {a: (other[0], now)}, False)
    assert not datarec._records_match(step, "u", {a: other}, False)
    # a record from before #715 beside it: its driver has no "extrapolation"
    old, now = {**old, "drivers": [{"path": "x"}]}, {**now, "drivers": [{"path": "x", "extrapolation": "CONSTANT"}]}
    assert not datarec._diff({a: old}, {a: now})


if __name__ == "__main__":
    for test in (test_two_slots, test_three_slots_and_a_keyframe_deleted, test_a_slot_removed,
                 test_a_shape_key_and_its_object, test_an_nla_strip, test_a_record_from_4_2_stops_no_animation,
                 test_a_property_named_slot_is_the_persons,
                 test_an_old_records_empty_slot_is_no_change_beside_another):
        H.run(test)
    H.finish()
