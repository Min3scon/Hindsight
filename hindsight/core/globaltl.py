"""Global timeline: every history's steps on one timeline, in step-number order.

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


def back_number(e):
    """A "Back to step N" says in extra["back"] which place N was: the number of its operation (0: the start). Else None."""
    extra = e.meta.get("extra") if isinstance(e.meta, dict) else None
    return extra.get("back") if isinstance(extra, dict) else None


def start_number(h) -> int:
    """The number of the place before h's first step. Not 0 after Delete Earlier Steps: a file closed without saving still has those."""
    return _group_key(h.entries[0]) - 1 if h.gone and h.entries else 0


def cursor_at(h, number, end=None) -> int:
    """h's cursor at that place: how many of its steps (before end) were made up to then."""
    return sum(_group_key(e) <= number for e in h.entries[:end])


def back_place(hists, key):
    """The number of the earlier place that shows what the list of hists shows right after the operation key, a Back. None: no
    place does (made in one object's list, others have gone on since)."""
    lo, hi = 0, key
    for h in hists:
        c = cursor_at(h, key)
        while c and (back := back_number(h.entries[c - 1])) is not None:
            c = cursor_at(h, back, c - 1)
        if c:
            lo = max(lo, _group_key(h.entries[c - 1]))
        if c < len(h.entries):
            hi = min(hi, _group_key(h.entries[c]))
    return lo if lo < hi else None


def beside(h, redo: bool) -> list:
    """(index, inverse) of the steps Blender's undo or redo may have crossed from here, the likely one first. A Back stands where N
    does: an undo there goes on from N, and a redo at N comes to the change after a Back to it."""
    c, back = h.cursor, back_number(h.entries[h.cursor - 1]) if h.cursor else None
    prev, nxt = [(c - 1, True)], [(c, False)]
    if back is not None and (n := cursor_at(h, back, c - 1)):
        prev.append((n - 1, True))
    nxt += [(i + 1, False) for i in range(len(h.entries) - 2, c - 1, -1) if (k := back_number(h.entries[i])) is not None
            and back_number(h.entries[i + 1]) is None and cursor_at(h, k, i) == c]
    return nxt + prev if redo else prev + nxt


def take_along(reg, h, was: int) -> list:
    """Blender's undo or redo took h from cursor was over a Back to place N, or from N over it: who has a Back of the same
    operation goes with it (it looks the same at both), or the slider would stand at neither. Returns them."""
    lo, hi = sorted((was, h.cursor))
    if hi - lo < 2 or (at := next((i for i in (hi - 1, hi - 2) if back_number(h.entries[i]) is not None), None)) is None:
        return []
    key, went = _group_key(h.entries[at]), []
    for x in reg.histories.values():
        j = next((i for i, e in enumerate(x.entries) if _group_key(e) == key and back_number(e) is not None), None) if x is not h else None
        if j is not None:
            n = cursor_at(x, back_number(x.entries[j]), j)
            if x.cursor == (j + 1 if h.cursor < was else n):
                x.cursor = n if h.cursor < was else j + 1
                went.append(x)
    return went


_FIRST = operator.itemgetter(0)


def global_groups(reg, visible=None) -> list:
    """The positions of the global timeline: one list of (seq, history uid, index) per operation,
    in the order of their first step. R073: the step metadata is read here directly (what _group_key and
    Entry.seq read, without a call per step: built when a file is opened, 10,000 steps took 67 ms)."""
    by = {}
    get = by.get
    for h in _visible_histories(reg, visible):
        uid = h.uid
        lo, hi = h.reach()       # #309: a step no jump can cross is no position (it would stop every other history)
        for i, e in enumerate(h.entries[lo:hi], lo):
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
            cur[h.uid] = e[1][k - 1] if k else h.reach()[0]
        return cur
    cur = {h.uid: h.reach()[0] for h in _visible_histories(reg, visible)}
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
    return moves_to(reg, plan_global_goto(reg, g, visible, groups, index))


def moves_to(reg, target: dict) -> list:
    """transition's moves for these histories: {history uid: cursor}."""
    undo, redo = [], []
    free, of = {}, {}
    hists = [h for uid in target if (h := reg.histories.get(uid)) is not None]
    for h in hists:
        for e in h.entries[min(target[h.uid], h.cursor):max(target[h.uid], h.cursor)]:
            of.setdefault(e.of, set()).add(h.uid)
    for h in hists:
        t = target[h.uid]
        one = len(h.members) == 1
        for i in range(t, h.cursor):
            undo.append((h.entries[i].seq, h.uid, i))
            free[(h.uid, i)] = one and _stroke(h.entries[i]) and len(of[h.entries[i].of]) == 1     # two histories' strokes on one mesh don't commute
        for i in range(h.cursor, t):
            redo.append((h.entries[i].seq, h.uid, i))
            free[(h.uid, i)] = one and _stroke(h.entries[i]) and len(of[h.entries[i].of]) == 1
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


BACK_LABEL = "Back in Global history"      # a step only so that another object stays as it was on screen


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
    # #755: what the person did decides, never the "Back" step of another object
    _seq, hid, i = next((t for t in groups[k] if reg.histories[t[1]].entries[t[2]].meta.get("label") != BACK_LABEL),
                        groups[k][0])
    return hid, i
