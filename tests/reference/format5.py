"""Format 5's save and open, as hindsight/core/persist.py had them before 24.7 (#135): the index part and the step
parts (registry_to_format5, _history_parts, _Part, _located, hand_over, take_back, index_doc, registry_from_format5,
parts_to_bytes), the raw steps a save encodes on threads (_encode_raw) and the header JSON (_json_default,
_meta_for_json, _hist_doc, _registry_doc). Moved unchanged but for the imports (dev/RUST_PLAN.md rule 1): the
registry, history, types and format 1 to 4 helpers are the reference copies; step.py's is_unknown is copied here (its
module is a facade); the step part bytes (ENGINE.part_build, part_read, part_salvage, index_build, index_read) were
the engine's before this move and stay so.
"""
from __future__ import annotations

import binascii
from . import exactjson as json  # json itself, floats exact under DAZ too (#215)
import os
import weakref
from itertools import accumulate
from zlib import crc32      # the value of the facade crc.py (rule 1: a reference never imports a facade)

import numpy as np

from hindsight.core.native import ENGINE
from .format4_reader import (REG_MAGIC, NewerFormatError, _U32, _entry, _put_history,  # noqa: F401
                             _settings_from_doc)
from .history import History
from .registry import Registry
from .delta import NORMAL     # a save writes raw steps at normal effort (#175)
from .types import Slice

WRITER = "Hindsight"            # replaced with "Hindsight <version>" by the add-on at register time


def _is_unknown(b) -> bool:
    """hindsight/core/step.py's is_unknown."""
    try:
        return ENGINE.step_encoding(b[:11]) not in ENGINE.ENCODINGS
    except ENGINE.CorruptStep:
        return False


