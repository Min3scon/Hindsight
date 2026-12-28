"""Data adapters: whose the number of a keyed Value or RGB node is, the person's or the curve's (#912, see ADAPTERS.md)."""
from __future__ import annotations

import bisect
import contextlib
import struct

import bpy
from .. import guard, idmap
from .drivers import _fcurves, _live
from .keys import (ACT_PREFIX, ANIM_KEY, LMAT_PREFIX, LWORLD_PREFIX, MATA_PREFIX, MAT_PREFIX, NGA_PREFIX, NG_PREFIX,
                   WORLDP_PREFIX, WORLD_PREFIX)
from .materials import _set_socket, _socket_value, material_changed

_FRAME = [None]         # the frame the timer saw last
_IDLE: set = set()      # node groups Blender doesn't play as a jump starts: it tells nobody of a number typed there, and no jump may write over it
_NOTED: dict = {}       # node tree -> what its curves played when its recorded numbers were set
_WHOLE: list = []       # Global: the end of the whole slider this jump leaves, its last step if the jump goes there
_TOUCHED: dict = {}     # (datablock, key) of such a tree -> the state
_LEFT: dict = {}        # history (0: Global) -> the last step and the frame when the slider left the end (None: of the one that jumps)
_OWN: dict = {}         # (the owner's uid, key) -> the record with played numbers, the numbers the steps hold instead
_END: dict = {}         # the tree's recorded id (Blender's own is another one when the slider made it again) -> the last step and the frame, its keyed numbers when the slider left the end, its (datablock, key), the state
_TYPED: set = set()     # (node tree, node) whose number was the person's when take_curves looked last
_SEEN: dict = {}        # (the owner's uid, key) of such a tree -> its record take_curves looked at last
_TREES = (MAT_PREFIX, NG_PREFIX, LMAT_PREFIX, WORLD_PREFIX, LWORLD_PREFIX)


def tree_of(path: str):
    """The node tree a recorded value holds, if an action plays on it."""
    x = idmap.find(path.rpartition(":")[2]) if path.startswith(_TREES) else None
    nt = x if isinstance(x, bpy.types.NodeTree) else getattr(x, "node_tree", None)
    return nt if getattr(getattr(nt, "animation_data", None), "action", None) is not None else None


def _anim(vals, k, nt=None):
    """What is recorded of how a tree plays its animation (nt: of its action), a node group's or a world's inside one value."""
    uid, p = k[1].rpartition(":")[2], ANIM_KEY
    if nt is not None:
        ad = nt.animation_data
        p = f"{ACT_PREFIX}{idmap.uid_of(ad.action)}|{getattr(getattr(ad, 'action_slot', None), 'identifier', '')}"
    for q in (NGA_PREFIX, WORLDP_PREFIX):
        if isinstance(v := vals.get((k[0], q + uid)), dict):
            return (v if q == NGA_PREFIX else v.get("tree_anim", {})).get(p)      # (4.2: a world without a tree)
    return vals.get((k[0], f"{MATA_PREFIX}{uid}|{p}" if nt is None else p))


def _curves(nt) -> dict:
    """Keyed Value and RGB node -> the number its curves give now (a strip's number stays the person's)."""
    at, frame = {}, bpy.context.scene.frame_current_final
    for f in _fcurves(nt.animation_data.action, getattr(nt.animation_data, "action_slot", None)):
        if _live(f) and f.data_path.endswith(".outputs[0].default_value"):
            at.setdefault(f.data_path, {})[f.array_index] = f.evaluate(frame)
    return _shown(nt, at)


def _shown(nt, at) -> dict:
    """RNA path -> channel -> number, as node -> the number Blender gives it (None: not known)."""
    out = {}
    for p, v in at.items():
        with contextlib.suppress(Exception):        # (its node is gone)
            n = nt.path_resolve(p.removesuffix(".outputs[0].default_value"))
            if n.bl_idname in ("ShaderNodeValue", "ShaderNodeRGB"):
                r = n.outputs[0].bl_rna.properties["default_value"]     # (Blender clamps what a curve plays)
                v = {i: min(max(x, r.hard_min), r.hard_max) for i, x in v.items()}
                out[n.name] = v.get(0) if n.bl_idname == "ShaderNodeValue" else [v.get(i) for i in range(4)]
    return out


