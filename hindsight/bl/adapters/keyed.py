"""Data adapters: whose the number of a keyed Value or RGB node is, the person's or the curve's (#912, see ADAPTERS.md)."""
from __future__ import annotations

import contextlib

import bpy
from .. import idmap
from .drivers import _fcurves, _live
from .keys import ACT_PREFIX, ANIMATED, LMAT_PREFIX, LWORLD_PREFIX, MAT_PREFIX, NG_PREFIX, WORLD_PREFIX, _MAT_CACHE
from .materials import _TREE_MAT, _set_socket, _socket_value

_FRAME = [None]         # the frame the timer saw last
_NOTED: dict = {}       # node tree -> what its curves played when its recorded numbers were set
_BEFORE: dict = {}      # node tree this jump touches -> its keyed numbers before
_TOUCHED: dict = {}     # (datablock, key) of such a tree -> the state, did the jump write the tree?
_LEFT: dict = {}        # history -> the last step and the frame when the slider left the end (None: of the one that jumps)
_END: dict = {}         # node tree -> the last step, the frame and its keyed numbers when the slider left the end
_TREES = (MAT_PREFIX, NG_PREFIX, LMAT_PREFIX, WORLD_PREFIX, LWORLD_PREFIX)


def tree_of(path: str):
    """The node tree a recorded value holds, if an action plays on it."""
    x = idmap.find(path.rpartition(":")[2]) if path.startswith(_TREES) else None
    nt = x if isinstance(x, bpy.types.NodeTree) else getattr(x, "node_tree", None)
    return nt if getattr(getattr(nt, "animation_data", None), "action", None) is not None else None


def _curves(nt) -> dict:
    """Keyed Value and RGB node -> the number its curves give now (a strip's number stays the person's)."""
    at, frame = {}, bpy.context.scene.frame_current_final
    for f in _fcurves(nt.animation_data.action, getattr(nt.animation_data, "action_slot", None)):
        if _live(f) and f.data_path.endswith(".outputs[0].default_value"):
            at.setdefault(f.data_path, {})[f.array_index] = f.evaluate(frame)
    out = {}
    for p, v in at.items():
        with contextlib.suppress(Exception):        # (its node is gone)
            n = nt.path_resolve(p.removesuffix(".outputs[0].default_value"))
            if n.bl_idname in ("ShaderNodeValue", "ShaderNodeRGB"):
                r = n.outputs[0].bl_rna.properties["default_value"]     # (Blender clamps what a curve plays)
                v = {i: min(max(x, r.hard_min), r.hard_max) for i, x in v.items()}
                out[n.name] = v[0] if n.bl_idname == "ShaderNodeValue" else [v.get(i) for i in range(4)]
    return out


def _note(nt, curves) -> bool:
    """Note what plays now. -> was it something else when the recorded numbers were set?"""
    ad = nt.animation_data
    now = (bpy.context.scene.frame_current_final, ad.action.session_uid, getattr(ad, "action_slot_handle", 0), curves)
    was, _NOTED[nt.session_uid] = _NOTED.get(nt.session_uid), now
    return was != now


def _number(rec, name):
    return ((rec.get("tree") or {}).get("node") or {}).get(name, {}).get("out")


def _with_numbers(rec, nums) -> dict:
    """A copy of the record with these numbers: the old one may be in a recorded step."""
    node = rec["tree"]["node"]
    return {**rec, "tree": {**rec["tree"], "node": {**node, **{n: {**node[n], "out": v} for n, v in nums.items()}}}}


def _live_numbers(nt, curves) -> dict:
    return {n: _socket_value(nt.nodes[n].outputs[0]) for n in curves}


def _end(h):
    """The last step and the frame, where the slider is at the end."""
    return (h.entries[-1], bpy.context.scene.frame_current_final) if h and h.entries and h.cursor == len(h.entries) else None


