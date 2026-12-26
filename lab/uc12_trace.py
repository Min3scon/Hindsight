"""prints for the row obj.addremove what every undo after the jump does to the doubt and the cursors"""
import os, sys
W = os.environ["HS_W"]; sys.path[:0] = [W]
import hindsight; print("RESULT product", hindsight.__file__)
import tests.test_bl_t1_real_undo as Q
from tests import t1_ops as T
from hindsight.bl import datarec as D, runtime as R
import bpy
o, n = D._on_undo, D.note_jump
nm = lambda k: (getattr(R.find_object(k), "name", None) or k)[:6]
st = lambda: {nm(h.members[0]) if h.members else "-": (h.cursor, len(h.entries), D._DOUBT.get(h.uid)) for h in R.reg().histories.values()}
lab = lambda: {nm(h.members[0]) if h.members else "-": [(e.meta.get("label") or "?")[:14] for e in h.entries] for h in R.reg().histories.values()}
def u(d):
    a = st(); r = o(d); b = st(); print("RESULT", d, D._MARK[2], "->", D._mark(), {k: (a.get(k), b[k]) for k in b if a.get(k) != b[k]}, [x.name for x in bpy.data.objects]); return r
def j(h, m):
    n(h, m); print("RESULT JUMP", [(nm(k), [(s[0], s[1] is not False) for s in v]) for k, v in D._JUMPS[-1]["hists"].items()], D._JUMPS[-1]["doubt"], lab())
D._on_undo, D.note_jump = u, j
s = T.sequences(); T.sequences = lambda: {k: v for k, v in s.items() if k == "obj.addremove"}
try: Q.test_real_undo_and_redo_for_every_row(); print("RESULT green")
except AssertionError as e: print("RESULT", str(e)[:200])
sys.stdout.flush(); os._exit(0)
