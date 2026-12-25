"""#500: a change of mesh and the next stroke on that mesh, with another object's step between them, are played in two
parts in Global history: the stroke is played on the mesh the object uses now, never on the state of the one it left."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, runtime
from tests.t1_gate_lib import tick_like

C = bpy.context


class Scene:
    def __init__(self, everywhere):
        H.fresh()
        self.seen, self.wrong, self.n, self.first = {}, [], 0, {}
        for name, size in (("A", 50), ("B", 62)):
            self.first[name] = H.make_mesh(size, name).data.name
        self.played(lambda: [datarec.set_tracked(bpy.data.objects[n], True) for n in "AB"])
        C.scene.hindsight.use_global = everywhere
        bpy.ops.ed.undo_push(message="Add")

    def played(self, do, name="A"):
        if C.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        C.view_layer.objects.active = bpy.data.objects[name]
        do()
        C.view_layer.update()
        tick_like("step")
        runtime._tick_once()
        datarec.tick()

    def look(self):
        for n in "AB":
            ob = bpy.data.objects[n]
            h = runtime.history_of(ob)
            co = np.empty(len(ob.data.vertices) * 3, np.float32)
            ob.data.vertices.foreach_get("co", co)
            yield (n, h.entries[h.cursor - 1].seq if h and h.cursor else 0), (len(co) // 3, co.tobytes())

    def make(self, do, name):
        self.played(lambda: (do(), bpy.ops.ed.undo_push(message="step")), name)
        for k, v in self.look():
            self.seen.setdefault(k, v)

    def another(self, name, size=40):
        def do():
            t = H.make_mesh(size, "T")
            me = t.data
            bpy.data.objects.remove(t)
            C.view_layer.objects.active = bpy.data.objects[name]
            bpy.data.objects[name].data = me
        self.make(do, name)

    def back_to_first(self, name):
        self.make(lambda: setattr(bpy.data.objects[name], "data", bpy.data.meshes[self.first[name]]), name)

    def stroke(self, name):
        self.n += 1
        self.make(lambda: H.fake_stroke(bpy.data.objects[name], self.n, n=20), name)

    def check(self, what):
        self.wrong += [f"{what}: {k} has {v[0]} points, not as it was ({self.seen[k][0]})"
                       for k, v in self.look() if k in self.seen and v != self.seen[k]]

    def slide(self, p, name="B"):
        self.played(lambda: runtime.goto(C, p), name)
        self.check(f"slider to {p}")

    def undo(self, name="B"):
        self.played(bpy.ops.ed.undo, name)
        self.check("Ctrl+Z")

    def length(self):
        i = runtime.scrub_info(C)
        return int(i["len"]) if i else 0

    def ends(self):
        for name in "AB":
            self.played(lambda: None, name)      # length() is the active object's
            for p in (*(q for p in range(self.length() + 1) for q in (0, p)), 0, *range(self.length() + 1)):
                self.slide(p, name)
            assert runtime.scrub_info(C)["pos"] == self.length(), (name, runtime.scrub_info(C))
        assert not self.wrong, self.wrong[:4]


def both(chain):
    for everywhere in (True, False):
        s = Scene(everywhere)
        chain(s)
        s.ends()


def test_a_step_of_another_object_between():
    both(lambda s: (s.another("B"), s.stroke("A"), s.stroke("B")))


def test_the_slider_back_one_place_before_the_stroke():
    both(lambda s: (s.another("B"), s.stroke("A"), s.slide(max(s.length() - 1, 0), "A"), s.stroke("B")))


def test_an_undo_before_the_stroke():
    both(lambda s: (s.another("B"), s.stroke("A"), s.undo(), s.stroke("B")))


def test_the_mesh_changed_back_again():
    both(lambda s: (s.another("B"), s.stroke("A"), s.stroke("B"), s.back_to_first("B"), s.stroke("A"), s.stroke("B")))


def test_both_objects_get_another_mesh():
    both(lambda s: (s.another("A", 100), s.another("B"), s.stroke("A"), s.stroke("B")))


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
