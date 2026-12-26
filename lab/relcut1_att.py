"""relcut1_att.py TREE CASE MODE SEED : one setup, one walk; RESULT lines. MODE: global | own | attack (the attacker's order)"""
import os, sys, random, traceback, uuid
T, case, MODE, SEED = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]); sys.path.insert(0, T)
RNG = random.Random(SEED); uuid.uuid4 = lambda: uuid.UUID(int=RNG.getrandbits(128))
def out(*a): print("RESULT", case, MODE, SEED, *a, flush=True)
import bpy
import tests.harness as H, hindsight
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime, idmap
from tests import t1_gate_lib as L
C, D, O = bpy.context, bpy.data, bpy.ops
out("FILE", hindsight.__file__, bpy.app.version_string)
def deep(a, b, p):
    if isinstance(a, dict) and isinstance(b, dict): return [x for k in {**a, **b} if a.get(k, "-") != b.get(k, "-") for x in deep(a.get(k, "-"), b.get(k, "-"), f"{p}.{k}")]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b): return [x for i, (c, d) in enumerate(zip(a, b)) if repr(c) != repr(d) for x in deep(c, d, f"{p}[{i}]")]
    return [f"{p}: {str(a)[:70]} -> {str(b)[:70]}"]
DIFFS = []; real = datarec._diff
def spy(old, new, hidden=None):
    r = real(old, new, hidden)
    if r: DIFFS.append("; ".join(x for k, (a, b) in r.items() for x in deep(a, b, f"{k[0]}/{k[1]}"))[:500])
    return r
datarec._diff = spy
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def ln(): return globaltl.global_length(runtime.reg(), runtime._visible_uids())
def nm(u): o = idmap.find(u); return o.name if o else str(u)[:6]
def steps(): return [(hid, i, e.meta.get("label"), e.meta.get("t")) for hid, h in sorted(runtime.reg().histories.items()) for i, e in enumerate(h.entries)]
def ptrs():
    """what points at what, by names"""
    r = {}
    def p(k, x): r[k] = x.name if x else None
    for o in C.scene.objects:
        p(f"{o.name}.parent", o.parent); p(f"{o.name}.inst", o.instance_collection)
        for c in o.constraints:
            if hasattr(c, "target"): p(f"{o.name}.con.{c.name}", c.target)
            for i, t in enumerate(getattr(c, "targets", ())): p(f"{o.name}.con.{c.name}.{i}", t.target)
        for m in o.modifiers:
            for a in ("object", "mirror_object", "node_group"):
                if hasattr(m, a): p(f"{o.name}.mod.{m.name}.{a}", getattr(m, a))
            if m.type == "NODES" and m.node_group:
                for n in m.node_group.nodes:
                    if n.type == "OBJECT_INFO": p(f"{o.name}.node", n.inputs[0].default_value)
        for a in ("bevel_object", "taper_object", "follow_curve"):
            if hasattr(o.data, a): p(f"{o.name}.data.{a}", getattr(o.data, a))
        if o.pose:
            for b in o.pose.bones: p(f"{o.name}.{b.name}.shape", b.custom_shape)
        if isinstance(o.get("who"), bpy.types.ID): p(f"{o.name}.who", o["who"])
        for i, s in enumerate(o.material_slots): p(f"{o.name}.slot{i}.{s.link}", s.material)
    for c in D.collections: r[f"col.{c.name}"] = sorted(o.name for o in c.objects)
    return r
def new(n, d=None): o = D.objects.new(n, d); C.scene.collection.objects.link(o); return o
def add(fn, name="Thing", **k): fn(**k); C.object.name = name; return C.object
def ob(n="Thing"): return D.objects[n]
def sel(*n):
    for o in C.scene.objects: o.select_set(o.name in n)
    C.view_layer.objects.active = ob(n[0])
