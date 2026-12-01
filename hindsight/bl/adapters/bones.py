"""Data adapters: armature bones and the pose (see ADAPTERS.md)."""
from __future__ import annotations

import bpy
from .. import idmap, log
from .core import _UI_PROPS, _props, animated_slots, normalise, set_struct_values, struct_values
from .idprops import _group_json, _sys_group, _write_group
from .keys import ANIMATED, _BONES_CACHE
from .membership import _write_constraints, constraint_row
from .settings import _skip_with_runtime


_BONE_SKIP = frozenset(_UI_PROPS | {"name", "hide", "hide_select", "select", "select_head", "select_tail"})


def bones_of(arm) -> dict:
    """An armature's bones as Edit Mode makes them: name, parent, head, tail, orientation (roll),
    connected or not, their settings and bone collections. Read from the armature's bones (Edit Mode
    changes reach them when Edit Mode ends)."""
    k = arm.session_uid
    rec = _BONES_CACHE.get(k)
    if rec is not None:
        return rec
    rows = []
    for b in arm.bones:
        rows.append({"name": b.name, "parent": b.parent.name if b.parent is not None else "",
                     "head": list(b.head_local), "tail": list(b.tail_local),
                     "matrix": [list(r) for r in b.matrix_local], "connect": bool(b.use_connect),
                     "values": struct_values(b, _BONE_SKIP),
                     "colls": sorted(c.name for c in getattr(b, "collections", ()))})
    colls = [[c.name, bool(getattr(c, "is_visible", True))] for c in getattr(arm, "collections_all", ())]
    rec = _BONES_CACHE[k] = {"bones": rows, "collections": colls}
    return rec


def _bone_shape(arm) -> list:
    return [(b.name, b.parent.name if b.parent is not None else "", [round(x, 6) for x in b.head_local],
             [round(x, 6) for x in b.tail_local], [round(x, 6) for r in b.matrix_local for x in r],
             bool(b.use_connect)) for b in arm.bones]


def write_bones(ob, rec) -> None:
    arm = ob.data
    if not isinstance(rec, dict) or arm is None:
        return
    _BONES_CACHE.pop(arm.session_uid, None)
    want = rec.get("bones") or []
    shape = [(w["name"], w["parent"], [round(x, 6) for x in w["head"]], [round(x, 6) for x in w["tail"]],
              [round(x, 6) for r in w["matrix"] for x in r], w["connect"]) for w in want]
    try:
        for name, vis in rec.get("collections") or ():       # bone collections first (by name)
            if arm.collections_all.get(name) is None:
                arm.collections.new(name)
        for c in list(getattr(arm, "collections_all", ())):
            if c.name not in {n for n, _v in rec.get("collections") or ()}:
                arm.collections.remove(c)
        for name, vis in rec.get("collections") or ():
            c = arm.collections_all.get(name)
            if c is not None and c.is_visible != vis:
                c.is_visible = vis
        if _bone_shape(arm) != shape:
            _edit_bones(ob, want)
        for w in want:
            b = arm.bones.get(w["name"])
            if b is None:
                continue
            set_struct_values(b, w.get("values") or {})
            have = {c.name for c in b.collections}
            for cn in set(w.get("colls") or ()) - have:
                c = arm.collections_all.get(cn)
                if c is not None:
                    c.assign(b)
            for cn in have - set(w.get("colls") or ()):
                c = arm.collections_all.get(cn)
                if c is not None:
                    c.unassign(b)
    except Exception as e:
        log.error_once(("bones", str(e)), f"could not restore the bones of {ob.name}: {e}", e)
    _BONES_CACHE.pop(arm.session_uid, None)


