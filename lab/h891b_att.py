"""h891b_att.py CASES : attacks on #882/#891. Each case: a child builds step by step and is killed, the parent opens, compares every place, saves, opens, compares again.
CASE[:MODE], MODE = mutation of the crash record's object bodies. OLD=tree: the child runs that tree's product."""
import os, sys, pickle, tempfile, time, traceback, subprocess
E = os.environ; A = sys.argv[1:]; sys.argv = [sys.argv[0]]
W = E.get("CHILD_W") or E.get("HS_W") or E["PYTHONPATH"].split(os.pathsep)[0]; E["PYTHONPATH"] = W + os.pathsep + E["PYTHONPATH"]; HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [W, HERE]
import h891_rig as R, hindsight, bpy, f891f_cmp
from h891_rig import *
from tests import test_bl_crash_objects as T
from hindsight.bl import persistence, idmap
from hindsight.bl.adapters import objects as OB
V = bpy.app.version
def say(*a): print("RESULT", *a, flush=True)
_state = R.state
def state():
    out = _state()
    for o in C.scene.objects:
        if o.type == "ARMATURE":
            a = o.data
            out[o.name]["det"] = [sorted((c.name, c.parent and c.parent.name) for c in a.collections_all), [(b.name, b.get("rigify"), b.bbone_segments, b.bbone_handle_type_start, b.bbone_custom_handle_start and b.bbone_custom_handle_start.name) for b in a.bones], a.get("owner")]
        if o.type in ("CURVES", "POINTCLOUD"): out[o.name]["att"] = [(q.name, q.data_type, [getattr(z, "value", None) for z in q.data][:12]) for q in o.data.attributes if q.name.startswith("a_")]
    return out
R.state = state
def setup():
    H.fresh(); T.SETTINGS.crash_recovery = "INTERRUPTED"; prefs.FORCE["record_scope"] = "EVERYTHING"
def link(n, d): o = D.objects.new(n, d); C.scene.collection.objects.link(o); return o
def attrs(o, n):
    for t, k, f in (("BOOLEAN", "value", lambda i: i % 3 == 0), ("INT", "value", lambda i: (-1, -4194305, 2139095041, i)[i % 4]), ("INT8", "value", lambda i: i % 100 - 50), ("FLOAT", "value", lambda i: i * .5)):
        a = o.attributes.new("a_" + t, t, "POINT")
        a.data.foreach_set(k, [f(i) for i in range(n)])
def points():
    if "resize" in bpy.types.PointCloud.bl_rna.functions:
        c = D.pointclouds.new("Cloud"); c.resize(6000); c.points.foreach_set("co", [i % 91 * .1 for i in range(18000)]); attrs(c, 6000); link("Cloud", c)
    h = D.hair_curves.new("Hair"); h.add_curves([5] * 1200); h.points.foreach_set("position", [i % 97 * .1 for i in range(18000)]); attrs(h, 6000); link("Hair", h)
def rig2(): rig(20)
def share(): o = link("Rig2", D.objects["Rig"].data); C.view_layer.update(); o.location = (3, 0, 0); o.pose.bones["b4"].location = (0, .3, 0)
def p2(): a = D.objects["Rig"].pose.bones["b3"]; a.rotation_mode = "XYZ"; a.rotation_euler = (.4, .2, 0); D.objects["Rig"].update_tag()
def turn(): p = D.objects["Rig"].pose.bones["b7"]; p.rotation_mode = "QUATERNION"; p.rotation_quaternion = (.95, .2, .1, 0); D.objects["Rig"].update_tag()
def act():
    a = D.objects["Rig"]; p = a.pose.bones["b7"]; p.rotation_mode = "XYZ"
    for f, x_ in ((20, 1), (1, 0)): p.rotation_euler = (x_, 0, 0); a.keyframe_insert('pose.bones["b7"].rotation_euler', frame=f)
