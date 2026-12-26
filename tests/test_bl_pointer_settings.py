"""A setting that points at another datablock, which is deleted later: no slider move cuts or makes a step, and the setting
points at it again wherever it exists. Every pointer the struct reader records one level deeper, Own and Global."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime

D = bpy.data
S = lambda: bpy.context.scene
P = lambda: D.objects["P"]


def _tick():
    for _ in range(3):
        bpy.context.view_layer.update(); L.tick_like("x"); runtime._tick_once(); datarec.tick()


def _obj():
    bpy.ops.mesh.primitive_cube_add(location=(5, 0, 0)); bpy.context.object.name = "Target"; return D.objects["Target"]


def _domain():      # (Blender takes no other object as a guide)
    ob = _obj(); ob.modifiers.new("F", "FLUID").fluid_type = "DOMAIN"; return ob


def _coll():
    c = D.collections.new("Target"); S().collection.children.link(c); return c


_tex = lambda: D.textures.new("Target", "CLOUDS")
_img = lambda: D.images.new("Target", 4, 4)


def _mod(kind, sub="", **sets):
    def make():
        m = P().modifiers.new("M", kind)
        for k, v in sets.items():
            setattr(m, k, v)
        return lambda: m_at(sub)
    m_at = lambda sub: P().modifiers["M"].path_resolve(sub) if sub else P().modifiers["M"]
    return make


def _field():
    bpy.context.view_layer.objects.active = P(); bpy.ops.object.forcefield_toggle(); P().field.type = "TEXTURE"
    return lambda: P().field


def _world(sub=""):
    def make():
        bpy.ops.rigidbody.world_add()
        return lambda: S().rigidbody_world.path_resolve(sub) if sub else S().rigidbody_world
    return make


def _joint():
    bpy.ops.rigidbody.world_add()
    bpy.context.view_layer.objects.active = P(); bpy.ops.rigidbody.constraint_add()
    return lambda: P().rigid_body_constraint


def _particles(sub):
    def make():
        P().modifiers.new("M", "PARTICLE_SYSTEM")
        P().particle_systems[0].settings.force_field_1.type = "TEXTURE"
        return lambda: P().particle_systems[0].settings.path_resolve(sub)
    return make


def _camera():
    ob = D.objects.new("Cam", D.cameras.new("Cam")); S().collection.objects.link(ob)
    return lambda: D.cameras["Cam"].dof


def _gp_material():
    m = D.materials.new("Ink"); D.materials.create_gpencil_data(m); P().data.materials.append(m)
    return lambda: D.materials["Ink"].grease_pencil


CASES = [
    ("scene render.bake", lambda: (lambda: S().render.bake), "cage_object", _obj),
    ("rigid body world", _world(), "collection", _coll),
    ("rigid body world", _world(), "constraints", _coll),
    ("rigid body world weights", _world("effector_weights"), "collection", _coll),
    ("field", _field, "texture", _tex),
    ("field", _field, "source_object", _obj),
    ("rigid body constraint", _joint, "object1", _obj),
    ("rigid body constraint", _joint, "object2", _obj),
    ("light linking", lambda: (lambda: P().light_linking), "receiver_collection", _coll),
    ("light linking", lambda: (lambda: P().light_linking), "blocker_collection", _coll),
    ("cloth weights", _mod("CLOTH", "settings.effector_weights"), "collection", _coll),
    ("cloth collision", _mod("CLOTH", "collision_settings"), "collection", _coll),
    ("soft body", _mod("SOFT_BODY", "settings"), "collision_collection", _coll),
    ("soft body weights", _mod("SOFT_BODY", "settings.effector_weights"), "collection", _coll),
    ("fluid domain", _mod("FLUID", "domain_settings", fluid_type="DOMAIN"), "fluid_group", _coll),
    ("fluid domain", _mod("FLUID", "domain_settings", fluid_type="DOMAIN"), "effector_group", _coll),
    ("fluid domain", _mod("FLUID", "domain_settings", fluid_type="DOMAIN"), "force_collection", _coll),
    ("fluid domain", _mod("FLUID", "domain_settings", fluid_type="DOMAIN"), "guide_parent", _domain),
    ("fluid domain weights", _mod("FLUID", "domain_settings.effector_weights", fluid_type="DOMAIN"), "collection", _coll),
    ("fluid flow", _mod("FLUID", "flow_settings", fluid_type="FLOW"), "noise_texture", _tex),
    ("particle weights", _particles("effector_weights"), "collection", _coll),
    ("particle force field", _particles("force_field_1"), "source_object", _obj),
    ("particle force field", _particles("force_field_1"), "texture", _tex),
    ("camera focus", _camera, "focus_object", _obj),
    ("grease pencil material", _gp_material, "stroke_image", _img),
    ("grease pencil material", _gp_material, "fill_image", _img),
]


def _seqs():
    return {(u, e.step.seq) for u, h in runtime.reg().histories.items() for e in h.entries}


def _case(make, attr, target, glob):
    """What is wrong with one pointer: [] or lines of text."""
    L.fresh_scene()
    bpy.ops.mesh.primitive_cube_add(); bpy.context.object.name = "P"
    at = make(); t = target(); uid = None
    L.track_all(); S().hindsight.use_global = glob; _tick()
    groups = lambda: len(runtime._groups(runtime._visible_uids()))
    g0, n0 = groups(), len(_seqs())
    setattr(at(), attr, t); _tick()
    assert getattr(at(), attr) == t and len(_seqs()) > n0, "not set, or not recorded"
    uid = idmap.uid_of(t)
    first = _seqs()
    P().location.x = 3.0; S().render.bake.margin = 5; _tick()      # a step after it, in the owner's own history whoever that is
    D.batch_remove([t]); _tick()
    steps = _seqs()
    wrong, seen = [], 0

    def look(place, on):
        nonlocal seen
        now = _seqs()
        if now != steps:
            wrong.append(f"{place}: cut {sorted(steps - now)} new {sorted(now - steps)}")
        back = idmap.find(uid) if uid else None
        if on and back is not None:
            seen += 1
            if getattr(at(), attr) != back:
                wrong.append(f"{place}: the target is there, the setting has {getattr(at(), attr)}")
    if glob:
        top = groups()
        for p in [*range(top - 1, g0 - 1, -1), *range(g0 + 1, top + 1)]:
            runtime.global_goto(bpy.context, p, True); _tick(); look(f"place {p - g0} of {top - g0}", g0 < p < top)
    else:
        for h in list(runtime.reg().histories.values()):
            top = len(h.entries)
            if not any((u, e.step.seq) in first for u, x in runtime.reg().histories.items() if x is h for e in h.entries):
                continue
            for p in [*range(top - 1, -1, -1), *range(1, top + 1)]:
                runtime._goto_history(h, p, True); _tick(); look(f"own place {p} of {top}", False)
    if os.environ.get("HS_SAY"):
        print("RESULT", "global" if glob else "own", attr, "steps", len(steps), "places with the target", seen, wrong[:2], flush=True)
    return wrong


def _all(glob):
    bad = {}
    for name, make, attr, target in CASES:
        try:
            w = _case(make, attr, target, glob)
        except Exception as e:      # (the other pointers are still looked at)
            w = [repr(e)]
        if w:
            bad[f"{name}.{attr}"] = w
    assert not bad, f"{len(bad)} of {len(CASES)}: {bad}"


def test_own_a_deleted_target_cuts_no_step():
    _all(False)


def test_global_a_deleted_target_cuts_no_step_and_comes_back():
    _all(True)


if __name__ == "__main__":
    H.run(test_own_a_deleted_target_cuts_no_step)
    H.run(test_global_a_deleted_target_cuts_no_step_and_comes_back)
    H.finish()
