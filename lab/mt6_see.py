# mt6_see.py VARIANT TEST[,TEST] [FILE] : the named tests with every Ctrl+Z and redo printed. Changes nothing in the product.
import os, subprocess, sys
if os.environ.get("SEE_IN") != "1":
    import mt6_tree
    t, eng = mt6_tree.tree(sys.argv[1])
    tests, f = (sys.argv[2:] + ["test_bl_t1_added"])[:2]
    e = dict(os.environ, SEE_IN="1", PYTHONPATH=t + os.pathsep + eng, BROWSER="true", PYTHONHASHSEED="1")
    r = subprocess.run([sys.executable, os.path.abspath(__file__), t, tests, f], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=700)
    open(os.path.join(os.environ["HS_OUT"], f"see_{sys.argv[1]}.txt"), "w", encoding="utf-8").write(r.stdout + "\n" + r.stderr)
    for l in (r.stdout + "\n" + r.stderr).splitlines():
        if l.startswith(("PASS", "FAIL ", "S ", "FILE")) or "Error" in l: print("SEE", sys.argv[1], "|", l[:420])
    print("END", sys.argv[1], r.returncode, flush=True)
    sys.exit(0)
tree, tests, f = sys.argv[1:]; tests = tests.split(",")
sys.path[:0] = [tree, os.path.join(tree, "tests")]
import zlib, traceback
from tests import runner
import hindsight; print("FILE", hindsight.__file__)
from hindsight.bl import runtime as RT, datarec as DR, idmap, adapters
from hindsight.core import history as HI
import bpy, numpy as np
BOD = getattr(HI, "BODIES", None)
POS = RT.meshio.POSITION_KEY
sid = lambda u: str(u)[-4:]
ON = [0]
def crc(a): return "-" if a is None else format(zlib.crc32(np.asarray(a, np.float32).tobytes()) & 0xffff, "04x")
def mcrc(me):
    a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a); return f"{me.name}#{sid(me.get(idmap.UID_PROP))} v{len(me.vertices)}:{crc(a)}"
def bcrc(b): return "none" if b is None or not b.counts else f"v{b.counts.get('POINT')}:{crc(b.light.get(POS))}"
def stc(st): return f"{'priv ' if getattr(st, 'private', False) else ''}of#{sid(getattr(st, 'mesh_id', '?'))} {bcrc(st)}"
def ent(e): return f"{e.kind}/{(e.meta.get('extra') or {}).get('mesh')}/#{sid(getattr(e, 'of', None))}"
def look(w):
    print("S  ", w, "cursors", {getattr(idmap.find(h.members[0] if h.members else h.uid), "name", sid(h.uid)): f"{h.cursor} of {[ent(e) for e in h.entries]}" for h in RT.reg().histories.values() if h.entries})
    print("S  ", w, "objects", {o.name: mcrc(o.data) for o in bpy.data.objects if o.type == "MESH"})
    print("S  ", w, "states", {getattr(idmap.find(u), "name", sid(u)): stc(st) for u, st in RT._STATES.items() if getattr(idmap.find(u), "type", "") == "MESH"}, "BODIES", None if BOD is None else {sid(u): bcrc(b) for u, b in BOD.items()})
def stp(s): return None if s is None else f"{s.kind} of#{sid((s.extra or {}).get('of'))} {[(d.key.split('|')[0], len(d.vals)) for d in s.deltas or ()][:4]} {'' if s.kind != 'TOPO' else (s.before and s.before.counts.get('POINT'), s.after.counts.get('POINT'))}"
_ou = DR._on_undo
def on_undo(direction):
    print("S ==", direction, "=" * 20); look("before"); ON[0] += 1
    print("S    left", {getattr(idmap.find(u), "name", u): mcrc(me) for u, me in DR._left_crossed(direction).items()})
    try: r = _ou(direction)
    finally: ON[0] -= 1
    look("after "); print("S    moved", [sid(x) for x in r or ()]); return r
DR._on_undo = on_undo
_ob = RT._observe
def observe(obj, st, *a, **k):
    if not ON[0]: return _ob(obj, st, *a, **k)
    w, m = stc(st), mcrc(k.get("me") or obj.data)
    r = _ob(obj, st, *a, **k); print("S    observe", obj.name, "| mesh read", m, "| state given", w, "| of passed", sid(k.get("of")), "->", stp(r)); return r
RT._observe = observe
_sm = DR._step_matches
def matches(step, uid, diff, mesh_step, st, inverse):
    r = _sm(step, uid, diff, mesh_step, st, inverse); why = ""
    if not r:
        has = step.kind != "DATA" and step.target == uid
        if has != (mesh_step is not None): why = f"has_mesh {has} but seen {mesh_step is not None}"
        elif has and not RT._inverse_matches(mesh_step, step, st, inverse):
            why = f"mesh: seen {stp(mesh_step)} recorded {stp(step)}"
            if mesh_step.kind == step.kind == "DELTA": why += f" keys only seen {sorted({d.key for d in mesh_step.deltas} - {d.key for d in step.deltas})} only recorded {sorted({d.key for d in step.deltas} - {d.key for d in mesh_step.deltas})} compared on {stc(st)}"
        else:
            want = {(x.adapter, p) for x in step.records if x.target == uid for p in x.changes}
            why = f"records: only recorded {sorted(want - set(diff))[:4]} only seen {sorted(set(diff) - want)[:4]}"
    print("S    match?", getattr(idmap.find(uid), "name", sid(uid)), "inverse" if inverse else "forward", repr(step.label)[:40], stp(step), "| diff", [k[1] for k in diff][:5], "->", r, why); return r
DR._step_matches = matches
_p = HI.History.push
def push(self, step):
    n = len(self.entries); r = _p(self, step)
    for e in self.entries[n:]: print("S   STEP MADE", repr(e.meta.get("label"))[:50], ent(e), "|", " < ".join(f"{z.name}:{z.lineno}" for z in reversed(traceback.extract_stack()[:-1]) if "hindsight" in z.filename)[:160])
    return r
HI.History.push = push
run = runner.run
def only(fn):
    if fn.__name__ in tests: print("S ######", fn.__name__); run(fn)
runner.run = only
import runpy
sys.argv = [os.path.join(tree, "tests", f + ".py")]
runpy.run_path(sys.argv[0], run_name="__main__")
