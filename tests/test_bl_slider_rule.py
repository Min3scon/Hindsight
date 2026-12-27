import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""The one rule of a slider jump: what a person did just before it is a step, what differs from the record when it has ended
is nobody's change, and the first act after it is a step again. Always WHICH steps, never how many."""
import tempfile
import tests.harness as H
import tests.test_bl_group_copied as T
from tests.test_bl_evening_rest import CLOCK, act, bar, look
from hindsight.bl import camrig, datarec, idmap, prefs, runtime

D, C, O = T.D, T.C, T.O
datarec._now = lambda: CLOCK[0]         # look() lets what waits settle
which, count, put, tree = T.which, T.count, T.put, T.tree
FILE = os.path.join(tempfile.mkdtemp(), "slider_rule.blend")      # (Blender takes its own temp folder away)
mat = lambda n="Paint": D.materials[n].node_tree
node = lambda nt, g: next(n for n in nt.nodes if getattr(n, "node_tree", None) == D.node_groups[g])
move = lambda: D.objects["O"].location.__setitem__(1, D.objects["O"].location[1] + 1)


def cp(a, b):
    c = D.node_groups[a].copy()
    c.name = b
    return c


def own(g):
    ad = D.node_groups[g].animation_data
    ad.action = ad.action.copy()


def key(g, v, f=10):
    s = D.node_groups[g].nodes["Value"].outputs[0]
    s.default_value = v
    s.keyframe_insert("default_value", frame=f)


def use(m, a, b):
    node(mat(m), a).node_tree = D.node_groups[b]


def go(k):
    runtime.goto(C, k)


BASE = [lambda: put(mat(), cp("Grp", "Copy")), lambda: own("Copy"), lambda: key("Copy", .2)]
ATTACKS = {
    "copy of a copy": BASE + [lambda: use("Paint", "Copy", cp("Copy", "Copy2").name), lambda: own("Copy2"), lambda: key("Copy2", .7), move],
    "in an unused group": [lambda: put(tree("Outer"), cp("Grp", "Copy")), lambda: own("Copy"), lambda: key("Copy", .4), lambda: put(mat(), D.node_groups["Outer"]), move],
    "made single twice": [lambda: put(mat("Second"), D.node_groups["Grp"]), lambda: use("Paint", "Grp", cp("Grp", "S1").name), lambda: own("S1"), lambda: key("S1", .3),
                          lambda: use("Second", "Grp", cp("Grp", "S2").name), lambda: own("S2"), lambda: key("S2", .6), move],
    "many users": [lambda: [put(mat(m), c) for c in [cp("Grp", "Copy")] for m in ("Paint", "Second")], lambda: own("Copy"), lambda: key("Copy", .4), move],
    "original deleted": BASE + [lambda: mat().nodes.remove(node(mat(), "Grp")), lambda: D.node_groups.remove(D.node_groups["Grp"]), lambda: key("Copy", .6, 5), move],
    "undo and redo": BASE + ["undo", "undo", "redo", "redo", move, "undo", "redo"],
    "opened again": BASE + ["open", lambda: key("Copy", .6, 5), "open", move],
    "a crash record": BASE + ["save", lambda: key("Copy", .6, 5), move],
    "fake user": [lambda: setattr(D.node_groups["Grp"], "use_fake_user", True), lambda: put(mat(), cp("Grp", "Copy")), lambda: mat().nodes.remove(node(mat(), "Grp")),
                  lambda: key("Copy", .2), lambda: key("Grp", .6, 5), move],
}


def other(f):
    if f in ("undo", "redo"):
        getattr(O.ed, f)()
    else:
        O.wm.save_as_mainfile(filepath=FILE)
        if f == "open":
            O.wm.open_mainfile(filepath=FILE)
            prefs.FORCE["record_scope"] = "EVERYTHING"
    look()


def played(name):
    datarec.forget()                    # (the seeded ids come again in every file)
    T.start(31)
    O.ed.undo_push(message="start")
    for f in [lambda: (key("Grp", 0.0, 1), key("Grp", 1.0, 20)), *ATTACKS[name]]:
        if isinstance(f, str):
            other(f)
        else:
            act(f)
            O.ed.undo_push(message="act")


def attacked(name):
    played(name)
    was, n = which(), count()
    for k in (*range(n, -1, -1), *range(n + 1), 0, n, 0, n):
        go(k)
        look()
        act(lambda: None)                   # an operator that changes nothing compares everything
        assert which() == was, (name, k, sorted(which() ^ was, key=str))
    for k in (*range(n, -1, -1), *range(n + 1)):        # (apart: reading everything also empties the caches a narrow look relies on)
        go(k)
        narrow = dict(datarec._JUMPED)
        all_read()
        missed = {(u[:8], x) for a, b in ((narrow, datarec._JUMPED), (datarec._JUMPED, narrow)) for u in a for x in a[u] if a[u][x] != b.get(u, {}).get(x)}
        assert not missed, (name, k, "the narrow look differs from reading everything", sorted(missed, key=str))


