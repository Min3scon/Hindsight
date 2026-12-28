"""Data adapters: actions, drivers and NLA (see ADAPTERS.md)."""
from __future__ import annotations

from collections import Counter

import bpy
from .. import idmap
from .core import DRIVERS_WRITTEN, refused, _UI_PROPS, set_struct_values, struct_values
from .drivers import _fcurves
from .keys import ACT_PREFIX, _ACT_CACHE


_AD_SKIP = frozenset(_UI_PROPS | {"action_tweak_storage", "action_slot_handle_tweak_storage", "use_tweak_mode",
                                  "use_pin", "action_slot_handle", "last_slot_identifier", "action_slot"})
_KEY_2 = ("co", "handle_left", "handle_right")
_KEY_INT = ("interpolation", "type", "handle_left_type", "handle_right_type", "easing")
_KEY_1 = ("back", "amplitude", "period")
_OWN_PATHS = ("hindsight.",)   # Hindsight's own animated properties (Movie Mode keys the scene's step)
_SLOT_TYPES = {"OB": "OBJECT", "ME": "MESH", "MA": "MATERIAL", "WO": "WORLD", "SC": "SCENE", "CA": "CAMERA",
               "LA": "LIGHT", "KE": "KEY", "NT": "NODETREE", "CU": "CURVE", "AR": "ARMATURE"}


_TARGET_SKIP = frozenset(_UI_PROPS | {"id_type"})
_STRIP_SKIP = frozenset(_UI_PROPS | {"select", "frame_start_raw", "frame_end_raw", "frame_start_ui", "frame_end_ui",
                                     "strip_time", "action_slot_handle", "last_slot_identifier", "action_slot",
                                     "name"})


def _keys_of(fc) -> dict:
    kp = fc.keyframe_points
    n = len(kp)
    r = {}
    for f in _KEY_2:
        buf = [0.0] * (2 * n)
        kp.foreach_get(f, buf)
        r[f] = buf
    for f in _KEY_INT:
        buf = [0] * n
        kp.foreach_get(f, buf)
        r[f] = buf
    for f in _KEY_1:
        buf = [0.0] * n
        kp.foreach_get(f, buf)
        r[f] = buf
    return r


def _set_keys(fc, r) -> None:
    kp = fc.keyframe_points
    n = len(r.get("interpolation") or ())
    if len(kp) != n:
        kp.clear()
        kp.add(n)
    if n:
        for f in _KEY_2 + _KEY_INT + _KEY_1:
            kp.foreach_set(f, r[f])
    fc.update()


def _driver_values(fc) -> dict:
    d = fc.driver
    out = {"path": fc.data_path, "index": int(fc.array_index), "mute": bool(fc.mute),
           "type": d.type, "expression": d.expression, "use_self": bool(d.use_self), "keys": _keys_of(fc),
           "extrapolation": fc.extrapolation}
    if len(fc.modifiers):       # (only that it has some: the one driver_add makes in 4.2 stays then)
        out["modified"] = True
    out["vars"] = [{"name": v.name, "type": v.type,
                    "targets": [dict(struct_values(t, _TARGET_SKIP), id_type=t.id_type) for t in v.targets]}
                   for v in d.variables]
    return out


def _slot_name(x):
    """The slot x (AnimData or strip) plays; "" for an action without one; None says nothing (4.2, no action, before #810)."""
    return getattr(getattr(x, "action_slot", None), "identifier", "" if x.action and hasattr(x, "action_slot") else None)


def _write_slot(x, ident) -> None:
    slot = _slot_of(x.action, ident)
    if x.action is not None and (slot is not None or ident == "" and hasattr(x, "action_slot")) and x.action_slot != slot:
        x.action_slot = slot


def _nla_values(ad) -> list:
    out = []
    for t in ad.nla_tracks:
        strips = []
        for st in t.strips:
            v = struct_values(st, _STRIP_SKIP)
            v["slot"] = _slot_name(st)
            strips.append([st.name, v])
        out.append({"name": t.name, "mute": bool(t.mute), "is_solo": bool(t.is_solo), "lock": bool(t.lock),
                    "strips": strips})
    return out