def detail():
    a = D.objects["Rig"].data; ch = a.collections["Arms"]
    a.collections.new("Hand", parent=ch); a.bones["b4"]["rigify"] = 7; a.bones["b5"].bbone_segments = 6
    b = a.bones["b5"]; b.bbone_handle_type_start = "ABSOLUTE"; b.bbone_custom_handle_start = a.bones["b2"]; a["owner"] = "me"; a.update_tag()
def d_nest(): a = D.objects["Rig"].data; a.collections.new("Hand", parent=a.collections["Arms"]); a.update_tag()
def d_bprop(): a = D.objects["Rig"].data; a.bones["b4"]["rigify"] = 7; a.update_tag()
def d_bb(): b = D.objects["Rig"].data.bones["b5"]; b.bbone_segments = 6; D.objects["Rig"].data.update_tag()
def d_hand(): a = D.objects["Rig"].data; b = a.bones["b5"]; b.bbone_segments = 6; b.bbone_handle_type_start = "ABSOLUTE"; b.bbone_custom_handle_start = a.bones["b2"]; a.update_tag()
def d_prop(): a = D.objects["Rig"].data; a["owner"] = "me"; a.update_tag()
def one_bone(): ops.object.armature_add(); C.object.name = "Rig"
def ed(n):
    def f(): only("Rig"); ops.object.mode_set(mode="EDIT"); e = D.objects["Rig"].data.edit_bones; e[n].tail = (.3, .1, 1.7); e[n].roll = .4; ops.object.mode_set(mode="OBJECT")
    return f
def ren(): D.objects["Rig"].name = "Hero"
def rep(): ops.object.empty_add(location=(1, 2, 3)); C.object.name = "Goal"
def rep2(): D.objects["Hero"].parent = D.objects["Goal"]
def move():
    s = D.scenes.get("Two") or D.scenes.new("Two"); o = D.objects["Hero"]; s.collection.objects.link(o); C.scene.collection.objects.unlink(o)
def many():
    a = D.objects["Rig"]
    for i in range(40): c = a.pose.bones[f"b{i * 4 + 3}"].constraints.new("COPY_ROTATION"); c.target = a if i % 2 else D.objects["Goal"]; c.subtarget = "b1" if i % 2 else ""; c.influence = .1
def lib():
    p = os.path.join(tempfile.gettempdir(), f"h891b_lib{V[0]}{V[1]}.blend")
    if not os.path.exists(p):
        a = D.armatures.new("LibArm"); o = link("tmp", a); C.view_layer.objects.active = o; ops.object.mode_set(mode="EDIT"); b = a.edit_bones.new("L"); b.tail = (0, 0, 2); ops.object.mode_set(mode="OBJECT")
        D.libraries.write(p, {a}); D.objects.remove(o); D.armatures.remove(a)
    with D.libraries.load(p, link=True) as (s, t): t.armatures = ["LibArm"]
    o = link("Rig", D.armatures["LibArm"]); o.pose.bones["L"].location = (0, .5, 0)
def par(): D.objects["Skin"].parent = None; D.objects["Rig"].parent = D.objects["Goal"]
def out(n):
    def f(): only(n); ops.outliner.delete() if False else D.batch_remove([D.objects[n]])
    return f
