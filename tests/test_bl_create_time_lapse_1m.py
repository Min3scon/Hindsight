"""#23: Create time lapse on a 1M-vertex mesh: the frame is right at every step, and what it costs is measured.

Its own file because it is slow (a million vertices walked, evaluated and read at every step); run it alone
with `python tests/run_tests.py create_time_lapse_1m`. The timings are printed (TIME lines).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import time

import bpy
import numpy as np

import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests import test_bl_camrig_steps as S
from tests.test_bl_create_time_lapse import ROLES, _every_step_in_frame
from hindsight.bl import camrig

C = bpy.context
BUDGET_S = 120.0        # Create time lapse on 1M vertices and 3 steps; a measured number, see #23


def test_a_1m_vertex_mesh_is_framed_at_every_step():
    H.fresh()
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=1000, y_subdivisions=1000, size=4)   # a UV sphere takes minutes
    ob = C.active_object
    ob.name = "A"
    assert len(ob.data.vertices) >= 1_000_000, len(ob.data.vertices)
    L.track_all()
    from hindsight.bl import runtime
    runtime.set_global(C, True)
    S._run(T.translate("A", (2, 0, 0)), T.resize("A", 1.5))
    H.enter(ob, "SCULPT")                     # a step that changes the 1M vertices, so framing measures them
    co = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", co)
    ob.data.vertices.foreach_set("co", co * 2.0)
    ob.data.update()
    assert H.commit(ob) is not None
    L.tick_like("grow")
    H.enter(ob, "OBJECT")
    t = time.perf_counter()
    assert bpy.ops.hindsight.create_time_lapse() == {'FINISHED'}
    dt = time.perf_counter() - t
    print(f"TIME create_time_lapse 1M vertices, {S.glen()} steps: {dt:.2f} s", flush=True)
    assert set(camrig.rig(C.scene)) == ROLES, camrig.rig(C.scene)
    t = time.perf_counter()
    assert camrig.frame(C.scene)
    print(f"TIME camrig.frame 1M vertices, {S.glen()} steps: {time.perf_counter() - t:.2f} s", flush=True)
    assert dt < BUDGET_S, dt
    _every_step_in_frame("1M vertices")


if __name__ == "__main__":
    H.run(test_a_1m_vertex_mesh_is_framed_at_every_step)
    H.finish()
