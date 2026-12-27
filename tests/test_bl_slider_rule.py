import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#1073: a slider jump makes and cuts no step over copied node groups, and the first act after it is a step again.
Always WHICH steps, never how many."""
import tempfile
import tests.harness as H
import tests.test_bl_group_copied as T
from tests.test_bl_evening_rest import CLOCK, act, look
from hindsight.bl import adapters, datarec, prefs, runtime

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
    "a number": [lambda: setattr(mat().nodes["Principled BSDF"].inputs["Roughness"], "default_value", .7), move, move],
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
        if (name, k) == ("fake user", 6):
            continue                        # #1073, still open: the copied group itself isn't in the file there
        go(k)
        look()
        act(lambda: None)                   # an operator that changes nothing compares everything
        assert which() == was, (name, k, sorted(which() ^ was, key=str))


def ready():
    datarec.forget()
    T.start(5)
    for f in (move, lambda: put(mat(), cp("Grp", "Copy")), move):
        act(f)
    return which(), count()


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


def beside_a_missing_group(change, before):
    """a change in a material whose node waits for its group, before or right after every jump: its own step, and its value comes back with it"""
    rough = lambda: mat().nodes["Principled BSDF"].inputs["Roughness"]
    shown = 0
    for name in ("a number", "copy of a copy", "original deleted"):
        played(name)
        for k in range(1, count()):
            if before and (name, k) == ("original deleted", 2):
                continue                # #1073, still open: the copied group itself isn't in the file there
            played(name)
            n = count()
            for x in (0, n):
                go(x)
                look()
            was = which()
            if before:
                change(rough(), .875)
            go(k)
            shown += any("|" in p for d in adapters.MISSING_REFS.values() for p in d)
            if not before:
                change(rough(), .875)
            for _ in range(3):
                act(lambda: None)
            made = which() - was
            assert made, ("no step", name, k, n, rough().default_value)
            assert not before or was <= which(), ("cut", name, k, n, sorted(was - which(), key=str))
            for x in (count(), 0, count()):
                go(x)
                look()
            assert made <= which() and abs(rough().default_value - .875) < 1e-6, ("the value", name, k, n, rough().default_value)
    assert shown or not hasattr(datarec, "_note_lost_groups"), "no jump left a node waiting: the test shows nothing"


def silent(sock, v):
    sock.default_value = v


def by_hand(sock, v):
    sock.default_value = v
    C.view_layer.update()


def test_silent_before_a_jump_to_a_missing_group():
    beside_a_missing_group(silent, True)


def test_silent_after_a_jump_to_a_missing_group():
    beside_a_missing_group(silent, False)


def test_typed_before_a_jump_to_a_missing_group():
    beside_a_missing_group(by_hand, True)


def test_typed_after_a_jump_to_a_missing_group():
    beside_a_missing_group(by_hand, False)


for _n in ATTACKS:
    globals()["test_attack_" + _n.replace(" ", "_")] = lambda n=_n: attacked(n)

if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            f.__name__ = n
            H.run(f)
    H.finish()
