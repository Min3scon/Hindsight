"""Data adapters: what animations and drivers set on a datablock (see ADAPTERS.md)."""
from __future__ import annotations

import contextlib
import math
import bpy
from .keys import ANIMATED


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


BY_HAND: dict = {}           # session_uid of a datablock -> {(RNA path, index): what its F-curve gives there now}
STOOD: dict = {}             # session_uid -> what stood there, not played, when it was first seen at this frame (just shown again, just opened)
PLAIN = [False]              # read as if nothing stood changed by hand


@bpy.app.handlers.persistent
def frame_played(_scene, depsgraph=None) -> None:
    """Blender played what it evaluates at this frame: only a hand changes that now (what is hidden keeps the values of another frame)."""
    if depsgraph is not None and depsgraph.mode == "VIEWPORT":
        STOOD.clear()
        STOOD.update(dict.fromkeys([u.id.original.session_uid for u in depsgraph.updates], ()))


def _by_hand(idb, curves) -> dict:
    """What stands changed by hand without a key (#944): not what its F-curve gave at the frame Blender last played."""
    out, seen = {}, {}
    with contextlib.suppress(Exception):
        dg = bpy.context.view_layer.depsgraph
        if idb.evaluated_get(dg).is_evaluated:          # (what is disabled or excluded isn't played: nobody changed it)
            frame, stood = dg.scene_eval.frame_current_final, STOOD.setdefault(idb.session_uid, seen)
            for f in curves:
                p, i, c = f.data_path, f.array_index, f.evaluate(frame)
                v = idb.path_resolve(p)
                v = v if type(v) in (float, int, bool, str) else v[i]
                if type(v) is float and not math.isclose(v, c, rel_tol=1e-6, abs_tol=1e-6):
                    owner, _dot, name = p.rpartition(".")
                    r = (idb.path_resolve(owner) if owner else idb)
                    lo, hi = ((r.slider_min, r.slider_max) if hasattr(r, "slider_max") else
                              (r.bl_rna.properties[name].hard_min, r.bl_rna.properties[name].hard_max) if "[" not in name else (c, c))
                    c = min(max(c, lo), hi)             # (Blender clamps what a curve plays)
                    if not math.isclose(v, c, rel_tol=1e-6, abs_tol=1e-6):
                        if stood is seen:
                            seen[p, i] = v
                        elif (p, i) not in stood or stood[p, i] != v:
                            out[p, i] = c
    return out


def play(idb) -> None:
    """What stands changed by hand gets what its F-curve gives."""
    animated_slots(idb)
    for (p, i), c in BY_HAND.get(idb.session_uid, {}).items():
        owner, _dot, name = p.rpartition(".")
        r = idb.path_resolve(owner) if owner else idb
        v = getattr(r, name)
        if type(v) is float:
            setattr(r, name, c)
        else:
            v[i] = c


def animated_slots(idb) -> dict:
    """RNA path -> the array indices an animation, an NLA strip or a driver sets on this datablock
    (muted F-curves, groups, tracks and strips and muted or invalid drivers set nothing), not what stands changed by hand."""
    ad = getattr(idb, "animation_data", None)
    if ad is None:
        return {}
    out = driven_slots(idb)
    played = []
    alone = getattr(ad, "action_influence", 1.0) == 1.0 and not ad.use_tweak_mode       # (else nobody knows what they give)

    def add(f):
        out.setdefault(f.data_path, set()).add(int(getattr(f, "array_index", 0)))
    if ad.action is not None and getattr(ad, "action_influence", 1.0) > 0.0:
        for f in _fcurves(ad.action, getattr(ad, "action_slot", None)):
            if _live(f):
                if f.array_index not in out.get(f.data_path, ()) and not f.data_path.endswith(".outputs[0].default_value"):
                    played.append(f)        # (Value nodes: keyed.py)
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
                        alone = False
    BY_HAND.pop(idb.session_uid, None)
    if alone and played and (hand := _by_hand(idb, played)):
        BY_HAND[idb.session_uid] = hand
        for p, i in () if PLAIN[0] else hand:
            out[p].discard(i)
            if not out[p]:
                del out[p]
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


def animated_paths(idb) -> dict:
    """RNA paths an animation, an NLA strip or a driver sets on this datablock -> which items of them.
    Their values change with the frame, not with the user (Tier 4 records the animation itself)."""
    return animated_slots(idb)
