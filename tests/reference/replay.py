"""Journal replay, as hindsight/core/persist.py had it before 24.8 (#136): journal_belongs, _save_point,
_journal_entry, _group and replay (with its settle). Moved unchanged but for the imports (dev/RUST_PLAN.md rule 1):
History, read_header, step_from_bytes, Entry and _clamp_hist are the reference copies (the lazy imports from .history
and .step now find tests/reference/history.py and step.py).
"""
from __future__ import annotations

from .format4_reader import _SHARED_META, _clamp_hist
from .types import Entry


def journal_belongs(reg, records: list) -> bool:
    """Whether the journal records were written on top of this very save of the file.

    Every save gives the history a new ``save_id`` and writes it into the SAVE record that starts the
    journal again. A journal whose last SAVE names another save (the .blend was replaced by another
    save of the same path: a .blend1 renamed back, a copy, a crash between writing the file and
    resetting the journal) describes positions in a different history and must not be replayed.
    Files and journals of builds without save ids have none on either side and match as before.
    A marker that the parts of this save hold every step journaled before it (#124) counts as its SAVE."""
    rid = getattr(reg, "save_id", None) or None
    at = _save_point(records, rid)
    if at < 0:
        return not records or rid is None
    rtype, header, _p = records[at]
    return ((header or {}).get("parts" if rtype == "META" else "save_id") or None) == rid


def _save_point(records: list, rid) -> int:
    """Where the journal starts again on top of save `rid`: its last SAVE, or a later marker that the parts of save
    `rid` hold every step journaled before it (put on the Text when Hindsight was turned off, #124; #11 review 7).
    -1 when there is neither."""
    at = -1
    for i, (rtype, header, _p) in enumerate(records):
        if rtype == "SAVE" or (rid and rtype == "META" and not header.get("hist") and header.get("parts") == rid):
            at = i
    return at


def _journal_entry(payload, strings: dict, decode) -> Entry:
    """R064: a journaled step as an Entry holding its bytes, with the meta read from the step's header (no
    decompression, as for a step loaded from a history file; the journal's checksum covers the bytes). A
    step whose header can't be read that way (an older step format) is decoded as before."""
    from .step import read_header
    blob = payload if type(payload) is bytes else bytes(payload)
    try:
        meta = read_header(blob).get("meta")
    except Exception:
        meta = None
    if type(meta) is not dict or "seq" not in meta or "target" not in meta:
        return Entry(step=decode(blob))
    for k in _SHARED_META:
        v = meta.get(k)
        if type(v) is str:
            meta[k] = strings.setdefault(v, v)
    return Entry(blob=blob, meta=meta)


def _group(e) -> int:
    """The global position (one operation) a step belongs to: extra "op", or its own number."""
    meta = getattr(e, "meta", None)
    ex = (meta.get("extra") if isinstance(meta, dict) else getattr(e, "extra", None)) or {}
    try:
        return int(ex.get("op", e.seq))
    except (TypeError, ValueError):
        return e.seq


