"""Data adapters: node groups, their sockets and panels (see ADAPTERS.md)."""
from __future__ import annotations

import bpy
from .. import idmap, log
from .core import _UI_PROPS, _note_ref, same, set_struct_values, struct_values
from .idprops import anim_of, id_props, write_id_props
from .keys import (
    META_PREFIX, NGA_PREFIX, NG_PREFIX, _EXT_CACHE, _EXT_DEPS, _EXT_GROUPS, _MAT_CACHE)
from .materials import _MAT_OWNER_OF, capture_tree, group_owner_map, groups_of, write_tree


_IFACE_SKIP = frozenset(_UI_PROPS | {"name", "socket_type", "select", "bl_socket_idname", "identifier",
                                     "item_type", "in_out", "index", "position", "parent", "is_panel_toggle"})


def interface_items(ng) -> list:
    iface = getattr(ng, "interface", None)
    if iface is None:
        return []
    rows = []
    for it in iface.items_tree:
        p = it.parent
        p = p.index if p is not None else -1        # the row of the panel it is in; -1: in none
        if it.item_type == "SOCKET":
            rows.append(["SOCKET", it.in_out, it.name, it.socket_type, it.identifier,
                         struct_values(it, _IFACE_SKIP)] + ([p] if p >= 0 else []))
        else:
            rows.append(["PANEL", "", it.name, "", "", struct_values(it, _IFACE_SKIP), p])
    return rows


def _sock_no(ident: str) -> int:
    return int(ident[7:]) if ident.startswith("Socket_") and ident[7:].isdigit() else -1


def _socket_again(iface, r):
    """A recorded socket made again, under its own identifier where it can be: nodes, links and modifiers name it by
    that. Blender only counts up, so a lower number is made and removed until it is this one's turn (#253)."""
    n = _sock_no(r[4])
    while True:
        it = iface.new_socket(r[2], in_out=r[1], socket_type=r[3])
        if n > 9999 or not 0 <= _sock_no(it.identifier) < n:
            return it
        iface.remove(it)


def group_record(ng, owner=None) -> dict:
    k = ng.session_uid
    if owner is not None:
        _MAT_OWNER_OF[k] = owner
    rec = _MAT_CACHE.get(k)
    if rec is None:
        rec = _MAT_CACHE[k] = {"tree": capture_tree(ng), "iface": interface_items(ng), "props": id_props(ng)}
    else:
        # #256: its custom and add-on properties (a group made again gets them back). Read each time: changing one
        # need not say the tree changed. The record is the same object while they are the same.
        p = id_props(ng)
        if p != rec.get("props"):
            rec = _MAT_CACHE[k] = {**rec, "props": p}
    return rec


_FIVE = bpy.app.version >= (5, 0, 0)     # a datablock keeps add-on properties apart from custom ones
_SEEN: dict = {}             # node group session_uid -> what look_at_groups found last


def look_at_groups() -> None:
    """Once per frame: what of a node group can change without the depsgraph saying so (#256: its name, fake user and
    properties; its animation; who records it). The objects using one that changed are read again, all others keep
    their values."""
    fc = idmap.frame_cache()
    if fc is not None:
        if "ng_seen" in fc:
            return
        fc["ng_seen"] = True
    now, owners = {}, None
    for g in bpy.data.node_groups:
        if g.library is None:
            shared = g.users > 1 + g.use_fake_user
            if shared and owners is None:
                owners = group_owner_map()
            own = None
            for k in g.keys():
                if k != idmap.UID_PROP:
                    own = id_props(g)
                    break
            else:
                if g.asset_data is not None or (_FIVE and g.bl_system_properties_get() is not None):
                    own = id_props(g)
            now[g.session_uid] = (g.users, g.use_fake_user, owners.get(g.as_pointer()) if shared else None, g.name, own,
                                  None if g.animation_data is None else anim_of(g))
    if now == _SEEN:
        return
    if now.keys() != _SEEN.keys() or any(v[0] != _SEEN[k][0] for k, v in now.items()):
        _EXT_GROUPS.clear()                 # made, removed, or used somewhere else: whose it is may be new
    else:
        for k, v in now.items():
            if v != _SEEN[k]:
                _forget_users(k)
    _SEEN.clear()
    _SEEN.update(now)


def _forget_users(sid) -> None:
    for o in _EXT_DEPS.pop(sid, ()):
        _EXT_CACHE.pop(o, None)
        _EXT_GROUPS.pop(o, None)


def groups_written() -> None:
    """A jump wrote values: node groups are looked at again in the same frame."""
    fc = idmap.frame_cache()
    if fc is not None:
        fc.pop("ng_seen", None)


def as_older(o, v):
    """The group record v in the form o has: v itself, or a copy without what a build from before #253, #256 left out."""
    if not isinstance(v, dict) or not isinstance(o, dict):
        return v
    older = any(r[0] == "PANEL" and len(r) < 7 for r in o.get("iface") or ())
    if not older and "props" in o:
        return v
    w = {**v, "iface": [r[:6] for r in v.get("iface") or ()]} if older else dict(v)
    if "props" not in o:
        w.pop("props", None)
    return w


def as_now(old: dict, new: dict) -> dict:
    """What of new says the same as old, which a build from before #253 and #256 recorded: that one left out a group's
    properties, which panel its rows are in, and what making it again needs."""
    out = {}
    for k, v in new.items():
        if k in old and old[k] == v:
            continue
        aid, p = k
        if p.startswith(NG_PREFIX):
            w = as_older(old.get(k), v)
            if w is not v and same(old[k], w):
                out[k] = v
        elif p.startswith(META_PREFIX) and k not in old and (aid, NG_PREFIX + p[len(META_PREFIX):]) in old:
            out[k] = v
    return out


