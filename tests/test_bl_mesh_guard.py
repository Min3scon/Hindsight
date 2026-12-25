"""A step of one mesh is never written onto another one (#837, #722): strokes with a change of mesh between them, in seven orders of slider moves"""
import os
import sys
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
        self.everywhere, self.truth = everywhere, {}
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
        self.truth[self.at()[0]] = look()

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
