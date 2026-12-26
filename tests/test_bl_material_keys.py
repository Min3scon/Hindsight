"""#716: a keyframe or a driver on a material's own value (Viewport Display, a custom property) is a step like one
on its nodes, and every place shows the value and the animation it had. In an object's own history and the Global one."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import itertools
from unittest import mock
import bpy
import hindsight
import tests.harness as H
import tests.test_bl_driver_back as T
from hindsight.bl import datarec, runtime

C, D = bpy.context, bpy.data
PAINT = lambda: D.materials["Paint"]
VALUES = {"metallic": ("metallic", 0.25, 0.75), "colour": ("diffuse_color", (0.1, 0.2, 0.3, 1), (0.9, 0.8, 0.7, 1)),
          "property": ('["glow"]', 0.25, 0.75)}
T.TARGETS.update({"own " + k: ("A", PAINT, p, -1) for k, (p, _a, _b) in VALUES.items()})


def put(path, v):
    PAINT().__setitem__(path[2:-2], v) if path.startswith("[") else setattr(PAINT(), path, v)


def curves(idb):
    return T.adapters._fcurves(idb.animation_data.action, getattr(idb.animation_data, "action_slot", None))


def move(name, z):
    return lambda: setattr(D.objects[name].location, "z", z)


def start(kind, glob, shared):
    """The scene of the driver tests; Paint has its value (shared: B has the material too)."""
    path, a, _b = VALUES[kind]
    first = T.scene

    def scene(g):
        first(g)
        put(path, a)
        if shared:
            D.objects["B"].data.materials.append(PAINT())
        T.done("Paint")
    with mock.patch.object(T, "scene", scene):
        return T.Session("own " + kind, glob), path


def story(kind, glob, shared):
    """What goes wrong: every way to change the animation, one step each, then through all places."""
    s, path = start(kind, glob, shared)

    def second():
        C.scene.frame_set(20)
        put(path, VALUES[kind][2])
        PAINT().keyframe_insert(path)
        T.done("Second key")
        C.scene.frame_set(1)

    def moved():
        for fc in curves(PAINT()):
            fc.keyframe_points[0].co.x, fc.keyframe_points[0].co.y = 5, 0.5
            fc.update()

    def driver():
        PAINT().driver_add(path)
        for fc in PAINT().animation_data.drivers:
            fc.driver.expression = "0.5"
    s.do("Move A", move("A", 1))
    s.do("First key", lambda: PAINT().keyframe_insert(path, frame=1))
    s.do("Second key", second)
    s.do("Key moved", moved)
    s.do("Move A", move("A", 2))
    s.do("Key deleted", lambda: PAINT().keyframe_delete(path, frame=20))
    s.do("Action unlinked", lambda: setattr(PAINT().animation_data, "action", None))
    s.do("Driver", driver)
    s.do("Move A", move("A", 3))
    s.do("Driver removed", lambda: PAINT().driver_remove(path))
    s.do("Move A", move("A", 4))
    s.walk()
    s.reopen(s.at())
    s.walk("opened, ")
    # own history: back past an action taken off, the scene gets a step, on objects and nodes too (#887)
    return [w for w in s.wrong if glob or w != "1 steps nobody made"]


def test_an_animation_of_a_materials_own_value_is_a_step():
    bad = {case: story(*case)[:3] for case in itertools.product(VALUES, (False, True), (False, True))}  # kind, Global, two objects
    assert not any(bad.values()), bad


def test_playing_is_no_step_and_a_key_at_frame_10_is_one():
    for glob in (False, True):
        s, path = start("metallic", glob, True)
        s.do("First key", lambda: PAINT().keyframe_insert(path, frame=1))
        s.do("Second key", lambda: (C.scene.frame_set(24), put(path, 0.75), PAINT().keyframe_insert(path)))
        heard, n = [], s.steps()
        bpy.app.handlers.frame_change_post.append(lambda *a: heard.append(PAINT().metallic))
        for f in [*range(1, 25), 17, 3, 10]:        # played, then scrubbed
            C.scene.frame_set(f)
            runtime._tick_once(); datarec.tick()
        datarec.finish_operation("Play")
        assert len(set(heard)) > 20 and s.steps() == n, (glob, len(set(heard)), s.steps() - n)
        s.do("Key at 10", lambda: (put(path, 0.1), PAINT().keyframe_insert(path, frame=10)))
        assert s.steps() == n + 1, (glob, s.steps() - n)


def test_a_value_changed_after_its_driver_is_gone_is_a_step():
    for glob in (False, True):
        s, path = start("metallic", glob, False)
        s.do("Driver", lambda: setattr(PAINT().driver_add(path).driver, "expression", "0.5"))
        s.do("Animation cleared", lambda: PAINT().animation_data_clear())       # Blender tells nobody
        s.do("Value", lambda: put(path, 0.1))
        s.walk()
        assert not s.wrong, (glob, s.wrong[:3])


def test_a_nodes_key_changed_while_its_material_changes_owner_is_a_step():
    s, _path = start("metallic", True, True)
    s.do("Key", lambda: T.NODES().keyframe_insert(T.TARGETS["node"][2], frame=1))
    n = s.steps()
    D.objects.remove(D.objects["A"])
    curves(T.NODES())[0].keyframe_points[0].co.y = 0.6
    T.done("Both")
    assert s.steps() == n + 2, s.steps() - n


if __name__ == "__main__":
    print("hindsight:", hindsight.__file__, bpy.app.version_string, flush=True)
    for test in [f for n, f in sorted(globals().items()) if n.startswith("test_")]:
        H.run(test)
    H.finish()