def _note(nt, curves) -> bool:
    """Note what plays now. -> was it something else when the recorded numbers were set?"""
    ad = nt.animation_data
    now = (ad.action.session_uid, getattr(ad, "action_slot_handle", 0), curves)
    was, _NOTED[nt.session_uid] = _NOTED.get(nt.session_uid), now
    return was != now


def _number(rec, name):
    return ((rec.get("tree") or {}).get("node") or {}).get(name, {}).get("out")


def _with_numbers(rec, nums, curve=False) -> dict:
    """A copy of the record with these numbers: the old one may be in a recorded step. curve: marked as the curve's: a jump
    there shows what Blender plays, this number only if no curve plays any more."""
    node = rec["tree"]["node"]
    new = {n: {**{x: y for x, y in node[n].items() if x != "curve"}, "out": v, **({"curve": True} if curve else {})} for n, v in nums.items()}
    return {**rec, "tree": {**rec["tree"], "node": {**node, **new}}}


def _marked(rec) -> dict:
    """Node -> its number, where the record says it is the curve's."""
    node = (rec.get("tree") or {}).get("node") if isinstance(rec, dict) else None
    return {n: x.get("out") for n, x in (node or {}).items() if isinstance(x, dict) and "curve" in x}


def _filled(v, rec):
    """A curve's number, what it doesn't give (a channel without a curve) from the recorded one."""
    if isinstance(v, list) and isinstance(rec, list):
        return [y if x is None else x for x, y in zip(v, rec)]
    return rec if v is None else v


def _take(uid, vals, k, nums) -> None:
    """The record takes these numbers; what the steps hold is kept for the next step (own_numbers)."""
    a, (rec, own) = vals[k], _OWN.get((uid, k), (None, {}))
    vals[k] = _with_numbers(a, nums)
    _OWN[uid, k] = vals[k], {**{n: _number(a, n) for n in nums}, **(own if rec is a else {})}


@guard.guarded("keyed")
def own_numbers(uid, vals, changes, new) -> None:
    """What a step holds from before it: the number of the step before, not what the curve played since (unless that number was typed again).
    A step that gives the tree another action, or takes it, holds the number too: no curve plays it on the other side."""
    changes.update({k: (vals[k], new[k]) for k in (new if changes else ())
                    if k[1].startswith(_TREES) and k in vals and k not in changes and _anim(vals, k) != _anim(new, k)})
    for k, (a, b) in changes.items():
        rec, own = _OWN.get((uid, k), (None, {}))
        if own and rec is a:
            changes[k] = (_with_numbers(a, {n: v for n, v in own.items() if not isinstance(b, dict) or _number(b, n) != v}), b)


def _at(r, x):
    """What a recorded curve gives at a frame, None if it isn't plain (Blender's own sum: evaluate_fcurve)."""
    xs, ys, n = r["co"][::2], r["co"][1::2], len(r["co"]) // 2
    i = bisect.bisect_right(xs, x) - 1
    if not n or not 0 <= i < n - 1 and r.get("extrapolation") != "CONSTANT" and x != xs[-1]:
        return None
    kind = r["interpolation"][i] if 0 <= i < n - 1 else 0
    if kind == 0 or xs[i] == x:
        return ys[max(i, 0)]
    x0, y0, x3, y3 = xs[i], ys[i], xs[i + 1], ys[i + 1]
    if kind == 1:
        return y0 + (y3 - y0) * (x - x0) / (x3 - x0)
    if kind != 2:
        return None
    (hx, hy), (gx, gy) = r["handle_right"][2 * i:2 * i + 2], r["handle_left"][2 * i + 2:2 * i + 4]
    p, q = (min(1, (x3 - x0) / abs(d)) if d else 1 for d in (hx - x0, x3 - gx))      # (Blender shortens handles that cross)
    x1, y1, x2, y2 = x0 + p * (hx - x0), y0 + p * (hy - y0), x3 - q * (x3 - gx), y3 - q * (y3 - gy)
    lo, hi = 0.0, 1.0
    for _ in range(40):
        t = (lo + hi) / 2
        s = 1 - t
        if s * s * s * x0 + 3 * s * s * t * x1 + 3 * s * t * t * x2 + t * t * t * x3 < x:
            lo = t
        else:
            hi = t
    return s * s * s * y0 + 3 * s * s * t * y1 + 3 * s * t * t * y2 + t * t * t * y3