circle, text, plane, arm, empty = O.curve.primitive_bezier_circle_add, O.object.text_add, O.mesh.primitive_plane_add, O.object.armature_add, O.object.empty_add
def A(f, name="Thing"): return ("Add " + name, lambda: add(f, name))
def mv(n="Thing", x=2.0): ob(n).location.x = x
def MV(n="Thing", x=2.0): return ("Move " + n, lambda: mv(n, x))
def mat(o, n): o.data.materials.append(D.materials.get(n) or D.materials.new(n))
def parent(): sel("Thing", "Parent"); C.view_layer.objects.active = ob("Parent"); O.object.parent_set(type="OBJECT")
def child(): sel("Child", "Thing"); C.view_layer.objects.active = ob(); O.object.parent_set(type="OBJECT")
def armcon(): c = ob().constraints.new("ARMATURE"); x = c.targets.new(); x.target = ob("Arm"); x.subtarget = "Bone"; x.weight = 0.5
def childof(): c = ob().constraints.new("CHILD_OF"); c.target = ob("Parent"); c.influence = 0.3; c.inverse_matrix = ((1, 0, 0, 2), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1))
def objmat(): t = ob(); mat(t, "Red"); mat(t, "Blue"); t.material_slots[1].link = "OBJECT"; t.material_slots[1].material = D.materials.new("Own")
def flags(): t = ob(); t["note"] = 5; t.color = (1, 0, 0, 1); t.show_name = True; t.pass_index = 4; t.delta_location.x = 0.2; t.rotation_mode = "QUATERNION"; t.show_in_front = True; t.visible_shadow = False; t.is_holdout = True; t.lock_location[1] = True; t.hide_render = True
def who(): ob()["who"] = ob("Arm")
def shape(): ob("Arm").pose.bones[0].custom_shape = ob()
def loaded():
    t = ob(); a = add(arm, "Arm"); par = new("Parent"); par.location.z = 1; objmat(); t.parent = par; ch = new("Child"); ch.parent = t; ch.location.x = 1
    armcon(); childof(); flags(); who(); shape()
def mods(): t = ob(); t.modifiers.new("Sub", "SUBSURF"); t.modifiers.new("Arr", "ARRAY").count = 3; g = t.vertex_groups.new(name="G"); g.add([0, 1], 0.5, "REPLACE"); m = t.modifiers.new("Arm", "ARMATURE"); m.vertex_group = "G"
def bevel(): ob("Follow").data.bevel_mode = "OBJECT"; ob("Follow").data.bevel_object = ob()
def taper(): ob("Follow").data.taper_object = ob()
def follow(): ob("Words").data.follow_curve = ob()
def mirror(): ob("Mir").modifiers.new("Mirror", "MIRROR").mirror_object = ob()
def gn():
    g = D.node_groups.new("G", "GeometryNodeTree"); g.interface.new_socket("O", in_out="INPUT", socket_type="NodeSocketObject"); g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    g.nodes.new("GeometryNodeObjectInfo").inputs[0].default_value = ob(); ob("Gn").modifiers.new("GN", "NODES").node_group = g
def inst(): c = D.collections.new("Inst"); c.objects.link(ob()); e = ob("Inst") if "Inst" in D.objects else new("Inst"); e.instance_type = "COLLECTION"; e.instance_collection = c
def users():
    add(circle, "Follow"); bevel(); taper(); add(text, "Words"); follow(); new("Mir", D.meshes.new("Mir")); mirror(); new("Gn", D.meshes.new("Gn")); gn(); inst()
