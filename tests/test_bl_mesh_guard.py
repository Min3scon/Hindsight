"""A step of one mesh is never written onto another one (#837, #722): strokes with a change of mesh between them, in seven orders of slider moves"""
import os
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context
WAYS = ((0, 9, 0), (0, 9), (0, 1, 9), (8, 9), (0, 2, 0), (1, 0, 2), (9, 1, 9))      # 9: the end, 8: one before it


def ball():
    return bpy.data.objects["Ball"]


def did(what):
    bpy.ops.ed.undo_push(message=what)
    C.view_layer.update()
    datarec.finish_operation(what)
    runtime._tick_once()
    datarec.tick()


def look():
    """Each mesh of the file by its name with its points, and which one each object uses"""
    C.view_layer.update()
    out = {o.name: o.data.name for o in bpy.data.objects if o.type == "MESH"}
    for me in bpy.data.meshes:
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        out["mesh " + me.name] = len(me.vertices), zlib.crc32(co)
    return out


class Desk:
    def __init__(self, everywhere):
        H.fresh()
        self.everywhere, self.truth, self.known = everywhere, {}, set()
        self.push = datarec.push_undo
        datarec.PUSH_IN_BACKGROUND[0] = True
        datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))
        H.make_mesh(60, "Ball")
        H.make_mesh(174, "Cube")
        H.make_mesh(100, "Spare").data.name = "Third"
        datarec.set_file_tracked(True)
        runtime.set_global(C, everywhere)
        C.view_layer.objects.active = ball()
        did("Add")
        self.learn()

    def close(self):
        datarec.push_undo = self.push
        datarec.PUSH_IN_BACKGROUND[0] = False

    def at(self):
        """(where the slider is, how many places it has)"""
        if self.everywhere:
            vis = runtime._visible_uids()
            groups = runtime._groups(vis)
            return runtime._gpos(vis, groups), len(groups)
        h = runtime.history_of(ball())
        return (h.cursor, len(h.entries)) if h else (0, 0)

    def steps(self):
        return sorted(e.seq for h in runtime.reg().all() for e in h.entries)

    def learn(self):
        now = self.truth[self.at()[0]] = look()
        self.known |= {(k, v) for k, v in now.items() if k.startswith("mesh ")}

    def stroke(self, seed, name="Ball"):
        ob = bpy.data.objects[name]
        C.view_layer.objects.active = ob
        n = len(self.steps())
        H.enter(ob, "SCULPT")
        did("Mode")
        H.fake_stroke(ob, seed)
        did("Stroke")
        H.enter(ob, "OBJECT")
        did("Mode")
        C.view_layer.objects.active = ball()
        assert len(self.steps()) > n, f"stroke {seed} is no step"
        self.learn()

    def act(self, what, do):
        do()
        did(what)
        self.learn()

    def go(self, p):
        runtime.goto(C, p, True)
        runtime._tick_once()
        datarec.tick()


def pick():
    ball().data = bpy.data.meshes["Third"]


def link():
    for o in C.view_layer.objects:
        o.select_set(o.name in ("Ball", "Cube"))
    C.view_layer.objects.active = bpy.data.objects["Cube"]
    bpy.ops.object.make_links_data(type="OBDATA")
    C.view_layer.objects.active = ball()


def edit():
    H.enter(ball(), "EDIT")
    did("Mode")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.transform.translate(value=(0, 0, 0.3))
    did("Move")
    H.enter(ball(), "OBJECT")


def walk(d, way, was, whole=True):
    """The slider goes the way: what is wrong first, or None. whole: everything is as it was at each place, else (a step
    is in another object's own History) Ball uses the mesh it used, and no mesh has a shape it never had"""
    n = d.at()[1]
    for p in way:
        p = {9: n, 8: n - 1}.get(p, p)
        try:
            d.go(p)
        except Exception as e:
            return f"error at {p}: {type(e).__name__} {e}"[:150]
        now, then = look(), d.truth.get(p)
        if d.at()[0] != p:
            return f"at {p}: stands at {d.at()[0]}"
        if d.steps() != was:
            return f"at {p}: the steps changed"
        if strange := {(k, v) for k, v in now.items() if k.startswith("mesh ")} - d.known:
            return f"at {p}: never had this shape: {strange}"
        if then and (now != then if whole else now["Ball"] != then["Ball"]):
            return f"at {p}: {[(k, then[k], now.get(k)) for k in then if now.get(k) != then[k]]}"
    return None


