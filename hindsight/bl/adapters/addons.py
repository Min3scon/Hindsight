"""Which add-on a recorded setting or type belongs to (#15), so a file whose history has data of an add-on that
isn't on says so by name. Learnt while the add-on is on (when the setting or node is read for a step) and saved
with the history, so the name is known in a session or on a computer that doesn't have the add-on."""
from __future__ import annotations

import sys
import types

import bpy

ADDON_OF = {}        # "Struct.property" or a node or tree type's bl_idname -> the add-on's name
_SEEN = set()        # what was looked at already: (Python class, property) or a bl_idname
_CODE_NAMES = {}     # add-on module -> the names its loaded code uses
_BUILTIN = ("bpy", "_bpy")
_SELF = __name__.rsplit(".bl.", 1)[0]             # Hindsight's own package: never the owner


def _name(module: str):
    """The add-on a Python module belongs to, by name: the enabled add-on it is part of (its bl_info name, or
    an extension's id), else a bl_info along its path, else the module (a script that registered it)."""
    keys = [k for k in bpy.context.preferences.addons.keys() if module == k or module.startswith(k + ".")]
    parts = module.split(".")
    heads = [max(keys, key=len)] if keys else [".".join(parts[:i]) for i in range(len(parts), 0, -1)]
    for head in heads:
        info = getattr(sys.modules.get(head), "bl_info", None)
        if isinstance(info, dict) and info.get("name"):
            return str(info["name"])
    return heads[0].rsplit(".", 1)[-1] if keys else module


def _uses(addon: str, ident: str) -> bool:
    """The add-on's loaded code sets, deletes or names this attribute (`bpy.types.PoseBone.rigify_type = ...`
    in its register, `del` in its unregister, or setattr with the name)."""
    names = _CODE_NAMES.get(addon)
    if names is None:
        names = _CODE_NAMES[addon] = set()
        codes = []
        for mn, m in list(sys.modules.items()):
            if m is None or not (mn == addon or mn.startswith(addon + ".")):
                continue
            for v in list(vars(m).values()):
                for f in (list(vars(v).values()) if isinstance(v, type) and v.__module__ == mn else (v,)):
                    if isinstance(f, types.FunctionType):
                        codes.append(f.__code__)
        while codes:
            c = codes.pop()
            names.update(c.co_names)
            for x in c.co_consts:
                if isinstance(x, str):
                    names.add(x)
                elif isinstance(x, types.CodeType):
                    codes.append(x)
    return ident in names


def note_prop(owner, k: str) -> None:
    """A top-level ID property k of owner (a datablock or a pose bone) was read: if an add-on registered it,
    remember whose."""
    cls = type(owner)
    _SEEN.add((cls, k))
    rna = getattr(owner, "bl_rna", None)
    p = rna.properties.get(k) if rna is not None else None
    if p is None or not p.is_runtime:
        return                                   # a custom property, or Blender's own
    module = None
    d = next((c.__dict__[k] for c in cls.__mro__ if k in c.__dict__), None)
    for v in getattr(d, "keywords", {}).values():      # its group's class, or a callback: the add-on's module
        m = getattr(v, "__module__", None)
        if callable(v) and isinstance(m, str) and not m.startswith(_BUILTIN):
            module = m
            break
    if module is None:
        # shortcut: the first enabled add-on whose code names it; a property name two add-ons both use (with no
        # class or callback) can be put down to the wrong one. Upgrade if that is ever seen
        module = next((a for a in sorted(bpy.context.preferences.addons.keys()) if a != _SELF and _uses(a, k)), None)
    if module is not None:
        ADDON_OF[f"{rna.identifier}.{k}"] = _name(module)


def note_type(x) -> None:
    """A node or node tree was read: if its type is an add-on's, remember whose ("Node:<bl_idname>" or
    "NodeTree:<bl_idname>")."""
    ident = x.bl_idname
    _SEEN.add(ident)
    kind = "NodeTree" if isinstance(x, bpy.types.NodeTree) else "Node"
    cls = getattr(bpy.types, kind).bl_rna_get_subclass_py(ident)      # None: Blender's own, or an undefined node
    if cls is not None and not cls.__module__.startswith(_BUILTIN):
        ADDON_OF[f"{kind}:{ident}"] = _name(cls.__module__)


def off() -> list:
    """The names of the add-ons the history has data of that aren't on now (their property or type is gone)."""
    out = set()
    for key, name in ADDON_OF.items():
        kind, colon, ident = key.partition(":")
        if colon:
            gone = getattr(bpy.types, kind).bl_rna_get_subclass_py(ident) is None
        else:
            t, _dot, p = key.partition(".")
            # Blender's own struct, or an add-on's node tree type (#256: node groups' properties are read)
            T = getattr(bpy.types, t, None) or bpy.types.ID.bl_rna_get_subclass_py(t)
            gone = T is None or T.bl_rna.properties.get(p) is None
        if gone:
            out.add(name)
    return sorted(out)


def reset(saved: dict | None = None) -> None:
    """A file was opened: what its history saved (the add-ons whose settings it has), nothing else."""
    ADDON_OF.clear()
    _SEEN.clear()
    ADDON_OF.update(saved or {})