def replay(reg, records: list) -> int:
    """Apply journal records after the last SAVE onto reg. Returns records applied.

    Never touches meshes. The file on disk holds every mesh as it was at the last save, so each
    history has to come out with that state at its cursor and the steps recorded since then as steps
    ahead of it. The records describe what the session did to its own history, which can leave the
    saved state behind. Three cases get special care:
    - The session dropped more of the oldest steps than lie before the saved state (step cap, memory
      limit, Delete earlier steps). Those before it are dropped; the rest stay, and later positions in
      the records are shifted by their count (``skew``).
    - The session went back past the saved state and recorded a new step, which removed the steps
      leading to the saved state, or cleared the history while it stood somewhere else. Nothing
      recorded from there on can be reached from the saved mesh: that history stops being replayed
      (``stopped``) and keeps what it had (or stays empty after a clear).
    - A join rewrites the target's history as RESET plus every step again. Steps known from before
      are recognised by their number, and the cursor goes after the ones that are part of the file.
    - A join whose merged history lacks steps that lead from the file's state of one of its objects
      (that object's history was stopped, or the session had dropped steps recovery kept) has no
      position for the file's state either: it is left out too.
    - The steps of one operation in several histories are one global position (extra "op"). When one
      of them is left out, the others go too, with what follows them, so the global timeline never
      plays half an operation.
    A META record with "resync" and no history (written when a recovered file is opened) says that the
    session went on from the recovered state, so all of this bookkeeping starts again there.
    Records carry the id of the session that wrote them ("s"). The session named by the last SAVE (or a
    later "resync") owns the journal; records of another session (the same file open in a second
    Blender) are not replayed. Records without one (older builds) are. Opening a
    file that was changed without Hindsight writes what recovery needs to know about it: "mesh" in the
    RESET of a history left out (the fingerprints its later steps start from), "file_at" for a history
    that got a step for changed values (the file's state is after that step), "saved" for the values.

    ``reg.replay_report`` is {"stopped": {history uid: steps left out}, "gaps": [uids that end before a missing step], if any}. The last journaled cursor of a
    history is kept in ``h.recovered_cursor``."""
    from .history import History
    from .step import step_from_bytes

    strings = {}                     # label, mode, target and kind values shared between the steps
    start = _save_point(records, getattr(reg, "save_id", None)) + 1
    owner = (records[start - 1][1] or {}).get("s") if start else None
    known_members = {}
    for rtype, header, _p in records[:start]:
        if rtype == "META" and header.get("hist") and header.get("members") is not None:
            known_members[header["hist"]] = list(header["members"])

    def get_hist(uid, target=None):
        h = reg.histories.get(uid)
        if h is not None:
            return h
        members = known_members.get(uid)
        if not members:
            members = [target] if target else []
        h = History(uid, list(members))
        reg.histories[uid] = h
        for m in members:     # only real object uids (History may default members to [uid])
            reg.by_object.setdefault(m, uid)
        return h

    skew = {}        # uid -> steps kept at the head that the session had dropped
    gaps = {}        # uid -> True: a step before this one is missing, nothing more goes in
    stopped = {}     # uid -> steps left out since replaying this history stopped
    live = {}        # uid -> the session's own cursor, as a position in the recovered history
    resets = {}      # uid -> [was the session at the saved state?, steps put back, sources replayed
                     #         in full?, numbers of the file's steps that must come back]
    home = {}        # step number -> (part of the file's state?, from a history replayed in full?)
    absorbed = []    # (history, replayed in full?, file's steps) of those a join cleared just before
    left_ops = set()  # operations (global positions) that lost a step

    def settle(h):
        """Decide what the last RESET of h was, once the records after it show it."""
        st = resets.pop(h.uid, None)
        if st is None:
            return
        synced, n, whole, need = st
        if n == 0:
            if not synced:
                stopped.setdefault(h.uid, 0)          # cleared somewhere else: later steps don't fit
            return
        flags = [home.get(e.seq) for e in h.entries[:n]]
        p = 0
        while p < n and flags[p] is not None and flags[p][0]:
            p += 1
        back = {e.seq for e in h.entries[:n]}
        if (whole and need <= back and all(f is not None and f[1] for f in flags)
                and not any(f[0] for f in flags[p:])):
            h.cursor = p
        else:           # the steps of the file's state aren't one run at the start: no place for it
            stopped[h.uid] = stopped.get(h.uid, 0) + len(h.entries)
            left_ops.update(_group(e) for e in h.entries)
            h.entries = []
            h.cursor = 0
        _clamp_hist(h)

    max_seq = None
    applied = 0
    for rtype, header, payload in records[start:]:
        header = header or {}
        uid = header.get("hist")
        if rtype == "META" and not uid and header.get("resync"):
            owner = header.get("s", owner)          # a recovered session took the journal over
        elif owner is not None and header.get("s", owner) != owner:
            continue                                # written by another Blender with the file open
        if rtype not in ("RESET", "META", "STEP"):
            absorbed.clear()
        if rtype == "STEP":
            if not uid:
                continue
            if absorbed:
                # the first step after a join cleared the histories it took in. Without a RESET of
                # this one (they had no steps left) this is the join itself: it starts from their
                # objects as the session had them, which is the file's state only if they were
                # replayed in full
                if absorbed[-1][0] != uid and not all(c for _u, c, _s in absorbed) and uid not in stopped:
                    stopped[uid] = 0
                absorbed.clear()
            entry = _journal_entry(payload, strings, step_from_bytes)
            h = get_hist(uid, entry.target)
            max_seq = entry.seq if max_seq is None else max(max_seq, entry.seq)
            st = resets.get(uid)
            if st is not None:
                if entry.seq in home and uid not in stopped:
                    st[1] += 1                       # a step the history had before: put back
                else:
                    settle(h)
            k = skew.get(uid, 0)
            at = int(header.get("at", len(h.entries) - k)) + k
            if uid not in stopped and (uid in gaps or at > len(h.entries)):
                gaps[uid] = True
                left_ops.add(_group(entry))
                continue
            if uid not in stopped and at < h.cursor:
                stopped[uid] = 0                     # replaces steps that lead to the saved state
            if uid in stopped:
                stopped[uid] += 1
                left_ops.add(_group(entry))
                continue
            if 0 <= at < len(h.entries):
                h.entries = h.entries[:at]
            h.entries.append(entry)
            live[uid] = len(h.entries)
            _clamp_hist(h)
        elif rtype == "CURSOR":
            if not uid:
                continue
            if uid in gaps:
                continue
            h = get_hist(uid)
            h.recovered_cursor = int(header.get("cursor", 0))
            live[uid] = h.recovered_cursor + skew.get(uid, 0)
        elif rtype == "TRUNC":
            if not uid:
                continue
            if uid in gaps:
                continue
            h = get_hist(uid)
            settle(h)
            keep = max(0, int(header.get("keep", len(h.entries)))) + skew.get(uid, 0)
            if uid not in stopped and keep < h.cursor:
                stopped[uid] = 0                     # removes steps that lead to the saved state
            if uid in stopped:
                continue
            h.entries = h.entries[:keep]
            _clamp_hist(h)
        elif rtype == "DROP":
            if not uid:
                continue
            if uid in gaps:
                continue
            h = get_hist(uid)
            settle(h)
            if uid in stopped:
                continue
            k = skew.get(uid, 0)
            n = max(0, min(int(header.get("n", 0)), len(h.entries) - k))
            d = min(n, h.cursor)                     # only steps before the saved state may go
            mt = h.morph_target
            if d:
                h.drop_oldest(d)
            if mt is not None and mt - k < n:
                h.morph_target = None                # the session dropped its morph target
            if n > d:
                skew[uid] = k + n - d
            if uid in live:
                live[uid] = max(0, live[uid] - d)
            _clamp_hist(h)
        elif rtype == "RESET":
            if not uid:
                continue
            h = get_hist(uid)
            settle(h)
            gaps.pop(uid, None)                     # written again from here
            clean = uid not in stopped and not skew.get(uid)
            at = header.get("at")
            where = live.get(uid, h.cursor) if at is None else int(at) + skew.get(uid, 0)
            for i, e in enumerate(h.entries):
                home[e.seq] = (i < h.cursor, clean)
            infile = {e.seq for e in h.entries[:h.cursor]}
            if at is None and "mesh" not in header:
                # a join (joinsep writes no "at"): the histories it cleared just before go into this
                # one. The file's state of their objects is only reachable if every one of them, this
                # one too, was replayed in full, and once every step of the file's state is back
                # (a crash can stop the join half way through writing them)
                whole = clean and all(c for _u, c, _s in absorbed)
                need = infile.union(*(s for _u, _c, s in absorbed))
                resets[uid] = [clean and where == h.cursor, 0, whole, need]
                absorbed.append((uid, clean, infile))
            else:
                resets[uid] = [clean and where == h.cursor, 0, True, set()]
            prints = header.get("mesh")          # cleared at load because a mesh was changed outside
            if isinstance(prints, dict) and isinstance(getattr(reg, "saved", None), dict):
                for m, fp in prints.items():     # later steps were recorded on that mesh
                    rec = reg.saved.get(m)
                    reg.saved[m] = dict(rec, mesh=fp) if isinstance(rec, dict) else {"mesh": fp}
            h.entries = []
            h.cursor = 0
            h.morph_target = None
            skew.pop(uid, None)
            live[uid] = 0
        elif rtype == "META_EVERYTHING":
            t = header.get("uid")
            if "unnamed" in header:
                # #104: ids given since the save are not in the .blend, so their records find nothing:
                # on or off for those objects (the default ended, or the whole file was switched)
                reg.unnamed_on = bool(header["unnamed"])
            elif t and hasattr(reg, "everything"):
                on = bool(header.get("on"))
                (reg.everything.add if on else reg.everything.discard)(t)
                if hasattr(reg, "named_off"):
                    (reg.named_off.discard if on else reg.named_off.add)(t)
                if not on:                      # #104: switched off is a choice the file keeps (#61)
                    reg.everything_chosen = True
        elif rtype == "META":
            if not uid:
                if header.get("resync"):
                    for u in list(resets):
                        settle(reg.histories[u])
                    skew.clear(); stopped.clear(); gaps.clear(); live.clear()
                    applied += 1
                elif isinstance(header.get("saved"), dict):      # objects as the file holds them now
                    if isinstance(getattr(reg, "saved", None), dict):
                        reg.saved.update(header["saved"])
                    applied += 1
                continue
            h = get_hist(uid)
            if "file_at" in header and uid not in stopped:
                # a step made when the file was opened, for changes the file already holds
                settle(h)
                h.cursor = int(header["file_at"]) + skew.get(uid, 0)
                live[uid] = h.cursor
            if header.get("members") is not None:
                h.members = list(header["members"])
                known_members[uid] = list(h.members)
                for m in h.members:
                    reg.by_object[m] = uid
            if "enabled" in header:
                h.enabled = bool(header["enabled"])
            if "morph_target" in header and uid not in stopped:
                mt = header["morph_target"]
                h.morph_target = None if mt is None else int(mt) + skew.get(uid, 0)
            _clamp_hist(h)
        else:
            continue
        applied += 1
    for u in list(resets):
        settle(reg.histories[u])
    # A crash in the middle of a join can leave an object pointing at a history that no longer lists
    # it (the join cleared it and was cut off before the merged history was written). It stays that
    # object's history, or jumps would move the cursor without moving its mesh.
    for m, u in list(reg.by_object.items()):
        h = reg.histories.get(u)
        if h is None:
            del reg.by_object[m]
        elif m not in h.members:
            h.members.append(m)
    # One operation is one global position: no history keeps a step of an operation that lost a step
    # elsewhere, nor what comes after it (its later steps start from that step's result). Steps of the
    # file's state (before the cursor) are never touched: an operation is either all in the file or not.
    while left_ops:
        more = set()
        for h in reg.histories.values():
            for i in range(h.cursor, len(h.entries)):
                if _group(h.entries[i]) in left_ops:
                    cut = h.entries[i:]
                    more.update(_group(e) for e in cut)
                    h.entries = h.entries[:i]
                    stopped[h.uid] = stopped.get(h.uid, 0) + len(cut)
                    _clamp_hist(h)
                    break
        if not more - left_ops:
            break
        left_ops |= more
    reg.replay_report = {"stopped": {u: n for u, n in stopped.items() if n}}
    if gaps:
        reg.replay_report["gaps"] = list(gaps)
    if max_seq is not None and reg.next_seq <= max_seq:
        reg.next_seq = int(max_seq) + 1
    return applied
