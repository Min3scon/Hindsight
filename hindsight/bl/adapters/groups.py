"""Data adapters: node groups that were deleted and come back: their snapshots (#426)."""
from __future__ import annotations

import bpy
from ...core.types import MISSING
from .. import idmap, log
from .core import note_name
from .keys import DNA_PREFIX, NG_PREFIX, SNAP_PREFIX, _MAT_CACHE
from .materials import interface_items

_GROUPS: dict = {}         # #426: uid -> the last snapshot record of a node group, deleted ones too
_GROUPS_FIRST: set = set() # ids of the node groups there were at the first read
_REMADE_GROUPS: set = set()      # ids of node groups made again from their snapshot


def groups_first(moves) -> None:
    """#426: before a jump writes anything, the node groups its place has that were deleted since are made again, with
    their sockets: whatever uses one is then written with it there, in any order. Their owner's write puts the nodes
    in. moves: (history of a scene, where it goes)."""
    want: dict = {}
    for h, cur in moves:
        fwd = cur > h.cursor
        for i in range(h.cursor, cur) if fwd else range(h.cursor - 1, cur - 1, -1):
            step = h.step(i)
            if step is None:
                break                           # the jump ends beside it too
            for r in step.records or ():
                for path, (old, new) in r.changes.items() if r.adapter == "scene" else ():
                    if path.startswith((SNAP_PREFIX, DNA_PREFIX)):
                        want[path] = new if fwd else old
                        if fwd and new is MISSING and old[0] == "node_groups":
                            _REMADE_GROUPS.add(path[len(SNAP_PREFIX):])     # deleted here: if it is there, a jump made it (also before a save)
    _groups_back({p: v for p, v in want.items() if v is not MISSING})


def _group_snapshots(out: dict, recorded=None) -> None:
    """#426: a snapshot of every node group without its nodes: its record holds those, but links and modifiers go by
    the numbers Blender gave its sockets and panels, and only Blender's own copy has them. Taken again only when a
    socket or panel is made, removed, renamed or moved."""
    from .loose import _SNAP_READ, _DNA
    for g in list(bpy.data.node_groups):
        if g.library is not None or not (u := idmap.claim(g)):
            continue
        if not _SNAP_READ[0]:
            _GROUPS_FIRST.add(u)
        try:
            rows = (_MAT_CACHE.get(g.session_uid) or {}).get("iface")
            key = [list(r[:5]) for r in (interface_items(g) if rows is None else rows)]
            rec = next((r for r in (recorded(SNAP_PREFIX + u) if recorded is not None else None, _GROUPS.get(u))
                        if isinstance(r, list) and len(r) == 6 and r[5] == key), None)
            rec = [*(rec[:3] if rec is not None else _take_group(g)), g.name, bool(g.use_fake_user), key]
        except Exception as e:
            log.error_once(("snap", "node_groups", str(e)), f"could not record {g.name}: {e}", e)
            continue
        out[SNAP_PREFIX + u] = _GROUPS[u] = rec
        did = rec[1]
        if did not in _DNA and recorded is not None and isinstance(dna := recorded(DNA_PREFIX + did), str):
            _DNA[did] = dna
        if did in _DNA:
            out[DNA_PREFIX + did] = _DNA[did]


def _take_group(g) -> list:
    """The snapshot of a copy with nothing in it that uses other data: they would be written along."""
    from .loose import _take
    stub = g.copy()
    try:
        stub.animation_data_clear()       # first: the copy shares the group's action, and nodes.clear() takes their keyframes out of it
        stub.nodes.clear()
        for k in [k for k in stub.keys() if k != idmap.UID_PROP]:
            del stub[k]
        for it in stub.interface.items_tree:
            if isinstance(getattr(it, "default_value", None), bpy.types.ID):
                it.default_value = None
        return _take("node_groups", stub, None, False)[1][:3]
    finally:
        bpy.data.node_groups.remove(stub)


def _groups_back(values: dict) -> None:
    """#360, #426: the node groups the values need that were deleted since, loaded from their snapshots before any
    tree is written (links to a group in it); write_group puts the nodes in."""
    from .loose import _recorded_loose, _load_snapshot
    want = {p[len(SNAP_PREFIX):]: v for p, v in values.items()
            if p.startswith(SNAP_PREFIX) and isinstance(v, list) and v[0] == "node_groups"}
    for p, v in values.items():
        if p.startswith(NG_PREFIX) and isinstance(v, dict):
            u = p[len(NG_PREFIX):]
            if u not in want and idmap.find(u) is None:
                want[u] = _recorded_loose(SNAP_PREFIX + u) or _GROUPS.get(u) or _in_steps(SNAP_PREFIX + u)
    for u, rec in want.items():
        if rec is None or idmap.find(u) is not None:
            continue
        try:
            g = _load_snapshot(u, rec, values, lambda k: _recorded_loose(k, str) or _in_steps(k))
            if g is None:
                continue
            idmap.note(g, u)
            g.name = rec[3]
            note_name(g, rec[3])
            g.use_fake_user = rec[4]
            _GROUPS[u] = rec
            _REMADE_GROUPS.add(u)
        except Exception as e:
            log.error_once(("snap_load", u, str(e)), f"could not make {rec[3]} again: {e}", e)


def _in_steps(key: str):
    """A snapshot, or its DNA, from the newest step of a scene that has it: on an object's own timeline no step of the
    scene is crossed, and after the file was opened again nothing else holds it (#426)."""
    from .. import runtime
    scenes = {idmap.uid_of(s) for s in bpy.data.scenes}
    for h in list(runtime.reg().histories.values()):
        for i in range(len(h.entries) - 1, -1, -1) if not scenes.isdisjoint(h.members) else ():
            for r in getattr(h.step(i), "records", None) or ():
                if r.adapter == "scene" and key in r.changes:
                    old, new = r.changes[key]
                    return old if new is MISSING else new
    return None


def first_group_snapshots(changes: dict) -> list:
    """The keys of a scene's changes that only add snapshots older files don't have, of groups that were there when
    the file was opened: no step of their own."""
    from ...core.types import MISSING
    new = [k for k, (a, b) in changes.items() if a is MISSING and k[1].startswith(SNAP_PREFIX)]
    first = [k for k in new if changes[k][1][0] == "node_groups" and k[1][len(SNAP_PREFIX):] in _GROUPS_FIRST]
    if first and len(first) == len(new):
        first += [k for k, (a, b) in changes.items() if a is MISSING and k[1].startswith(DNA_PREFIX)]
    return first


def queue_left_group(uid: str) -> None:
    """#360: a jump forward over the deletion of a group Hindsight made again takes it away again. Only such a group:
    one the user made stays, with all a record doesn't hold."""
    from . import loose
    if uid in _REMADE_GROUPS and idmap.find(uid) is not None:
        loose._LOOSE_GONE.setdefault(uid, "ng")
