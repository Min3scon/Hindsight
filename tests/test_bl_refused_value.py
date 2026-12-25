"""#653: a step holds a value Blender refuses when a jump puts it back (from a newer Blender, or a damaged file): the
person is told once, what the object really has is its state, no step is made for the difference, none ahead is lost."""
import copy, os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, guard, idmap, log, prefs, runtime

TOLD = [datarec.NOT_SHOWN_TEXT.format("A")]
PART = [datarec.NOT_ALL_SHOWN_TEXT.format("A")]      # the move of the same step is shown
NAN = float("nan")
VALUES = {      # name: (path, the value in the step, what the person reads)
    "text": ("location", "abc", TOLD),
    "short": ("location", [1.0], TOLD),
    "nan": ("location", [NAN] * 3, []),
    "inf": ("location", [float("inf"), 0.0, 0.0], TOLD),
    "more than a float": ("location", [1e300, 0.0, 0.0], TOLD),
    "the biggest": ("location", [3.4028234663852886e38, 0.0, -0.0], []),
    "rounded": ("location", [2.0 + 1e-9, 0.0, 0.0], []),
    "list": ("scale", [[1], {"a": 2}, None], PART),
    "numbers": ("rotation_euler", 7, PART),
    "parent": ("parent", "../../x\0y", []),
    "name": ("name", "N" * 100000, []),
}


def made(aid, path, bad, before=lambda ob: None, each=lambda ob, x: None, at=(2,), more={}):
    """An object with three moves; the second one's step (or those of `at`) holds `bad`: a value, or a function of the
    real one, and `more`: path -> value. before(ob) can give another object, each(ob, x) does more in every move."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    datarec.set_file_tracked(True)
    a = H.make_mesh(300, name="A")
    a = before(a) or a
    bpy.context.view_layer.objects.active = a
    datarec.commit("Add")
    cls = type(adapters.ADAPTERS[aid])
    real = cls.capture

    def capture(self, idb, *r, **k):
        out = real(self, idb, *r, **k)
        if idb == a:
            assert path in out, (path, sorted(out))
            out = {**out, path: bad(out[path]) if callable(bad) else bad, **more}
        return out
    for x in 1, 2, 3:
        a.location.x = x
        each(a, x)
        bpy.context.view_layer.update()
        with mock.patch.object(cls, "capture", capture) if x in at else mock.patch.object(cls, "capture", real):
            assert datarec.commit("Move", uids=[idmap.uid_of(a)])
    return a


def slide(a, want, why):
    h, u = runtime.history_of(a), idmap.uid_of(a)
    n, said = len(h.entries), []
    runtime._TOLD[:] = "", 0.0, False
    with mock.patch.object(log, "warn", said.append):
        for pos in [*range(n, -1, -1), *range(n + 1)]:
            runtime.goto(bpy.context, pos)
            assert h.cursor == pos, (why, pos, h.cursor)
            bpy.context.view_layer.update()
            assert not datarec.commit("Nobody", uids=[u]) and len(h.entries) == n, (why, "a step nobody made at", pos)
    said = [s for s in said if "Could not show" in s]
    assert said == want, (why, said)
    assert tuple(a.location) == (3.0, 0.0, 0.0), (why, a.location[:])
    a.location.z = 9
    bpy.context.view_layer.update()
    assert datarec.commit("Person", uids=[u]) and len(h.entries) == n + 1, (why, "the person's move isn't recorded")
    keys = {(r.adapter, *r.changes) for r in h.step(n).records}
    assert keys == {("rna", "location")}, (why, keys)


def every(cases):
    bad = []
    for name, (aid, path, value, want, before) in cases.items():
        try:
            slide(made(aid, path, value, before), want, name)
        except Exception as e:
            bad.append((name, type(e).__name__, str(e)[:170]))
    for b in bad:
        print("RESULT", *b)
    assert not bad, [b[0] for b in bad]


def test_a_refused_value_is_told_and_nobodys_step():
    every({n: ("rna", p, v, w, lambda ob: None) for n, (p, v, w) in VALUES.items()})


def grow(ob, x):
    ob.scale.x = x


def test_a_refused_and_a_nearest_value_in_one_step():
    near = {"scale": [2.0 + 1e-9, 1.0, 1.0]}
    slide(made("rna", "location", "abc", each=grow, more=near), PART, "the scale is shown")


def test_a_lost_mesh_stops_the_jump_and_is_told_once():
    """Not a refused value: a change to a mesh that is gone isn't crossed, the slider stays at the step before it."""
    a = made("rna", "data", "no-such-mesh", each=grow)
    h, u, me, said = runtime.history_of(a), idmap.uid_of(a), a.data, []
    n = len(h.entries)
    runtime._TOLD[:] = "", 0.0, False
    with mock.patch.object(log, "warn", said.append), mock.patch.object(runtime, "TOLD_SECONDS", 999.0):
        for pos in [*range(n, -1, -1), *range(n + 1)]:
            runtime.goto(bpy.context, pos)
            assert h.cursor == n, (pos, h.cursor)
            bpy.context.view_layer.update()
            assert not datarec.commit("Nobody", uids=[u]) and len(h.entries) == n, ("a step nobody made at", pos)
            assert a.data == me and a.location.x == 3 and a.scale.x == 3, (pos, a.data, a.location[:], a.scale[:])
    assert said == [runtime.GONE_TEXT.format(way="back", n=n)], said


