"""Blender side of bench/graph.py, run by a real Blender with one Hindsight zip installed. Prints "HS {json}" lines.

blender --background --python graph_blender.py -- build DIR SECONDS SIZE...   one history grown by strokes, saved at each size
blender --background --python graph_blender.py -- run FILE                    record, jump, save, open on that file
blender --background --python graph_blender.py -- verts SIZE...               record strokes on meshes of that many vertices
Uses only calls that both beta 2 and today's add-on have: runtime.commit, tick, goto, history_of.
"""
import importlib
import json
import os
import sys
import time

import bpy
import numpy as np

EXT = "bl_ext.user_default.hindsight"
runtime = importlib.import_module(EXT + ".bl.runtime")
prefs = bpy.context.preferences.addons[EXT].preferences
MODE, ARGS = sys.argv[sys.argv.index("--") + 1], sys.argv[sys.argv.index("--") + 2:]
MESH = 10_000       # vertices of the mesh whose history grows
clock = time.perf_counter


def out(op, size, value, unit="ms", note=""):
    print("HS " + json.dumps({"op": op, "size": size, "value": value, "unit": unit, "note": note}), flush=True)


def ms(f):
    t = clock()
    f()
    return (clock() - t) * 1000


def make_mesh(n):
    """A lat/long sphere with about n vertices (bench_bl.make_mesh, without its imports)."""
    rows = max(2, int(np.sqrt(n / 2)))
    cols = n // rows
    th = np.repeat(np.linspace(0.05, np.pi - 0.05, rows), cols)
    ph = np.tile(np.linspace(0, 2 * np.pi, cols, endpoint=False), rows)
    co = np.stack([np.sin(th) * np.cos(ph), np.sin(th) * np.sin(ph), np.cos(th)], 1).astype(np.float32)
    r, c = np.arange(rows - 1)[:, None], np.arange(cols)[None, :]
    a, b = r * cols + c, r * cols + (c + 1) % cols
    quads = np.stack([a, b, b + cols, a + cols], -1).reshape(-1).astype(np.int32)
    me = bpy.data.meshes.new("Bench")
    me.vertices.add(rows * cols)
    me.vertices.foreach_set("co", co.reshape(-1))
    me.loops.add(quads.size)
    me.loops.foreach_set("vertex_index", quads)
    me.polygons.add(quads.size // 4)
    me.polygons.foreach_set("loop_start", np.arange(0, quads.size, 4, dtype=np.int32))
    me.update(calc_edges=True)
    ob = bpy.data.objects.new("Bench", me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


class Strokes:
    """The same strokes for both versions: 2% of the mesh pushed out, then what the add-on does on Blender's main thread."""

    def __init__(self, ob):
        self.ob, self.rng = ob, np.random.default_rng(42)
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        if ob.mode != "SCULPT":
            bpy.ops.object.mode_set(mode="SCULPT")
        self.n = len(ob.data.vertices)
        self.k = max(1, self.n // 50)
        self.fall = np.sin(np.linspace(0.1, np.pi - 0.1, self.k, dtype=np.float32)) ** 2
        self.co = np.empty(self.n * 3, np.float32)
        runtime.commit(ob)      # the first call only takes the starting state

    def one(self):
        pos = self.ob.data.attributes["position"].data
        pos.foreach_get("vector", self.co)
        s = int(self.rng.integers(0, self.n - self.k))
        self.co.reshape(-1, 3)[s:s + self.k] *= (1 + 1e-3 * self.fall * self.rng.uniform(0.9, 1.1, self.k))[:, None]
        pos.foreach_set("vector", self.co)
        self.ob.data.update()
        t = clock()
        step = runtime.commit(self.ob)
        runtime.tick()          # the packing and checks its timer runs between strokes
        t = (clock() - t) * 1000
        assert step is not None, "the stroke was not recorded"
        return t


def steps(ob):
    return len(runtime.history_of(ob).entries)


def build(folder, seconds, *sizes):
    prefs.max_steps = max(map(int, sizes))      # a version that allows less keeps its own maximum
    bpy.ops.wm.read_homefile(use_empty=True)
    s, stop = Strokes(make_mesh(MESH)), clock() + float(seconds)
    for size in sorted(map(int, sizes)):
        if size > prefs.max_steps:
            out("stop", size, prefs.max_steps, "steps", f"keeps at most {prefs.max_steps:,} steps")
            return
        while steps(s.ob) < size:
            before = steps(s.ob)
            s.one()
            if steps(s.ob) <= before:
                out("stop", size, before, "steps", f"history stopped growing at {before:,} steps")
                return
            if clock() > stop:
                out("stop", size, before, "steps", f"not built in the time limit ({before:,} steps)")
                return
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, f"{size}.blend"), copy=True)


def run(path):
    size = int(os.path.basename(path).split(".")[0])
    prefs.max_steps = size + 100
    out("size", size, os.path.getsize(path) / 1e6, "MB")
    for _ in range(3):
        out("open", size, ms(lambda: bpy.ops.wm.open_mainfile(filepath=path)))
    ob = bpy.data.objects["Bench"]
    s = Strokes(ob)
    assert steps(ob) >= size, f"only {steps(ob)} of {size} steps came back"
    end = runtime.history_of(ob).cursor
    for _ in range(3):
        out("jump", size, ms(lambda: runtime.goto(bpy.context, 0, True)))
        assert runtime.history_of(ob).cursor == 0
        runtime.goto(bpy.context, end, True)
    for i in range(35):
        t = s.one()
        if i >= 5:
            out("record", size, t)
    for _ in range(3):
        s.one()
        out("save", size, ms(lambda: bpy.ops.wm.save_as_mainfile(filepath=path + ".again.blend", copy=True)))


def verts(*sizes):
    for size in map(int, sizes):
        bpy.ops.wm.read_homefile(use_empty=True)
        s = Strokes(make_mesh(size))
        for i in range(35):
            t = s.one()
            if i >= 5:
                out("record_verts", size, t)


{"build": build, "run": run, "verts": verts}[MODE](*ARGS)
print("HS-DONE", flush=True)