def dele(*n): return lambda: x(*[q for q in n if q in D.objects])
CASES = {
 "edit1": [one_bone, ed("Bone"), dele("Rig")], "edit": [rig2, ed("b4"), dele("Rig")], "editstay": [rig2, ed("b4")],
 "basic": [rig2, p2, dele("Rig")],
 **{f.__name__: [rig2, f, p2, dele("Rig")] for f in (d_nest, d_bprop, d_bb, d_hand, d_prop)},
 "points": [points, dele("Cloud", "Hair")],
 "shared": [rig2, share, p2, dele("Rig", "Rig2")],
 "sharedone": [rig2, share, p2, dele("Rig"), dele("Rig2")],
 "detail": [rig2, detail, p2, dele("Rig")],
 "renamed": [rig2, p2, rep, ren, rep2],
 "moved": [rig2, p2, rep, ren, rep2, move],
 "many": [lambda: rig(200), rep, many, p2, dele("Rig")],
 "lib": [lib, dele("Rig")],
 "outliner": [rig2, lambda: skin(D.objects["Rig"], "Skin"), p2, out("Rig")],
 "rotmode": [rig2, act, turn, p2, dele("Rig")],
 "bad": [rig2, rep, lambda: skin(D.objects["Rig"], "Skin"), par, (lambda: setattr(D.objects["Rig"].pose.bones["b3"].constraints.new("COPY_LOCATION"), "target", D.objects["Goal"])), points, dele("Rig", "Skin", "Hair", "Cloud", "Goal")],
}
def mutate(mode, b, uid):
    if mode == "names":
        if "data_bones" in b: b["data_bones"] = dict(b["data_bones"], colors={**b["data_bones"]["colors"], **{f"x{i}": {"palette": "THEME01"} for i in range(100000)}})
        if isinstance(b.get("pose"), dict):
            k = next((k for k, v in b["pose"].items() if isinstance(v, dict) and v), None)
            tgt = b["pose"][k] if k in ("bones",) else b["pose"]; row = next(iter(tgt.values())); tgt.update({f"x{i}": row for i in range(100000)})
        return b
    def w(v, k=""):
        if isinstance(v, dict):
            if "ref" in v and mode in ("ghost", "self"): return dict(v, ref=uid if mode == "self" else "f" * len(str(v["ref"] or uid)))
            if mode == "cycle" and "parent" in v and "head" in v: return dict(v, parent="b%d" % ((int(v["name"][1:]) + 1) % 20))
            return {q: w(y, q) for q, y in v.items()}
        if mode == "short" and isinstance(v, bytes): return v[:len(v) // 8 * 4]
        if mode == "short" and isinstance(v, (list, tuple)) and v and all(type(q) in (int, float) for q in v): return list(v)[:len(v) // 2]
        if isinstance(v, (list, tuple)): return [w(y, k) for y in v]
        if k in ("parent", "data") and isinstance(v, str) and mode in ("ghost", "self") and k == "parent": return uid if mode == "self" else "f" * len(v)
        return v
    return w(b)
def child(case, path):
    name, _, mode = case.partition(":"); setup(); T.opened(path); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); SEEN[length()] = state()
    if mode:
        real = OB.object_body
        def bad(ob): return mutate(mode, real(ob), idmap.claim(ob))
        for m_ in list(sys.modules.values()):
            if getattr(m_, "object_body", None) is real: m_.object_body = bad
    made = [do(getattr(f, "__name__", "?"), f) for f in CASES[name]]
    pickle.dump((length(), dict(SEEN), made), open(path + ".truth", "wb")); persistence.current_journal().flush(); T.say(path + ".ready"); time.sleep(300)
def child2(path):
    setup(); open(path + ".go", "w").close(); T.opened(path); runtime.set_global(C, True); tick(); T.say(path + ".ready2"); time.sleep(300)
def start(*a):
    e = dict(E, CHILD_W=E["OLD"]) if "OLD" in E and a[0] == "child" else dict(E)
    if "CHILD_W" in e: e["PYTHONPATH"] = e["CHILD_W"] + os.pathsep + E.get("OLD_ENG", ""); e["HS_W"] = e["CHILD_W"]
    return subprocess.Popen([sys.executable, os.path.abspath(__file__), *a], env=e, stdout=open(a[-1] + "." + a[0] + ".txt", "w"), stderr=subprocess.STDOUT)
def wait(f, p, s=240):
    t = time.time()
    while not os.path.exists(f):
        if p.poll() is not None or time.time() - t > s: raise RuntimeError("child ended: " + open(p.args[-1] + "." + p.args[2] + ".txt").read()[-700:])
        time.sleep(.05)
def plain(case):
    setup(); tick(); SEEN.clear(); POS[0] = 0; L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); SEEN[length()] = state()
    made = [do("x", f) for f in CASES[case]]; top = length(); bad = []
    for i in [top, *range(top, -1, -1), *range(top + 1)]: walk([i], "a", bad)
    say(case, "NO KILL made", made, "steps", top, "->", length(), "wrong", len(bad), str(bad[:2])[:300])
