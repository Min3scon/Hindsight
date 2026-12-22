"""Data adapters: what a file could know of the values recorded now (see ADAPTERS.md).

A file from another Blender version was saved without the settings this version added, and with ones it took away; a
file from another computer has that one's thread count and slashes. Nobody changed those: opening it makes no step."""
from __future__ import annotations

import bpy

from .core import same
from .groups import as_now, as_older
from .keys import ACT_PREFIX, ANIM_KEY, MATA_PREFIX, NGA_PREFIX, NG_PREFIX

_EXACT = frozenset({"custom", "idprops", "sysprops", "gn"})     # keys somebody chose: one more or less is a change
_FROM_5 = frozenset({"sysprops"})                               # these a file from before 5.0 doesn't have
_NAMED = frozenset({"view_layers"})                             # the same for its keys only


def as_opened(old: dict, new: dict) -> dict:
    """What of new says the same as old, as far as the file that recorded old could know."""
    other = tuple(bpy.data.version[:2]) != bpy.app.version[:2]
    unknown = _FROM_5 if bpy.data.version[0] < 5 <= bpy.app.version[0] else frozenset()
    out = as_now(old, new)
    for k, v in new.items():
        p = k[1]
        if k in out or p.endswith(ANIM_KEY) or p.startswith((ACT_PREFIX, NGA_PREFIX, MATA_PREFIX)):
            continue
        if k not in old:
            if other and p.endswith("sysprops") and (unknown or not v):
                out[k] = v
        elif _alike(old[k], as_older(old[k], v) if p.startswith(NG_PREFIX) else v, other, unknown):
            out[k] = v
    return out


def _alike(o, v, other: bool, unknown=frozenset(), key=None) -> bool:
    if key in _EXACT:
        return same(o, v)
    if isinstance(o, dict) and isinstance(v, dict):
        if other and v.get("gn") and not o.get("gn"):
            if not _inputs_alike(o.get("custom") or {}, v.get("custom") or {}, v["gn"]):
                return False
            o, v = ({q: x for q, x in d.items() if q not in ("custom", "gn")} for d in (o, v))
        for q in o.keys() | v.keys():
            if q in o and q in v:
                if q == "threads" and o.get("threads_mode") == v.get("threads_mode") == "AUTO":
                    continue                    # as many as the computer has
                if not _alike(o[q], v[q], other, unknown, q):
                    return False
            elif not other or key in _NAMED or (q in _EXACT and (o.get(q) or (v.get(q) and q not in unknown))):
                return False
        return True
    if isinstance(o, (list, tuple)) and isinstance(v, (list, tuple)):
        return len(o) == len(v) and all(_alike(a, b, other, unknown, key) for a, b in zip(o, v))
    if isinstance(o, str) and isinstance(v, str) and o != v:
        if key is not None and "path" in key:
            return o.replace("\\", "/") == v.replace("\\", "/")      # Blender turns them on opening
        return other and key == "engine" and {o, v} == {"BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"}
    return same(o, v)


def _inputs_alike(custom: dict, left: dict, gn: dict) -> bool:
    """Before 5.0 a Geometry Nodes modifier kept its inputs as custom properties."""
    rest = dict(custom)
    for s, r in gn.items():
        if s not in rest:
            if "value" in r:
                return False
            continue
        by_name = bool(rest.pop(s + "_use_attribute", False))
        if (not same(rest.pop(s), r.get("value")) or by_name != (r.get("type") == "ATTRIBUTE")
                or rest.pop(s + "_attribute_name", "") != r.get("attribute_name", "")):
            return False
    return same(rest, left)