def test_one_object_is_recorded_when_the_set_of_all_says_so():
    a = made("rna", "location", [2.0, 0.0, 0.0])
    u, r = idmap.uid_of(a), runtime.reg()
    r.disabled.add(u)
    assert not datarec.uid_tracked(u) and u not in datarec.tracked_uids()       # turned off
    r.disabled.discard(u)
    assert datarec.uid_tracked(u) and u in datarec.tracked_uids()
    assert not datarec.uid_tracked("no such")
    prefs.FORCE["record_scope"] = "MESH"
    assert not datarec.uid_tracked(u) and not datarec.tracked_uids()


def parts(ob):
    ob.modifiers.new("Sub", "SUBSURF")
    ob.constraints.new("LIMIT_LOCATION").name = "Limit"
    ob["mine"] = 1


def value(**new):
    return lambda rec: {**rec, "values": {**rec["values"], **new}}


def strip(ob):
    ob.keyframe_insert("location", index=1, frame=1)
    ad = ob.animation_data
    ad.nla_tracks.new().strips.new("S", 1, ad.action)
    ad.action = None
    frames(ob, 0)
    return ob


def frames(ob, x):
    st = ob.animation_data.nla_tracks[0].strips[0]
    for _ in 1, 2:      # Blender doesn't take a start after the end, or an end before the start
        st.action_frame_start, st.action_frame_end = 1 + 100 * x, 51 + 100 * x


def start_after_end(rec):
    rec = copy.deepcopy(rec)
    rec["nla"][0]["strips"][0][1]["action_frame_start"] = 9999.0
    return rec


def test_the_parts_of_an_object_too():
    every({
        "a modifier's value": ("object", "mod:Sub", value(levels="abc"), PART, parts),
        "a modifier's limit": ("object", "mod:Sub", value(levels=99), PART, parts),       # never 11 levels instead
        "under anybody's reach": ("object", "mod:Sub", value(levels=-5), [], parts),      # the nearest is its state
        "inf": ("object", "mod:Sub", value(uv_smooth=float("inf")), PART, parts),
        "in its limits, not taken": ("object", "anim", start_after_end, PART, strip),
        "an unknown modifier": ("object", "modifiers", lambda v: [*v, ["NOPE", "New"]], PART, parts),
        "a constraint's value": ("object", "constraints", lambda v: [{**v[0], "values": {**v[0]["values"], "influence": "abc"}}], PART, parts),
        "an unknown constraint": ("object", "constraints", lambda v: [*v, {**v[0], "type": "NOPE", "name": "New"}], PART, parts),
        "a property": ("object", "idprops", lambda v: {**v, "mine": [1, "a", None]}, PART, parts),
    })