def one(case):
    if "NOKILL" in E: return plain(case)
    name, _, mode = case.partition(":"); setup(); path = os.path.join(tempfile.mkdtemp(prefix="h891b_"), "k.blend"); ops.wm.save_as_mainfile(filepath=path); f891f_cmp.MAX.clear()
    p = start("child", case, path); wait(path + ".ready", p); p.kill(); p.wait()
    top, seen, made = pickle.load(open(path + ".truth", "rb"))
    for k in range(int(E.get("AGAIN", "0"))):      # killed while the recovery runs, and right after it
        for late in (0.02, 0.15, 0.4, None):
            for q in (".go", ".ready2"):
                if os.path.exists(path + q): os.remove(path + q)
            p = start("child2", path); wait(path + (".go" if late else ".ready2"), p); time.sleep(late or 0); p.kill(); p.wait()
    def begin(): T.opened(path); say("  opened with", length(), "of", top); runtime.set_global(C, True); tick()
    t0 = time.time(); begin(); t1 = time.time() - t0; SEEN.clear(); SEEN.update(seen); bad = [] if length() == top else [("steps", top, length())]
    if "TRACE" in E:
        from hindsight.core import history as HH
        push = HH.History.push
        def traced(self, step, *a, **k):
            st = getattr(step, "step", step)
            with __import__("contextlib").suppress(Exception): say("   PUSH", getattr(st, "label", None), length(), [(r.adapter, q, str(f891f_cmp.diff({"o": {q: o}}, {"o": {q: n}}))[:260]) for r in st.records for q, (o, n) in r.changes.items()][:3], [f.function for f in __import__("inspect").stack()[1:7]])
            return push(self, step, *a, **k)
        HH.History.push = traced
    order = [top, *range(top, -1, -1), *range(top + 1)]; t0 = time.time(); worst = 0
    for i in order:
        q = time.time(); l0 = length(); walk([i], "a", bad); "TRACE" in E and say("   move to", i, "steps", l0, "->", length()); worst = max(worst, time.time() - q)
    go(max(0, top - 1)); own = ""
    if not mode and C.scene.objects:
        runtime.set_global(C, False); o = next((o for o in C.scene.objects if o.type == "ARMATURE"), C.scene.objects[0]); only(o.name); tick(); want = state()
        n = (runtime.scrub_info(C, True) or {}).get("length", 0)
        for i in (0, n // 2, n, 0, n): runtime.goto(C, i); tick(); tick()
        d = f891f_cmp.diff(want, state()); own = f"own {n} -> {(runtime.scrub_info(C, True) or {}).get('length')} wrong {len(d)} {d[:2]}"[:260]; runtime.set_global(C, True); tick()
    go(top); nb = len(bad); ops.wm.save_mainfile(); begin()
    for i in order: walk([i], "saved", bad)
    say(case, V[:2], "made", made, "steps", top, "->", length(), "wrong", nb, "then saved", len(bad) - nb, f"open {t1:.1f}s worst move {worst:.1f}s", own)
    if bad: say("  ", case, " ## ".join(str(b)[:330] for b in bad[:2]))
if __name__ == "__main__":
    try:
        if A[0] == "child": child(*A[1:])
        if A[0] == "child2": child2(*A[1:])
        for w in ("OLD", "AGAIN", "NOKILL"):
            if w in A:
                A.remove(w); E[w] = E.get("HS_BASE", "") if w == "OLD" else "1"
                if "HS_BASE_ENG" in E: E["OLD_ENG"] = E["HS_BASE_ENG"]
        for c in A:
            try: one(c)
            except Exception: say("ERROR", c, repr(traceback.format_exc()[-500:]))
        say("ENDED", *A)
    except Exception: say("ERROR", A, repr(traceback.format_exc()[-700:]))
    sys.stdout.flush(); os._exit(0)
