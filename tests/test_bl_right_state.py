"""A stroke holds a difference. Put on another shape than the one it was made from it gives garbage (points at 1e38,
NaN): a mesh never gets a shape it never had, whoever brought the wrong state."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime
from hindsight.core.history import History

C, D = bpy.context, bpy.data
if os.environ.get("GUARD_OFF"):         # to see the tests red
    History._not_its = lambda *a: None
WORDS = []
warn = runtime.log.warn
BRUSH = "can't be taken away: something uses it now"     # 4.2 says it of its own brush in these acts, without the guard too
runtime.log.warn = lambda text, *a, **k: (BRUSH in text or WORDS.append(text), warn(text, *a, **k))[1]


def shape(o):
    a = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    return a


def tick():
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()


def stroke(o, seed):
    H.enter(o, "SCULPT")
    H.fake_stroke(o, seed, n=30)
    runtime.commit(o)
    H.enter(o, "OBJECT")


def start(*names):
    L.fresh_scene()
    for o in list(D.objects):
        D.objects.remove(o)
    obs = [H.make_mesh(200, name=n) for n in names]
    L.track_all()
    C.scene.hindsight.use_global = True
    L.tick_like("baseline")
    tick()
    WORDS.clear()
    return obs


def test_original_deleted_stroke_on_the_copy():
    a, = start("A")
    had, places = [shape(a)], [L.max_seq()]

    def act(do):
        do()
        L.tick_like("act")
        tick()
        had.extend(shape(o) for o in D.objects)
        places.append(L.max_seq())

    def dup():
        b = a.copy()
        b.name = "B"
        C.scene.collection.objects.link(b)
    act(dup)
    act(lambda: stroke(D.objects["A"], 2))
    act(lambda: D.objects.remove(D.objects["A"]))
    act(lambda: stroke(D.objects["B"], 3))
    act(lambda: setattr(D.objects["B"].location, "x", 1.0))
    bad = []
    for p in places[::-1] + places + [places[0], places[-1]] + places[::-1] + places:
        L.goto_after(p)
        tick()
        bad += [(p, o.name, float(np.abs(shape(o)).max())) for o in D.objects
                if not any(np.array_equal(shape(o), x) for x in had)]
    print("RESULT act: shapes never had", len(bad), bad[:3], "words", len(WORDS), WORDS[:2])
    assert not bad


def planted(whole):
    a, z = start("A", "Z")
    if whole:                           # a whole mesh in its history: a point more
        a.data.vertices.add(1)
        L.tick_like("point")
        tick()
        runtime.commit(a)
    for seed in 2, 2, 3:
        stroke(a, seed)
        tick()
    h = runtime.reg().history_for(idmap.uid_of(a))
    st = runtime._STATES[idmap.uid_of(a)]
    key = runtime.POSITION_KEY
    was, right, at = shape(a), st.arrays[key].copy(), h.cursor
    runtime.goto(C, at - 1)
    before = shape(a)
    runtime.goto(C, at)
    assert np.array_equal(shape(a), was) and not WORDS, WORDS
    st = runtime._STATES[idmap.uid_of(a)]
    st.arrays[key] = right * np.float32(.3)
    runtime.goto(C, at - 1)
    return a, h, at, was, before


def test_planted_state_without_a_whole_mesh():
    C.scene.hindsight.use_global = False
    a, h, at, was, before = planted(False)
    print("RESULT planted: cursor", h.cursor, "of", at, WORDS[:1])
    assert np.array_equal(shape(a), was) and h.cursor == at and WORDS
    n = len(h.entries)
    runtime.ensure_state(a, refresh=True, force=True)
    stroke(a, 5)
    assert len(h.entries) == n + 1, "recording goes on"


def test_planted_state_made_anew():
    C.scene.hindsight.use_global = False
    a, h, at, was, before = planted(True)
    print("RESULT anew: cursor", h.cursor, "of", at, WORDS[:1])
    assert np.array_equal(shape(a), before) and h.cursor == at - 1 and WORDS


def test_after_a_reopen():
    """The checksums are saved with the steps: a real jump (ten million times larger) is shown, a wrong state is seen."""
    import tempfile
    a, = start("A")
    stroke(a, 2)
    tick()
    small = shape(a)
    a.data.vertices.foreach_set("co", small.ravel() * 1e7)
    a.data.update()
    L.tick_like("scale")
    tick()
    large, path = shape(a), os.path.join(tempfile.mkdtemp(), "a.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    tick()
    a, WORDS[:] = D.objects["A"], []
    uid = idmap.uid_of(a)
    n = runtime.reg().history_for(uid).cursor
    for to, want in ((n - 1, small), (n, large)):
        runtime.goto(C, to)
        tick()
        assert shape(a).tobytes() == want.tobytes(), f"the shape at {to}"
    assert not WORDS, f"a real jump was refused: {WORDS}"
    st = runtime._STATES[uid]
    st.arrays[runtime.POSITION_KEY] = st.arrays[runtime.POSITION_KEY] + 1
    runtime.goto(C, n - 1)
    assert runtime.reg().history_for(uid).wrong is not None, "the wrong state was not seen"
    assert shape(a).tobytes() == large.tobytes(), "the mesh got a shape it never had"


if __name__ == "__main__":
    for t in (test_original_deleted_stroke_on_the_copy, test_planted_state_without_a_whole_mesh, test_planted_state_made_anew,
              test_after_a_reopen):
        H.run(t)
    H.finish()
