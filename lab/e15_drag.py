"""e15_drag.py : test_bl_evening_rest's cases with the timeline bar as a person drags it: frames final=False, then the end final=True."""
import os, sys, bpy
sys.path.insert(0, os.environ["HSV"])
import tests.test_bl_evening_rest as T
from hindsight.bl import runtime, datarec
datarec._now = lambda: T.CLOCK[0]
def drag(tl, k):
    if tl != "global": return real(tl, k)
    k = min(k, len(runtime._groups(runtime._visible_uids())))
    runtime.goto(bpy.context, k, final=False); runtime.goto(bpy.context, k, final=True, compared=True); T.look()
real = T.goto
for name, g in (("click", real), ("drag", drag)):
    T.goto = g
    for f in (T.test_unused_material, T.test_unused_text):
        try: f(); print("RESULT", name, f.__name__, "ok", flush=True)
        except AssertionError as e: print("RESULT", name, f.__name__, "LOST", str(e)[:140], flush=True)
os._exit(0)