CASES = {
 "load_all": [A(plane), ("Load", loaded), ("Mods", mods), MV()], "users_all": [A(circle), ("Users", users), MV()],
 "load_each": [A(plane), A(arm, "Arm"), A(empty, "Parent"), MV("Parent"), ("ObjMat", objmat), ("Parent set", parent), A(empty, "Child"), ("Child set", child), ("ArmCon", armcon), ("ChildOf", childof), ("Flags", flags), ("Who", who), ("Shape", shape), ("Mods", mods), MV()],
 "users_each": [A(circle), A(circle, "Follow"), ("Bevel", bevel), ("Taper", taper), A(text, "Words"), ("Follow", follow), A(plane, "Mir"), ("Mirror", mirror), A(plane, "Gn"), ("GN", gn), A(empty, "Inst"), ("Inst", inst), MV()],
 "l_parent": [A(plane), A(empty, "Parent"), ("Parent set", parent), MV(), MV("Parent", 4)], "l_child": [A(plane), A(empty, "Child"), ("Child set", child), MV(), MV("Child", 4)],
 "l_armcon": [A(plane), A(arm, "Arm"), ("ArmCon", armcon), MV()], "l_childof": [A(plane), A(empty, "Parent"), ("ChildOf", childof), MV()], "l_who": [A(plane), A(arm, "Arm"), ("Who", who), MV()],
 "l_shape": [A(plane), A(arm, "Arm"), ("Shape", shape), MV()], "l_objmat": [A(plane), ("ObjMat", objmat), MV()], "l_flags": [A(plane), ("Flags", flags), MV()], "l_mods": [A(plane), ("Mods", mods), MV()],
 "u_bevel": [A(circle), A(circle, "Follow"), ("Bevel", bevel), MV()], "u_taper": [A(circle), A(circle, "Follow"), ("Taper", taper), MV()], "u_follow": [A(circle), A(text, "Words"), ("Follow", follow), MV()],
 "u_mirror": [A(circle), A(plane, "Mir"), ("Mirror", mirror), MV()], "u_gn": [A(circle), A(plane, "Gn"), ("GN", gn), MV()], "u_inst": [A(circle), A(empty, "Inst"), ("Inst", inst), MV()],
}
def dup(n):
    sel(n); O.object.duplicate(); C.object.name = "Dup"; C.object.location.y = 3
