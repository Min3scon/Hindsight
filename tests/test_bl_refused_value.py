"""#653: a step holds a value Blender refuses when a jump puts it back (from a newer Blender, or a damaged file): the
person is told once, what the object really has is its state, no step is made for the difference, none ahead is lost."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, idmap, log, prefs, runtime

TOLD = [datarec.NOT_SHOWN_TEXT.format("A")]
PART = [datarec.NOT_ALL_SHOWN_TEXT.format("A")]      # the move of the same step is shown
NAN = float("nan")
VALUES = {      # name: (path, the value in the step, what the person reads)
    "text": ("location", "abc", TOLD),
    "short": ("location", [1.0], TOLD),
    "nan": ("location", [NAN] * 3, []),
    "inf": ("location", [float("inf"), 0.0, 0.0], TOLD),
    "list": ("scale", [[1], {"a": 2}, None], PART),
    "numbers": ("rotation_euler", 7, PART),
    "parent": ("parent", "../../x\0y", []),
    "name": ("name", "N" * 100000, []),
    "data": ("data", "no-such-mesh", []),
}


def made(aid, path, bad, before=lambda ob: None):
    """An object with three moves; the second one's step holds `bad`: a value, or a function of the real one."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    datarec.set_file_tracked(True)
    a = H.make_mesh(300, name="A")
    bpy.context.view_layer.objects.active = a
    before(a)
    datarec.commit("Add")
    cls = type(adapters.ADAPTERS[aid])
    real = cls.capture

    def capture(self, idb, *r, **k):
        out = real(self, idb, *r, **k)
        if idb == a:
            assert path in out, (path, sorted(out))
            out = {**out, path: bad(out[path]) if callable(bad) else bad}
        return out
    for x in 1, 2, 3:
        a.location.x = x
        bpy.context.view_layer.update()
        with mock.patch.object(cls, "capture", capture) if x == 2 else mock.patch.object(cls, "capture", real):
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
    said = [s for s in said if s in TOLD + PART]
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


def parts(ob):
    ob.modifiers.new("Sub", "SUBSURF")
    ob.constraints.new("LIMIT_LOCATION").name = "Limit"
    ob["mine"] = 1


def value(**new):
    return lambda rec: {**rec, "values": {**rec["values"], **new}}


def test_the_parts_of_an_object_too():
    every({
        "a modifier's value": ("object", "mod:Sub", value(levels="abc"), PART, parts),
        "a modifier's limit": ("object", "mod:Sub", value(levels=99), PART, parts),
        "an unknown modifier": ("object", "modifiers", lambda v: [*v, ["NOPE", "New"]], PART, parts),
        "a constraint's value": ("object", "constraints", lambda v: [{**v[0], "values": {**v[0]["values"], "influence": "abc"}}], PART, parts),
        "an unknown constraint": ("object", "constraints", lambda v: [*v, {**v[0], "type": "NOPE", "name": "New"}], PART, parts),
        "a property": ("object", "idprops", lambda v: {**v, "mine": [1, "a", None]}, PART, parts),
    })


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            H.run(fn)
    H.finish()
