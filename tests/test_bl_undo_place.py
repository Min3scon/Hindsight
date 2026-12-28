import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""After Blender's undo and redo the slider stands where the picture is, however far that is; a look that fails is made
again and never switches recording off; what a person does afterwards is a step, and every place shows what it showed."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from tests.t1_real_undo import RealUndo
from hindsight.bl import datarec, guard, prefs, runtime

C = bpy.context


def ob():
    return bpy.data.objects["O"]


def picture():
    if ob().mode == "EDIT":
        ob().update_from_editmode()
    return tuple(round(x, 3) + 0.0 for v in (ob().location, *(v.co for v in ob().data.vertices)) for x in v)


def steps():
    return [e.seq for e in runtime.history_of(ob()).entries]


class Play:
    def __init__(self, mode="OBJECT"):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        L.track_all()
        datarec.finish_operation("set up")
        look()
        C.scene.hindsight.use_global = False
        C.view_layer.objects.active = ob()
        ob().select_set(True)
        self.u, self.at = RealUndo(), {}
        if mode != "OBJECT":
            self.u.op(mode, lambda: bpy.ops.object.mode_set(mode=mode))
            look()
        self.at[self.place()] = picture()

    def place(self):
        return runtime.history_of(ob()).cursor if runtime.history_of(ob()) else 0

    def do(self, fn):
        before = steps() if runtime.history_of(ob()) else []
        self.u.op("act", fn)
        look()
        now = steps()
        assert now[:len(before)] == before and len(now) > len(before), f"steps {before} -> {now}: a person's change is a step, and cuts none"
        self.at[self.place()] = picture()

    def move(self, x):
        self.do(lambda: setattr(ob(), "location", (ob().location.x + x, 0, 0)))

    def stroke(self, z):
        def fn():
            if ob().mode == "EDIT":
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.transform.translate(value=(0, 0, z))
            else:
                ob().data.vertices[0].co.z += z
                ob().data.update()
                runtime.commit(ob(), "Draw")
        self.do(fn)

    def native(self, way, times=1):
        for _ in range(times):
            before = steps()
            getattr(bpy.ops.ed, way)()
            look()
            assert steps() == before, f"{way} made or cut a step"
            self.right(way)

    def go(self, p):
        before = steps()
        runtime.goto(C, p, True)
        look()
        assert steps() == before, f"the slider to {p} made or cut a step"
        self.right(f"slider {p}")

    def right(self, act):
        assert picture() == self.at[self.place()], f"{act}: the slider is at {self.place()}, the picture isn't"

    def on(self, change):
        """GO ON WORKING: two changes, then every place back and forth"""
        change(0.37)
        change(0.53)
        for p in (*range(len(steps()), -1, -1), *range(len(steps()) + 1)):
            if p in self.at:
                self.go(p)


def played(fn, mode="OBJECT"):
    p = Play(mode)
    try:
        fn(p)
    finally:
        p.u.close()
        if ob().mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")


def test_a_failed_look_is_made_again():
    def act(p):
        for x in (1, 2, 3, 4):
            p.move(x)
        orig, left = datarec._on_undo, [2]

        def fail(way):
            left[0] -= 1
            if left[0] >= 0:
                raise RuntimeError("planted")
            return orig(way)
        datarec._on_undo = fail
        try:
            p.native("undo", 2)
        finally:
            datarec._on_undo = orig
        assert left[0] < 0, "the look was not made again"
        assert not guard._FAILED, guard._FAILED
        assert p.place() == len(steps()) - 2, (p.place(), len(steps()))
        p.on(p.move)
    played(act)


def test_a_look_that_always_fails_leaves_recording_on():
    def act(p):
        for x in (1, 2, 3):
            p.move(x)
        orig = datarec._on_undo

        def fail(way):
            raise RuntimeError("planted")
        datarec._on_undo = fail
        try:
            bpy.ops.ed.undo()
            look()
        finally:
            datarec._on_undo = orig
        assert not guard._FAILED, guard._FAILED
        p.move(0.37)
        p.move(0.53)
    played(act)


def test_two_places_with_one_picture_the_nearest_the_way_blender_went():
    def act(p):
        for x in (1, 2, -2, 2, -2):          # places n+1, n+3 and n+5 show the same
            p.move(x)
        end = p.place()
        p.native("undo", 2)
        assert p.place() == end - 2, (p.place(), end)
        p.native("redo", 2)
        assert p.place() == end, (p.place(), end)
        p.on(p.move)
    played(act)


def in_mode(mode):
    def act(p):
        for z in (0.1, 0.2, 0.3, 0.4):
            p.stroke(z)
        p.native("undo", 3)
        p.stroke(0.7)
        p.native("undo")
        p.native("redo")
        p.on(p.stroke)
    played(act, mode)


def test_sculpt_mode():
    in_mode("SCULPT")


def test_edit_mode():
    in_mode("EDIT")


if __name__ == "__main__":
    for t in (test_a_failed_look_is_made_again, test_a_look_that_always_fails_leaves_recording_on, test_two_places_with_one_picture_the_nearest_the_way_blender_went, test_sculpt_mode, test_edit_mode):
        H.run(t)
    H.finish()