def anim_values(ob):
    """How the object plays its action, its drivers and its NLA tracks, or None when it has no
    animation data."""
    ad = ob.animation_data
    if ad is None:
        return None
    v = struct_values(ad, _AD_SKIP)
    v["slot"] = _slot_name(ad)
    if len(ad.drivers):
        v["drivers"] = [_driver_values(fc) for fc in ad.drivers]
    if len(ad.nla_tracks):
        v["nla"] = _nla_values(ad)
    return v


def _write_drivers(ob, ad, want: list) -> None:
    if any(w.get("extrapolation", "LINEAR") not in ("CONSTANT", "LINEAR") for w in want):      # before one is removed
        return refused(("driver", "extrapolation"), "could not restore drivers: a curve's extrapolation is no known one")
    if [(_d["path"], _d["index"]) for _d in want] != [(f.data_path, f.array_index) for f in ad.drivers]:
        for fc in list(ad.drivers):
            ad.drivers.remove(fc)
        for w in want:
            try:
                fc = ob.driver_add(w["path"], w["index"]) if w["index"] >= 0 else ob.driver_add(w["path"])
            except Exception:
                try:
                    fc = ob.driver_add(w["path"])
                except Exception as e:
                    refused(("driver_add", str(e)), f"could not restore a driver: {e}", e)
                    continue
            if isinstance(fc, list):
                fc = fc[0]
            k = w.get("keys") or {}
            if k.get("co"):     # #806: 4.2's driver_add makes another curve than typing does. (CONSTANT makes the end handles flat)
                flat = all(k["handle_left"][i] == k["handle_right"][i] == k["co"][i] for i in (1, -1))
                fc.extrapolation = w.get("extrapolation") or ("CONSTANT" if flat else "LINEAR")      # (older: guessed)
                for m in list(fc.modifiers) if not w.get("modified") else ():
                    fc.modifiers.remove(m)
    by = {(f.data_path, f.array_index): f for f in ad.drivers}
    for w in want:
        fc = by.get((w["path"], w["index"]))
        if fc is None:
            continue
        cur = _driver_values(fc)
        if {**cur, **w} == cur:
            continue
        d = fc.driver
        fc.extrapolation = w.get("extrapolation", fc.extrapolation)
        fc.mute = w.get("mute", False)
        d.type = w["type"]
        d.expression = w.get("expression", "")
        DRIVERS_WRITTEN[0] += 1
        d.use_self = w.get("use_self", False)
        while len(d.variables):
            d.variables.remove(d.variables[0])
        for vw in w.get("vars") or ():
            v = d.variables.new()
            v.name = vw["name"]
            v.type = vw["type"]
            for t, tw in zip(v.targets, vw.get("targets") or ()):
                try:
                    if t.id_type != tw.get("id_type", t.id_type):
                        t.id_type = tw["id_type"]
                except Exception:
                    refused()
                set_struct_values(t, {k: x for k, x in tw.items() if k != "id_type"})
        _set_keys(fc, w.get("keys") or {})


def _write_nla(ad, want: list) -> None:
    shape = [(t["name"], [n for n, _v in t["strips"]]) for t in want]
    if shape != [(t.name, [s.name for s in t.strips]) for t in ad.nla_tracks]:
        for t in list(ad.nla_tracks):
            ad.nla_tracks.remove(t)
        for tw in want:
            t = ad.nla_tracks.new()
            t.name = tw["name"]
            for name, sv in tw["strips"]:
                ref = (sv.get("action") or {}).get("ref")
                act = idmap.find(ref) if ref else None
                if act is None:
                    continue
                try:
                    st = t.strips.new(name, int(sv.get("frame_start", 1)), act)
                except Exception as e:
                    refused(("nla_strip", str(e)), f"could not restore an NLA strip: {e}", e)
    for t, tw in zip(ad.nla_tracks, want):
        t.mute, t.lock = tw.get("mute", False), tw.get("lock", False)
        if t.is_solo != tw.get("is_solo", False):
            t.is_solo = tw.get("is_solo", False)
        for st, (name, sv) in zip(t.strips, tw["strips"]):
            set_struct_values(st, {k: x for k, x in sv.items() if k != "slot"})
            _write_slot(st, sv.get("slot"))


def _slot_of(action, ident):
    if not ident or not hasattr(action, "slots"):
        return None
    return next((x for x in action.slots if x.identifier == ident), None)