def test_a_refused_number_stays_as_it_was():
    """The message says so: not the most that Blender would take instead."""
    def half(ob):
        parts(ob)
        ob.constraints[0].influence = .5
    a = made("object", "constraints", lambda v: [{**v[0], "values": {**v[0]["values"], "influence": 5.0}}], half)
    runtime.goto(bpy.context, 2)
    assert a.constraints[0].influence == .5, a.constraints[0].influence
    slide(a, PART, "influence")


def test_values_that_limit_each_other_are_both_put_back():
    a = made("rna", "location", lambda v: v, strip, frames)
    for pos in 1, 3, 0, 2, 1, 3:
        runtime.goto(bpy.context, pos)
        st = a.animation_data.nla_tracks[0].strips[0]
        assert (st.action_frame_start, st.action_frame_end) == (100 * pos + 1, 100 * pos + 51), (pos, st.action_frame_start, st.action_frame_end)
    slide(a, [], "a strip's frames")


def test_a_shape_keys_range_and_its_value_are_both_put_back():
    """Blender keeps a shape key's value inside its range, and the range's start before its end."""
    ranges = (0, 1, .5), (2, 5, 3), (-5, -2, -3), (0, 5, 4)      # start, end, value: at the beginning and after each move

    def key(ob):
        return ob.data.shape_keys.key_blocks["K"]

    def keys(ob):
        ob.shape_key_add(name="Basis")
        ob.shape_key_add(name="K").value = .5

    def move(ob, x):
        k = key(ob)
        k.slider_min = -10
        k.slider_max, k.slider_min, k.value = ranges[x][1], ranges[x][0], ranges[x][2]
    a = made("rna", "location", lambda v: v, keys, move)
    for pos in 1, 3, 0, 2, 1, 3, 2, 0, 3:
        runtime.goto(bpy.context, pos)
        k = key(a)
        assert (k.slider_min, k.slider_max, k.value) == ranges[pos], (pos, k.slider_min, k.slider_max, k.value)
    slide(a, [], "a shape key's range")


def new_of(data):
    def before(_a):
        ob = bpy.data.objects.new("New", data())
        bpy.context.scene.collection.objects.link(ob)
        return ob
    return before


def bezier():
    cu = bpy.data.curves.new("C", "CURVE")
    cu.splines.new("BEZIER")
    return cu


def test_what_blender_gives_a_new_item_is_no_message():
    """Blender makes these with a value that it doesn't take back: ordinary work says nothing, makes no step."""
    bad = []
    for why, before, each in (
            ("build", lambda a: a.modifiers.new("B", "BUILD") and None, lambda a, x: setattr(a.modifiers[0], "seed", x)),
            ("particles", lambda a: a.modifiers.new("P", "PARTICLE_SYSTEM") and None,
             lambda a, x: setattr(a.particle_systems[0].settings, "trail_count", x)),
            ("text", new_of(lambda: bpy.data.curves.new("T", "FONT")), lambda a, x: setattr(a.data, "active_textbox", 0)),
            ("curve", new_of(bezier), lambda a, x: setattr(a.data.splines[0], "order_v", 2)),
            ("ball", new_of(lambda: bpy.data.metaballs.new("M")), turn_ball)):
        try:
            slide(made("rna", "location", lambda v: v, before, each), [], why)
        except Exception as e:
            bad.append(why)
            print("RESULT", why, type(e).__name__, str(e)[:170])
    assert not bad, bad