def _json_default(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    return None   # non-serialisable (e.g. Snapshot objects); the blob keeps the real data


# meta keys whose (few distinct) string values are shared between the steps of a loaded file; `extra`


def _meta_for_json(meta: dict) -> dict:
    m = dict(meta or {})
    extra = m.get("extra")
    if isinstance(extra, dict) and "_snapshots" in extra:
        m["extra"] = {k: v for k, v in extra.items() if k != "_snapshots"}
    return m



# the raw steps a save encodes, the history header (format 5's writer)
# ---------------------------------------------------------------------------
# R066: the raw steps a save has to encode (the newest of each history are kept unpacked) are encoded on
# a few threads when there is much to encode: the engine packs and compresses without the GIL, so four
# threads take about a third of the time of one (64 strokes of a 1M mesh: about 50 ms on one).
_ENCODE_THREADS = min(4, os.cpu_count() or 1)
_PAR_MIN_BYTES = 4 << 20        # raw bytes to encode before threads pay
ENCODED_ON_THREADS = [0]        # tests: raw steps the last save encoded on threads


def _encode_raw(raw, codec: str) -> dict:
    """{id(entry): (bytes, crc)} of the raw steps `raw`, encoded on threads; {} when one thread is the better
    choice (then the save encodes them in place, as it always did). The bytes are the same."""
    ENCODED_ON_THREADS[0] = 0
    if _ENCODE_THREADS < 2:
        return {}
    if len(raw) < 2 or sum(e.nbytes() for e in raw) < _PAR_MIN_BYTES:
        return {}
    from concurrent.futures import ThreadPoolExecutor

    def enc(e):
        b = e.to_bytes(codec, NORMAL)
        return b, crc32(b) & 0xFFFFFFFF
    with ThreadPoolExecutor(max_workers=min(_ENCODE_THREADS, len(raw))) as pool:
        done = list(pool.map(enc, raw))
    ENCODED_ON_THREADS[0] = len(raw)
    return {id(e): r for e, r in zip(raw, done)}


def _hist_doc(h) -> dict:
    mt = h.morph_target
    return {"uid": h.uid, "members": list(h.members), "cursor": int(h.cursor), "enabled": bool(h.enabled),
            "morph_target": None if mt is None else int(mt), "n_entries": len(h.entries)}


def _registry_doc(reg, fmt: int, hjson: list) -> bytes:
    doc = {
        "version": fmt,
        "format": fmt,
        "writer": WRITER,
        "next_seq": int(reg.next_seq),
        "use_global": bool(reg.use_global),
        "preserve_modes": bool(reg.preserve_modes),
        "by_object": dict(reg.by_object),
        "disabled": sorted(getattr(reg, "disabled", ()) or ()),
        "everything": sorted(getattr(reg, "everything", ()) or ()),
        "saved": getattr(reg, "saved", None) or {},
        "histories": hjson,
    }
    if getattr(reg, "everything_chosen", False):
        doc["everything_chosen"] = True  # the file keeps it, so the default stays off (#61; older builds ignore it)
    sid = getattr(reg, "save_id", None)
    if sid:
        doc["save_id"] = str(sid)       # ties the crash journal to this save (ignored by older builds)
    return json.dumps(doc, separators=(",", ":"), default=_json_default).encode("utf-8")


# ---------------------------------------------------------------------------
# format 5: the index part and the step parts (dev/FORMAT5_LAYOUT.md; their bytes are the engine's, format5.rs)
# ---------------------------------------------------------------------------
# the index part's format number: 5 for format 5's layout; 6 since #175 (encoding 5 steps, metas through zstd), so
# a build before it says "saved by a newer Hindsight" and keeps the history untouched (owner point, #233)
INDEX_FORMAT = 6
PART_LIMIT = 4 << 20            # a step part is full at this many bytes of steps (a starting value, #41)
MOST_STEPS = 1 << 22            # #144: steps an index part may list for one history, 42 times the old step cap's
                                # most (100,000; no cap since decision 3, #283) and past any real history; more is
                                # MemoryError, needing no part data
# The stub on V1's Text: a V1 history header with no steps, so older builds say "saved by a newer Hindsight"
# and keep the Text as it is. V2 writes it and never reads it: it knows format 5 by its parts.
_STUB_JSON = b'{"format":5,"version":5,"writer":"Hindsight 2.0.0"}'
STUB = binascii.b2a_base64(REG_MAGIC + _U32.pack(len(_STUB_JSON)) + _STUB_JSON, newline=False).decode("ascii")


SAVE_WORK = {"encoded": 0, "built": 0}     # tests (#65): raw steps the last format 5 save encoded, step parts built
_NOWHERE = (None, -1)


class _Part:
    """A step part as Hindsight last built or read it (#65). A save hands the same bytes over again while its steps
    are the same Entry objects with the same bytes, and copies a raw step's bytes out of it, by offset. #125: its
    packed steps are read out of it by offset (types.Slice), so the history is held once; `bytes` is None while
    Blender holds it during a save (hand_over, take_back)."""
    __slots__ = ("bytes", "first", "listed", "keys", "offs", "lens", "crcs", "size")

    def __init__(self, part, first, listed, offs, lens, crcs):
        self.bytes, self.first, self.listed = part, int(first), listed
        self.offs, self.lens, self.crcs = list(offs), list(lens), list(crcs)
        self.size = sum(self.lens)
        self.keys = []

    def hold(self, entries) -> None:
        """Its steps, in order: weakly (a step that goes, cut or dropped, isn't kept alive by the last save's step
        parts), each with the bytes it holds (the packer swaps them whole, which a save then sees)."""
        self.keys = [(weakref.ref(e), id(e._bc)) for e in entries]

    def own(self) -> None:
        """#125: each packed step whose bytes this step part was built from is read out of it from now on, so it
        lets go of its own bytes (a raw step stays raw for the packer)."""
        for k, (ref, bc) in enumerate(self.keys):
            e = ref()
            if e is not None and e.step is None and id(e._bc) == bc:
                e._bc = (Slice(self, self.offs[k], self.lens[k]), self.crcs[k])
                self.keys[k] = (ref, id(e._bc))


def _located(cached) -> dict:
    """{id(entry): (step part, place in it)} of the steps in `cached` that are still the same bytes (the packer
    swaps a step's bytes whole, so a step it packed since is not found)."""
    loc = {}
    for p in cached:
        for k, (ref, bc) in enumerate(p.keys):
            e = ref()
            if e is not None and id(e._bc) == bc:
                loc[id(e)] = (p, k)
    return loc


def _history_parts(h, cached, loc, step_bytes, built: list) -> list:
    """The history's step parts: each step part in `cached` whose steps are all still there, in order, under the
    same numbers, handed over as it is (the open one only while no new step fits in it); the rest built, each up
    to PART_LIMIT bytes of steps and never across the start of a step part that may be reused.
    A step part numbers its first step from the first step the history ever recorded (#65): dropping the
    oldest steps rebuilds only the step part they were in. The step parts built are added to `built` too."""
    ents = h.entries
    # numbered from the first step still in a step part: the steps before it may be from a damaged one (#69)
    at = next(((i, hit) for i, e in enumerate(ents) if (hit := loc.get(id(e))) is not None), None)
    if at is not None:
        i, (p, k) = at
        base = max(0, p.first + k - i)
    else:
        base = cached[0].first if cached else 0
    out, i = [], 0
    while i < len(ents):
        p, k = loc.get(id(ents[i]), _NOWHERE)
        n = len(p.keys) if p is not None else 0
        if (k == 0 and p.first == base + i and i + n <= len(ents)
                and all(loc.get(id(ents[i + j])) == (p, j) for j in range(n))
                and (i + n == len(ents) or loc.get(id(ents[i + n]), _NOWHERE)[1] == 0     # a build stops there too
                     or p.size + len(step_bytes(ents[i + n])[0]) > PART_LIMIT)):
            out.append(p)
            i += n
            continue
        j, size, blobs, crcs = i, 0, [], []
        while j < len(ents):
            b, c = step_bytes(ents[j])
            if j > i and (size + len(b) > PART_LIMIT or loc.get(id(ents[j]), _NOWHERE)[1] == 0):
                break
            blobs.append(b)
            crcs.append(c)
            size += len(b)
            j += 1
        ms = json.dumps([_meta_for_json(e.meta) for e in ents[i:j]], separators=(",", ":"),
                        default=_json_default).encode("utf-8")
        part, begin, crc = ENGINE.part_build(base + i, blobs, crcs, ms)
        SAVE_WORK["built"] += 1
        lens = [len(b) for b in blobs]
        del blobs
        p = _Part(part, base + i, {"n": j - i, "len": len(part), "crc": crc, "begin": begin},
                  accumulate(lens[:-1], initial=begin), lens, crcs)
        p.hold(ents[i:j])
        out.append(p)
        built.append(p)
        i = j
    return out


def registry_to_format5(reg, codec: str = "auto"):
    """(index part, {history uid: [step parts]}): every step of the registry, in step parts of up to PART_LIMIT
    bytes of steps (a bigger step gets one of its own). The steps are copied, never decoded. #65: only the steps
    added since the step parts in `reg.parts` (the last save's, or the ones read at open) are encoded, and only
    the step parts they changed are built; `reg.parts` becomes this save's."""
    hists = list(reg.histories.values())
    old = getattr(reg, "parts", None) or {}
    locs = {h.uid: _located(old.get(h.uid, ())) for h in hists}
    raw = [e for h in hists for e in h.entries if e.step is not None and id(e) not in locs[h.uid]]
    SAVE_WORK.update(encoded=len(raw), built=0)
    done = _encode_raw(raw, codec)

    def step_bytes(e, loc):
        b, c = e._bc                    # R046: packed steps carry their CRC-32
        if b is not None:
            return (b.view() if type(b) is Slice else b), c
        hit = loc.get(id(e))
        if hit is not None:             # saved before: copied out of its step part, not encoded again
            p, k = hit
            return memoryview(p.bytes)[p.offs[k]:p.offs[k] + p.lens[k]], p.crcs[k]
        hit = done.get(id(e))
        if hit is None:
            b = e.to_bytes(codec, NORMAL)    # raw steps: normal effort (#175; main thread)
            hit = done[id(e)] = (b, crc32(b) & 0xFFFFFFFF)
        return hit

    hjson, out, new, built = [], {}, {}, []
    for h in hists:
        loc = locs[h.uid]
        ps = new[h.uid] = _history_parts(h, old.get(h.uid, ()), loc, lambda e: step_bytes(e, loc), built)
        out[h.uid] = [p.bytes for p in ps]
        hjson.append(dict(_hist_doc(h), parts=[p.listed for p in ps]))
    index = ENGINE.index_build(_registry_doc(reg, INDEX_FORMAT, hjson))
    del locs, done
    for p in built:                     # only once every step part is built: a save that fails changes no step
        p.own()
    reg.parts = new
    return index, out


def hand_over(reg, parts, put) -> None:
    """#125: while a save runs, Blender's copy of the step parts is the only one. put(history uid, number, bytes)
    gives Blender each step part in `parts` (registry_to_format5's), and Hindsight lets go of it straight away,
    there and in reg.parts (the peak is one step part above the history). The packer is drained first: nothing
    may read a saved step until take_back."""
    for uid, ps in parts.items():
        held = reg.parts.get(uid, ())
        for i in range(len(ps)):
            put(uid, i, ps[i])
            ps[i] = None
            if i < len(held):
                held[i].bytes = None


def take_back(reg, take) -> int:
    """#125: after the save (or a failed one), each step part handed over comes back: take(history uid, number)
    gives Blender's copy and lets go of it, or None when it is gone. A step part that is gone or isn't the bytes
    handed over (length and CRC-32 as listed) takes its packed steps with it, and the history is cut as damage
    cuts it. Returns how many steps were lost."""

    lost = 0
    for uid, ps in reg.parts.items():
        gone = set()
        for i, p in enumerate(ps):
            if p.bytes is None:
                b = take(uid, i)
                if b is not None and len(b) == p.listed["len"] and crc32(b) & 0xFFFFFFFF == p.listed["crc"]:
                    p.bytes = b
                else:
                    gone.add(id(p))
        h = reg.histories.get(uid)
        if not gone or h is None:
            continue
        slots = [None if type(e._bc[0]) is Slice and id(e._bc[0].part) in gone else e for e in h.entries]
        _put_history(reg, h, _hist_doc(h), slots, {"damaged": []})
        lost += len(slots) - len(h.entries)
        h.unknown = sum(1 for e in h.entries if e.step is None and _is_unknown(e._bc[0]))
    for uid, ps in reg.parts.items():
        reg.parts[uid] = [p for p in ps if p.bytes is not None]
    return lost


NEWER_STEP_LABEL = "Saved by a newer Hindsight"     # an unknown step whose meta is lost


def index_doc(index, index_copy):
    """The index part's JSON as a dict (`index_copy`'s when `index` is damaged), None when neither can be read."""
    for b in (index, index_copy):
        js = ENGINE.index_read(b) if b is not None else None
        if js is not None:
            return json.loads(bytes(js).decode("utf-8"))
    return None


def registry_from_format5(index, index_copy, take):
    """The registry from its index part (`index_copy` when `index` is damaged) and its step parts, asked for one
    at a time: take(history uid, number) gives a part's bytes, or None when it is missing (the add-on deletes
    Blender's copy as it hands it over). ValueError when neither index part can be read, NewerFormatError for
    a format from the future. A step part that doesn't match the index part is checked finer (#69,
    dev/FORMAT5_DAMAGE.md): the steps that are damaged, missing or can't be found are never applied, cut as
    registry_from_bytes cuts damaged steps; damage that lost nothing is listed in the report's "mended"."""

    doc = index_doc(index, index_copy)
    if doc is None:
        raise ValueError("damaged Hindsight history index (both copies)")
    found = int(doc.get("format", 0) or 0)
    if found > INDEX_FORMAT:
        raise NewerFormatError(found)
    reg = Registry()
    report = _settings_from_doc(reg, doc, found)
    report["unknown"] = []      # #66: only format 5 holds steps in a later encoding; formats 1 to 4 report as before
    report["mended"] = []       # #69: damage that lost nothing (an index copy, a step part's metas or step table)
    strings, max_seq = {}, [0]
    listed = there = 0          # over all histories: steps listed, bytes of step parts there
    if index is None or ENGINE.index_read(index) is None:
        report["mended"].append({"index": 0})       # read from index_copy; the next save writes both
    for hd in doc.get("histories", []):
        slots = []
        held = reg.parts[hd["uid"]] = []
        for i, pd in enumerate(hd.get("parts", [])):
            n, p, got, rows, part = int(pd["n"]), take(hd["uid"], i), None, None, None
            if not 0 <= n <= int(pd["len"]) // 8:
                # each step takes 8 bytes or more; the engine and the slots below trust n (#127 review 5)
                raise ValueError(f"the index part lists {n} steps for a step part of {pd['len']} bytes")
            if len(slots) + n > MOST_STEPS:
                raise MemoryError(f"the index part lists more than {MOST_STEPS} steps for one history")
            size = len(p) if p is not None else 0
            if n > size // 8 and n > (begin := int(pd.get("begin", 0))) // 8:
                # #144: neither its bytes nor its step table (12 bytes a step, before "begin") hold n steps, so "len"
                # lies; the n slots below would take memory no machine holds (macOS kills the process filling them)
                raise MemoryError(f"the index part lists {n} steps for a step part of {size} bytes whose steps begin "
                                  f"at byte {begin}")
            listed, there = listed + n, there + size
            if listed * 8 > there + MOST_STEPS * 8:     # the slots of lost steps are bounded over the whole file
                raise MemoryError(f"the index part lists {listed} steps in all for step parts of {there} bytes")
            if p is not None:
                try:
                    whole = len(p) == int(pd["len"]) and crc32(p) & 0xFFFFFFFF == int(pd["crc"])
                    if whole:
                        _first, offs, lens, crcs, metas = ENGINE.part_read(p)
                        rows = list(zip(offs, lens, crcs)) if len(offs) == n else None
                        part = _Part(p, _first, dict(pd), offs, lens, crcs)     # #125: steps read out of it
                    else:           # #69: checked finer; its steps found from the step table or by prefix
                        metas, rows = ENGINE.part_salvage(p, n, int(pd.get("begin", 0)))
                    metas = json.loads(bytes(metas).decode("utf-8")) if metas is not None else []
                    if rows is not None:
                        got = []

                        def lost():     # #11 review 3: an unknown step whose meta is lost (dev/FORMAT5_DAMAGE.md)
                            prev = next((e for e in reversed(slots + got) if e is not None), None)
                            return {"seq": prev.seq if prev is not None else 0, "label": NEWER_STEP_LABEL,
                                    "target": (hd.get("members") or [""])[0]}
                        for k, r in enumerate(rows):
                            got.append(None if r is None else _entry(
                                Slice(part, r[0], r[1]) if whole else p[r[0]:r[0] + r[1]],
                                metas[k] if k < len(metas) else None, r[2], strings, max_seq, lost))
                        if None not in got and whole:       # #65: the next save hands these bytes over again
                            part.hold(got)
                            held.append(part)
                        elif None not in got:   # every step found: nothing lost; the next save rebuilds it
                            report["mended"].append({"uid": hd["uid"], "part": i})
                except ValueError:          # damage (the engine's Corrupt* are ValueErrors); anything else fails
                    got = None              # the load, which keeps every part (#11 review 1)
            del p, part
            slots += got if got is not None else [None] * n
        h = History(hd["uid"], list(hd.get("members", [])))
        _put_history(reg, h, hd, slots, report)
        h.unknown = sum(1 for e in h.entries if _is_unknown(e._bc[0]))   # #66: kept as bytes, never decoded
        if h.unknown:
            report["unknown"].append({"uid": h.uid, "members": list(h.members), "n": h.unknown, "held": h.held()})
    if reg.next_seq <= max_seq[0]:
        reg.next_seq = max_seq[0] + 1
    reg.load_report = report
    return reg


def parts_to_bytes(parts) -> bytes:
    """The buffers in `parts` joined: the history as the .blend stores it (R061; earlier builds stored its
    base64 as text). One allocation of the final size."""
    return b"".join(parts)

