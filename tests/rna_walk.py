"""Everything in bpy.data, read through RNA: {python path: value}. No list of kinds: a datablock, struct or
property that a later Blender adds is read without a change here. Used by test_bl_on_off.py.

SKIP is the whole list of what is left out, by property name, with the reason. Everything else is read, and
a value of an unknown type is an error, so nothing is left out silently.
What RNA doesn't show (Multires displacement) is read from the evaluated meshes, see evaluated()."""
import hashlib

import bpy

SKIP = {
    "rna_type": "the description of the type",
    "session_uid": "a number for this session, never in the file",
    "icon_id": "a number for this session; reading it makes an icon",
    "depsgraph": "Blender's evaluated copy of the data that is read here",
    "keyconfigs": "shortcuts of the program, not in the file",
    "operators": "the list of operators that ran, for this session",
    "clipboard": "the clipboard of the computer",
}
_PROPS = {}


def _props(st):
    rna = st.bl_rna
    key = rna.identifier, len(rna.properties)
    if key not in _PROPS:
        _PROPS[key] = [(p.identifier, p.type) for p in rna.properties if p.identifier not in SKIP]
    return _PROPS[key]


def id_name(i):
    return f"<{type(i).__name__} {i.name_full}>"


def value(v):
    if v is None or isinstance(v, (bool, int, float, str, bytes)):
        return repr(v)
    if isinstance(v, bpy.types.ID):
        return id_name(v)
    if isinstance(v, (set, frozenset)):
        return tuple(sorted(v))
    if hasattr(v, "to_dict"):       # a group of custom properties: keeps the order
        return tuple((k, value(v[k])) for k in v.keys())
    if isinstance(v, dict):
        return tuple((k, value(x)) for k, x in v.items())
    return tuple(value(x) for x in v)     # not iterable: TypeError, on purpose




def _own_props(st, path, out, without):
    """Custom properties, and the storage of add-on properties (apart from them since Blender 5.0)."""
    try:
        keys = list(st.keys())
    except TypeError:               # this type can't have any
        keys = []
    for n, k in enumerate(k for k in keys if k not in without):
        out[f"{path}[{k!r}]"] = (n, value(st[k]))
    if hasattr(st, "bl_system_properties_get"):
        try:
            group = st.bl_system_properties_get()
        except TypeError:
            group = None
        for k in (group.keys() if group is not None else ()):
            if k not in without:
                out[f"{path}.bl_system_properties_get()[{k!r}]"] = value(group[k])


def walk(st, path, without=frozenset(), out=None, owner=None, seen=None):
    """`without`: names of custom properties and properties to leave out (what Hindsight stores)."""
    if out is None:
        out, owner, seen = {}, st, {}
    here = st.as_pointer(), st.bl_rna.identifier
    if here in seen:
        out[path] = "same as " + seen[here]
        return out
    seen[here] = path
    out[path] = st.bl_rna.identifier
    _own_props(st, path, out, without)
    for ident, kind in _props(st):
        if ident in without:
            continue
        p = f"{path}.{ident}"
        try:
            v = getattr(st, ident)
            if kind == "COLLECTION":
                items = list(v)
                out[p] = len(items)
                for i, x in enumerate(items):
                    _struct(x, f"{p}[{i}]", without, out, owner, seen)
            elif kind == "POINTER":
                _struct(v, p, without, out, owner, seen)
            else:
                out[p] = value(v)
        except (AttributeError, RuntimeError, ValueError, UnicodeDecodeError) as e:
            out[p] = f"{type(e).__name__} when read"
    return out


def _struct(x, path, without, out, owner, seen):
    if x is None:
        out[path] = "None"
    elif isinstance(x, bpy.types.ID):
        if x.is_embedded_data and x != owner:      # a material's node tree, a scene's root collection
            walk(x, path, without, out, x, seen)
        else:
            out[path] = id_name(x)
    elif x.id_data is not None and x.id_data != owner:
        out[path] = f"{x.bl_rna.identifier} {getattr(x, 'name', '')!r} of {id_name(x.id_data)}"
    else:
        walk(x, path, without, out, owner, seen)


def id_lists():
    for p in bpy.data.bl_rna.properties:
        if p.type == "COLLECTION" and p.identifier != "all_ids":     # 5.2: every datablock once more
            yield p.identifier, getattr(bpy.data, p.identifier)


def id_path(kind, i):
    key = i.name if i.library is None else (i.name, i.library.filepath)
    return f"bpy.data.{kind}[{key!r}]"


def everything(without=frozenset(), without_ids=frozenset()):
    """`without_ids`: names of datablocks to leave out, as "texts/name"."""
    out = {}
    for kind, ids in id_lists():
        ids = [i for i in ids if f"{kind}/{i.name}" not in without_ids]
        out[f"bpy.data.{kind}"] = tuple(id_name(i) for i in ids)
        for i in ids:
            walk(i, id_path(kind, i), without, out, i, {})
    return out


def evaluated():
    """The mesh every object of the open scene shows, after its modifiers."""
    out, dg = {}, bpy.context.evaluated_depsgraph_get()
    for ob in bpy.context.view_layer.objects:
        if ob.type == "MESH":
            ev = ob.evaluated_get(dg)
            me = ev.to_mesh()
            text = repr([tuple(v.co) for v in me.vertices]) + repr([tuple(p.vertices) for p in me.polygons])
            out[f"evaluated {ob.name}"] = hashlib.sha1(text.encode()).hexdigest()
            ev.to_mesh_clear()
    return out


def state():
    """What the person has in hand: scene, view layer, mode, active object, selection in the order of the scene."""
    c = bpy.context
    vl = c.view_layer
    return {"state scene": c.scene.name, "state view layer": vl.name, "state mode": c.mode,
            "state active": value(vl.objects.active),
            "state selected": tuple(o.name for o in vl.objects if o.select_get()),
            "state hidden": tuple(o.name for o in vl.objects if o.hide_get()),
            "state modes": tuple((o.name, o.mode) for o in bpy.data.objects if o.mode != "OBJECT")}


def diff(a, b):
    """[(path, in a, in b)], in the order of the paths in a."""
    gone = "(not there)"
    return [(k, a.get(k, gone), b.get(k, gone)) for k in dict.fromkeys([*a, *b]) if a.get(k, gone) != b.get(k, gone)]