def turn_ball(ob, x):       # a rotation is made a unit again each time it is set: the last digit differs
    for i in range(len(ob.data.elements), 9):
        ob.data.elements.new()
    for i, e in enumerate(ob.data.elements):
        e.rotation = (.1 * x, .3 + i, .5, .7 - x)


def test_a_shape_beside_a_refused_value_is_a_part():
    def bend(ob, x):
        ob.data.vertices[0].co.z = x
        ob.data.update()
    a = made("rna", "location", [1.0], lambda ob: H.commit(ob) and None, bend)
    slide(a, PART, "a shape")


def test_a_rotation_refused_because_the_mode_changed():
    """The step changes only the mode: the rotation is written because of it, and what it really has is its state."""
    def mode(ob, x):
        ob.rotation_mode = "XYZ" if x < 3 else "QUATERNION"
    a = made("rna", "rotation_euler", [1.0], lambda ob: None, mode, (2, 3))
    h, said = runtime.history_of(a), []
    n = len(h.entries)
    runtime._TOLD[:] = "", 0.0, False
    with mock.patch.object(log, "warn", said.append):
        runtime.goto(bpy.context, n - 1)
    assert h.cursor == n - 1 and a.rotation_mode == "XYZ"
    assert [s for s in said if "Could not show" in s] == PART, said
    assert not datarec.commit("Nobody", uids=[idmap.uid_of(a)]) and len(h.entries) == n, "a step nobody made"


def told(a, pos):
    """What a jump to pos says about values that aren't shown."""
    said = []
    runtime._TOLD[:] = "", 0.0, False
    with mock.patch.object(log, "warn", said.append):
        runtime.goto(bpy.context, pos)
    return [s for s in said if "Could not show" in s]


def test_a_refused_place_stays_as_it_was():
    """inf: Blender would take its biggest number instead, far away from everything."""
    a = made("rna", "location", [float("inf"), 0.0, 0.0])
    assert told(a, 2) == TOLD
    assert tuple(a.location) == (3.0, 0.0, 0.0), a.location[:]


def test_nothing_is_missing_so_nothing_is_said():
    a = made("rna", "location", lambda v: v)
    cls = type(adapters.ADAPTERS["rna"])
    real = cls.write

    def write(self, *r, **k):
        real(self, *r, **k)
        adapters.REFUSED.append("location")      # refused once, but it has the recorded value all the same
    with mock.patch.object(cls, "write", write):
        slide(a, [], "all of it is shown")


def test_a_jump_notes_only_objects_that_are_recorded():
    """For Blender's own undo of the jump: an object that is turned off would make it look like another state."""
    a = made("rna", "location", lambda v: v)
    u = idmap.uid_of(a)
    for off in False, True:
        if off:
            runtime.reg().disabled.add(u)
        noted = []
        with mock.patch.object(datarec, "push_undo", lambda: True), mock.patch.object(datarec, "can_push", lambda: True), \
                mock.patch.object(datarec, "note_jump", lambda _h, vb, va, *_m: noted.append((set(vb), set(va)))):
            runtime.goto(bpy.context, 1 if off else 2)
        runtime.reg().disabled.discard(u)
        assert noted == [(set(), set()) if off else ({u}, {u})], (off, noted)


def test_a_kind_that_can_be_neither_written_nor_read_is_told():
    """Then a look at the object can't say what is missing: only the failed write can."""
    a = made("rna", "location", lambda v: v)
    cls = type(adapters.ADAPTERS["rna"])
    real, wrote = cls.capture, []

    def write(self, *r, **k):
        wrote.append(1)
        raise RuntimeError("not written")

    def capture(self, *r, **k):
        if wrote:
            raise RuntimeError("not read")
        return real(self, *r, **k)
    try:
        with mock.patch.object(cls, "write", write), mock.patch.object(cls, "capture", capture):
            assert told(a, 2) == TOLD
        assert wrote
    finally:
        guard.reset()       # the kind is on again for the next test


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            H.run(fn)
    H.finish()
