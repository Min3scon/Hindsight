import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""What the slider took away and made again keeps its name after Blender's Undo and Redo: the material, mesh or node
group the undo brings back is the same one (its id was not in Blender's undo step), so no second one called 'Rot.001' is
made. No undo or redo makes or cuts a step, and a slider move only the one that holds what Ctrl+Z showed (#1018)."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look, seeded
from hindsight.bl import datarec, idmap, prefs, runtime

D, O = bpy.data, bpy.ops
KINDS = ("materials", "meshes", "node_groups", "shown")      # shown: a material with a preview, set aside, not removed (#1035)


def steps():
    return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def op(label, f):
    f()
    bpy.context.view_layer.update()
    O.ed.undo_push(message=label)      # Blender's own, before the timer hands out the ids
    datarec.finish_operation(label)
    look()


def goto(k):
    runtime.goto(bpy.context, k)
    look()


def shape(name, x):
    me = D.meshes.new(name); me.from_pydata([(0, 0, 0), (x, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    return me


def make(kind):
    ob = D.objects["O"]
    if kind in ("materials", "shown"):
        m = D.materials.new("Rot"); ob.data.materials.append(m)
        if kind == "shown":
            m.preview_ensure()
    elif kind == "meshes":
        ob.data = shape("Rot", 2)
    else:
        ob.modifiers.new("N", "NODES").node_group = D.node_groups.new("Rot", "GeometryNodeTree")


def used(kind):
    ob = D.objects["O"]
    if kind in ("materials", "shown"):
        return next((s.material for s in ob.material_slots), None)
    if kind == "meshes":
        return ob.data
    return next((m.node_group for m in ob.modifiers), None)


def move():
    D.objects["O"].location.x += 1


def evening(kind, seed=1):
    H.fresh(); seeded(seed); prefs.FORCE["record_scope"] = "EVERYTHING"
    ob = D.objects.new("O", shape("M", 1)); bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    L.track_all(); datarec.finish_operation("start"); bpy.context.scene.hindsight.use_global = True
    O.ed.undo_push(message="start"); look()
    op("New", lambda: make(kind)); op("Move", move); op("Move", move)


# A material: only with an undo before the slider. With the slider first the bpy module itself ends in most runs at the
# undo or redo, with and without this change (#1035).
ACTS = {"materials": ("undo", 0, "end", "undo", 0, "end", 1, "end"),
        "meshes": (0, "end", "undo", "redo", 0, "end", "undo", 0, "end", 1, "end"),
        "node_groups": (0, "end", "undo", "redo", 0, "end", "undo", 0, "end", 1, "end")}
ACTS["shown"] = ACTS["meshes"]


def test_undo_after_the_slider_makes_no_second_one():
    bad = []; print("product", os.path.dirname(runtime.__file__))
    for kind in KINDS:
        evening(kind)
        a = steps(); n = len(runtime._groups(runtime._visible_uids()))
        assert n >= 3, f"nothing recorded: {n} places"
        for i, act in enumerate(ACTS[kind]):
            if act in ("undo", "redo"):
                getattr(O.ed, act)(); look()
            else:
                goto(n if act == "end" else act)
            rot = [x.name for x in getattr(D, "materials" if kind == "shown" else kind) if x.name.startswith("Rot")]
            it = used(kind)
            if rot != ["Rot"] and (rot or act == "end") or act == "end" and (it is None or it.name != "Rot"):
                bad.append((kind, i, act, rot, getattr(it, "name", None)))
            if (kind, i) == ("materials", 4):       # that undo went two steps back, to where the slider isn't beside
                e = runtime.history_of(D.objects["O"]).entries[-1]
                assert {(h.uid, x.seq) for h in runtime.reg().histories.values() for x in h.entries if x is e} == steps() - a, "not one step"
                got = e.step.label, [{k: tuple(map(list, v)) for k, v in rec.changes.items()} for rec in e.step.records]
                assert got == ("Undo in Blender", [{"location": ([2, 0, 0], [0, 0, 0])}]), got
                a = a | steps()
            if steps() != a:
                bad.append((kind, i, act, "cut", sorted(a - steps()), "made", sorted(steps() - a)))
        u = it.get(idmap.UID_PROP) if it else None
        if u is None or idmap.given(True).get(it.session_uid) != u:
            bad.append((kind, "a crash record would not know it", u))
    for b in bad:
        print("BAD", *b)
    assert not bad, len(bad)


def test_one_set_aside_stays_so_through_an_undo():
    """Blender's undo gives back lost ids: not to a material set aside, or two would carry one id."""
    evening("shown"); m = used("shown"); u = m[idmap.UID_PROP]
    goto(0); O.ed.undo_push(message="slider")
    aside = [x for x in D.materials if x.name.startswith(idmap.HELD)]
    assert len(aside) == 1, [x.name for x in D.materials]
    D.objects["O"].name = "P"; O.ed.undo_push(message="name")
    O.ed.undo(); look()
    got = [(x.name, x.get(idmap.UID_PROP)) for x in D.materials]
    assert [n for n, _ in got if n.startswith(idmap.HELD)] and u not in [i for _, i in got], got


if __name__ == "__main__":
    H.run(test_undo_after_the_slider_makes_no_second_one)
    H.run(test_one_set_aside_stays_so_through_an_undo)
    H.finish()
