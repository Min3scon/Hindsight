"""big.py new|old WHAT N: one large operation: seconds, record's growth; then its 4th step damaged and replayed: seconds, steps left."""
import os, sys, time, tempfile
WHO, WHAT, N = sys.argv[1], sys.argv[2], int(sys.argv[3])
W = os.environ["HS_W" if WHO == "new" else "HS_BASE"]
if WHO == "old": sys.path[:] = [p for p in sys.path if p not in (os.environ["HS_W"], os.environ.get("HS_ENG"))] + [os.environ["HS_BASE_ENG"]]
sys.path.insert(0, W)
import bpy, tests.harness as H
from hindsight.bl import persistence as P, runtime, datarec, prefs
from hindsight.core import persist
from tests import t1_gate_lib as L, test_bl_recovery as R
H.fresh(); R.setup(); prefs.FORCE["record_scope"] = "EVERYTHING"; ps, cs, me = [], [], None
for i in range(N):
    c = H.make_mesh(8, name="c%d" % i, location=(i, 0, 0)); cs.append(c); c.scale = (2, 1, 1)
    if WHAT in ("del", "altp"): e = bpy.data.objects.new("E%d" % i, None); bpy.context.scene.collection.objects.link(e); c.parent = e; ps.append(e)
    if WHAT == "single": me = me or c.data; c.data = me
L.track_all(); L.tick_like("baseline"); runtime._tick_once(); datarec.tick(); bpy.ops.wm.save_as_mainfile(filepath=tempfile.mkdtemp() + "/s.blend"); runtime._tick_once()
steps = lambda reg: sum(len(h.entries) for h in reg.histories.values())
def pick(obs): bpy.ops.object.select_all(action="DESELECT"); [o.select_set(True) for o in obs]; bpy.context.view_layer.objects.active = obs[0]
def go(what, f):
    P.drain_journal_writer(); s = os.path.getsize(P.current_journal().path); a = time.perf_counter(); f()
    bpy.context.view_layer.update(); datarec.finish_operation(what); runtime._tick_once(); datarec.tick(); P.drain_journal_writer(); d = time.perf_counter() - a
    print("RESULT", WHO, "%d.%d" % bpy.app.version[:2], WHAT, N, what, "%.2f s" % d, "+%d KB" % ((os.path.getsize(P.current_journal().path) - s) // 1024), "steps", steps(runtime.reg()), flush=True)
def one(): cs[0].location.x += 1
go("one move", one); pick(ps if WHAT == "del" else cs)
go("operation", {"del": lambda: bpy.ops.object.delete(), "altp": lambda: bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM"), "join": lambda: bpy.ops.object.join(),
   "single": lambda: bpy.ops.object.make_single_user(type="SELECTED_OBJECTS", object=False, obdata=True), "apply": lambda: bpy.ops.object.transform_apply()}[WHAT])
path = P.current_journal().path; b = bytearray(open(path, "rb").read()); at = []; i = b.find(b'{"hist"')
while i >= 0:
    e = b.find(b"}", i)
    if b.find(b'"at"', i, e) > 0: at.append(e)
    i = b.find(b'{"hist"', i + 1)
b[at[min(4, len(at) - 1)] + 60] ^= 0x41; open(path + ".bad", "wb").write(b); recs = P._read_record(path + ".bad")
reg = type(runtime.reg())(); a = time.perf_counter(); persist.replay(reg, recs)
print("RESULT", WHO, WHAT, N, "opened: damaged", sum(r[0] == "DAMAGED" for r in recs), "replay %.2f s" % (time.perf_counter() - a), "steps left", steps(reg), "of", len(at), flush=True)
sys.stdout.flush(); os._exit(0)