def all_read():
    """the look at a jump's end, at every datablock"""
    datarec.adapters.forget_materials()
    datarec._TOLD.update(datarec.tracked_uids())
    datarec.jump_ended(())


def ready():
    datarec.forget()
    T.start(5)
    for f in (move, lambda: put(mat(), cp("Grp", "Copy")), move):
        act(f)
    return which(), count()


def told_first(jump):
    was, n = ready()
    D.objects["O"].location[2] = 7.0        # typed, and nothing waits before the jump
    jump(n)
    look()
    assert was < which() and count() == n + 1, (n, count(), sorted(was ^ which(), key=str))
    go(n + 1)
    look()
    assert D.objects["O"].location[2] == 7.0, D.objects["O"].location[2]


def movie(step, off=False):
    h = C.scene.hindsight
    h.movie_mode = True
    h.movie_step = step
    h.movie_mode = False


def own_slider(n):
    C.view_layer.objects.active = D.objects["O"]
    C.scene.hindsight.use_global = False
    runtime.drag_goto(C, 1, ("slider", idmap.uid_of(D.objects["O"])), False)
    C.scene.hindsight.use_global = True


WAYS = {
    "goto": lambda n: go(1),
    "global_goto": lambda n: runtime.global_goto(C, 1),
    "bar": lambda n: bar([n, 2, 1]),
    "arrow": lambda n: runtime.step(C, -1),
    "field": lambda n: O.hindsight.goto(position=1),
    "own slider": own_slider,
    "movie step": lambda n: movie(1),
    "time lapse walk": lambda n: camrig._at_every_step(lambda: None),
}


def after(first, *, back=True):
    """a jump over the group's step, then first() at once: exactly one step more, held there and back"""
    was, n = ready()
    go(1)
    go(n)
    act(first)
    assert was < which() and count() == n + 1, (n, count(), sorted(was ^ which(), key=str))
    now = which()
    for k in (0, n + 1, n, n + 1):
        go(k)
        look()
    assert which() == now


def test_after_a_typed_value():
    after(lambda: D.objects["O"].location.__setitem__(2, 3.0))


def test_after_a_number_in_the_same_material():
    after(lambda: setattr(mat().nodes["Principled BSDF"].inputs["Roughness"], "default_value", .9))


def typed(z):
    D.objects["O"].location[2] = z
    C.view_layer.update()                   # (Blender does so after every number typed)


def rendered(n):
    """Movie Mode's frames as a render asks for them: the Step is keyed, Blender moves the frame"""
    h, r = C.scene.hindsight, C.scene.render
    h.movie_mode = True
    for f, k in ((1, 0), (2, 1), (3, n)):
        h.movie_step = k
        h.keyframe_insert("movie_step", frame=f)
    C.scene.frame_start, C.scene.frame_end, r.engine = 1, 3, "CYCLES"
    r.resolution_x = r.resolution_y = 8
    C.scene.cycles.samples = 1
    r.filepath = FILE[:-6]
    O.render.render(animation=True)
    h.animation_data_clear() if hasattr(h, "animation_data_clear") else C.scene.animation_data_clear()
    h.movie_mode = False


def test_before_a_render():
    was, n = ready()
    D.objects["O"].location[2] = 7.0
    rendered(n)
    look()
    go(count())
    assert was < which() and D.objects["O"].location[2] == 7.0, (n, count(), D.objects["O"].location[2])


def test_before_the_jump_after_movie_mode():
    """a setting changed on the way makes it jump to the end; typed at step 1 before that, it cuts what is ahead as any act there does"""
    for waited in (True, False):
        was, n = ready()
        h = C.scene.hindsight
        h.movie_mode = True
        h.movie_step = 1
        look()
        C.scene.render.resolution_percentage = 37
        C.view_layer.update()
        h.movie_mode = False
        if waited:
            look()
        typed(7.0)
        look()
        now, m = which(), count()
        assert len(now - was) == 2 and m == (n + 2 if waited else 3), (waited, n, m, sorted(now ^ was, key=str))
        go(0)
        go(m)
        assert which() == now and D.objects["O"].location[2] == 7.0 and C.scene.render.resolution_percentage == 37


def test_before_an_undo():
    was, n = ready()
    O.ed.undo_push(message="ready")
    typed(7.0)
    O.ed.undo_push(message="typed")
    look()
    O.ed.undo()
    look()
    assert was <= which() and D.objects["O"].location[2] == 0.0
    O.ed.redo()
    look()
    assert was < which() and count() == n + 1 and D.objects["O"].location[2] == 7.0, (n, count())


