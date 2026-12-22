"""Data adapters: collection settings and the collection tree (see ADAPTERS.md)."""
from __future__ import annotations

import bpy
from .. import idmap, log
from .core import _UI_PROPS, set_struct_values, struct_values
from .idprops import _set_hidden
from .keys import COLL_NAMES, COLL_SETTINGS, _RECREATED
from .meshlists import _give_name
from .settings import _ID_SKIP


_COLL_SKIP = frozenset(_UI_PROPS | _ID_SKIP | {"active_exporter_index"})
_LC_FLAGS = ("exclude", "hide_viewport", "holdout", "indirect_only")


def _walk_colls(c, out):
    for ch in c.children:
        out.append(ch)
        _walk_colls(ch, out)


def collection_settings(sc) -> dict:
    """Every collection's own settings (hide in viewport and render, selectable, colour tag, Line
    Art, instance offset) and, per view layer, each collection's Exclude, Hide in Viewport, Holdout
    and Indirect Only."""
    colls = []
    _walk_colls(sc.collection, colls)
    vals = {}
    for c in colls:
        if c.library is not None:
            continue
        cu = idmap.claim(c)
        if cu:
            vals[cu] = struct_values(c, _COLL_SKIP)
    layers = {}
    for vl in sc.view_layers:
        rows = {}
        stack = list(vl.layer_collection.children)
        while stack:
            lc = stack.pop()
            cu = idmap.ref_of(lc.collection)
            if cu:
                rows[cu] = [bool(getattr(lc, f)) for f in _LC_FLAGS]
            stack.extend(lc.children)
        layers[vl.name] = rows
    return {"colls": vals, "layers": layers}


def write_collection_settings(sc, rec) -> None:
    if not isinstance(rec, dict):
        return
    try:
        for cu, v in (rec.get("colls") or {}).items():
            c = idmap.find(cu)
            if c is not None and isinstance(v, dict):
                set_struct_values(c, v)
        for vl in sc.view_layers:
            rows = idmap.refs_now((rec.get("layers") or {}).get(vl.name))
            if not rows:
                continue
            if vl.layer_collection is None:
                vl.update()                       # #110: a scene just made has none until then
            stack = list(vl.layer_collection.children)
            while stack:
                lc = stack.pop()
                want = rows.get(idmap.ref_of(lc.collection))
                if want:
                    for f, w in zip(_LC_FLAGS, want):     # Exclude first: it changes the others
                        if bool(getattr(lc, f)) != w:
                            setattr(lc, f, w)
                stack.extend(lc.children)
    except Exception as e:
        log.error_once(("coll_settings", str(e)), f"could not restore collection settings: {e}", e)


def layers_again() -> None:
    """#385: linking a collection again gives it back with Exclude and its objects' eyes at their defaults, in the
    view layers of every scene that shows it: put back what each scene has recorded where the jump goes."""
    from .. import runtime
    for sc in bpy.data.scenes:
        st = runtime._STATES.get(idmap.uid_of(sc))
        if st is None or sc.library is not None:
            continue
        write_collection_settings(sc, st.values.get(("scene", COLL_SETTINGS)))
        for ob in sc.objects:
            o = runtime._STATES.get(idmap.uid_of(ob))
            hide = o.values.get(("object", "hide")) if o is not None else None
            if isinstance(hide, dict) and any(hide.values()):
                _set_hidden(ob, hide)


def collection_tree(scene) -> list:
    """The scene's collections as [[id, name, parent id or "scene"], ...] in tree order. A collection
    linked from another file is a row (#359); what is inside it belongs to that file and is not."""
    rows = []

    def walk(c, parent):
        for ch in c.children:
            u = idmap.ref_of(ch)
            rows.append([u, ch.name, parent])
            if u:
                COLL_NAMES[u] = ch.name
            if ch.library is None:
                walk(ch, u)
    walk(scene.collection, "scene")
    return rows


