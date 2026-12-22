import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Second wave of smallest scenes: one suspect per test, with and without save + reopen."""
import cProfile, io, pstats, time
import bpy
import numpy as np
import tests.harness as H
from tests import brk, t1_gate_lib as L
from tests import brk_cases as B
from tests.brk import cube, edit, ob, on, say, sel

C, O_, move, D = bpy.context, bpy.ops, B.move, bpy.data


def cubes():
    cube("A"); cube("Z", (5, 0, 0))


def two():
    cubes(); C.scene.name = "One"; D.scenes.new("Two")


def keyed(drive=False, n=2):
    def go():
        cubes(); sel("A")
        for _ in range(n):
            O_.object.shape_key_add(from_mix=False)
        if drive:
            d = ob("A").data.shape_keys.key_blocks[1].driver_add("value").driver; d.expression = "0.5"
    return go


def case(name, setup, ops, reopen=False, after=None):
    def fn():
        a = brk.Attack(name, reopen=reopen)
        try:
            a.run(setup, ops)
        finally:
            if after:
                after(a)
    fn.__name__ = "w2_" + name
    H.run(fn)


two_c = lambda: D.scenes["Two"].collection.objects
sub = lambda n: ("Subdivide " + n, lambda: edit(n, lambda: O_.mesh.subdivide()))
link = ("Link A to Two", lambda: two_c().link(ob("A")))
unlink = ("Unlink A from Two", lambda: two_c().unlink(ob("A")))
loc = lambda *v: (f"Location {v}", lambda: setattr(ob("A"), "location", v))
nan = float("nan")
for r in (False, True):
    t = "_reopen" if r else ""
    case("link_unlink_scene" + t, two, [move("A"), link, unlink, move("Z")], r)
    case("nan_loc" + t, cubes, [move("A"), move("Z"), loc(nan, 0, float("inf")), loc(1, 2, 3), move("Z")], r)
    case("driver_subdivide" + t, keyed(True), [move("A"), sub("A"), move("Z")], r)
    case("keys_subdivide" + t, keyed(), [move("A"), sub("A"), move("Z")], r)
    case("plain_reopen_control" + t, cubes, [move("A"), sub("A"), move("Z"), sub("A"), move("A")], r)
case("key_removed", keyed(n=3), [move("A"), ("Remove key", lambda: (sel("A"), setattr(ob("A"), "active_shape_key_index", 1), O_.object.shape_key_remove())), move("Z")])
case("driver_expression", keyed(True), [move("A"), ("Expression", lambda: setattr(ob("A").data.shape_keys.animation_data.drivers[0].driver, "expression", "0.7")), sub("A"), move("Z")], True)


def shared():
    cubes(); ob("Z").data = ob("A").data


single = lambda n: ("Single user " + n, on([n], lambda: O_.object.make_single_user(type="SELECTED_OBJECTS", object=True, obdata=True)))
case("owner_leaves_mesh", shared, [sub("A"), single("A"), sub("Z"), sub("A"), move("Z")])
case("user_leaves_mesh", shared, [sub("A"), single("Z"), sub("Z"), sub("A"), move("Z")])
case("edit_through_user", shared, [sub("A"), sub("Z"), move("A")])
LONG = "N" * 299
case("long_names", cubes, [("Rename A", lambda: setattr(ob("A"), "name", LONG)), ("Rename Z", lambda: setattr(ob("Z"), "name", LONG)),
                           ("Move both", lambda: [setattr(o, "location", (o.location.x + 1, 0, 0)) for o in C.scene.objects])])


def lib_after(a):
    if len(getattr(a, "seqs", [])) > 2:
        f = lambda: [(c.name, bool(c.library), len(c.objects)) for c in C.scene.collection.children]
        a.go(a.seqs[3]); x = f(); a.go(a.seqs[2]); say(f"LIBCOLL end {x} | jumped back to when it was linked {f()} | {[c.name + '/' + str(bool(c.library)) for c in D.collections]}")


case("linked_collection", lambda: B.linked()[0](), B.linked()[1][3:6], after=lib_after)
hide = lambda v: (f"Hide {v}", lambda: ob("A").hide_set(v))
case("hide_h", cubes, [move("A"), hide(True), move("Z"), move("A"), hide(False), move("Z")], True)


def sculpt_empty():
    cubes(); C.collection.objects.link(D.objects.new("E", D.meshes.new("E")))


def visit():
    sel("E"); H.enter(ob("E"), "SCULPT"); H.commit(ob("E")); H.enter(ob("E"), "OBJECT")


case("sculpt_empty", sculpt_empty, [move("E"), ("Sculpt visit", visit), move("E"), ("Add in E", lambda: edit("E", lambda: O_.mesh.primitive_cube_add())), move("Z")])
case("hair", cubes, [("Add hair", on(["A"], lambda: O_.object.curves_empty_hair_add())), move("Z"), move("A")])
case("delete_material", cubes, [("Material", lambda: ob("A").data.materials.append(D.materials.new("M"))), ("Delete material", lambda: D.batch_remove([D.materials["M"]])), move("Z")])


def geo():
    cubes(); g = D.node_groups.new("G", "GeometryNodeTree")
    for d in ("INPUT", "OUTPUT"):
        g.interface.new_socket("Geometry", in_out=d, socket_type="NodeSocketGeometry")
    i, s, o = (g.nodes.new(n) for n in ("NodeGroupInput", "GeometryNodeSubdivideMesh", "NodeGroupOutput"))
    g.links.new(i.outputs[0], s.inputs[0]); g.links.new(s.outputs[0], o.inputs[0])
    ob("A").modifiers.new("GN", "NODES").node_group = g


case("geonodes_apply", geo, [move("A"), ("Apply", on(["A"], lambda: O_.object.modifier_apply(modifier="GN"))), move("Z")])


# ---- Multires: recorded in Sculpt Mode, Blender's own undo ----------------------------------------------
def top():
    m = ob("MR").modifiers["Multires"]; m.levels = m.total_levels; C.view_layer.update()
    e = ob("MR").evaluated_get(C.evaluated_depsgraph_get()); me = e.to_mesh()
    a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a); e.to_mesh_clear()
    return a


def multires_undo():
    H.fresh(); B.multires()[0](); L.track_all(); L.tick_like("setup"); O_.ed.undo_push(message="Original")
    reshape = next(f for n, f in B.multires()[1] if n == "Reshape 1"); s0, a0 = L.max_seq(), top()
    reshape(); sel("MR"); H.enter(ob("MR"), "SCULPT"); H.commit(ob("MR")); H.enter(ob("MR"), "OBJECT"); L.tick_like("reshape")
    s1, a1 = L.max_seq(), top(); O_.ed.undo_push(message="reshape")
    C.scene.hindsight.use_global = True
    err = lambda a, b: float(np.abs(a - b).max()) if a.shape == b.shape else (a.shape, b.shape)
    out = [("steps", s0, s1), ("the reshape moved", err(a0, a1))]
    if s1 > s0:
        L.goto_after(s0); out.append(("jump back off by", err(top(), a0))); L.goto_after(s1); out.append(("jump on off by", err(top(), a1)))
    O_.ed.undo(); L.tick_like("after undo"); out.append(("Blender undo off by", err(top(), a0)))
    O_.ed.redo(); L.tick_like("after redo"); out.append(("Blender redo off by", err(top(), a1)))
    say(f"MULTIRES {out}")


H.run(multires_undo)


# ---- how long recording N duplicates takes, and where the time goes -------------------------------------
def duplicates():
    for total, n in ((1000, 50), (1000, 100), (1000, 200), (2000, 100)):
        H.fresh(); cube("S"); ms = ob("S").data
        for i in range(total):
            C.collection.objects.link(D.objects.new(f"O{i:04}", ms.copy()))
        L.track_all(); L.tick_like("setup")
        sel(*[f"O{i:04}" for i in range(n)]); O_.object.duplicate()
        p = cProfile.Profile(); t = time.perf_counter()
        if n == 200:
            p.enable()
        L.tick_like("dup"); dt = time.perf_counter() - t; p.disable()
        say(f"DUP scene={total} duplicated={n} {dt:.2f}s v={bpy.app.version_string}")
        if n == 200:
            b = io.StringIO(); pstats.Stats(p, stream=b).sort_stats("tottime").print_stats(8)
            [say("PROF " + x[:150]) for x in b.getvalue().splitlines() if "{" in x or ".py:" in x]


H.run(duplicates)
H.finish()
