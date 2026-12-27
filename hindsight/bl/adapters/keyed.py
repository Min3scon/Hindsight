"""Data adapters: whose the number of a keyed Value or RGB node is, the person's or the curve's (#912, see ADAPTERS.md)."""
from __future__ import annotations

import contextlib

import bpy
from .. import guard, idmap
from .drivers import _fcurves, _live
from .keys import ACT_PREFIX, LMAT_PREFIX, LWORLD_PREFIX, MAT_PREFIX, NG_PREFIX, WORLD_PREFIX
from .materials import _set_socket, _socket_value

_FRAME = [None]         # the frame the timer saw last
_NOTED: dict = {}       # node tree -> what its curves played when its recorded numbers were set
_WHOLE: list = []       # Global: the end of the whole slider this jump leaves, its last step if the jump goes there
_TOUCHED: dict = {}     # (datablock, key) of such a tree -> the state
_LEFT: dict = {}        # history (0: Global) -> the last step and the frame when the slider left the end (None: of the one that jumps)
_OWN: dict = {}         # (values of a state, key) -> the record with played numbers, the numbers the steps hold instead
_END: dict = {}         # node tree -> the last step and the frame, its keyed numbers when the slider left the end, its (datablock, key), the state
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
    now = (ad.action.session_uid, getattr(ad, "action_slot_handle", 0), curves)
    was, _NOTED[nt.session_uid] = _NOTED.get(nt.session_uid), now
    return was != now


def _number(rec, name):
    return ((rec.get("tree") or {}).get("node") or {}).get(name, {}).get("out")


def _with_numbers(rec, nums) -> dict:
    """A copy of the record with these numbers: the old one may be in a recorded step."""
    node = rec["tree"]["node"]
    return {**rec, "tree": {**rec["tree"], "node": {**node, **{n: {**node[n], "out": v} for n, v in nums.items()}}}}


def _take(vals, k, nums) -> None:
    """The record takes these numbers; what the steps hold is kept for the next step (own_numbers)."""
    a, (rec, own) = vals[k], _OWN.get((id(vals), k), (None, {}))
    vals[k] = _with_numbers(a, nums)
    _OWN[id(vals), k] = vals[k], {**{n: _number(a, n) for n in nums}, **(own if rec is a else {})}


@guard.guarded("keyed")
def own_numbers(vals, changes) -> None:
    """What a step holds from before it: the number of the step before, not what the curve played since (unless that number was typed again)."""
    for k, (a, b) in changes.items():
        rec, own = _OWN.get((id(vals), k), (None, {}))
        if own and rec is a:
            changes[k] = (_with_numbers(a, {n: v for n, v in own.items() if not isinstance(b, dict) or _number(b, n) != v}), b)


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
def take_curves(idb, vals, new) -> bool:
    """#912: a keyed number that changed is the curve's only if it equals the curve now and the frame, the action or the
    curve changed since the recorded one was set: the record takes it. Else it is the person's; so is the recorded number
    typed again after Blender played another one: the record takes the played one. -> did it take one?"""
    took = False
    for k, b in new.items():
        a = vals.get(k)
        if a is b or not isinstance(b, dict) or (nt := tree_of(k[1])) is None:
            continue
        curves, noted = _curves(nt), nt.session_uid in _NOTED
        if any(v != _number(b, n) for n, v in _live_numbers(nt, curves).items()) or not _note(nt, curves):
            continue            # (kept from before the frame changed, or nothing changed)
        played = noted and isinstance(idb, bpy.types.Object) and idb.visible_get()
        nums = {n: v for n, v in curves.items() if isinstance(a, dict) and _number(a, n) not in (None, v)
                and (_number(b, n) == v or played and _number(b, n) == _number(a, n) and None not in (v if isinstance(v, list) else ()))}
        if nums:
            _take(vals, k, nums)
            took = True
    return took


def look() -> None:
    """The timer: a new frame is a change for what is noted, also frame 1, 5 and 1 again."""
    _WHOLE.clear()      # (a jump that failed left them; one never runs over a tick)
    _TOUCHED.clear()
    if (frame := bpy.context.scene.frame_current_final) != _FRAME[0]:
        _FRAME[0] = frame
        _LEFT.clear()       # (else a number typed at the end is lost: Blender played another one since)
        _NOTED.update(dict.fromkeys(_NOTED))


def leave(h) -> None:
    """A jump of this history starts."""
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
    for k in list(st.values) if every else [(a, t + i) for a in keys for i in ids for t in _TREES]:
        if k not in st.values or not k[1].startswith(_TREES):
            continue
        nt = tree_of(k[1])
        written = k[1].rpartition(":")[2] in ids or nt is not None and idmap.uid_of(nt.animation_data.action) in ids
        if hidden or written:
            _TOUCHED[uid, k] = st
            if nt is not None and not written and isinstance(rec := st.values[k], dict):    # (typed while hidden, it is in no step: it stays)
                st.values[k] = _with_numbers(rec, {n: v for n, v in _live_numbers(nt, _curves(nt)).items() if _number(rec, n) is not None})
            if nt is not None and (end := _LEFT[None]) and _END.get(nt.session_uid, (0,))[0] is not end:
                _END[nt.session_uid] = (end, _live_numbers(nt, _curves(nt)), (uid, k), st)


def arrive() -> None:
    """Global: at the end a tree this jump did not cross shows its numbers of the end again too (not one typed on since)."""
    if _WHOLE and (now := _end(None)):
        for end, nums, k, st in _END.values():
            if end == now and (nt := tree_of(k[1][1])) is not None and isinstance(rec := st.values.get(k[1]), dict):
                if all(_number(rec, n) == v for n, v in _live_numbers(nt, nums.keys() & nt.nodes.keys()).items()):
                    _TOUCHED.setdefault(k, st)


def settle_curves(vals, k, nt, h) -> None:
    """The end of a jump, after Blender played the keyframes: the number back that was there (at the end of the slider) or
    the recorded one, and the record takes it."""
    nums, curves = {}, _curves(nt)
    end, kept = _END.get(nt.session_uid, (None, None))[:2]
    if end is None or end != _end(h):
        kept = {}
    for n in curves.keys() | kept.keys() if isinstance(vals[k], dict) else ():     # (a node made again: Blender has its curve off)
        want, sock = _number(vals[k], n), nt.nodes[n].outputs[0]
        if want is not None:
            if _socket_value(sock) != (want := kept.get(n, want)):
                _set_socket(sock, want)
            nums[n] = _socket_value(sock)
    if nums:
        _take(vals, k, nums)
    _note(nt, curves)
