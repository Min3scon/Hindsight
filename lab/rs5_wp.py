"""rs5_wp.py TREE 0|1: the two weight paint tests, saying which jump makes which step; 1: an update before each jump, as a window sends one"""
import os, sys
sys.path[:0] = [sys.argv[1]]
import bpy, hindsight
import tests.test_bl_weight_paint as M
from hindsight.bl import runtime
real = runtime.goto
ids = lambda: {(h.uid[:6], e.seq, str(e.meta.get("label"))) for h in runtime.reg().histories.values() for e in h.entries}


def goto(c, pos, *r, **k):
    was = ids()
    if sys.argv[2] == "1":
        c.view_layer.update()
        runtime._commit_dirty(0.0)
    mid = ids()
    real(c, pos, *r, **k)
    now = ids()
    if now != was:
        print("WP jump to", pos, c.mode, "by the timer: came", mid - was, "went", was - mid, "| in the jump: came", now - mid, "went", mid - now, flush=True)


runtime.goto = goto
print("WP product", hindsight.__file__, flush=True)
for n in ("test_without_vertex_groups_nothing_breaks", "test_group_added_between_strokes"):
    try:
        getattr(M, n)()
        print("WP", n, "green", flush=True)
    except BaseException as e:
        print("WP", n, "RED", repr(e)[:150], flush=True)
os._exit(0)
