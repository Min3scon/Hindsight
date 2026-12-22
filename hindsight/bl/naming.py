"""The name of a step made by changing a value: what changed, as Blender's interface calls it."""
import bpy

from ..core.types import MISSING

_PLAIN = {"scene", "settings", "values", "data", "object", "props"}     # keys of records that name nothing
_STRUCT = (bpy.types.bpy_struct, bpy.types.bpy_prop_collection)


def _changed(old, new) -> list:
    """The keys down to the first value that differs."""
    if isinstance(old, dict) and isinstance(new, dict):
        for k in [*new, *(k for k in old if k not in new)]:
            if k not in old or k not in new or old[k] != new[k]:
                return [k] + _changed(old.get(k), new.get(k))
    elif isinstance(old, (list, tuple)) and isinstance(new, (list, tuple)) and len(old) == len(new):
        for i, (a, b) in enumerate(zip(old, new)):
            if a != b and isinstance(a, dict) and isinstance(b, dict):
                return [(i, b.get("name"))] + _changed(a, b)
    return []


def _down(st, key):
    try:
        for part in key.split(".") if isinstance(key, str) else [key[0]]:
            st = getattr(st, part) if isinstance(part, str) and hasattr(st, part) else st[part]
        return st if isinstance(st, _STRUCT) else None
    except Exception:
        return None


def step_name(idb, changes: dict, default: str) -> str:
    """changes: (adapter, path) -> (old, new), as datarec._diff gives them."""
    found = sorted(((path, old, new) for (_a, path), (old, new) in changes.items() if not path.startswith("body:")),
                   key=lambda c: c[0])
    if not found:
        return default
    path, old, new = found[0]
    keys = [path] + ([] if old is MISSING or new is MISSING else _changed(old, new))
    st, group, name = idb, "", default
    for k in keys:
        below = _down(st, k)
        if isinstance(k, tuple):
            group = k[1] or group
        elif k not in _PLAIN:
            prop = getattr(st, "bl_rna", None) and st.bl_rna.properties.get(k)
            words = prop.name if prop and below is None else k.rsplit(".", 1)[-1].split(":", 1)[-1].replace("_", " ").strip().title()
            if name is not default and not group:
                group = name
            name = words
        st = st if below is None else below
    return (f"{group}: {name}" if group and group != name else name)[:60]
