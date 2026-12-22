"""The name of a step made by changing a value: what changed, as Blender's interface calls it."""
import bpy

from ..core.types import MISSING
from . import idmap
from .adapters.keys import IDPROPS_KEY, SYSPROPS_KEY

_PLAIN = {"scene", "settings", "values", "data", "object", "props", "in", IDPROPS_KEY, SYSPROPS_KEY}     # keys of records that name nothing
_STRUCT = (bpy.types.bpy_struct, bpy.types.bpy_prop_collection)


def _named(v) -> bool:
    """A node's input: [its name, its value]."""
    return isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], str)


def _changed(old, new) -> list:
    """The keys down to the first value that differs."""
    if isinstance(old, dict) and isinstance(new, dict):
        # a camera's angles follow from its lens: the lens is what was changed
        for k in sorted([*new, *(k for k in old if k not in new)], key=lambda k: k in ("angle", "angle_x", "angle_y")):
            if k not in old or k not in new or old[k] != new[k]:
                return [k] + _changed(old.get(k, {}), new.get(k, {}))     # {}: a group its first value makes
    elif isinstance(old, (list, tuple)) and isinstance(new, (list, tuple)) and len(old) == len(new):
        for i, (a, b) in enumerate(zip(old, new)):
            if a != b and isinstance(a, dict) and isinstance(b, dict):
                return [(i, b.get("name"))] + _changed(a, b)
            if a != b and _named(a) and _named(b):
                return [b[0]]
    return []


def settings_of(changes: dict, at=()) -> set:
    """The paths of the single values that differ, groups made or taken away included: which settings changed."""
    out = set()
    for k, (old, new) in changes.items():
        if isinstance(old, dict) or isinstance(new, dict):
            o, n = (v if isinstance(v, dict) else {} for v in (old, new))
        elif isinstance(old, (list, tuple)) and isinstance(new, (list, tuple)) and len(old) == len(new) \
                and (all(isinstance(v, dict) for v in (*old, *new)) or all(_named(v) for v in (*old, *new))):
            o, n = dict(enumerate(old)), dict(enumerate(new))
        else:
            out.add((*at, k))
            continue
        out |= settings_of({i: (o.get(i, MISSING), n.get(i, MISSING)) for i in {**o, **n}
                            if i not in o or i not in n or o[i] != n[i]}, (*at, k)) or {(*at, k)}
    return out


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
        tail = k.rsplit(".", 1)[-1].split(":", 1)[-1] if isinstance(k, str) else ""
        owner = (getattr(idb, "data", None) if tail == "values" and k not in _PLAIN
                 else idmap.find(tail) if k is path and len(tail) == 16 else None)
        if owner is not None:                     # a light's, a camera's, a material's, a world's own record
            st, group = owner, owner.name
            continue
        below = _down(st, k)
        if isinstance(k, tuple):
            group = k[1] or group
        elif k not in _PLAIN:
            prop = getattr(st, "bl_rna", None) and st.bl_rna.properties.get(k)
            # (a mirror's own name is only "X": "Use Mirror X" says it)
            words = prop.name if prop and below is None and len(prop.name) > 1 else k.rsplit(".", 1)[-1].split(":", 1)[-1].replace("_", " ").strip().title()
            if name is not default and not group:
                group = name
            name = words
        st = st if below is None else below
    return (f"{group}: {name}" if group and group != name else name)[:60]
