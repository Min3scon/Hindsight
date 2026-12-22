"""No Python thread of ours beside Blender, on any version.

On Python 3.11 (Blender 4.2 to 5.0) an operator called from Python lets go of the interpreter's lock, and Blender's own
check whether it holds it says yes while another thread does: it goes on without the lock and crashes. One plain Python
thread is enough, without Hindsight. A crash here ends the process, which the runner counts as red. Threads of the
engine never hold the lock, so they don't count (threading.enumerate does not know them).
"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import tempfile
import threading
import time

import bpy

import tests.harness as H
from hindsight.bl import persistence, runtime

SECONDS = float(os.environ.get("HS_BESIDE_S", "20"))
STARTED = []
_start = threading.Thread.start


def _spy(self):                  # a thread that has ended again by the time of a check counts too
    STARTED.append(self.name)
    _start(self)


def none_of_ours(when):
    alive = [t.name for t in threading.enumerate() if t is not threading.main_thread()]
    assert not alive and not STARTED, f"Python threads {when}: alive {alive}, started {STARTED}"


def _setup():
    H.fresh()
    runtime.TOPO_PACK_MIN[0], runtime.TOPO_PACK_IDLE_S, persistence.BIG_RECORD[0] = 0, 0.0, 0   # small meshes too
    H.enter(H.make_mesh(600, name="T"), "SCULPT")
    return bpy.data.objects["T"]


def test_no_python_thread_is_started():
    ob = _setup()
    none_of_ours("after registering")
    for s in range(4):
        H.fake_stroke(ob, s, n=40)
        assert H.commit(ob) is not None
    none_of_ours("after strokes")
    assert runtime.pack_idle_states() == 0 and runtime._PACKING, "(test sanity) no topology is being packed"
    none_of_ours("while a mesh's topology is packed")
    runtime.pack_idle_states(wait=True)
    with tempfile.TemporaryDirectory() as d:
        gone = persistence.journal_path("")
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "t.blend"))
        none_of_ours("after a save")
        persistence.wait_removals()
        assert not os.path.exists(gone + ".del"), "the unsaved session's journal is still there"
        runtime.goto(bpy.context, 1)
        none_of_ours("after a jump")
        persistence._close_journal()     # Windows can't delete the folder's files while they are open


def test_operators_while_steps_are_recorded_do_not_crash():
    ob = _setup()
    other = bpy.data.objects.new("Other", None)
    bpy.context.collection.objects.link(other)
    end, n = time.time() + SECONDS, 0
    while time.time() < end:
        H.fake_stroke(ob, n, n=40)
        H.commit(ob)
        runtime.pack_idle_states()
        for _ in range(20):
            with bpy.context.temp_override(object=other, active_object=other, selected_objects=[other]):
                bpy.ops.object.select_all(action="SELECT")   # (a sculpt operator needs an undo stack: none in bpy)
        n += 1
    assert n > 10, n
    none_of_ours(f"after {n} rounds")


def test_turning_off_leaves_none():
    _setup()
    persistence.unregister()
    runtime.unregister()
    none_of_ours("after turning off")
    assert not runtime._PACKING
    runtime.register()
    persistence.register()


threading.Thread.start = _spy
for fn in (test_no_python_thread_is_started, test_operators_while_steps_are_recorded_do_not_crash,
           test_turning_off_leaves_none):
    H.run(fn)
print("python", sys.version.split()[0], "blender", bpy.app.version_string, flush=True)
H.finish()
