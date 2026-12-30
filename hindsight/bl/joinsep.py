"""Join with history merge (Ctrl+J) and unmerge on scrub.

Joining asks first, then merges the undo histories of all joined meshes into one
timeline that ends with a JOIN step. Scrubbing back past the JOIN re-creates the
absorbed objects (name, transform, collections, materials, exact mesh) so their
own earlier steps play back on them; going forward again re-applies the merge.
Joining never destroys history.
"""
from __future__ import annotations

import contextlib
import time

import bpy

from . import reg
from mathutils import Matrix

from ..core.history import MeshState, TOPO_MARK
from ..core.step import SNAPSHOTS_KEY
from ..core.types import JOIN, Step, split_key
from . import idmap, log, meshio, runtime
from .adapters.materials import write_material

MAP_ATTR = "_hs_src"
CONFIRM_MESSAGE = "Join these objects and merge their histories?"
CHANGED_TEXT = "Not joined: the scene or the selection changed after the question. Join again"


# ----------------------------------------------------------------------------- helpers
def _mat_names(me) -> list:
    return [m.name if m is not None else "" for m in me.materials]


def _set_materials(me, names) -> None:
    if names is None or _mat_names(me) == list(names):
        return
    me.materials.clear()
    for n in names:
        me.materials.append(bpy.data.materials.get(n) if n else None)


def _matrix_list(ob) -> list:
    return [float(v) for row in ob.matrix_world for v in row]


def _strip_map_attr(snap) -> None:
    for k in [k for k in snap.arrays if split_key(k)[0] == MAP_ATTR]:
        del snap.arrays[k]


def _remove_map_attr(me) -> None:
    if me is None:
        return
    a = me.attributes.get(MAP_ATTR)
    if a is not None:
        me.attributes.remove(a)


def _set_mode(mode: str) -> None:
    with runtime.suspended():
        bpy.ops.object.mode_set(mode=mode)


def _plain_join(context) -> bool:
    try:
        return 'FINISHED' in bpy.ops.object.join()
    except RuntimeError as e:
        log.error_once(("join", str(e)), f"join failed: {e}", e)
        return False


def _members(context):
    a = context.view_layer.objects.active
    others = [o for o in context.selected_objects if o != a]
    return a, others


def _any_history(objs) -> bool:
    return any(o is not None and o.type == "MESH" and runtime.history_of(o) is not None for o in objs)


def _question(context) -> tuple:
    """What the join's question is about: the scene, the active object, the selection."""
    a, others = _members(context)
    return context.scene.session_uid, a.session_uid, {o.session_uid for o in others}


def _info(o, uid) -> dict:
    return {"uid": uid, "name": o.name, "matrix": _matrix_list(o),
            "collections": [c.name for c in o.users_collection],
            "materials": _mat_names(o.data), "mesh_name": o.data.name, "mesh": idmap.claim(o.data)}


# ----------------------------------------------------------------------------- join
def join_with_history(context) -> bool:
    """Join the selected meshes into the active one and merge their histories.

    Returns True if a JOIN step was recorded, False for a plain join / failure."""
    A, others = _members(context)
    if A is None or A.type != "MESH" or not others or any(o.type != "MESH" for o in others):
        return _plain_join(context) and False
    if not _any_history([A] + others):
        _plain_join(context)
        return False
    R = runtime.reg()

    # (1) leave non-object modes and commit pending changes
    if A.mode == "EDIT":
        _set_mode("OBJECT")
        runtime.commit(A, label="Edit Mode", mode="EDIT", full=True)
    elif A.mode != "OBJECT":
        if A.mode in runtime.RECORD_MODES:
            runtime.commit(A)
        _set_mode("OBJECT")
    members = [A] + others
    can = {A} < set(context.selected_editable_objects)      # else Blender refuses: nothing goes to the end for it
    kept = []
    for o in members:
        uid = runtime.obj_uid(o, create=True)
        h = R.history_for(uid)
        if h is not None and h.waits:
            runtime.after_recovered(h, None, True)
        elif can and (runtime.others_behind() or h is not None and h.future_count() and not h.held()):
            # the later steps stay: what is on screen comes after them, then the join. A step of its own: the join's holds
            # no place, material or value the members had at the last step
            name = runtime._back_to(h)[0]
            went = runtime.after_later(h, o, name, keep=members)
            if went is None:            # said by after_later
                _take_back(kept)
                return False
            kept.append((o, went))
        if h is not None:
            runtime.keep_ahead(h)
        if uid in runtime._STATES and h is not None:
            runtime.commit(o, label="Changes Outside History", mode=o.mode, full=True)

    try:
        return _join(context, A, others, kept)
    except Exception:
        _take_back(kept)
        raise