def frames(*fs):
    for f in fs:
        C.scene.frame_set(f)
        look()


def test_after_a_driver_has_run():
    ready()
    act(lambda: setattr(D.objects["P"].driver_add("scale", 0).driver, "expression", "frame / 10"))
    was, n = which(), count()
    go(1)
    go(n)
    frames(4, 8)
    assert which() == was
    act(lambda: D.objects["P"].location.__setitem__(1, 3.0))
    assert was < which() and count() == n + 1


def test_after_a_frame_change_and_while_it_plays():
    was, n = ready()
    act(lambda: key("Copy", .8, 5))
    was, n = which(), count()
    go(1)
    go(n)
    frames(7, 12)                           # the keyed group's number moves: no step
    assert which() == was
    C.scene.frame_set(13)
    typed(3.0)                              # between two frames
    C.scene.frame_set(14)
    look()
    assert was < which() and count() == n + 1 and D.objects["O"].location[2] == 3.0, (n, count())


def test_after_an_add_ons_timer():
    was, n = ready()
    go(1)
    go(n)
    for i in range(6):
        D.objects["P"].location[1] += .1
        if i == 2:
            D.objects["O"].location[2] = 3.0
        look()
    assert was < which()
    n = count()
    go(0)
    go(n)
    assert D.objects["O"].location[2] == 3.0


def test_after_ctrl_z_past_the_jump():
    was, n = ready()
    O.ed.undo_push(message="a")
    act(lambda: D.objects["O"].location.__setitem__(2, 2.0))
    O.ed.undo_push(message="b")
    go(1)
    go(n + 1)
    O.ed.undo_push(message="jumped")
    for f in ("undo", "undo"):
        other(f)
    n = count()
    act(lambda: D.objects["P"].location.__setitem__(2, 3.0))
    assert was < which() and count() == n + 1 and D.objects["P"].location[2] == 3.0, (n, count())


def test_after_set_back_by_hand_and_twice():
    was, n = ready()
    go(1)
    go(n)
    ob = D.objects["O"]
    z = ob.location[2]
    for i, v in enumerate((3.0, z, 4.0, 5.0), 1):
        act(lambda: D.objects["O"].location.__setitem__(2, v))
        assert was < which() and count() == n + i, (v, n, count())


def test_after_an_operator_and_its_redo_panel():
    was, n = ready()
    go(1)
    go(n)
    C.view_layer.objects.active = D.objects["O"]
    D.objects["O"].select_set(True)
    O.ed.undo_push(message="a")
    z = D.objects["O"].location[2]
    act(lambda: O.transform.translate(value=(0, 0, 1)))
    O.ed.undo_push(message="moved")
    O.ed.undo()                             # F9: Blender takes it back and runs it again with the new number
    act(lambda: O.transform.translate(value=(0, 0, 2)))
    assert was < which() and abs(D.objects["O"].location[2] - z - 2) < 1e-5, (n, count())
    n = count()
    go(0)
    go(n)
    assert abs(D.objects["O"].location[2] - z - 2) < 1e-5


def test_what_the_jump_left_wrong_and_a_person_puts_right():
    """noted as the jump's: the recorded value set by hand is no change, the next other value is one, and the wrong one set by hand too"""
    was, n = ready()
    ob, u = D.objects["O"], idmap.uid_of(D.objects["O"])
    good = ob.location[0]
    go(1)
    go(n)
    with runtime.suspended():
        ob.location[0] = 55.0               # a jump that left a wrong place
        all_read()
    assert u in datarec._JUMPED
    act(lambda: None)
    assert which() == was and u in datarec._JUMPED and ob.location[0] == 55.0
    act(lambda: ob.location.__setitem__(0, 77.0))
    assert was < which() and count() == n + 1 and u not in datarec._JUMPED      # neither recorded nor what the jump left: a person's
    was, n = which(), count()
    with runtime.suspended():
        good, ob.location[0] = 77.0, 55.0
        all_read()
    act(lambda: ob.location.__setitem__(0, good))
    assert which() == was and u not in datarec._JUMPED
    act(lambda: ob.location.__setitem__(0, 55.0))
    assert was < which() and count() == n + 1


def test_forgotten_at_a_file_load_and_an_undo():
    ready()
    for f in ("undo", "open"):
        datarec._JUMPED["x"] = {}
        O.ed.undo_push(message="a")
        O.ed.undo_push(message="b")
        other(f)
        assert not datarec._JUMPED, f


for _n in ATTACKS:
    globals()["test_attack_" + _n.replace(" ", "_")] = lambda n=_n: attacked(n)
for _n in WAYS:
    globals()["test_before_" + _n.replace(" ", "_")] = lambda n=_n: told_first(WAYS[n])

if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            f.__name__ = n
            H.run(f)
    H.finish()
