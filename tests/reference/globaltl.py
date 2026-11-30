"""REFERENCE COPY (tests only; nothing under hindsight/ may import it). hindsight/core/globaltl.py at ee6f61c,
unchanged, and at its end the kept groups of hindsight/bl/runtime.py at ee6f61c (24.9, #137), the oracles of the
engine's (native/src/globaltl.rs).

Global timeline: every history's steps on one timeline, in step-number order.

A position on the global timeline is one operation: the steps one user operation made in several
histories (moving two objects at once, M > New Collection on a recorded scene) carry the number of
its first step in extra["op"] and are one position, applied or undone together. Steps without it
(sculpt strokes, single-history operations) are a position each.
"""
from __future__ import annotations

import operator


def _visible_histories(reg, visible=None):
    hs = []
    for h in reg.histories.values():
        if visible is not None and not (set(h.members) & visible):
            continue
        hs.append(h)
    return hs


def _group_key(e) -> int:
    extra = e.meta.get("extra") if isinstance(e.meta, dict) else None
    op = extra.get("op") if isinstance(extra, dict) else None
    return int(op) if op is not None else e.seq


_FIRST = operator.itemgetter(0)


def global_groups(reg, visible=None) -> list:
    """The positions of the global timeline: one list of (seq, history uid, index) per operation,
    in the order of their first step. R073: the step metadata is read here directly (what _group_key and
    Entry.seq read, without a call per step: built when a file is opened, 10,000 steps took 67 ms)."""
    by = {}
    get = by.get
    for h in _visible_histories(reg, visible):
        uid = h.uid
        for i, e in enumerate(h.entries):
            m = e.meta
            if isinstance(m, dict):
                seq = m["seq"]
                extra = m.get("extra")
                op = extra.get("op") if isinstance(extra, dict) else None
            else:
                seq, op = e.seq, None
            key = int(op) if op is not None else seq
            g = get(key)
            if g is None:
                by[key] = [(seq, uid, i)]
            else:
                g.append((seq, uid, i))
    groups = [g if len(g) == 1 else sorted(g) for g in by.values()]
    # by the first step, (seq, uid, index): a step number is in one group only, so the order is the one by
    # its seq, without a Python call per group
    groups.sort(key=_FIRST)
    return groups


def global_length(reg, visible=None, groups=None) -> int:
    return len(global_groups(reg, visible) if groups is None else groups)


def position_index(groups) -> dict:
    """R055: for global_position without walking every step. History uid -> a list whose item c is the
    index of the first group holding a step of that history at index c or later (len(groups) past its
    last step): the first operation not applied while the history's cursor is at c."""
    by = {}
    for gi, g in enumerate(groups):
        for _seq, hid, i in g:
            by.setdefault(hid, {})[i] = gi
    n = len(groups)
    out = {}
    for hid, d in by.items():
        top = max(d) + 1
        suf = [n] * (top + 1)
        m = n
        for i in range(top - 1, -1, -1):
            gi = d.get(i)
            if gi is not None and gi < m:
                m = gi
            suf[i] = m
        out[hid] = suf
    return out


def global_position(reg, visible=None, groups=None, index=None) -> int:
    """How many operations from the start are applied (up to the first one that isn't, when
    histories were moved one by one). groups: global_groups(reg, visible) when the caller has it;
    index: position_index(groups), kept with them (then the cost is one look-up per history)."""
    if index is not None and groups is not None:
        pos = len(groups)
        for h in _visible_histories(reg, visible):
            suf = index.get(h.uid)
            if suf is not None and h.cursor < len(suf):
                v = suf[h.cursor]
                if v < pos:
                    pos = v
        return pos
    cur = {h.uid: h.cursor for h in _visible_histories(reg, visible)}
    n = 0
    for g in global_groups(reg, visible) if groups is None else groups:
        if all(i < cur[hid] for _seq, hid, i in g):
            n += 1
        else:
            break
    return n


def plan_index(groups) -> dict:
    """R059: for plan_global_goto without walking the first g operations. History uid -> (the group
    index of each of its steps, sorted; the largest step index + 1 among the steps up to there): the
    history's cursor after the first g operations is found by bisection."""
    by = {}
    for gi, grp in enumerate(groups):
        for _seq, hid, i in grp:
            by.setdefault(hid, []).append((gi, i))
    out = {}
    for hid, items in by.items():
        items.sort()
        gis, pref, m = [], [], 0
        for gi, i in items:
            if i + 1 > m:
                m = i + 1
            gis.append(gi)
            pref.append(m)
        out[hid] = (gis, pref)
    return out


def plan_global_goto(reg, g: int, visible=None, groups=None, index=None) -> dict:
    """History uid -> cursor that applies exactly the first g operations. index: plan_index(groups),
    kept with them (one bisection per history instead of a walk over the first g operations)."""
    if groups is None:
        groups = global_groups(reg, visible)
    g = max(0, min(int(g), len(groups)))
    if index is not None:
        from bisect import bisect_left
        cur = {}
        for h in _visible_histories(reg, visible):
            e = index.get(h.uid)
            k = bisect_left(e[0], g) if e is not None else 0
            cur[h.uid] = e[1][k - 1] if k else 0
        return cur
    cur = {h.uid: 0 for h in _visible_histories(reg, visible)}
    for grp in groups[:g]:
        for _seq, hid, i in grp:
            cur[hid] = max(cur[hid], i + 1)
    return cur