def _take_back(kept) -> None:
    """No join: its steps "Back to step N" go with it. What Blender did all the same is a change, recorded at the next tick."""
    while kept:
        o, went = kept.pop()
        runtime._put_back_far(o, None, *went)
        runtime._DIRTY[runtime.obj_uid(o)] = time.time()


def _join(context, A, others, kept) -> bool:
    R, members = runtime.reg(), [A] + others
    # (2) uids, baselines and info for every member
    a_uid = runtime.obj_uid(A, create=True)
    runtime.ensure_state(A)
    a_before = meshio.read_snapshot(A.data)
    infos, snaps = [], {}
    for o in others:
        uid = runtime.obj_uid(o, create=True)
        runtime.ensure_state(o)
        infos.append(_info(o, uid))
        snaps[uid] = meshio.read_snapshot(o.data)
    a_mats_before = _mat_names(A.data)

    # (3) tag every vertex with its source member
    tagged = []
    for i, o in enumerate(members):
        me = o.data
        if me.name in tagged:
            continue
        _remove_map_attr(me)
        at = me.attributes.new(MAP_ATTR, "INT", "POINT")
        at.data.foreach_set("value", [i] * len(at.data))
        tagged.append(me.name)

    # (4) join
    a_name = A.name
    with runtime.suspended():
        ok = _plain_join(context)
    A = bpy.data.objects.get(a_name)
    if not ok or A is None:
        for n in tagged:
            _remove_map_attr(bpy.data.meshes.get(n))
        _take_back(kept)
        return False

    # (5) joined mesh
    after = meshio.read_snapshot(A.data)
    _remove_map_attr(A.data)
    _strip_map_attr(after)
    for n in tagged:
        me = bpy.data.meshes.get(n)
        if me is None or me == A.data:
            continue
        if me.users == 0:
            bpy.data.meshes.remove(me)     # absorbed mesh: recreated from the snapshot on unmerge
        else:
            _remove_map_attr(me)

    # (6) merge histories into one timeline
    kept.clear()                    # from here on they belong to the join
    hist = R.history_for(a_uid) or R.create(a_uid)
    absorbed = []
    for info in infos:
        hb = R.history_for(info["uid"])
        if hb is not None and hb is not hist and hb not in absorbed:
            absorbed.append(hb)
    all_members = list(hist.members)
    entries = list(hist.entries)
    for hb in absorbed:
        entries.extend(hb.entries)
        for m in hb.members:
            if m not in all_members:
                all_members.append(m)
    for info in infos:
        if info["uid"] not in all_members:
            all_members.append(info["uid"])
    if a_uid in all_members:
        all_members.remove(a_uid)
    all_members.insert(0, a_uid)
    rewrite = bool(absorbed and any(hb.entries for hb in absorbed))
    # #309: steps no jump can reach any more go first, so they don't stand before another object's steps
    behind = {id(e) for hb in (hist, *absorbed) for e in hb.entries[:hb.reach()[0]]}
    entries.sort(key=lambda e: (id(e) not in behind, e.seq))
    hist.entries = entries
    hist.unknown += sum(hb.unknown for hb in absorbed)
    hist.cursor = len(entries)
    hist.members = all_members
    if not hist.enabled and any(hb.enabled for hb in absorbed):
        hist.enabled = True
    for hb in absorbed:
        R.histories.pop(hb.uid, None)
        hb.entries = []
        hb.cursor = 0
        runtime._journal("RESET", {"hist": hb.uid})
        runtime._journal("META", {"hist": hb.uid, "members": []})
        hb.members = []
    for m in all_members:
        R.attach(m, hist)
    runtime._journal("META", {"hist": hist.uid, "members": list(hist.members), "enabled": hist.enabled,
                              "morph_target": hist.morph_target})
    if rewrite:
        runtime._journal("RESET", {"hist": hist.uid})
        for i, e in enumerate(hist.entries):
            runtime._journal("STEP", {"hist": hist.uid, "at": i}, runtime.step_payload(e))

    # (7) the JOIN step
    step = Step(seq=R.new_seq(), label="Join", mode="OBJECT", target=a_uid, time=time.time(),
                kind=JOIN, before=a_before, after=after,
                extra={"of": idmap.claim(A.data), "members": infos, "map_attr": MAP_ATTR,
                       "target_materials": a_mats_before,
                       "target_materials_after": _mat_names(A.data),
                       SNAPSHOTS_KEY: snaps})
    at = hist.cursor
    hist.push(step)
    entry = hist.entries[-1]
    runtime._journal("STEP", {"hist": hist.uid, "at": at}, runtime.step_payload(entry))

    # (8) baselines
    runtime.ensure_state(A, refresh=True, force=True)
    for info in infos:
        runtime._STATES.pop(info["uid"], None)
        runtime._DIRTY.pop(info["uid"], None)
        runtime._UID_CACHE.pop(info["uid"], None)
    runtime._enforce()
    runtime.tag_redraw_all()
    return True