def _row_id(u, name: str):
    """The id of a recorded row. Before #359 a linked collection was recorded with the id it has in its
    own file, or None: such a row means the linked collection of that name."""
    if idmap.find(u) is None:
        for c in bpy.data.collections:
            if c.library is not None and c.name == name and c.get(idmap.UID_PROP) == u:
                return idmap.ref_of(c)
    return idmap.refs_now(u)


def _rows_now(rows: list) -> list:
    """Recorded rows as collection_tree gives them now: before #359 what is inside a linked collection had rows too."""
    out, linked = [], {None}
    for u, name, p in rows:
        if p in linked:
            linked.add(u)
            continue
        new = _row_id(u, name)
        if new != u:
            linked.add(u)
        out.append([new, name, p])
    return out


def update_older_rows(values: dict, new: dict, changes: dict) -> None:
    """The first comparison after a file from before #359 is opened: its rows for linked collections become
    those of now in the baseline (values) and in changes, so they are no step."""
    k, ks = ("scene", "collections"), ("scene", COLL_SETTINGS)
    old = values.get(k)
    rows = _rows_now(old) if isinstance(old, list) and isinstance(new.get(k), list) else old
    if rows == old:
        return
    values[k] = rows
    sets, now = values.get(ks), new.get(ks)
    if isinstance(sets, dict) and isinstance(now, dict):
        refs = {c.get(idmap.UID_PROP): idmap.ref_of(c) for c in bpy.data.collections if c.library is not None}
        layers = {}
        for vl, flags in (sets.get("layers") or {}).items():
            # not recorded before (the library's file was made without Hindsight): as it is now
            layers[vl] = {u: f for u, f in now["layers"].get(vl, {}).items() if u.startswith(idmap.LIB_PREFIX)}
            layers[vl].update((refs.get(u, u) if idmap.find(u) is None else u, f) for u, f in flags.items())
        values[ks] = dict(sets, layers=layers)
    for key in (k, ks):
        if key in changes:
            changes[key] = (values.get(key), new[key])
            if values.get(key) == new[key]:
                del changes[key]


def _write_collection_tree(scene, want: list) -> None:
    """Make the scene's collection tree match: collections taken out are only unlinked (their
    objects and the datablock stay, so an object step can still put objects back in them),
    collections that no longer exist are made again with their id and name. A linked one that is no
    longer in the file can't be made here: a note says so."""
    want = _rows_now(want)
    if collection_tree(scene) == want:
        return

    def coll(ref):
        return scene.collection if ref == "scene" else idmap.find(ref)
    want_links = {(u, p) for u, _n, p in want}
    for u, _n, p in collection_tree(scene)[::-1]:            # children before parents
        if (u, p) not in want_links:
            par, ch = coll(p), idmap.find(u)
            if par is not None and ch is not None and ch in par.children[:]:
                par.children.unlink(ch)
    names = {u: name for u, name, _p in want}
    for u, name, p in want:
        ch, par = idmap.find(u), coll(p)
        if par is None:
            continue
        if ch is None and (not u or u.startswith(idmap.LIB_PREFIX)):
            log.error_once(("linked_gone", name), f"the linked collection {name} is no longer in this file: "
                                                  "link it again to see it at these steps")
            continue
        if ch is None:
            ch = bpy.data.collections.new(name)
            ch[idmap.UID_PROP] = u
            idmap.note(ch, u)
            _RECREATED.add(u)
        _give_name(ch, name, names)
        if ch not in par.children[:]:         # not by name: a linked and a local one can share it
            par.children.link(ch)
    # child order: relink the children of a parent whose order differs
    order = {}
    for u, _n, p in want:
        order.setdefault(p, []).append(u)
    for p, kids in order.items():
        par = coll(p)
        if par is None:
            continue
        have = [idmap.ref_of(c) for c in par.children]
        if [k for k in have if k in kids] != kids:
            for k in kids:
                c = idmap.find(k)
                if c is not None and c in par.children[:]:
                    par.children.unlink(c)
                    par.children.link(c)
