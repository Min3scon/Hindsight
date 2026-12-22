"""REFERENCE COPY (tests only; nothing under hindsight/ may import it). bl/runtime.py's `_multires_stops` at fe0fded
(D221, #144's merge), unchanged, the oracle of native/src/multires.rs's `multires_stops` (#141 owner point 7: a loop
over the entries' meta, no Blender and no engine call).
"""
from __future__ import annotations


def _multires_stops(h, pos: int) -> list:
    """D221: where a jump to pos stops on its way: just past the last Multires step it crosses, if a delta
    step follows it (before a whole mesh). The snapshot is written and read back there, so the deltas apply to
    the mesh, not to zeros (the state held the snapshot alone); a snapshot before it is written over anyway."""
    fwd = pos > h.cursor
    stop, delta = None, False
    for i in (range(h.cursor, pos) if fwd else range(h.cursor - 1, pos - 1, -1)):
        m = h.entries[i].meta
        m = m if isinstance(m, dict) else {}
        if (m.get("extra") or {}).get("multires"):
            stop, delta = (i + 1 if fwd else i), False
        elif m.get("kind") == "TOPO":
            stop = None                      # a whole mesh again
        elif m.get("kind") == "DELTA":
            delta = True
    return [stop] if stop is not None and delta else []