# ----------------------------------------------------------------------------- playback
def _link(ob, names) -> None:
    linked = False
    for n in names or ():
        coll = bpy.data.collections.get(n)
        if coll is None:
            for sc in bpy.data.scenes:
                if sc.collection.name == n:
                    coll = sc.collection
                    break
        if coll is not None and ob.name not in coll.objects:
            coll.objects.link(ob)
            linked = True
    if not linked:
        bpy.context.scene.collection.objects.link(ob)


def _material(name, target):
    """A material of the absorbed object. The step after the join has it as new to the target: undone, it takes it out of the file."""
    if (m := bpy.data.materials.get(name)) is None and (h := runtime.reg().history_for(target)) is not None:
        for i in range(len(h.entries) - 1, -1, -1):
            for r in getattr(h.step(i), "records", None) or ():
                for p, (_, v) in r.changes.items():
                    if p.startswith("@mat:") and isinstance(v, dict) and v["values"].get("name") == name:
                        write_material(p[5:], v, make="materials")
                        return idmap.find(p[5:])
    return m


def _recreate(info, snap, target):
    uid = info["uid"]
    ob = runtime.find_object(uid)
    if ob is not None:            # still there (e.g. restored by native undo): just reset its mesh
        if ob.mode == "OBJECT":
            meshio.write_snapshot(ob.data, snap)
        return ob
    me = bpy.data.meshes.new(info.get("mesh_name") or info.get("name") or "Mesh")
    meshio.write_snapshot(me, snap)
    for n in info.get("materials") or ():
        me.materials.append(_material(n, target) if n else None)
    ob = bpy.data.objects.new(info.get("name") or me.name, me)
    _link(ob, info.get("collections"))
    m = info.get("matrix")
    if m and len(m) == 16:
        ob.matrix_world = Matrix([m[0:4], m[4:8], m[8:12], m[12:16]])
    ob[runtime.UID_PROP] = uid
    from . import idmap
    idmap.note(ob, uid)
    mu = info.get("mesh")       # its own id again: the steps before the join name that mesh
    if mu is None and (h := runtime.reg().history_for(target)) is not None:     # a join from before the id was kept
        of = {e.of for e in h.entries if e.target == uid and e.of}
        mu = of.pop() if len(of) == 1 else None
    if mu and idmap.find(mu) is None:
        me[idmap.UID_PROP] = mu
        idmap.note(me, mu)
    runtime._UID_CACHE[uid] = ob.name
    return ob


def _remove(uid, target_uid) -> None:
    ob = runtime.find_object(uid)
    if ob is None:
        return
    vl = bpy.context.view_layer
    was_active = vl.objects.active == ob
    if was_active and ob.mode != "OBJECT":
        _set_mode("OBJECT")
    me = ob.data
    with runtime.suspended():
        bpy.data.objects.remove(ob, do_unlink=True)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
    runtime._UID_CACHE.pop(uid, None)
    runtime._DIRTY.pop(uid, None)
    if was_active:
        a = runtime.find_object(target_uid)
        if a is not None:
            with contextlib.suppress(Exception):
                vl.objects.active = a
                a.select_set(True)


def join_states(step, forward, states) -> dict:
    """What a JOIN step does to the states alone, Blender's objects stay as they are. With "unjoin" in its extra
    (record_members) the objects come back going forward and go away going back."""
    extra = step.extra or {}
    st, snap = states.get(step.target), step.after if forward else step.before
    if st is not None and snap is not None:
        st.set_snapshot(snap)
    snaps = extra.get(SNAPSHOTS_KEY) or {}
    for info in extra.get("members") or ():
        uid = info["uid"]
        if forward != bool(extra.get("unjoin")):
            states.pop(uid, None)
        elif uid in snaps:
            c = snaps[uid].copy()
            states[uid] = MeshState(c.counts, c.arrays)
    return {}


