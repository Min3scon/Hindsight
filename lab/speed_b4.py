"""speed_b4.py TREE: a jump over 100 steps, 20 linked copies of a 100k mesh"""
import statistics, sys, time
T = sys.argv[1]; sys.path[:0] = [T, T + "/tests"]
import bpy, hindsight
print("FILE", hindsight.__file__)
import tests.harness as H
from hindsight.bl import datarec as D, runtime as R
C = bpy.context
H.fresh(); a = H.make_mesh(100000, "One"); D.set_file_tracked(True); C.view_layer.update(); D.finish_operation("Add")
for _ in range(20):
    bpy.ops.object.select_all(action="DESELECT"); a.select_set(True); C.view_layer.objects.active = a
    bpy.ops.object.duplicate(linked=True); D.finish_operation("Duplicate Linked")
C.view_layer.objects.active = a
rec = []
for i in range(100):
    H.fake_stroke(a, i + 1); a.data.update(); C.view_layer.update()
    t = time.perf_counter(); H.commit(a); rec.append((time.perf_counter() - t) * 1000)
h = R.history_of(a); last, jumps = len(h.entries) - 1, []
for _ in range(3):
    for to in (max(0, last - 100), last):
        t = time.perf_counter(); R._goto_history(h, to, True); jumps.append((time.perf_counter() - t) * 1000)
print(f"SPEED users {a.data.users} verts {len(a.data.vertices)} steps {len(h.entries)} stroke {statistics.median(rec):.1f} ms, "
      f"jump 100 back {statistics.median(jumps[::2]):.1f} ms, forward {statistics.median(jumps[1::2]):.1f} ms")