def action_record(action, ident) -> dict:
    per = _ACT_CACHE.get(action.session_uid)
    if per is not None and ident in per:
        return per[ident]
    rows = []
    for fc in _fcurves(action, _slot_of(action, ident)):
        if fc.data_path.startswith(_OWN_PATHS):
            continue                    # Hindsight's own keys (Movie Mode's step) are never recorded
        r = {"path": fc.data_path, "index": int(fc.array_index),
             "group": fc.group.name if fc.group is not None else "", "mute": bool(fc.mute),
             "extrapolation": fc.extrapolation, "lock": bool(fc.lock), "color_mode": fc.color_mode}   # D157
        r.update(_keys_of(fc))
        rows.append(r)
    rec = {"name": action.name, "fcurves": rows}
    _ACT_CACHE.setdefault(action.session_uid, {})[ident] = rec
    return rec


def action_owner_map() -> dict:
    """(action pointer, slot identifier) -> uid of the object that records that action (the first
    recorded object by name that plays it). Kept for one recorder frame."""
    fc = idmap.frame_cache()
    if fc is not None and "act_owner" in fc:
        return fc["act_owner"]
    from .. import datarec
    users = []
    for u in datarec.tracked_uids():
        ob = idmap.find(u)
        ad = getattr(ob, "animation_data", None) if isinstance(ob, bpy.types.Object) else None
        if ad is not None and ad.action is not None and ad.action.library is None:
            slot = getattr(ad, "action_slot", None)
            users.append((ob.name, u, ad.action.as_pointer(), slot.identifier if slot is not None else None))
    out = {}
    for _n, u, ap, ident in sorted(users, key=lambda t: t[0]):
        out.setdefault((ap, ident), u)
    if fc is not None:
        fc["act_owner"] = out
    return out


def _slots_played(x, action) -> set:
    """The slots of the action that x plays: with its action, its NLA strips (meta strips at any depth), its action constraints
    and its bones'. One that only holds the action (a custom property, an open editor) plays none, as in Blender's own list."""
    ad, pose = getattr(x, "animation_data", None), getattr(x, "pose", None)
    ps = [] if ad is None else [ad, *(st for t in ad.nla_tracks for st in t.strips)]
    for c in (x, *(pose.bones if pose is not None else ())):
        ps += [k for k in getattr(c, "constraints", ()) if k.type == "ACTION"]
    for p in ps:
        ps += getattr(p, "strips", ())      # (the loop goes on into these)
    return {getattr(s, "handle", 0) for p in ps if p.action == action and (s := getattr(p, "action_slot", p)) is not None}      # (4.2: no slots)


def slot_players(action, slot) -> int:
    """How many datablocks play this slot of the action. Never slot.users(): Blender still lists a deleted material's node
    tree there, and touching that crashes (#899). Counted from the datablocks that exist, once a recorder frame. A user that
    plays no slot we can see counts for none: in doubt the keys are recorded, twice rather than not at all. Nor does one nobody uses: a jump leaves a copied group so (#1073; a material's action has a path of its own, its coming and going is no change)."""
    fc = {} if (fc := idmap.frame_cache()) is None else fc
    if "slot_players" not in fc:
        n = fc["slot_players"] = Counter()
        for a, users in bpy.data.user_map(key_types={"ACTION"}).items():
            for b in users if a.users > 1 + bool(a.use_fake_user) else ():      # (one user: nobody asks)
                for x in filter(None, (b, getattr(b, "node_tree", None)) if b.users > bool(b.use_fake_user) or isinstance(b, bpy.types.Material) else ()):
                    n.update((a.session_uid, h) for h in _slots_played(x, a))
    return fc["slot_players"][action.session_uid, getattr(slot, "handle", 0)]


def owned_action(ob) -> dict:
    ad = ob.animation_data
    if ad is None or ad.action is None or ad.action.library is not None:
        return {}
    a = ad.action
    slot = getattr(ad, "action_slot", None)
    ident = slot.identifier if slot is not None else None
    if a.users > 1 + bool(a.use_fake_user):
        if action_owner_map().get((a.as_pointer(), ident)) != idmap.uid_of(ob):
            return {}
    au = idmap.claim(a)
    if not au:
        return {}
    return {ACT_PREFIX + au + "|" + (ident or ""): action_record(a, ident)}