def record_members(h, found, states, label) -> int:
    """commit_paused moved h's states to the last position, where other objects can exist than now (found): the
    steps that lead from there to these objects, so none is missing or left over at the new last position."""
    gone, back = [m for m in found if m not in states], [m for m in states if m not in found]
    target = next((m for m in found if m in states), None)
    if target is None or not gone and not back:
        return 0
    a, before = found[target], states[target].to_snapshot()
    now = runtime.read_mesh_snapshot(a)
    n = 0
    for uids, unjoin in ((back, False), (gone, True)):
        if not uids:
            continue
        if unjoin:
            infos = [_info(found[m], m) for m in uids]
            snaps = {m: runtime.read_mesh_snapshot(found[m]) for m in uids}
        else:
            known = {i["uid"]: i for k, e in enumerate(h.entries) if e.meta.get("kind") == JOIN and (s := h.step(k))
                     for i in s.extra.get("members") or ()}
            infos = [known[m] for m in uids if m in known]
            snaps = {m: states[m].to_snapshot() for m in uids}
        step = runtime._number(Step(
            seq=0, label=label, mode="OBJECT", target=target, time=time.time(), kind=JOIN, before=before, after=now,
            extra={"of": idmap.claim(a.data), "members": infos, "unjoin": unjoin, SNAPSHOTS_KEY: snaps, "target_materials": _mat_names(a.data),
                   "target_materials_after": _mat_names(a.data)}))
        at = h.cursor
        h.push(step)
        runtime._journal("STEP", {"hist": h.uid, "at": at}, runtime.step_payload(h.entries[-1]))
        before = now
        n += 1
    for m in [target, *gone]:
        runtime.refresh_state_any_mode(found[m])
    for m in back:
        runtime._STATES.pop(m, None)
    return n


def join_hook(step, forward, states) -> dict:
    """History.goto hook for JOIN steps: unmerge (backward) / re-merge (forward)."""
    from . import datarec
    target = step.target
    extra = step.extra or {}
    a = runtime.find_object(target)
    join_states(step, forward, states)
    # forward they come with the next step, if values are recorded: the list of this one is a change to what is recorded here
    if a is not None and not (forward and target in states and ("object", "slots") in states[target].values):
        _set_materials(a.data, extra.get("target_materials_after" if forward else "target_materials"))
    with runtime.suspended():
        for info in extra.get("members") or ():
            uid = info["uid"]
            if forward != bool(extra.get("unjoin")):
                _remove(uid, target)
                runtime._STATES.pop(uid, None)
            elif uid in (extra.get(SNAPSHOTS_KEY) or {}):
                _recreate(info, extra[SNAPSHOTS_KEY][uid], target)
                s = states[uid]
                if s.private:       # one state for both: the jump goes on playing its steps into it
                    s = states[uid] = MeshState(s.counts, s.arrays, s.values, runtime.mesh_of(uid, s.values))
                runtime._STATES[uid] = s
                # the join keeps no values: as it comes back is no change of a person's
                if (o := runtime.find_object(uid)) is not None and datarec.is_tracked(o):
                    states[uid].values = datarec.capture(o)
    mine, key = {i["uid"] for i in extra.get("members") or ()}, ("scene", "objects")
    for sc in bpy.data.scenes:      # the scene's own step (the next one) may be back already: its list has them as they are now
        st = runtime._STATES.get(idmap.uid_of(sc))
        if st is not None and isinstance(st.values.get(key), (list, tuple)):
            here = {u for u in mine if (o := runtime.find_object(u)) is not None and sc.objects.get(o.name) == o}
            st.values[key] = sorted({*st.values[key]} - mine | here)
    return {target: {TOPO_MARK}}


# ----------------------------------------------------------------------------- operator
class HINDSIGHT_OT_join(bpy.types.Operator):
    bl_idname = "hindsight.join"
    bl_label = "Join"
    bl_description = "Join the selection into the active object and merge their histories. Scrubbing back past the join separates them again"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.view_layer.objects.active is not None

    def invoke(self, context, event):
        if _any_history(list(context.selected_objects) + [context.view_layer.objects.active]):
            try:
                self.asked = _question(context)
                return context.window_manager.invoke_confirm(self, event, message=CONFIRM_MESSAGE)
            except TypeError:
                return context.window_manager.invoke_confirm(self, event)
        return bpy.ops.object.join()

    def execute(self, context):
        asked = self.__dict__.pop("asked", None)        # None: a script, it is never asked
        if asked and asked != _question(context):
            self.report({'WARNING'}, CHANGED_TEXT)
            return {'CANCELLED'}
        A, others = _members(context)
        if not others:
            return bpy.ops.object.join()
        if A is not None and A.type == "MESH" and _any_history([A] + others):
            return {'FINISHED'} if join_with_history(context) else {'CANCELLED'}
        return bpy.ops.object.join()


classes = (HINDSIGHT_OT_join,)
_keymaps = []


def _add_keymaps():
    for mods in ({"ctrl": True}, {"oskey": True}):
        reg.add_keymap(_keymaps, "Object Mode", "hindsight.join", 'J', **mods)


def register():
    reg.register_classes(classes)
    _add_keymaps()


def unregister():
    reg.remove_keymaps(_keymaps)
    reg.unregister_classes(classes)
