import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#870: a copy (Shift+D) points at what it pointed at when the slider went back over both and forward again: a curve's bevel
object, a text's curve, a camera's focus object and the rest of KINDS. Step by step and at once, whichever comes back first."""
import uuid
import bpy
import tests.harness as H
from tests import test_bl_evening_rest as E
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime

O, D = bpy.ops, bpy.data
circle, plane, empty = O.curve.primitive_bezier_circle_add, O.mesh.primitive_plane_add, O.object.empty_add


def lattice(): O.object.add(type="LATTICE")


def bevel(o, t): o.data.bevel_mode = "OBJECT"; o.data.bevel_object = t


def modifier(o, kind, **values):
    m = o.modifiers.new("M", kind)
    for k, v in values.items(): setattr(m, k, v)


def particles(o, t): o.modifiers.new("P", "PARTICLE_SYSTEM"); s = o.particle_systems[0].settings; s.render_type = "OBJECT"; s.instance_object = t


def hidden_collection(o, t): c = D.collections.new("Kept"); c.objects.link(t); o.instance_type = "COLLECTION"; o.instance_collection = c


# what is pointed at, what is copied, how it points, what to read
KINDS = {
    "bevel object": (circle, circle, bevel, lambda o: o.data.bevel_object),
    "taper object": (circle, circle, lambda o, t: setattr(o.data, "taper_object", t), lambda o: o.data.taper_object),
    "text's curve": (circle, O.object.text_add, lambda o, t: setattr(o.data, "follow_curve", t), lambda o: o.data.follow_curve),
    "camera's focus": (empty, O.object.camera_add, lambda o, t: setattr(o.data.dof, "focus_object", t), lambda o: o.data.dof.focus_object),
    "texture mesh": (plane, plane, lambda o, t: setattr(o.data, "texture_mesh", t.data), lambda o: o.data.texture_mesh),
    "bone's shape": (plane, O.object.armature_add, lambda o, t: setattr(o.pose.bones[0], "custom_shape", t), lambda o: o.pose.bones[0].custom_shape),
    "lattice modifier": (lattice, plane, lambda o, t: modifier(o, "LATTICE", object=t), lambda o: o.modifiers[0].object),
    "mirror modifier": (empty, plane, lambda o, t: modifier(o, "MIRROR", mirror_object=t), lambda o: o.modifiers[0].mirror_object),
    "constraint": (empty, plane, lambda o, t: setattr(o.constraints.new("COPY_LOCATION"), "target", t), lambda o: o.constraints[0].target),
    "parent": (empty, plane, lambda o, t: setattr(o, "parent", t), lambda o: o.parent),
    "particle object": (plane, plane, particles, lambda o: o.particle_systems[0].settings.instance_object),
    "custom property": (empty, plane, lambda o, t: o.__setitem__("who", t), lambda o: o["who"]),
    "instance": (plane, empty, hidden_collection, lambda o: o.instance_collection),
}
KNOWN = {"bone's shape": 751, "particle object": 1051, "instance": 1000}      # kind -> its issue: lost, and not what this file is about


def steps(): return {(h, e.meta.get("label"), e.meta.get("t"), i) for h, x in runtime.reg().histories.items() for i, e in enumerate(x.entries)}


def lost(kind, first):
    """What is wrong when the copy (first) or what it points at comes back first: the ids decide."""
    add, source, point, read = KINDS[kind]
    n, real = [2000 if first else 1000], uuid.uuid4
    def ids(): n[0] += -1 if first else 1; return uuid.UUID(int=n[0] << 112 | real().int >> 16)
    uuid.uuid4 = ids
    try:
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        L.track_all(); datarec.finish_operation("set up"); E.look()
        bpy.context.scene.hindsight.use_global = True
        def made(op, name): op(); bpy.context.object.name = name
        def copy():
            for o in bpy.context.scene.objects: o.select_set(o.name == "Source")
            bpy.context.view_layer.objects.active = D.objects["Source"]; O.object.duplicate(); bpy.context.object.name = "Copy"
        low, seen = (runtime.scrub_info(bpy.context) or {"pos": 0})["pos"], {}
        for act in (lambda: made(add, "Target"), lambda: made(source, "Source"), lambda: point(D.objects["Source"], D.objects["Target"]),
                    copy, lambda: setattr(D.objects["Copy"].location, "x", 3), lambda: setattr(D.objects["Target"].location, "y", 2)):
            E.act(act); seen[runtime.scrub_info(bpy.context)["pos"]] = who(read)
        if (idmap.uid_of(D.objects["Copy"]) < idmap.uid_of(D.objects["Target"])) != first: return ["the ids are not in the order asked for"]
        was, top, bad = steps(), max(seen), []
        for p in [*range(top - 1, low - 1, -1), *range(low + 1, top + 1), low, top, low, top - 1, top]:
            E.goto("global", p); E.look()
            if p in seen and who(read) != seen[p]: bad.append(f"place {p} of {top}: {who(read)}, was {seen[p]}")
            datarec.commit(label="Change", uids=None, mesh=True, settled=True); E.look()
            if steps() != was: return [*bad, f"place {p} of {top}: steps gone {[s[1] for s in was - steps()]}, made {[s[1] for s in steps() - was]}"]
        return bad
    finally:
        uuid.uuid4 = real


def who(read):
    """The names of what Source and Copy point at, or no such object."""
    def one(o):
        try: return getattr(read(o), "name", None)
        except (IndexError, KeyError): return "nothing set"
    return {n: one(D.objects[n]) for n in ("Source", "Copy") if n in D.objects}


def test_a_copy_points_at_what_it_did():
    red = []
    for kind in KINDS:
        for first in (False, True):
            bad = lost(kind, first)
            print(f"{'ROW' if not bad else 'LOST'} {kind}, {'the copy' if first else 'the other'} comes back first:", *bad[:3])
            if bad and kind not in KNOWN: red.append(kind)
    assert not red, sorted({*red})


if __name__ == "__main__":
    H.run(test_a_copy_points_at_what_it_did)
    H.finish()
