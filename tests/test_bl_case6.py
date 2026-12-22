"""python case.py <source folder>: the monkey's groups A, B, C without a window. Each case prints RESULT."""
import os, sys, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import tempfile
os.environ["CASE_TMP"] = tempfile.mkdtemp()
import numpy as np, bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime, datarec
C = bpy.context
RED = []
# the timer's own call: on a branch with the guard it says whether the user edited since the jump
if hasattr(datarec, "user_edited"):
    L.tick_like = lambda label: datarec.finish_operation(label, user=datarec.user_edited())
print("GUARD", hasattr(datarec, "user_edited"))
PUSHES = []
def co(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32); ob.data.vertices.foreach_get("co", a); return a.copy()
def push(m): bpy.ops.ed.undo_push(message=m)
def real_push(message="Hindsight jump"): PUSHES.append(message); push(message); return True
def lens(): return {h.uid[:4]: (len(h.entries), h.cursor, [e.meta.get("label") for e in h.entries][-3:]) for h in runtime.reg().histories.values()}
def mode(ob, m): C.view_layer.objects.active = ob; bpy.ops.object.mode_set(mode=m)
def end(): return sum(len(h.entries) for h in runtime.reg().histories.values())
def start(name="W"):
    H.fresh(); datarec.PUSH_IN_BACKGROUND[0] = True; datarec.push_undo = real_push; runtime.datarec.push_undo = real_push; PUSHES.clear()
    ob = H.make_mesh(1500, name=name); push("Scene"); L.track_all(); L.tick_like("baseline"); push("Record")
    return ob
def strokes(ob, m="SCULPT", n=2):
    mode(ob, m); push(m)
    for i in range(n):
        if m == "SCULPT": H.fake_stroke(ob, i + 1)
        else: (ob.vertex_groups.get("G") or ob.vertex_groups.new(name="G")).add(list(range(i * 50, i * 50 + 80)), 0.5 + i / 9, "REPLACE")
        H.commit(ob)
    mode(ob, "OBJECT"); push("Object Mode"); L.tick_like("Object Mode")

from hindsight.core.history import History
_old = History.push
TR = [False]
def _push(self, step, **kw):
    at, n = self.cursor, len(self.entries)
    if TR[0]:
        what = [(r.adapter, str(r.target)[:4], str(r.changes)[:300]) for r in step.records][:4]
        print("  PUSH", self.uid[:4], "at", at, "of", n, "LOSES" if at < n else "", step.label, step.mode, step.kind, [(x.key, len(x.idx)) for x in step.deltas][:6], str(what)[:800])
        print("  STACK", " < ".join("%s:%d" % (f.name, f.lineno) for f in reversed(traceback.extract_stack(limit=12)[:-1])))
    return _old(self, step, **kw)
History.push = _push
def total(): return sorted((h.uid[:4], len(h.entries)) for h in runtime.reg().histories.values())
def look(tag, x):
    y = total(); RED.append(tag) if x != y else None; print("RESULT", tag, "same" if x == y else "CHANGED %s -> %s" % (x, y))
def big(m, parent, delete, reopen, drag, other):
    TR[0] = False
    ob = start(); piv = bpy.data.objects.new("Pivot", None); C.scene.collection.objects.link(piv); piv.rotation_euler.z = .4; piv.location = (1, 2, 3); push("Pivot"); L.track_all(); L.tick_like("Pivot")
    strokes(ob, m, 3); ob = C.scene.objects["W"]
    if parent:
        ob.parent = piv; C.view_layer.update(); ob.matrix_parent_inverse = piv.matrix_world.inverted(); push("Parent"); L.tick_like("Parent")
    if other:
        o = H.make_mesh(400, name="Other"); push("Add"); L.track_all(); L.tick_like("Add"); o.location.x += 1; push("Move"); L.tick_like("Move")
    if delete: bpy.data.objects.remove(C.scene.objects["W"]); push("Delete"); L.tick_like("Delete")
    if reopen:
        f = os.path.join(os.environ.get("CASE_TMP", "."), "case.blend"); bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); L.tick_like("open")
    tag = "%s parent=%d delete=%d reopen=%d drag=%d other=%d" % (m, parent, delete, reopen, drag, other)
    x = total(); n = end(); TR[0] = True; print("CASE", tag, x)
    if drag:
        for g in range(n - 1, -1, -1): runtime.global_goto(bpy.context, g, final=False); L.tick_like("drag")
    runtime.global_goto(bpy.context, 0); L.tick_like("jump"); L.tick_like("later"); look(tag + " AT 0", x)
    runtime.global_goto(bpy.context, end()); L.tick_like("jump"); L.tick_like("later"); look(tag + " AT END", x)
def test_no_step_goes_after_a_jump_alone():
    for m in ("SCULPT", "WEIGHT_PAINT"):
        for a in [(1,0,0,0,0), (0,1,1,0,0), (1,1,1,0,0), (0,0,0,1,1), (0,0,1,1,1)]:
            big(m, *a)
    assert not RED, RED


if __name__ == "__main__":
    H.run(test_no_step_goes_after_a_jump_alone)
    H.finish()