def _edit_bones(ob, want) -> None:
    """Put the bones back through a short Edit Mode visit (bones can only be made, moved and parented
    there), then back to the mode the object was in."""
    from mathutils import Matrix
    ctx = bpy.context
    vl = ctx.view_layer
    prev_active = vl.objects.active
    prev_mode = ob.mode
    with ctx.temp_override(active_object=ob, object=ob, selected_objects=[ob], selected_editable_objects=[ob]):
        vl.objects.active = ob
        if prev_mode != "EDIT":
            bpy.ops.object.mode_set(mode="EDIT")
        try:
            eb = ob.data.edit_bones
            names = {w["name"] for w in want}
            for b in [b for b in eb if b.name not in names]:
                eb.remove(b)
            for w in want:
                b = eb.get(w["name"]) or eb.new(w["name"])
                b.use_connect = False
                b.head, b.tail = w["head"], w["tail"]
                b.matrix = Matrix(w["matrix"])
                b.tail = w["tail"]
            for w in want:
                b = eb.get(w["name"])
                b.parent = eb.get(w["parent"]) if w["parent"] else None
                b.use_connect = w["connect"]
        finally:
            if prev_mode != "EDIT":
                bpy.ops.object.mode_set(mode=prev_mode if prev_mode in ("OBJECT", "POSE") else "OBJECT")
    if prev_active is not None and prev_active != ob:
        vl.objects.active = prev_active
_POSE_FIELDS = (("location", 3), ("rotation_quaternion", 4), ("rotation_euler", 3),
                ("rotation_axis_angle", 4), ("scale", 3))
# a pose bone's other settings (locks, custom shape, IK limits, B-Bone values): kept in an object's body (#15)
_POSE_SKIP = frozenset(_UI_PROPS | {"name", "rotation_mode", "matrix", "matrix_basis"} | {f for f, _k in _POSE_FIELDS})


def pose_values(ob) -> dict:
    """An armature object's pose: each pose bone's transform and rotation mode, its constraint stack, its
    custom properties and, on Blender 5, its add-on settings (sys: #15, a rig type set in Rigify's Bone panel
    is a step). What an animation or driver sets is ANIMATED."""
    pose = ob.pose
    if pose is None:
        return {}
    bones = pose.bones
    n = len(bones)
    flat = {}
    for f, k in _POSE_FIELDS:
        buf = [0.0] * (n * k)
        bones.foreach_get(f, buf)
        flat[f] = buf
    anim = animated_slots(ob) if ob.animation_data is not None else {}
    out = {}
    five = n and hasattr(bones[0], "bl_system_properties_get")
    for i, pb in enumerate(bones):
        name = pb.name
        row = {}
        pre = f'pose.bones["{bpy.utils.escape_identifier(name)}"].' if anim else ""
        for f, k in _POSE_FIELDS:
            v = flat[f][i * k:(i + 1) * k]
            idx = anim.get(pre + f) if anim else None
            if idx:
                v = [ANIMATED if j in idx else x for j, x in enumerate(v)]
            row[f] = v
        row["rotation_mode"] = pb.rotation_mode
        if len(pb.constraints):
            row["constraints"] = [constraint_row(c, anim or None) for c in pb.constraints]
        props = _group_json(pb)
        if props:
            row["props"] = props
        if five:                # Blender 5 keeps add-ons' settings apart (D114): always there, so one taken off is seen
            g = pb.bl_system_properties_get()
            row["sys"] = _group_json(g.id_properties_ensure(), pb) if g is not None else {}
        out[name] = row
    return out


def body_pose(ob, pose=None) -> dict:
    """The pose an object's body keeps (#15): pose_values (or pose, what the step just read: R095) with each
    pose bone's other settings (pose_values has its add-on settings on Blender 5: kept with the add-on off)."""
    bones = ob.pose.bones if ob.pose is not None else ()
    names = bones.keys() if bones else []          # (one call: not a name a bone)
    if not isinstance(pose, dict) or pose.keys() != set(names):
        pose = pose_values(ob)
    if not pose:
        return pose
    values = _pose_settings(bones, animated_slots(ob) if ob.animation_data is not None else {}, names)
    return {name: {**pose[name], "values": v} for name, v in zip(names, values)}


_BULK = frozenset(("FLOAT", "INT", "BOOLEAN"))      # foreach_get gives them as getattr does
_NONE = object()


