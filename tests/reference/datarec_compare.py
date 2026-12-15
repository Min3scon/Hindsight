"""REFERENCE COPY (tests only; nothing under hindsight/ may import it). The data recorder's comparisons in
hindsight/bl/datarec.py at bc37bfe (with D187 to D189), unchanged but for its imports: _same_values, _fast_diff_ok,
_diff, _data_diff and _moves_only, the oracles of the engine's (24.11, #139). The recorder's other code (capture, the
adapters, adapter_ok, _adapter_failed, _jump_matches) stays in datarec.py, and this copy calls it there.
"""
from __future__ import annotations

import marshal

from hindsight.bl import adapters
from hindsight.bl.datarec import _adapter_failed, adapter_ok
from hindsight.core.native import ENGINE as _ENGINE

MISSING = _ENGINE.MISSING

_STRICT_SAME = _ENGINE.same_values    # R070: exact types, floats by bits, dicts in the same key order


def _same_values(old: dict, new: dict) -> bool:
    """True only if the two value dicts are identical: same keys, same types, floats bit for bit (marshal writes a float's 8 bytes; version 2 never shares objects). Then
    _diff finds nothing. False says nothing: _diff decides."""
    if len(old) != len(new):
        return False
    try:
        # R070: the engine's strict comparison walks both dicts at once (a value that is the same
        # object on both sides is equal at once). True means marshal would find them equal too;
        # False (another key order, a type it doesn't know, a real change) says nothing, and the
        # marshal compare below decides as before
        if _STRICT_SAME(old, new):
            return True
        if old.keys() != new.keys():
            return False
        # a value that is the same object on both sides (kept records: a material's until the
        # material changes, D112; settings until their datablock changes, D117) is the same value:
        # only the others are compared
        ks = [k for k, v in new.items() if old[k] is not v]
        return marshal.dumps([old[k] for k in ks], 2) == marshal.dumps([new[k] for k in ks], 2)
    except Exception:
        return False


def _fast_diff_ok() -> bool:
    """_same_values may stand in for _diff only while every adapter compares exactly (the base
    Adapter.changed); an adapter with its own comparison always goes through _diff."""
    base = adapters.Adapter.changed
    for a in adapters.ADAPTERS.values():
        fn = getattr(a.changed, "__func__", None)
        if fn is not base and not getattr(fn, "equal_means_unchanged", False):
            return False
    return True


def _diff(old: dict, new: dict) -> dict:
    """(adapter, path) -> (old, new) for every value that differs (MISSING on a side it lacks). An
    adapter that is switched off (after an error) is left out: its values aren't read any more,
    which isn't a removal."""
    out = {}
    failed = set()
    exact = _fast_diff_ok()
    dumps = marshal.dumps
    for k in set(old) | set(new):
        aid = k[0]
        if aid in failed or not adapter_ok(aid):
            continue
        a, b = old.get(k, MISSING), new.get(k, MISSING)
        if a is MISSING and b is MISSING:
            continue
        if k[1].startswith("body:"):
            continue        # stored with creation and deletion steps, never read back from Blender
        if b is MISSING:
            kd = adapters.kind_of(*k)
            if kd is not None and not adapters.kind_on(kd):
                continue    # a kind switched off isn't read; that isn't a removal (a path of no kind is always read: D152)
        if a is b:
            continue        # the same object: unchanged
        if exact and a is not MISSING and b is not MISSING:
            try:
                if dumps(a, 2) == dumps(b, 2):
                    continue    # identical (see _same_values): the adapter would find no change
            except Exception:
                pass
        try:
            changed = a is MISSING or b is MISSING or adapters.ADAPTERS[aid].changed(k[1], a, b)
        except Exception as e:
            _adapter_failed(aid, e, "diff")
            failed.add(aid)
            continue
        if changed:
            out[k] = (a, b)
    if failed:
        out = {k: v for k, v in out.items() if k[0] not in failed}
    return out


def _data_diff(old: dict, new: dict) -> dict:
    """_diff without the values that only come and go with ownership (see _owner_moves): after
    Blender's undo another object can own a shared mesh than when the history was made."""
    out = _diff(old, new)
    for k in _moves_only(out):
        del out[k]
    return out


def _moves_only(changes: dict) -> list:
    """The keys of changes that only come and go with ownership. An action that appears or goes
    while the object starts or stops playing one (the first keyframe, D120) is a change of its own, and so
    is a material put in or taken out of the slots (D163: made with a slot, it goes back with it; D188)."""
    assigned = any(k[0] == "object" and adapters.assignment_path(k[1]) for k in changes)
    # D163 only for a material put in or taken out of the slots: one in them on both sides that an
    # object starts or stops recording changed owner (a stale owner's values after a jump, say)
    old, new = ({m for row in v[:-1] for m in row[1:] if m} if v is not MISSING else set()
                for v in changes.get(("object", "slots"), (MISSING, MISSING)))
    slotted = old ^ new
    return [k for k, (a, b) in changes.items()
            if (a is MISSING or b is MISSING) and adapters.owned_path(k[0], k[1])
            and not (assigned and k[1].startswith(adapters.ACT_PREFIX))
            and not (k[1].startswith(_MAT_PATHS) and k[1].split(":", 1)[1].split("|", 1)[0] in slotted)]


_MAT_PATHS = (adapters.MAT_PREFIX, adapters.MATP_PREFIX, adapters.MATA_PREFIX)