def _old(nt, rec) -> dict:
    """Keyed node -> the number its recorded curves give at this frame, by our own sum: right to about 0.00002."""
    at, frame = {}, bpy.context.scene.frame_current_final
    for r in rec.get("fcurves") or ():
        if r["path"].endswith(".outputs[0].default_value") and r.get("interpolation") and not r.get("mute"):
            chans = at.setdefault(r["path"], {})
            if (v := _at(r, frame)) is not None:
                chans[r["index"]] = struct.unpack("f", struct.pack("f", v))[0]
    return _shown(nt, at)


def _near(v, w) -> bool:
    if isinstance(v, list) and isinstance(w, list):
        return len(v) == len(w) and all(map(_near, v, w))
    return isinstance(v, float) and isinstance(w, float) and abs(v - w) <= 1e-4 * max(1, abs(v))


def _live_numbers(nt, curves) -> dict:
    return {n: _socket_value(nt.nodes[n].outputs[0]) for n in curves}


def _end(h):
    """The last step and the frame, where the slider is at the end (in Global the whole slider, not this history)."""
    step = _WHOLE[1] if _WHOLE else h.entries[-1] if h and h.entries and h.cursor == len(h.entries) else None
    return None if step is None else (step, bpy.context.scene.frame_current_final)


def whole(groups, old: int, new: int) -> None:
    """A jump in Global starts."""
    _WHOLE[:] = [groups[-1][-1] if groups and at >= len(groups) else None for at in (new, old)]
    _WHOLE[:] = [_end(None), _WHOLE[0]]


@guard.guarded("keyed")       # (an error here must not cost the person's step)
def take_curves(idb, uid, vals, new) -> bool:
    """#912: a keyed number that changed is the curve's only if it equals the curve now and the frame, the action or the
    curve changed since the recorded one was set: the record takes it. Else it is the person's; so is the recorded number
    typed again after Blender played another one: the record takes the played one. -> did it take one?"""
    took = False
    for k, b in new.items():
        if not k[1].startswith(_TREES) or (a := vals.get(k)) is b or not isinstance(b, dict):
            continue
        if marked := _marked(a):        # (its action is gone, no jump took the marks off: they are no change)
            a = vals[k] = _with_numbers(a, marked)
            took = True
        if _SEEN.get((uid, k)) is b:
            continue            # (a record looked at is made again only when its tree changed)
        _SEEN[uid, k] = b
        if (nt := tree_of(k[1])) is None or not isinstance(_anim(new, k, nt), dict):
            continue            # (an action two trees play is recorded nowhere, nobody can say what it played before: the number is the person's)
        curves, noted = _curves(nt), nt.session_uid in _NOTED
        live = _live_numbers(nt, curves)
        _TYPED.update((nt.session_uid, n) for n, v in live.items() if v != curves[n])
        if any(v != _number(b, n) for n, v in live.items()) or not _note(nt, curves):
            continue            # (kept from before the frame changed, or nothing changed)
        if (was := _anim(vals, k, nt)) != _anim(new, k, nt):       # typed and keyed in one go, or the curve changed: before it the old curve played
            if isinstance(was, dict) and isinstance(a, dict):
                nums = {n: _filled(v, _number(a, n)) for n, v in _old(nt, was).items()
                        if (nt.session_uid, n) not in _TYPED and isinstance(_number(a, n), (float, list))}
                if nums:        # (our sum's last digits are no change)
                    vals[k] = _with_numbers(a, {n: _number(b, n) if _near(v, _number(b, n)) else v for n, v in nums.items()}, curve=True)
                    took = True
            _TYPED.difference_update([(nt.session_uid, n) for n in curves])
            continue
        played = noted and isinstance(idb, bpy.types.Object) and idb.visible_get()
        nums = {n: v for n, v in curves.items() if isinstance(a, dict) and _number(a, n) not in (None, v)
                and (_number(b, n) == v or played and _number(b, n) == _number(a, n) and None not in (v if isinstance(v, list) else ()))}
        if nums:
            _take(uid, vals, k, nums)
            took = True
    return took


def look() -> None:
    """The timer: a new frame is a change for what is noted, also frame 1, 5 and 1 again."""
    _WHOLE.clear()      # (a jump that failed left them; one never runs over a tick)
    _TOUCHED.clear()
    _LEFT.pop(None, None)
    if (frame := bpy.context.scene.frame_current_final) != _FRAME[0]:
        _FRAME[0] = frame
        _LEFT.clear()       # (else a number typed at the end is lost: Blender played another one since)
        _NOTED.update(dict.fromkeys(_NOTED))