def transition(reg, g: int, visible=None, groups=None, index=None) -> list:
    """How to get every visible history to global position g, as moves [(history uid, cursor)] in
    step-number order: the steps to undo newest first, then the steps to redo oldest first, so a
    step is never applied before an earlier step of another history (an object brought back by the
    scene history exists before its own steps are replayed). Consecutive moves of one history are
    merged. Works from any starting point, also after histories were moved one by one."""
    target = plan_global_goto(reg, g, visible, groups, index)
    undo, redo = [], []
    free = {}
    for h in _visible_histories(reg, visible):
        t = target.get(h.uid, h.cursor)
        one = len(h.members) == 1
        for i in range(t, h.cursor):
            undo.append((h.entries[i].seq, h.uid, i))
            free[(h.uid, i)] = one and _stroke(h.entries[i])
        for i in range(h.cursor, t):
            redo.append((h.entries[i].seq, h.uid, i))
            free[(h.uid, i)] = one and _stroke(h.entries[i])
    moves = []
    for items, d in ((sorted(undo, reverse=True), "u"), (sorted(redo), "r")):
        run = {}            # R056: history uid -> its move in the current run of stroke steps
        for _seq, hid, i in items:
            cur = i if d == "u" else i + 1
            if free[(hid, i)]:
                k = run.get(hid)
                if k is not None:
                    moves[k] = (hid, cur, d)
                    continue
                if moves and moves[-1][0] == hid and moves[-1][2] == d:
                    moves[-1] = (hid, cur, d)
                else:
                    moves.append((hid, cur, d))
                run[hid] = len(moves) - 1
                continue
            run.clear()
            if moves and moves[-1][0] == hid and moves[-1][2] == d:
                moves[-1] = (hid, cur, d)
            else:
                moves.append((hid, cur, d))
    return [(hid, cur) for hid, cur, _ in moves]


# R056: a stroke's step (sculpt, paint, Edit Mode step by step) changes only its own object's mesh:
# no data records (those come with Object Mode operations, recorded with mode OBJECT), no operation
# shared with other histories. The moves of such steps of different histories commute, so a run of
# them is one move per history instead of one per step; any other step stays in its place in
# step-number order and ends the run (an object deleted or brought back by the scene, a join...).
_STROKE_MODES = frozenset(("SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT", "TEXTURE_PAINT", "EDIT"))


def _stroke(e) -> bool:
    m = e.meta if isinstance(e.meta, dict) else {}
    if m.get("kind", "DELTA") != "DELTA" or m.get("mode") not in _STROKE_MODES:
        return False
    extra = m.get("extra")
    return not (isinstance(extra, dict) and ("op" in extra or "_snapshots" in extra))


def pivot_entry(reg, old_g: int, new_g: int, visible=None, groups=None):
    """(hist_uid, entry_index) of the step that decides which object is 'current' after a move: the
    first step of the operation the move ended on (or, going back, the one just undone)."""
    if groups is None:
        groups = global_groups(reg, visible)
    if not groups:
        return None
    if new_g < old_g:
        k = min(new_g, len(groups) - 1)
    else:
        k = max(0, min(new_g, len(groups)) - 1)
    _seq, hid, i = groups[k][0]
    return hid, i


# The kept groups of bl/runtime.py (_hist_sig, _groups, _extend_groups, _entry), its globals passed in: state is its
# _GROUPS, ver its _GROUPS_VER, reg its _REG (24.9, #137).
def hist_sig(h):
    return (tuple(h.members), len(h.entries), h.entries[0].seq if h.entries else 0,
            h.entries[-1].seq if h.entries else 0)


def kept_groups(state, ver, reg, vis) -> list:
    """global_groups, kept between calls: the slider, the header, the sidebar and Movie
    Mode ask for it on every redraw and every frame, and building it walks and sorts every step.
    A step recorded at the end of one history (the usual case) extends the kept groups; anything else
    (a history gains, loses or replaces steps or objects, what is visible changes) builds them again."""
    vis = frozenset(vis)
    sigs = {h.uid: hist_sig(h) for h in reg.histories.values()}
    key = (id(reg), reg.next_seq, vis, tuple(sorted(sigs.items())))
    if state.get("key") == key:
        return state["groups"]
    groups = extend_groups(state, reg, vis, sigs)
    if groups is None:
        groups = global_groups(reg, vis)
    state.clear()
    state.update(key=key, groups=groups, vis=vis, reg=id(reg), sigs=sigs,
                 ver=ver[0] + 1)
    ver[0] += 1
    return groups


def extend_groups(state, reg, vis, sigs):
    """The kept groups with the one step appended since they were built, or None to build again."""
    old = state.get("sigs")
    if old is None or state.get("vis") != vis or state.get("reg") != id(reg) or set(old) != set(sigs):
        return None
    grown = [u for u in sigs if sigs[u] != old[u]]
    if len(grown) != 1:
        return None
    u = grown[0]
    om, olen, ofirst, olast = old[u]
    m, n, first, last = sigs[u]
    if m != om or n != olen + 1 or (olen and first != ofirst) or last <= olast:
        return None
    h = reg.histories[u]
    groups = list(state["groups"])
    if vis is not None and not (set(h.members) & vis):
        return groups                                    # not on the visible timeline
    if groups and last <= groups[-1][-1][0]:
        return None                                      # not after every kept step: build again
    e = h.entries[-1]
    item = (e.seq, h.uid, n - 1)
    gk = _group_key(e)
    if gk != e.seq:                                      # D52: part of an operation already on it
        for gi in range(len(groups) - 1, -1, -1):
            g = groups[gi]
            if _group_key(_entry(reg, g[0])) == gk:
                groups[gi] = sorted(g + [item])
                return groups
    groups.append([item])
    return groups


def _entry(reg, t):
    _seq, hid, i = t
    return reg.histories[hid].entries[i]