def DUP(n): return [("Duplicate", lambda: dup(n)), MV("Dup"), MV()]
def coll_new(): sel("Thing"); O.collection.create(name="Inst")
def coll_scene(): c = D.collections.new("Inst"); C.scene.collection.children.link(c); c.objects.link(ob()); C.scene.collection.objects.unlink(ob())
def coll_inst(): O.object.collection_instance_add(collection="Inst", location=(5, 0, 0)); C.object.name = "Shown"
def gn_mod(): ob("Gn").modifiers.new("GN", "NODES")
def gn_new(): g = D.node_groups.new("G", "GeometryNodeTree"); g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"); g.nodes.new("NodeGroupOutput"); ob("Gn").modifiers[0].node_group = g
def gn_node(): D.node_groups["G"].nodes.new("GeometryNodeObjectInfo")
def gn_set(): D.node_groups["G"].nodes["Object Info"].inputs[0].default_value = ob()
def gn_in(): g = D.node_groups["G"]; g.interface.new_socket("O", in_out="INPUT", socket_type="NodeSocketObject")
def gn_inset(): m = ob("Gn").modifiers[0]; k = next(i.identifier for i in m.node_group.interface.items_tree if i.name == "O"); m[k] = ob(); ob("Gn").update_tag()
def ac_new(): ob().constraints.new("ARMATURE")
def ac_add(): ob().constraints[0].targets.new()
def ac_tar(): ob().constraints[0].targets[0].target = ob("Arm")
def ac_bone(): ob().constraints[0].targets[0].subtarget = "Bone"
GN = [("Mod", gn_mod), ("Group", gn_new), ("Node", gn_node), ("Set", gn_set)]
CASES.update({
 "d_bevel": [A(circle), A(circle, "Follow"), ("Bevel", bevel), *DUP("Follow")], "d_follow": [A(circle), A(text, "Words"), ("Follow", follow), *DUP("Words")], "d_mirror": [A(circle), A(plane, "Mir"), ("Mirror", mirror), *DUP("Mir")],
 "d_childof": [A(plane), A(empty, "Parent"), ("ChildOf", childof), *DUP("Thing")], "d_child": [A(plane), A(empty, "Child"), ("Child set", child), *DUP("Child")], "d_gn": [A(circle), A(plane, "Gn"), *GN, *DUP("Gn")],
 "c_group": [A(plane), ("Collection", coll_new), MV()], "c_inst": [A(plane), ("Collection", coll_new), ("Instance", coll_inst), MV()], "c_scene": [A(plane), ("Collection", coll_scene), ("Instance", coll_inst), MV()], "c_scene_dup": [A(plane), ("Collection", coll_scene), ("Instance", coll_inst), *DUP("Shown")],
 "g_steps": [A(circle), A(plane, "Gn"), *GN, MV()], "g_first": [A(plane, "Gn"), *GN[:3], A(circle), GN[3], MV()], "g_empty": [A(plane, "Gn"), *GN[:3], MV("Gn")], "g_input": [A(circle), A(plane, "Gn"), *GN[:2], ("Input", gn_in), ("Set in", gn_inset), MV()],
 "a_steps": [A(plane), A(arm, "Arm"), ("Con", ac_new), ("Target", ac_add), ("Arm set", ac_tar), ("Bone", ac_bone), MV()],
})
class Stop(Exception): pass
def main():
    acts = CASES[case]; H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick(); O.ed.undo_push(message="Start"); low = ln(); seen = {low: ptrs()}
    for label, run in acts:
        run(); tick(); L.tick_like(label); tick(); O.ed.undo_push(message=label); seen[ln()] = ptrs()
    n0 = len(steps()); L.tick_like("Nothing"); tick()
    if len(steps()) != n0: out("BEFORE ANY SLIDER a second look makes", [s[2] for s in steps()[n0:]] or "a step", DIFFS[-1:])
    was, top = steps(), ln(); out("STEPS", len(was), "places", sorted(seen), "low", low); wrong = []
    def compare(where, stage):
        now = steps()
        if now != was:
            out("CUT", where, "of", top, "by", stage, "| gone", [(nm(s[0]), s[2]) for s in was if s not in now], "made", [(nm(s[0]), s[2]) for s in now if s not in was], "| diff", DIFFS[-2:]); raise Stop
    def look(where, place=None):
        if place in seen:
            now = ptrs(); s = seen[place]
            for k in sorted({*s, *now}):
                if s.get(k, "-") != now.get(k, "-") and k not in wrong: wrong.append(k); out("POINTER", where, k, s.get(k, "-"), "->", now.get(k, "-"))
        DIFFS.clear(); tick(); compare(where, "timer")
        datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick(); compare(where, "commit")
        if MODE != "attack": L.tick_like("Look"); tick(); compare(where, "next act")
    def walk():
        for p in [*range(top - 1, low - 1, -1), *range(low + 1, top + 1), low, top, low + 1, top]:
            runtime.global_goto(C, p); look(f"global@{p}", p)
    def own(names, places=None):
        runtime.set_global(C, False); tick(); compare("Global off", "timer")
        for name in names:
            o = D.objects.get(name)
            if o is None: out("NO OBJECT", name); continue
            C.view_layer.objects.active = o; tick(); h = runtime.history_of(o); n = len(h.entries) if h else 0
            for p in ((0, 1, n - 1, 0, n) if places else [*range(n - 1, -1, -1), *range(1, n + 1), 0, n]):
                if 0 <= p <= n: runtime.goto(C, p); look(f"own {name}@{p}/{n}", top if p == n else None)
    try:
        if MODE in ("global", "attack"): walk()
        if MODE == "undo":
            for p in sorted({low + 1, low, top - 1}):
                runtime.global_goto(C, top); tick(); compare(f"to top before {p}", "timer"); O.ed.undo_push(message="slid"); runtime.global_goto(C, p); look(f"undo: slid to {p}", p); O.ed.undo(); look(f"undo of the jump to {p}", top)
        if MODE == "undo2":     # as a person: slider, Ctrl+Z at once, then the next act
            for p in sorted({low + 1, low, top - 1}):
                runtime.global_goto(C, top); tick(); compare(f"to top before {p}", "timer"); O.ed.undo_push(message="slid"); runtime.global_goto(C, p); tick(); O.ed.undo(); look(f"undo at once of the jump to {p}", top)
        if MODE == "attack": own(["Thing"], True)
        if MODE == "own": own([o.name for o in C.scene.objects])
        out("SAME STEPS")
    except Stop: pass
try: main()
except Exception: out("ERROR", " / ".join(traceback.format_exc().strip().splitlines()[-3:])[:400])
out("ENDED"); sys.stdout.flush(); os._exit(0)