def _pose_settings(bones, anim, names) -> list:
    """Each pose bone's other settings as struct_values reads them, plus the custom shape transform (a pose
    bone, kept by name: #15). Numbers are read a property at a time for all the bones (R095)."""
    n = len(bones)
    if not n:
        return []
    rna = bones[0].bl_rna.properties
    animated = {}                       # property -> the bones where an animation or driver sets it
    if anim:
        at = {f'pose.bones["{bpy.utils.escape_identifier(name)}"]': i for i, name in enumerate(names)}
        for path in anim:
            head, _dot, ident = path.rpartition(".")
            if head in at:
                animated.setdefault(ident, []).append(at[head])
    idents, cols, holes = [], [], []
    # add-ons' settings are kept with the custom properties (Blender 4) or in sys (Blender 5): not read twice
    for ident, ptype, is_flag in _props(bones[0], _skip_with_runtime(bones[0], _POSE_SKIP), ()):
        col = None
        if ptype in _BULK and not rna[ident].array_dimensions[1]:
            k = rna[ident].array_length
            buf = [0] * (n * (k or 1))
            try:
                bones.foreach_get(ident, buf)
                col = list(map(list, zip(*[iter(buf)] * k))) if k else buf
            except Exception:
                col = None
        if col is None:
            col = [_pose_value(pb, ident, ptype, is_flag) for pb in bones]
            if _NONE in col:
                if col.count(_NONE) == n and ident not in animated:
                    continue            # (a group of an add-on's settings: not a value)
                holes.append(ident)
        for i in animated.get(ident, ()):
            col[i] = ANIMATED
        idents.append(ident)
        cols.append(col)
    rows = [dict(zip(idents, vals)) for vals in zip(*cols)] if cols else [{} for _ in range(n)]
    for ident in holes:
        for row in rows:
            if row[ident] is _NONE:
                del row[ident]
    return rows


def _pose_value(pb, ident, ptype, is_flag):
    """One value as struct_values reads it (_NONE: left out)."""
    try:
        v = getattr(pb, ident)
    except Exception:
        return _NONE
    if ptype != "POINTER":
        return sorted(v) if is_flag else normalise(v)
    if v is None or isinstance(v, bpy.types.ID):
        return {"ref": idmap.ref_of(v) if v is not None else None}
    return {"bone": v.name} if isinstance(v, bpy.types.PoseBone) else _NONE


def write_pose(ob, want: dict) -> None:
    if not isinstance(want, dict):
        return
    pose = ob.pose
    if pose is None and want:
        # #15: Blender makes an object's pose on its first evaluation; an armature that just came back has none yet
        bpy.context.view_layer.update()
        pose = ob.pose
    if pose is None:
        return
    for pb in pose.bones:
        row = want.get(pb.name)
        if row is None:
            continue
        try:
            if pb.rotation_mode != row.get("rotation_mode", pb.rotation_mode):
                pb.rotation_mode = row["rotation_mode"]
            for f, _k in _POSE_FIELDS:
                v = row.get(f)
                if not v:
                    continue
                cur = list(getattr(pb, f))
                new = [c if x == ANIMATED else x for x, c in zip(v, cur)]
                if new != cur:
                    setattr(pb, f, new)
            if row.get("constraints") or len(pb.constraints):
                _write_constraints(ob, row.get("constraints") or [], holder=pb,
                                   base=f'pose.bones["{bpy.utils.escape_identifier(pb.name)}"].')
            _write_group(pb, row.get("props") or {})
            if "sys" in row:                            # (older bodies have none: left as they are)
                _write_group(_sys_group(pb, bool(row["sys"])), row["sys"], pb)
            vals = row.get("values") or {}
            bone_refs = {k: v["bone"] for k, v in vals.items() if isinstance(v, dict) and "bone" in v}
            if vals:
                set_struct_values(pb, {k: v for k, v in vals.items() if k not in bone_refs})
            for k, name in bone_refs.items():          # #15: the custom shape transform
                if getattr(getattr(pb, k), "name", None) != name:
                    setattr(pb, k, pose.bones.get(name))
        except Exception as e:
            log.error_once(("pose", str(e)), f"could not restore the pose of {pb.name}: {e}", e)
