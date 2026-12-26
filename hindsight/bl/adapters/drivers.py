"""Data adapters: what animations and drivers set on a datablock (see ADAPTERS.md)."""
from __future__ import annotations

import contextlib

import bpy
from .keys import ANIMATED, Evaluated


def _fcurves(action, slot) -> list:
    if action is None:
        return []
    with contextlib.suppress(Exception):
        from bpy_extras import anim_utils
        cb = anim_utils.action_get_channelbag_for_slot(action, slot)
        if cb is not None:
            return list(cb.fcurves)
        return []
    try:                                                    # Blender 4.x: legacy actions
        return list(action.fcurves)
    except Exception:
        return []


def _live(f) -> bool:
    """An F-curve that sets its property: not muted, not in a muted group."""
    if getattr(f, "mute", False):
        return False
    g = getattr(f, "group", None)
    return not (g is not None and getattr(g, "mute", False))


def driven_slots(idb) -> dict:
    """RNA path -> the array indices a driver sets on this datablock (a muted or invalid driver sets nothing)."""
    out = {}
    for f in getattr(getattr(idb, "animation_data", None), "drivers", ()):
        drv = getattr(f, "driver", None)
        if _live(f) and getattr(f, "is_valid", True) and (drv is None or getattr(drv, "is_valid", True)):
            out.setdefault(f.data_path, set()).add(int(getattr(f, "array_index", 0)))
    return out


_DRIVEN_OF: dict = {}        # a cache and its key -> what drivers set on the datablock when its record was read


def kept(cache: dict, k, *idbs):
    """The kept record, unless drivers set other values of `idbs` now than when it was read: 4.2 tells nobody that one is
    removed."""
    now = [driven_slots(x) for x in idbs]
    if _DRIVEN_OF.get((id(cache), k), now) != now:
        cache.pop(k, None)
    _DRIVEN_OF[id(cache), k] = now
    return cache.get(k)


def without_driven(v, idx):
    """A value without what a driver sets: those items as ANIMATED, or ANIMATED where that is all of it."""
    if idx and isinstance(v, list) and not idx.issuperset(range(len(v))):
        return [ANIMATED if i in idx else x for i, x in enumerate(v)]
    return ANIMATED if idx else v


def with_current(v, cur):
    """A recorded value to write: what is ANIMATED in it stays what it is now."""
    if v == ANIMATED:
        return cur
    if isinstance(v, dict) and isinstance(cur, dict):
        return {k: with_current(x, cur.get(k, x)) for k, x in v.items()}
    if isinstance(v, list) and isinstance(cur, list) and len(v) == len(cur):
        return list(map(with_current, v, cur))
    return [c if x == ANIMATED else x for x, c in zip(v, cur)] if isinstance(v, list) and ANIMATED in v else v


def animated_slots(idb) -> dict:
    """RNA path -> the array indices an animation, an NLA strip or a driver sets on this datablock
    (muted F-curves, groups, tracks and strips and muted or invalid drivers set nothing)."""
    ad = getattr(idb, "animation_data", None)
    if ad is None:
        return {}
    out = driven_slots(idb)

    def add(f):
        out.setdefault(f.data_path, set()).add(int(getattr(f, "array_index", 0)))
    if ad.action is not None and getattr(ad, "action_influence", 1.0) > 0.0:
        for f in _fcurves(ad.action, getattr(ad, "action_slot", None)):
            if _live(f):
                add(f)
    if getattr(ad, "use_nla", True):
        for track in ad.nla_tracks:
            if getattr(track, "mute", False):
                continue
            for strip in track.strips:
                if getattr(strip, "mute", False):
                    continue
                for f in _fcurves(strip.action, getattr(strip, "action_slot", None)):
                    if _live(f):
                        add(f)
    return out


def driven_sockets(nt, anim) -> dict:
    """The sockets a driver sets, by pointer -> which items: a path can name a socket by number or by name. A list with
    only some items keyed counts too (what is keyed whole is not in here)."""
    out = {}
    driven = driven_slots(nt)
    for p, idx in anim.items():
        if p.endswith(".default_value"):
            with contextlib.suppress(Exception):        # its node or socket is gone, or one keyed number
                sock = nt.path_resolve(p.rpartition(".")[0])
                if p in driven or len(sock.default_value) > len(idx):
                    out.setdefault(sock.as_pointer(), set()).update(idx)
    return out


def playing(idb) -> dict:
    """RNA path -> the F-curves of the playing action that set it."""
    ad, out = idb.animation_data, {}
    for f in _fcurves(ad.action, getattr(ad, "action_slot", None)) if ad.action is not None else ():
        if _live(f):
            out.setdefault(f.data_path, []).append(f)
    return out


_WROTE: dict = {}       # node tree -> how often Blender's animation has run over it, the action and slot it plays
_SEEN: dict = {}        # node tree, path, item -> (how often, the number) when it was read last, was it Blender's?


def wrote(depsgraph, frame=False) -> None:
    """#912: Blender's animation ran over the node trees of this update: at a new frame, with an action that
    changed, or with another action."""
    ids = [u.id.original for u in depsgraph.updates]
    ran = frame or any(isinstance(x, bpy.types.Action) for x in ids)
    for x in ids:
        if isinstance(x, bpy.types.NodeTree) and (ad := x.animation_data):
            n, was = _WROTE.get(x.session_uid, (0, None))
            plays = ad.action and (ad.action.session_uid, getattr(ad, "action_slot_handle", 0))
            if ran or plays != was:
                _WROTE[x.session_uid] = n + 1, plays


def evaluated(nt, path, curves, v):
    """#912: v (a value now) with the numbers Blender's keyframes wrote marked: a number is theirs only if they ran since it was
    read last, else the person's, also when it is the curve's own.
    shortcut: the playing action only, a number an NLA strip gives counts as the person's: read the strips if that cuts steps."""
    now, out = bpy.context.scene.frame_current_final, v if isinstance(v, list) else [v]
    ran = _WROTE.get(nt.session_uid, (0,))[0]
    for f in curves:
        i = f.array_index
        if i < len(out) and type(out[i]) is float:
            k, is_now = (nt.session_uid, path, i), (ran, out[i])
            was, own = _SEEN.get(k, ((None, None), False))
            if was != is_now:
                own = was[0] != ran and f.evaluate(now) == out[i]
                _SEEN[k] = is_now, own
            if own:
                out[i] = Evaluated(out[i])
    return out if isinstance(v, list) else out[0]


def animated_paths(idb) -> dict:
    """RNA paths an animation, an NLA strip or a driver sets on this datablock -> which items of them.
    Their values change with the frame, not with the user (Tier 4 records the animation itself)."""
    return animated_slots(idb)