def owned_groups(ob) -> dict:
    groups = groups_of(ob)
    if not groups:
        return {}
    uid = idmap.uid_of(ob)
    owners = None
    out = {}
    for g in groups:
        if g.users > 1 + bool(g.use_fake_user):
            if owners is None:
                owners = group_owner_map()
            if owners.get(g.as_pointer()) != uid:
                continue
        gu = idmap.claim(g)
        if gu:
            try:
                out[NG_PREFIX + gu] = group_record(g, uid)
                out[NGA_PREFIX + gu] = anim_of(g)            # D146: always there (None without animation)
                out[META_PREFIX + gu] = ["ng", g.name, bool(g.use_fake_user), g.bl_idname]   # #253: made again
            except Exception:
                continue
    return out


def write_interface(ng, rows) -> None:
    iface = getattr(ng, "interface", None)
    if iface is None or not isinstance(rows, list):
        return
    want_ids = {r[4] for r in rows if r[0] == "SOCKET"}
    for it in [x for x in iface.items_tree if x.item_type == "SOCKET" and x.identifier not in want_ids]:
        iface.remove(it)
    have = {x.identifier: x for x in iface.items_tree if x.item_type == "SOCKET"}
    for r in sorted((r for r in rows if r[0] == "SOCKET" and r[4] not in have), key=lambda r: _sock_no(r[4])):
        try:
            have[r[4]] = _socket_again(iface, r)
        except Exception as e:
            log.error_once(("iface", str(e)), f"could not restore a group input or output: {e}", e)
    spare = [x for x in iface.items_tree if x.item_type == "PANEL"]
    items = []                      # each row's socket or panel
    for r in rows:
        it = have.get(r[4]) if r[0] == "SOCKET" else next((p for p in spare if p.name == r[2]), None)
        if r[0] != "SOCKET":        # panels after the sockets: they use up the same numbers
            if it is None:
                it = iface.new_panel(r[2])
            else:
                spare.remove(it)
        items.append(it)
    for p in spare:
        iface.remove(p)             # what is in it moves out
    if not any(r[0] == "PANEL" and len(r) < 7 for r in rows):     # (a record from before panels were: order left)
        _place_items(iface, rows, items)
    for r, it in zip(rows, items):
        if it is None:
            continue
        try:
            if it.name != r[2]:
                it.name = r[2]
            set_struct_values(it, r[5] or {})
        except Exception:
            pass


def _place_items(iface, rows, items) -> None:
    """Each socket and panel into its recorded panel, in the recorded order (a panel's row comes before what is in it)."""
    root = next((x.parent for x in items if x is not None and (x.parent is None or x.parent.index < 0)), None)
    for _ in range(2):              # what isn't in its panel yet takes up places: the first round moves it out
        filled: dict = {}
        for r, it in zip(rows, items):
            if it is None:
                continue
            pi = r[6] if len(r) > 6 else -1
            parent = items[pi] if pi >= 0 else root
            pos = filled.get(pi, 0)
            filled[pi] = pos + 1
            try:
                now = it.parent.index if it.parent is not None else -1
                if now != (parent.index if pi >= 0 else -1) or it.position != pos:
                    iface.move_to_parent(it, parent, pos)
            except Exception as e:
                log.error_once(("iface_place", str(e)), f"could not put a group input or panel in its place: {e}", e)


def write_groups(values: dict) -> None:
    """The recorded node groups in values. All their inputs and outputs first: a group's nodes can use another's."""
    recs = [(p[len(NG_PREFIX):], v) for p, v in values.items() if p.startswith(NG_PREFIX) and isinstance(v, dict)]
    for gu, v in recs if len(recs) > 1 else ():
        ng = idmap.find(gu)
        if ng is not None:
            try:
                write_interface(ng, v.get("iface"))
            except Exception as e:
                log.error_once(("group", str(e)), f"could not restore the node group {ng.name}: {e}", e)
    for gu, v in recs:
        write_group(gu, v)


def note_groups(ob, path: str, rec: dict) -> None:
    """#253: a node of this material or group uses a group that isn't back yet (the object that records it is written
    later): the tree at path is written again once it is."""
    nodes = ((rec.get("tree") or {}).get("node") or {}).values()
    refs = [v["ref"] for n in nodes if isinstance(v := (n.get("props") or {}).get("node_tree"), dict) and v.get("ref")]
    _note_ref(ob, path, next((r for r in refs if idmap.find(r) is None), None), None, "object", path)


def write_group(gu: str, rec) -> None:
    ng = idmap.find(gu)
    if ng is None or not isinstance(rec, dict):
        return
    _MAT_CACHE.pop(ng.session_uid, None)
    _forget_users(ng.session_uid)
    try:
        write_interface(ng, rec.get("iface"))
        if rec.get("tree"):
            write_tree(ng, rec["tree"])
        if isinstance(rec.get("props"), dict):          # #256 (a record from before it has none: left as it is)
            write_id_props(ng, rec["props"], whole=True)
    except Exception as e:
        log.error_once(("group", str(e)), f"could not restore the node group {ng.name}: {e}", e)
    _MAT_CACHE.pop(ng.session_uid, None)
