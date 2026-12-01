"""REFERENCE COPY (tests only; nothing under hindsight/ may import it). The last value walks under hindsight/bl/ at
308da0a, unchanged but for their imports, the oracles of native/src/walks.rs (24.15, #169): bl/adapters/core.py's
`same` and `_without_animated`, bl/adapters/idprops.py's `_mark_animated`, bl/datarec.py's `split_keys` and
bl/persistence.py's `_since_save`. `_without_animated` calls this copy's `same`, and DATA_MARK is the reference
history's (rule 1: never a facade).
"""
from __future__ import annotations

import struct

from hindsight.bl.adapters.keys import ANIMATED
from tests.reference.history import DATA_MARK

_F64 = struct.Struct("<d")


def same(a, b) -> bool:
    """Exact equality for normalised values: floats bit for bit (so -0.0 differs from 0.0 and a NaN
    equals the same NaN), lists element by element, everything else by type and value."""
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        return _F64.pack(a) == _F64.pack(b)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b


def _without_animated(a, b) -> bool:
    """True if a and b differ outside what an animation sets (ANIMATED, whole or per item)."""
    if a == ANIMATED or b == ANIMATED:
        return False
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and (ANIMATED in a or ANIMATED in b):
        return any(not same(x, y) for x, y in zip(a, b) if x != ANIMATED and y != ANIMATED)
    return not same(a, b)


def _mark_animated(d: dict, anim) -> None:
    """Paths an animation or driver sets ('["prop"]', 'addon.value') become ANIMATED in d."""
    for p in anim:
        if p.startswith('["'):
            k = p[2:p.find('"]', 2)]
            rest = p[p.find('"]', 2) + 2:]
        else:
            head = p.split(".", 1)
            k, rest = head[0], ("." + head[1] if len(head) > 1 else "")
            k = k.split("[", 1)[0]
        if k not in d:
            continue
        node = d
        key = k
        ok = True
        for part in [x for x in rest.split(".") if x]:
            if "[" in part or not isinstance(node.get(key), dict):
                ok = False
                break
            node, key = node[key], part
        if ok and isinstance(node, dict) and key in node:
            node[key] = ANIMATED
        else:
            d[k] = ANIMATED


def split_keys(keys) -> tuple:
    """(mesh keys, {adapter: {paths}}) from the changed keys History.goto returns."""
    mesh, data = set(), {}
    for k in keys:
        if isinstance(k, tuple) and k and k[0] == DATA_MARK:
            data.setdefault(k[1], set()).add(k[2])
        else:
            mesh.add(k)
    return mesh, data


def _since_save(recs, save_id=None) -> list:
    """The records after the last SAVE (all of them without one), or after the last marker that the parts of save
    `save_id` hold every step before it (#124: put on the Text when Hindsight was turned off); resync and parts
    markers left out."""
    start = 0
    for i, r in enumerate(recs):
        if r[0] == "SAVE" or (save_id and r[0] == "META" and r[1].get("parts") == save_id):
            start = i + 1
    return [r for r in recs[start:]
            if not (r[0] == "META" and not r[1].get("hist") and (r[1].get("resync") or r[1].get("parts")))]