def every(name, build, ways=((0, 9, 0), (0, 2, 0, 9)), whole=True, desks=(False, True)):
    bad, n = [], 0
    for everywhere in desks:
        right = 0
        for way in ways:
            d = Desk(everywhere)
            try:
                wrong = build(d) or walk(d, way, d.steps(), whole or everywhere)
            except AssertionError as e:
                wrong = str(e)
            finally:
                d.close()
            right += not wrong
            if wrong:
                bad.append(f"{'Global' if everywhere else 'own'} {way}: {wrong}")
        n += right
        print(f"RESULT {bpy.app.version_string[:3]} {name} {'Global' if everywhere else 'own'} {right} of {len(ways)}", flush=True)
    assert not bad, bad[0]


def swap(d, how=pick):
    d.stroke(1)
    d.act("Change Mesh" if how is pick else "Link Object Data", how)


def test_pick_seven_orders():
    every("pick", lambda d: (swap(d), d.stroke(2))[2:], WAYS)


def test_link_seven_orders():
    every("link", lambda d: (swap(d, link), d.stroke(2))[2:], WAYS)


def test_no_stroke_before():
    """#722 as reported"""
    every("no stroke before", lambda d: (d.act("Change Mesh", pick), d.stroke(2))[2:])


def test_only_looked():
    """Sculpt Mode and back without a stroke is no step"""
    def build(d):
        swap(d)
        was = d.steps()
        for mode in ("SCULPT", "OBJECT"):
            H.enter(ball(), mode)
            did("Mode")
        return "" if d.steps() == was else "a step nobody made"
    every("only looked", build, ((0, 9, 0), (1, 0, 9)))


def test_other_has_steps():
    def build(d):
        d.stroke(5, "Spare")
        swap(d)
        d.stroke(2)
    every("the other one has steps", build, whole=False)


def test_edit_mode():
    def build(d):
        swap(d)
        n = len(d.steps())
        d.act("Mode", edit)
        return "" if len(d.steps()) == n + 1 else f"{len(d.steps()) - n} steps for one visit"
    every("Edit Mode", build, whole=False)


def test_undo():
    def build(d):
        swap(d)
        there = look()
        d.stroke(2)
        was = d.steps()
        for _ in range(3):              # the mode, the stroke, the mode
            bpy.ops.ed.undo()
            C.view_layer.update()
            runtime._tick_once()
            datarec.tick()
        if ball().mode != "OBJECT":
            H.enter(ball(), "OBJECT")
            did("Mode")
        if look() != there:
            return "Ctrl+Z shows something else"
        return "" if d.steps() == was else "Ctrl+Z changed the steps"
    every("Ctrl+Z", build)


def test_save_and_open():
    def build(d):
        swap(d)
        d.stroke(2)
        path = os.path.join(tempfile.mkdtemp(), "guard.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        C.view_layer.update()
        runtime._tick_once()
        datarec.tick()
    every("save and open", build)


def test_deleted_and_purged():
    """Global only: in the own History nothing can make a mesh again that another object lost (wrong before #837 too)"""
    def build(d):
        swap(d)
        d.stroke(2)
        d.act("Delete", lambda: bpy.data.objects.remove(bpy.data.objects["Spare"]))
        was = d.steps()
        d.go(0)
        bpy.data.orphans_purge()
        return "" if d.steps() == was else "the steps changed"
    every("deleted and purged", build, desks=(True,))


if __name__ == "__main__":
    for t in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        H.run(t)
    H.finish()
