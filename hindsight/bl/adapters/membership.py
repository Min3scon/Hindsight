"""Data adapters: collection membership and constraints (see ADAPTERS.md)."""
from __future__ import annotations

import bpy
from .. import idmap, log
from .core import _note_ref, set_struct_values


_UC_DIRECT = 4      # objects read with Object.users_collection in a frame before the table is built


def users_collection(ob) -> tuple:
    """ob.users_collection: the collections it is in, in the same order (bpy.data.collections, then
    each scene's own collection). Blender's version reads every collection's objects for each object
    it is asked about; in a frame (idmap.frame) that is done once for all of them."""
    fc = idmap.frame_cache()
    if fc is None:
        return ob.users_collection
    m = fc.get("users_collection")
    if m is None:
        n = fc["users_collection_n"] = fc.get("users_collection_n", 0) + 1
        if n <= _UC_DIRECT:
            return ob.users_collection      # a few objects: cheaper than reading everything
        m = {}
        for c in bpy.data.collections:
            for o in c.objects:
                m.setdefault(o.as_pointer(), []).append(c)
        for sc in bpy.data.scenes:
            c = sc.collection
            for o in c.objects:
                m.setdefault(o.as_pointer(), []).append(c)
        fc["users_collection"] = m
    return tuple(m.get(ob.as_pointer(), ()))


def _coll_ref(c) -> str:
    """A collection as a value: its Hindsight id, or "scene:<id>" for a scene's own collection."""
    for sc in bpy.data.scenes:
        if sc.collection == c:
            return "scene:" + (idmap.claim(sc) or "")
    return idmap.claim(c) or ""


def _coll_from_ref(ref: str):
    if ref.startswith("scene:"):
        sc = idmap.find(ref[6:])
        return sc.collection if sc is not None else None
    return idmap.find(ref)


def recorded_collections(uid):
    """The collections (references) object uid is in where the jump goes, or None if that isn't recorded."""
    from .. import runtime
    st = runtime._STATES.get(uid)
    refs = st.values.get(("object", "collections")) if st is not None else None
    return refs if refs and isinstance(refs, (list, tuple)) else None


def refs_in(scene) -> set:
    """The references of the scene's own collection and every one below it."""
    return {_coll_ref(c) for c in (scene.collection, *scene.collection.children_recursive)}


def scenes_there() -> tuple:
    """(object ids, collection references) in any scene where the jump goes: recorded scenes as recorded there
    (they may not be written yet), others as they are."""
    from .. import runtime
    held, shown, seen = set(), set(), set()
    for u, st in runtime._STATES.items():
        obs, tree = st.values.get(("scene", "objects")), st.values.get(("scene", "collections"))
        if isinstance(obs, (list, tuple)):
            seen.add(u)
            held.update(obs)
            shown.add("scene:" + u)
            shown.update(r[0] for r in (tree if isinstance(tree, (list, tuple)) else ()))
    for sc in bpy.data.scenes:
        if idmap.uid_of(sc) not in seen:
            held.update(idmap.uid_of(o) for o in sc.objects)
            shown |= refs_in(sc)
    return held, shown


def write_collections(ob, refs) -> None:
    """Put ob in exactly these collections."""
    want = set(refs)
    have = {_coll_ref(c): c for c in ob.users_collection}
    missing = []
    for ref in sorted(want - set(have)):
        c = _coll_from_ref(ref)
        if c is None:
            if not ref.startswith("scene:"):
                missing.append(ref)
            continue
        try:
            c.objects.link(ob)
        except Exception as e:
            log.error_once(("coll_link", str(e)), f"could not put the object back in a collection: {e}", e)
    # D55: a collection that's deleted now: the object goes in when it's back (the global
    # history brings collections back before it puts objects in them)
    _note_ref(ob, "collections", missing[0] if missing else None, None, "object", "collections")
    for ref in set(have) - want:
        if len(ob.users_collection) > 1:      # never take an object out of its last collection
            try:
                have[ref].objects.unlink(ob)
            except Exception:
                pass


def _write_constraints(ob, want: list, holder=None, base: str = "") -> None:
    """Put a constraint stack back on ob (or on holder, a pose bone of ob, whose path is base). One that stays is
    kept: its drivers go when it is removed, and nothing would write them again."""
    st = holder if holder is not None else ob
    have = [(c.type, c.name) for c in st.constraints]
    if have == [(w["type"], w["name"]) for w in want]:
        pairs = list(zip(st.constraints, want))
    else:
        names = {(w["type"], w["name"]) for w in want}
        for c in [c for c in st.constraints if (c.type, c.name) not in names]:
            if bpy.app.version >= (4, 4) and ob.animation_data is not None:
                # Blender deletes its drivers too, but doesn't tell the dependency graph: the next evaluation reads
                # past the end of the driver list and can crash. drivers.remove does tell it.
                path = f'{base}constraints["{bpy.utils.escape_identifier(c.name)}"]'
                for fc in [f for f in ob.animation_data.drivers if f.data_path.startswith(path)]:
                    ob.animation_data.drivers.remove(fc)
            st.constraints.remove(c)
        # each constraint made gets its own recorded values: one that can't be made is left out
        # (zipping the stack with the recorded list gave every later one the wrong values)
        pairs = []
        for w in want:
            c = st.constraints.get(w["name"])
            if c is None:
                try:
                    c = st.constraints.new(w["type"])
                except Exception as e:
                    log.error_once(("constraint_new", str(e)), f"could not restore a constraint: {e}", e)
                    continue
                try:
                    c.name = w["name"]
                except Exception as e:
                    log.error_once(("constraint_name", str(e)), f"could not name a restored constraint: {e}", e)
            at = st.constraints.find(c.name)
            if at != len(pairs):
                st.constraints.move(at, len(pairs))
            pairs.append((c, w))
    for c, w in pairs:
        set_struct_values(c, w.get("values") or {}, ob, f'{base}constraints["{c.name}"].')
