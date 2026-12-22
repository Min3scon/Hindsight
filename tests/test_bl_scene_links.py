"""#385: a jump never takes an object out of a scene or collection it is in at that step. Every case walks from
each step to each other step and compares, per object, the scenes and collections it is in, and per view layer
the excluded collections and the hidden objects."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import log, prefs

D = bpy.data


def one():
    return D.scenes["Scene"]


def coll(name, *parents):
    c = D.collections.new(name)
    for p in parents:
        p.children.link(c)
    return c


def new(name):
    me = D.meshes.new(name)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])     # one without points is #361
    return D.objects.new(name, me)


def setup():
    L.fresh_scene()
    a = coll("A", one().collection)
    b = coll("B", a)
    coll("Kit").use_fake_user = True          # in no scene, as a collection an instance shows
    for name, c in (("X", one().collection), ("Y", one().collection), ("InA", a), ("InB", b)):
        c.objects.link(new(name))


def copy_scene(kind, name):
    def op():
        bpy.context.window.scene = one()
        bpy.ops.scene.new(type=kind)
        bpy.context.window.scene.name = name
        bpy.context.window.scene = one()
    return op


def link(ob, c):
    return lambda: where(c).objects.link(D.objects[ob])


def unlink(ob, c):
    return lambda: where(c).objects.unlink(D.objects[ob])


def where(c):
    return D.scenes[c].collection if c in D.scenes else D.collections[c]


def move_y():
    D.objects["Y"].location.x += 1


def look():
    """({object: its collections}, {scene: its objects}, {view layer: (excluded collections, hidden objects)})"""
    own = {sc.collection: "scene:" + sc.name for sc in D.scenes}
    obs = {o.name: sorted(own.get(c, c.name) for c in o.users_collection) for o in D.objects}
    layers = {}
    for sc in D.scenes:
        for vl in sc.view_layers:
            out, stack = [], list(vl.layer_collection.children)
            while stack:
                lc = stack.pop()
                out.append((lc.collection.name, lc.exclude))
                stack.extend(lc.children)
            vl.update()
            layers[sc.name, vl.name] = (sorted(out), sorted(o.name for o in vl.objects if o.hide_get(view_layer=vl)))
    return obs, {sc.name: sorted(o.name for o in sc.objects) for sc in D.scenes}, layers


def wrong(got, want):
    """What differs. An object that isn't there yet, or no longer, may be left in the file (#110), in no scene."""
    out = []
    for name, colls in want[0].items():
        if colls and name not in got[0]:
            out.append(f"{name} is deleted (not in bpy.data.objects)")
        elif colls and got[0][name] != colls:
            out.append(f"{name} is in {got[0][name] or 'no collection'}, not in {colls}")
    return out + [f"{a} not {b}" for a, b in zip(got[1:], want[1:]) if a != b]


def shapes():
    """{object in a scene: (location, points of its mesh)}"""
    return {o.name: (tuple(o.location), [tuple(v.co) for v in o.data.vertices] if o.type == "MESH" else None)
            for sc in D.scenes for o in sc.objects}


def walk(ops, reopen=False, saved_at=None):
    """saved_at: the step the file is at when it is saved and opened again (twice), before the walk.
    Returns the names of the objects in the file after that."""
    L.track_all()
    L.tick_like("baseline")
    states, seqs, forms = [look()], [L.max_seq()], [shapes()]
    for i, fn in enumerate(ops):
        fn()
        L.tick_like(f"op {i + 1}")
        states.append(look())
        forms.append(shapes())
        seqs.append(L.max_seq())
        assert seqs[-1] > seqs[-2], f"operation {i + 1} made no step"
    tmp, keep, bad = tempfile.mkdtemp(prefix="hs_links_"), log.error_once, []
    log.error_once = lambda key, text, exc=None: bad.append(text)
    try:
        if reopen:
            path = os.path.join(tmp, "f.blend")
            if saved_at is not None:
                L.goto_after(seqs[saved_at])
            for _ in range(1 if saved_at is None else 2):     # what has no user is gone after the second at the latest
                bpy.ops.wm.save_as_mainfile(filepath=path)
                bpy.ops.wm.open_mainfile(filepath=path)
                prefs.FORCE["record_scope"] = "EVERYTHING"
        left = {o.name for o in D.objects}
        n = len(states)
        for i in range(n):
            for j in range(n):
                for k in (i, j):
                    L.goto_after(seqs[k])
                    bad += [f"{i}->{j}, at {k}: {w}" for w in wrong(look(), states[k])]
                    now = shapes()
                    bad += [f"{i}->{j}, at {k}: {o} is {now.get(o)}, not {v}" for o, v in forms[k].items()
                            if now.get(o) != v]
    finally:
        log.error_once = keep
        shutil.rmtree(tmp, ignore_errors=True)
    assert not bad, f"{len(bad)} wrong: " + " | ".join([b[:160] for b in dict.fromkeys(bad)][:40])
    return left