def take_curves(idb, vals, new) -> bool:
    """#912: a keyed number that changed is the curve's only if it equals the curve now and the frame, the action or the
    curve changed since the recorded one was set: the record takes it. Else it is the person's; so is the recorded number
    typed again after Blender played another one: the record takes the played one. -> did it take one?"""
    took = False
    for k, b in new.items():
        a = vals.get(k)
        if a is b or not isinstance(b, dict) or (nt := tree_of(k[1])) is None:
            continue
        curves, ad, noted = _curves(nt), nt.animation_data, nt.session_uid in _NOTED
        if any(v != _number(b, n) for n, v in _live_numbers(nt, curves).items()) or not _note(nt, curves):
            continue            # (kept from before the frame changed, or nothing changed)
        played = (noted and isinstance(idb, bpy.types.Object) and idb.visible_get() and ad.action_influence == 1
                  and ad.action_blend_type == "REPLACE" and not ad.use_tweak_mode)
        nums = {n: v for n, v in curves.items() if isinstance(a, dict) and _number(a, n) not in (None, v)
                and (_number(b, n) == v or played and _number(b, n) == _number(a, n) and None not in (v if isinstance(v, list) else ()))}
        if nums:
            vals[k], took = _with_numbers(a, nums), True
    return took


def look() -> None:
    """The timer: frame 1, 5 and 1 again is a change too (what is noted holds only the frame of the last commit)."""
    _BEFORE.clear()     # (a jump that failed left them; one never runs over a tick)
    _TOUCHED.clear()
    if (frame := bpy.context.scene.frame_current) != _FRAME[0]:
        _FRAME[0] = frame
        _LEFT.clear()
        _NOTED.update(dict.fromkeys(_NOTED))


def leave(h) -> None:
    """A jump of this history starts."""
    if (end := _end(h)) is not None:
        _LEFT[h.uid] = end
    _LEFT[None] = _LEFT.get(h.uid)


def touch(idb, uid, st, keys) -> None:
    """The jump is about to write these values: note the trees Blender plays for it (written, their action written, or of a
    hidden object that may be shown) and their numbers as they are now: the end of the slider shows them again."""
    ids = {p.partition(":")[2].partition("|")[0] for ps in keys.values() for p in ps if ":" in p}
    hidden = isinstance(idb, bpy.types.Object) and not idb.visible_get()
    if None not in _LEFT or not (ids or hidden):
        return
    every = hidden or any(p.startswith(ACT_PREFIX) for ps in keys.values() for p in ps)
    for k in list(st.values) if every else [(a, t + i) for a in keys for i in ids for t in _TREES]:
        if k not in st.values or not k[1].startswith(_TREES):
            continue
        nt = tree_of(k[1])
        if hidden or k[1].rpartition(":")[2] in ids or nt is not None and idmap.uid_of(nt.animation_data.action) in ids:
            _TOUCHED.setdefault((uid, k), [st, False])[1] |= k[1] in keys.get(k[0], ())
            if nt is not None and nt.session_uid not in _BEFORE:
                nums, end, u = _live_numbers(nt, _curves(nt)), _LEFT[None], nt.session_uid
                _BEFORE[u] = nums
                if end and end[1] == bpy.context.scene.frame_current_final and _END.get(u, (0,))[0] is not end:
                    _END[u] = (end, nums)


def settle_curves(vals, k, nt, wrote, h) -> None:
    """The end of a jump, after Blender played the keyframes: the number back that was there (at the end of the slider, or
    where the jump wrote none) or the recorded one, and the record takes it."""
    nums, curves = {}, _curves(nt)
    end, kept = _END.get(nt.session_uid, (None, None))
    if end is None or end != _end(h):
        kept = {} if wrote else _BEFORE.get(nt.session_uid, {})
    for n in curves if isinstance(vals[k], dict) else ():
        want, sock = _number(vals[k], n), nt.nodes[n].outputs[0]
        if want is not None and ANIMATED not in (want if isinstance(want, list) else [want]):
            if _socket_value(sock) != (want := kept.get(n, want)):
                _set_socket(sock, want)
                _MAT_CACHE.pop(_TREE_MAT.get(nt.session_uid, nt.session_uid), None)
            nums[n] = _socket_value(sock)
    if nums:
        vals[k] = _with_numbers(vals[k], nums)
    _note(nt, curves)