def _fcurve_coll(action, ident, create: bool):
    if hasattr(action, "slots"):                       # Blender 4.4+: layered actions, a slot's channels
        from bpy_extras import anim_utils
        slot = _slot_of(action, ident)
        if slot is None:
            if not create or not ident:
                return None, None
            slot = action.slots.new(id_type=_SLOT_TYPES.get(ident[:2], "OBJECT"), name=ident[2:])
        if create:                  # by hand: 4.4 and 4.5 have no action_ensure_channelbag_for_slot (#804)
            layer = action.layers[0] if len(action.layers) else action.layers.new("Layer")
            strip = layer.strips[0] if len(layer.strips) else layer.strips.new(type="KEYFRAME")
            cb = strip.channelbag(slot, ensure=True)
        else:
            cb = anim_utils.action_get_channelbag_for_slot(action, slot)
        return (cb.fcurves if cb is not None else None), cb
    return action.fcurves, None


def write_action(key: str, rec) -> None:
    if not isinstance(rec, dict):
        return
    au, _sep, ident = key[len(ACT_PREFIX):].partition("|")
    ident = ident or None
    a = idmap.find(au)
    try:
        if a is None:
            # gone from the file (nothing used it when it was saved, a jump took it away): made again under its id
            from .loose import made_again
            a = made_again(au) or bpy.data.actions.new(rec.get("name") or "Action")
            a[idmap.UID_PROP] = au
            idmap.note(a, au)
        _ACT_CACHE.pop(a.session_uid, None)
        coll, cb = _fcurve_coll(a, ident, create=True)
        if coll is None:
            return
        want = {(r["path"], r["index"]): r for r in rec.get("fcurves") or ()}
        for fc in [f for f in coll if (f.data_path, f.array_index) not in want
                   and not f.data_path.startswith(_OWN_PATHS)]:
            coll.remove(fc)
        for r in rec.get("fcurves") or ():
            fc = coll.find(r["path"], index=r["index"])
            if fc is None:
                if cb is None:
                    fc = coll.new(r["path"], index=r["index"], action_group=r.get("group") or "")
                else:
                    fc = coll.new(r["path"], index=r["index"])
                    if r.get("group"):
                        g = cb.groups.get(r["group"]) or cb.groups.new(r["group"])
                        fc.group = g
            fc.mute = r.get("mute", False)
            fc.lock = r.get("lock", False)
            if fc.extrapolation != r.get("extrapolation", fc.extrapolation):
                fc.extrapolation = r["extrapolation"]
            if fc.color_mode != r.get("color_mode", fc.color_mode):
                fc.color_mode = r["color_mode"]
            _set_keys(fc, r)
        _ACT_CACHE.pop(a.session_uid, None)
    except Exception as e:
        refused(("action", str(e)), f"could not restore the animation {rec.get('name')}: {e}", e)


def write_anim(ob, want) -> None:
    old = getattr(ob.animation_data, "action", None)
    try:
        if want is None:
            if ob.animation_data is not None:      # animated later than this: it had none then
                ob.animation_data_clear()
            return
        ad = ob.animation_data or ob.animation_data_create()
        ref = (want.get("action") or {}).get("ref")
        act = idmap.find(ref) if ref else None
        if ad.action != act:
            ad.action = act
        _write_slot(ad, want.get("slot"))
        set_struct_values(ad, {k: v for k, v in want.items() if k not in ("action", "slot", "drivers", "nla")})
        if want.get("drivers") or len(ad.drivers):
            # #682: a channel that is keyed too follows its keys again (a modifier's or node's value is recorded, keyed or not)
            follow = any(not fc.data_path.startswith(("modifiers[", "nodes[")) for fc in ad.drivers)
            _write_drivers(ob, ad, want.get("drivers") or [])
            if follow:
                ob.update_tag(refresh={"TIME"})
        if want.get("nla") or len(ad.nla_tracks):
            _write_nla(ad, want.get("nla") or [])
    except Exception as e:
        refused(("anim", str(e)), f"could not restore which animation {ob.name} plays: {e}", e)
    finally:
        if old is not None and getattr(ob.animation_data, "action", None) != old:
            from .loose import queue_left
            queue_left(old, "actions")