def test_smallest():
    """Linked copy, X taken out of the copy: X stays in the first scene."""
    setup()
    walk([copy_scene("LINK_COPY", "Two"), unlink("X", "Two")])


LINKED = [copy_scene("LINK_COPY", "Two"), unlink("X", "Two"), move_y, link("X", "Two"), unlink("X", "Scene"),
          link("X", "A"), unlink("X", "Two"), lambda: D.objects.remove(D.objects["X"])]


def test_linked_copy():
    setup()
    walk(LINKED)


def test_linked_copy_reopened():
    setup()
    walk(LINKED, reopen=True)


def test_full_copy():
    setup()
    walk([copy_scene("FULL_COPY", "Two"), unlink("X.001", "Two"), link("X", "Two"), move_y, unlink("X", "Two"),
          link("Y", "Two"), unlink("Y", "Scene")])


def test_three_scenes_with_nested_and_shared_collections():
    setup()
    walk([copy_scene("LINK_COPY", "Two"), copy_scene("EMPTY", "Three"),
          lambda: where("Three").children.link(D.collections["B"]), unlink("X", "Two"), link("X", "B"),
          unlink("X", "Scene"), lambda: where("A").children.unlink(D.collections["B"]),
          lambda: where("Two").children.unlink(D.collections["A"]), link("X", "A"),
          unlink("X", "B")])


def test_object_in_several_collections():
    """Kit is in no scene: leaving the scene for it is no deletion."""
    setup()
    walk([link("X", "A"), link("X", "B"), link("X", "Kit"), unlink("X", "Scene"), unlink("X", "A"), unlink("X", "B"),
          move_y, link("X", "A"), lambda: D.objects.remove(D.objects["X"])])


def in_two_only():
    """A second scene, and all that is in no other: an object made there, one moved there, edited there."""
    def edit():
        D.objects["New"].data.vertices[1].co.x = 5
        D.objects["New"].data.update()

    def move():
        D.objects["New"].location.y = 3
    return [copy_scene("EMPTY", "Two"), lambda: where("Two").objects.link(new("New")), edit, move,
            link("X", "Two"), unlink("X", "Scene"), move_y]


def test_saved_before_a_scene_was_made():
    """#110: going back over a scene's making leaves what only it held in no scene; Blender drops that when the
    file is saved. Going forward again brings all of it back."""
    setup()
    left = walk(in_two_only(), reopen=True, saved_at=0)
    assert "New" not in left, "New was still in the file: this shows nothing about what Blender drops"


def test_saved_before_a_scene_with_an_armature_was_made():
    """An armature isn't one of the types made again from the history (OBJECT_TYPES_REMADE)."""
    setup()
    walk([copy_scene("EMPTY", "Two"),
          lambda: where("Two").objects.link(D.objects.new("Rig", D.armatures.new("Rig"))), move_y],
         reopen=True, saved_at=0)


def test_saved_before_a_full_copy_was_made():
    setup()
    walk([copy_scene("FULL_COPY", "Two"), lambda: setattr(D.objects["X.001"].location, "z", 4), move_y],
         reopen=True, saved_at=0)


def test_excluded_in_one_view_layer():
    """Changing the order of the collections, or taking X out, leaves Exclude and the eyes of every view layer."""
    setup()
    coll("C", one().collection)
    one().view_layers.new("Second")
    copy_scene("LINK_COPY", "Two")()

    def keep():
        for sc, vl in (("Scene", "Second"), ("Two", 0)):
            v = D.scenes[sc].view_layers[vl]
            v.layer_collection.children["A"].exclude = True
            v.update()
        v = D.scenes["Scene"].view_layers[0]
        v.update()
        D.objects["InA"].hide_set(True, view_layer=v)

    def reorder():
        a = D.collections["A"]
        where("Scene").children.unlink(a)
        where("Scene").children.link(a)
        keep()
    keep()
    walk([reorder, move_y, unlink("X", "Two"), unlink("InB", "B"), move_y])


if __name__ == "__main__":
    for _n, _f in list(globals().items()):
        if _n.startswith("test_"):
            H.run(_f)
    H.finish()