def leave(h) -> None:
    """A jump of this history starts."""
    if None not in _LEFT:       # (the first one of this jump)
        dg = bpy.context.view_layer.depsgraph
        _IDLE.clear()
        _IDLE.update(g.session_uid for g in bpy.data.node_groups if g.animation_data and not (dg and g.evaluated_get(dg).is_evaluated))
    uid, end = (0, _WHOLE[0]) if _WHOLE else (h.uid, _end(h))
    if end is not None:
        _LEFT[uid] = end
    _LEFT[None] = _LEFT.get(uid)


def touch(idb, uid, st, keys) -> None:
    """The jump is about to write these values: note the trees Blender plays for it (written, their action written, or of a
    hidden object that may be shown) and their numbers as they are now: the end of the slider shows them again."""
    ids = {p.partition(":")[2].partition("|")[0] for ps in keys.values() for p in ps if ":" in p}
    hidden = isinstance(idb, bpy.types.Object) and not idb.visible_get()
    if None not in _LEFT or not (ids or hidden):
        return
    every = hidden or any(p.startswith(ACT_PREFIX) for ps in keys.values() for p in ps)     # (1,000 slots: only what is written)
    gone = {(a, p) for a, ps in keys.items() for p in ps if p.startswith(_TREES)} - st.values.keys()      # (its record goes to another owner: holders)
    for k in [*st.values, *gone] if every else [(a, t + i) for a in keys for i in ids for t in _TREES]:
        if k not in st.values and k not in gone or not k[1].startswith(_TREES):
            continue
        nt = tree_of(k[1])
        written = k[1].rpartition(":")[2] in ids or nt is not None and idmap.uid_of(nt.animation_data.action) in ids
        if hidden or written:
            _TOUCHED[uid, k] = st
            if nt is not None and not written and isinstance(rec := st.values.get(k), dict):    # (typed while hidden, it is in no step: it stays)
                st.values[k] = _with_numbers(rec, {n: v for n, v in _live_numbers(nt, _curves(nt)).items() if _number(rec, n) is not None})
            if nt is not None and (end := _LEFT[None]) and _END.get(own := k[1].rpartition(":")[2], (0,))[0] is not end:
                _END[own] = (end, _live_numbers(nt, _curves(nt)), (uid, k), st)


def holders(uid, k, st, states) -> list:
    """(owner, its values, key) that record this tree after the jump: an unused one is in the scene's record, in the object's
    when a mesh that uses it came back."""
    keys = [(a, t + k[1].rpartition(":")[2]) for a in ("object", "scene") for t in _TREES]
    return [(uid, st.values, k)] if k in st.values else [(u, s.values, j) for u, s in states.items() for j in keys if j in (s.values or ())]


def arrive() -> None:
    """Global: at the end a tree this jump did not cross shows its numbers of the end again too (not one typed on since)."""
    if _WHOLE and (now := _end(None)):
        for end, nums, k, st in _END.values():
            if end == now and (nt := tree_of(k[1][1])) is not None and isinstance(rec := st.values.get(k[1]), dict):
                if all(_number(rec, n) == v for n, v in _live_numbers(nt, nums.keys() & nt.nodes.keys()).items()):
                    _TOUCHED.setdefault(k, st)


def settle_curves(uid, vals, k, nt, h) -> None:
    """The end of a jump, after Blender played the keyframes: the number back that was there (at the end of the slider) or
    the recorded one, and the record takes it."""
    nums, curves = {}, _curves(nt)
    end, kept = _END.get(k[1].rpartition(":")[2], (None, None))[:2]
    if end is None or end != _end(h):
        kept = {}
    if marked := {n: _filled(curves[n], v) for n, v in _marked(vals[k]).items() if n in curves}:
        vals[k] = _with_numbers(vals[k], marked)        # the curve's: what Blender plays, not our sum
    for n in curves.keys() | kept.keys() if isinstance(vals[k], dict) else ():     # (a node made again: Blender has its curve off)
        want, sock = _number(vals[k], n), nt.nodes[n].outputs[0]
        if want is not None:
            if _socket_value(sock) != (want := kept.get(n, want)):
                _set_socket(sock, want)
            nums[n] = _socket_value(sock)
    if nums:
        _take(uid, vals, k, nums)
    _note(nt, curves)
    material_changed(nt)        # (Blender played it inside the jump and told nobody: its kept record is older)
