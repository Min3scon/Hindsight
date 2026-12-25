"""The later steps have Dyntopo on, the person is back at the start where it is off, a stroke; then one step back."""
import os, sys
T, who = os.environ["HS_T"], os.environ["HS_WHO"]
sys.path[:0] = [T, T + "/tests"]
import test_bl_dyntopo as D
from tests import harness as H
from hindsight.bl import runtime as R
def one(back):
    ob, states = D.recorded_session()
    h, n = R.history_of(ob), len(states) - 1
    was, R.SETTINGS.truncation_threshold = R.SETTINGS.truncation_threshold, 2
    try:
        R.goto(D.C, back)
        H.fake_stroke(ob, 700, n=20)
        shape = D.read(ob); rec = R.commit(ob) is not None
        print("RESULT", D.bpy.app.version_string, who, "from", back, "recorded", rec, "cursor", h.cursor, "of", len(h.entries), "stroke still on the mesh", D.read(ob) == shape, flush=True)
        for pos in (n, len(h.entries), 0, len(h.entries), n):
            R.goto(D.C, pos)
            want = states[pos] if pos <= n else shape
            print("RESULT   at", pos, "Dyntopo", "on" if ob.use_dynamic_topology_sculpting else "off", "| shape right", D.read(ob) == want, "| mode", ob.mode, flush=True)
    finally: R.SETTINGS.truncation_threshold = was
one(0)
