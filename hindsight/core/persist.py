"""Registry serialisation, sidecar folder and journal replay (pure Python, no bpy).

Registry blob (``history.hsr`` / embedded ID property):

    b"HSR1" | u32 json_len | JSON | for each history, for each entry: u64 len | Entry.to_bytes()

JSON = {"version", "format", "writer", "next_seq", "use_global", "preserve_modes", "by_object",
        "disabled", "everything", "histories": [{"uid", "members", "cursor", "enabled", "morph_target",
                                   "n_entries", "metas": [entry.meta, ...], "crcs": [...]}]}

A history also has "waits" while steps that came back after a crash are ahead and weren't shown (#628): the place of the
first of them, counted from 0; the next change goes after them. Older readers skip the field and open every step; a change
made there cuts the steps after the cursor.

Entry metas are stored in the JSON so loading never unpacks a step: entries come back as
``Entry(blob=..., meta=...)``.

Format versions (``format``, falling back to ``version`` for files written before it existed):
  1  beta 1. No checksums.
  2  beta 2 work in progress. Adds ``format``, ``writer`` and a CRC-32 per step (``crcs``). The
     binary layout is unchanged, so beta 1 can still read format 2 files (it ignores the new keys).
  3  beta 2 work in progress. New steps use the format 3 step blob (see step.py: smaller, with its
     own checksum), and the file ends with b"HSRT" + u32 CRC-32 of the JSON header. Beta 1 can open
     these files but can't play back format 3 steps; it saves them back unchanged.
  4  beta 2. Steps may carry data records (adapters other than the mesh recorder; step blob
     version 4). Otherwise the same as format 3.
Loading formats 1 and 2 needs no conversion: their steps are read as they are (and re-packed in the
background later, see store.Packer); every step gets a checksum on the next save.
A file with a format newer than FORMAT_VERSION is refused with NewerFormatError (nothing is
guessed and nothing is overwritten). Damaged steps are never applied: a history keeps the steps
between the damaged ones that are reachable from the saved position, and the loss is listed
in ``reg.load_report``.
"""
from __future__ import annotations

import binascii
import functools
import json
import operator
import os
import re
import struct
import time
import traceback
import weakref
from itertools import accumulate
from math import inf
from .crc import crc32

import numpy as np

from .types import Entry, Slice

REG_MAGIC = b"HSR1"
FORMAT_VERSION = 4
TRAILER = b"HSRT"
WRITER = "Hindsight"            # replaced with "Hindsight <version>" by the add-on at register time


class NewerFormatError(ValueError):
    """The history was written by a newer Hindsight; this one must not guess at it."""

    def __init__(self, found: int):
        super().__init__(f"history format {found} is newer than this Hindsight understands ({FORMAT_VERSION})")
        self.found = found
HSR_NAME = "history.hsr"
INDEX_NAME = "index.json"

_U32 = struct.Struct("<I")
_U64 = struct.Struct("<Q")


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
# is never shared (callers may change it)
_SHARED_META = ("label", "mode", "target", "kind")


def _meta_for_json(meta: dict) -> dict:
    m = dict(meta or {})
    extra = m.get("extra")
    if isinstance(extra, dict) and "_snapshots" in extra:
        m["extra"] = {k: v for k, v in extra.items() if k != "_snapshots"}
    return m


def _clamp_hist(h) -> None:
    n = len(h.entries)
    if h.cursor > n:
        h.cursor = n
    if h.cursor < 0:
        h.cursor = 0
    mt = getattr(h, "morph_target", None)
    if mt is not None and (mt > n or mt < 0):
        h.morph_target = None


# ---------------------------------------------------------------------------
# registry <-> bytes
# ---------------------------------------------------------------------------
def registry_to_bytes(reg, codec: str = "auto") -> bytes:
    return b"".join(registry_parts(reg, codec))


# R066: the raw steps a save has to encode (the newest of each history are kept unpacked) are encoded on
# a few threads when there is much to encode: the engine packs and compresses without the GIL, so four
# threads take about a third of the time of one (64 strokes of a 1M mesh: about 50 ms on one).
_ENCODE_THREADS = min(4, os.cpu_count() or 1)
_PAR_MIN_BYTES = 4 << 20        # raw bytes to encode before threads pay
PYTHON_THREADS = [True]         # False up to Blender 5.0 (#481): the engine's own thread helps instead
ENCODED_ON_THREADS = [0]        # tests: raw steps the last save encoded on threads


NOT_ENCODED: list = []          # (name, kind of error) of the steps the last save could not encode


def _encoded(e, codec: str) -> bytes:
    """The bytes of the raw step `e`; when it can't be encoded, a step with its name that no jump crosses: the others are saved."""
    try:
        return e.to_bytes(codec, 0)
    except (MemoryError, AssertionError):       # the save says it, and the file keeps the last one's history; a check of the tests
        raise
    except Exception as err:
        from .step import bare
        NOT_ENCODED.append((e.step.label, type(err).__name__))
        return bare(e.step, codec)


def _encode_raw(raw, codec: str) -> dict:
    """{id(entry): (bytes, crc)} of the raw steps `raw`, encoded on threads; {} when one thread is the better
    choice (then the save encodes them in place, as it always did). The bytes are the same."""
    ENCODED_ON_THREADS[0] = 0
    if _ENCODE_THREADS < 2:
        return {}
    if len(raw) < 2 or sum(e.nbytes() for e in raw) < _PAR_MIN_BYTES:
        return {}
    if not PYTHON_THREADS[0]:      # the engine begins with the oldest, this thread with the newest
        from .step import step_to_bytes
        jobs = [(id(e), step_to_bytes(e.step, codec, 0, later=True)) for e in raw]
        ENCODED_ON_THREADS[0] = len(raw)
        return {k: (b, crc32(b) & 0xFFFFFFFF) for k, b in ((k, job.result()) for k, job in reversed(jobs))}
    from concurrent.futures import ThreadPoolExecutor

    def enc(e):
        b = _encoded(e, codec)
        return b, crc32(b) & 0xFFFFFFFF
    with ThreadPoolExecutor(max_workers=min(_ENCODE_THREADS, len(raw))) as pool:
        done = list(pool.map(enc, raw))
    ENCODED_ON_THREADS[0] = len(raw)
    return {id(e): r for e, r in zip(raw, done)}


def registry_parts(reg, codec: str = "auto") -> list:
    """The registry blob as a list of buffers (the step blobs themselves, not copies): written to a
    file one after another, the history is never held twice while saving."""
    hists = list(reg.histories.values())
    pre = _encode_raw([e for h in hists for e in h.entries if e.step is not None], codec)
    blobs = []
    hjson = []
    for h in hists:
        b, crcs, metas = _hist_steps(h, pre, codec)
        blobs += b
        hjson.append(dict(_hist_doc(h), metas=metas, crcs=crcs))
    js = _registry_doc(reg, FORMAT_VERSION, hjson)
    parts = [REG_MAGIC, _U32.pack(len(js)), js]
    for b in blobs:
        parts.append(_U64.pack(len(b)))
        parts.append(b)
    parts += [TRAILER, _U32.pack(crc32(js) & 0xFFFFFFFF)]
    return parts


def _hist_steps(h, pre, codec: str):
    """A history's steps as a save writes them: (bytes, CRC-32s, metas). Packed steps as they are, raw ones in
    the quick encoding (from `pre` when they were encoded on threads)."""
    blobs, crcs, metas = [], [], []
    for e in h.entries:
        b, crc = e.blob_crc()               # R046: packed steps carry their CRC-32
        if b is None:
            hit = pre.get(id(e))
            if hit is not None:
                b, crc = hit
            else:
                b = e.to_bytes(codec, 0)    # raw steps: the quick form (main thread)
                crc = crc32(b) & 0xFFFFFFFF
        blobs.append(b)
        crcs.append(crc)
        metas.append(_meta_for_json(e.meta))
    return blobs, crcs, metas


def _hist_doc(h) -> dict:
    mt = h.morph_target
    return {"uid": h.uid, "members": list(h.members), "cursor": int(h.cursor), "enabled": bool(h.enabled),
            "morph_target": None if mt is None else int(mt), "n_entries": len(h.entries),
            **({} if (at := h.waits_at()) is None else {"waits": at})}      # #628: a change goes after the steps ahead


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
        "files": getattr(reg, "files_out", {}),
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
FORMAT5 = 5
PART_LIMIT = 4 << 20            # a step part is full at this many bytes of steps (a starting value, #41)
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
    swaps a step's bytes whole, so a step it packed since is not found). A raw step whose bytes there are a wall
    could not be encoded then: it isn't found either, so this save tries it again."""
    from .step import is_wall
    loc = {}
    for p in cached:
        for k, (ref, bc) in enumerate(p.keys):
            e = ref()
            if e is not None and id(e._bc) == bc and not (e.step is not None and is_wall(p.bytes[p.offs[k]:p.offs[k] + 11])):
                loc[id(e)] = (p, k)
    return loc


def _history_parts(h, cached, loc, step_bytes, built: list) -> list:
    """The history's step parts: each step part in `cached` whose steps are all still there, in order, under the
    same numbers, handed over as it is (the open one only while no new step fits in it); the rest built, each up
    to PART_LIMIT bytes of steps and never across the start of a step part that may be reused.
    A step part numbers its first step from the first step the history ever recorded (#65): dropping the
    oldest steps rebuilds only the step part they were in. The step parts built are added to `built` too."""
    from .native import ENGINE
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
    NOT_ENCODED.clear()
    try:
        done = _encode_raw(raw, codec)
    except Exception:                   # one by one, then
        done = {}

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
            b = _encoded(e, codec)      # raw steps: the quick form (main thread)
            hit = done[id(e)] = (b, crc32(b) & 0xFFFFFFFF)
        return hit

    hjson, out, new, built = [], {}, {}, []
    for h in hists:
        loc = locs[h.uid]
        ps = new[h.uid] = _history_parts(h, old.get(h.uid, ()), loc, lambda e: step_bytes(e, loc), built)
        out[h.uid] = [p.bytes for p in ps]
        hjson.append(dict(_hist_doc(h), parts=[p.listed for p in ps]))
    from .native import ENGINE
    index = ENGINE.index_build(_registry_doc(reg, FORMAT5, hjson))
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
    from .step import is_unknown as _is_unknown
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
    from .native import ENGINE
    from .step import text_of
    for b in (index, index_copy):
        js = ENGINE.index_read(b) if b is not None else None
        if js is not None:
            return json.loads(text_of(js))
    return None


def registry_from_format5(index, index_copy, take):
    """The registry from its index part (`index_copy` when `index` is damaged) and its step parts, asked for one
    at a time: take(history uid, number) gives a part's bytes, or None when it is missing (the add-on deletes
    Blender's copy as it hands it over). ValueError when neither index part can be read, NewerFormatError for
    a format from the future. A step part that doesn't match the index part is checked finer (#69,
    dev/FORMAT5_DAMAGE.md): the steps that are damaged, missing or can't be found are never applied, cut as
    registry_from_bytes cuts damaged steps; damage that lost nothing is listed in the report's "mended"."""
    from .history import History
    from .native import ENGINE
    from .registry import Registry
    from .step import is_unknown as _is_unknown, is_wall
    doc = index_doc(index, index_copy)
    if doc is None:
        raise ValueError("damaged Hindsight history index (both copies)")
    found = int(doc.get("format", 0) or 0)
    if found > FORMAT5:
        raise NewerFormatError(found)
    reg = Registry()
    report = _settings_from_doc(reg, doc, found)
    report["unknown"] = []      # #66: only format 5 holds steps in a later encoding; formats 1 to 4 report as before
    report["mended"] = []       # #69: damage that lost nothing (an index copy, a step part's metas or step table)
    strings, max_seq = {}, [0]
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
        newer = sum(1 for e in h.entries if _is_unknown(e._bc[0]) and not is_wall(e._bc[0])) if h.unknown else 0
        if newer:
            report["unknown"].append({"uid": h.uid, "members": list(h.members), "n": newer, "held": h.held()})
    if reg.next_seq <= max_seq[0]:
        reg.next_seq = max_seq[0] + 1
    reg.load_report = report
    return reg


def parts_to_bytes(parts) -> bytes:
    """The buffers in `parts` joined: the history as the .blend stores it (R061; earlier builds stored its
    base64 as text). One allocation of the final size."""
    return b"".join(parts)


class _FileBytes:
    """A history file read in slices (each slice is read when asked for), so loading holds each
    step once instead of the whole file plus every step."""

    def __init__(self, fh):
        self._fh = fh
        self._n = os.fstat(fh.fileno()).st_size
        self._pos = None              # where the file is now (steps are read in order: no seeks)

    def __len__(self) -> int:
        return self._n

    def __getitem__(self, sl: slice) -> bytes:
        start, stop = sl.start, sl.stop
        if start is None or stop is None or start < 0 or stop < 0 or stop > self._n:
            start, stop, _step = sl.indices(self._n)
        if start != self._pos:
            self._fh.seek(start)
        out = self._fh.read(max(0, stop - start))
        self._pos = start + len(out)
        return out


def registry_from_bytes(b):
    """Parse a registry blob (bytes, or a history file through _FileBytes). Raises ValueError if it
    is not a Hindsight blob at all, and NewerFormatError for a format from the future. Damaged or
    missing steps are dropped (never applied) and reported in ``reg.load_report``."""
    from .history import History
    from .registry import Registry

    mv = b if isinstance(b, _FileBytes) else memoryview(b)
    if len(mv) < 8 or bytes(mv[:4]) != REG_MAGIC:
        raise ValueError("not a Hindsight registry blob")
    (jlen,) = _U32.unpack(mv[4:8])
    pos = 8 + jlen
    if pos > len(mv):
        raise ValueError("truncated Hindsight registry blob (header)")
    try:
        from .step import text_of
        doc = json.loads(text_of(mv[8:pos]))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"damaged Hindsight registry header: {exc}") from exc
    found = int(doc.get("format", doc.get("version", 1)) or 1)
    if found > FORMAT_VERSION:
        raise NewerFormatError(found)
    if found >= 3 and len(mv) >= pos + 8 and bytes(mv[-8:-4]) == TRAILER:
        (want,) = _U32.unpack(mv[len(mv) - 4:])
        if crc32(mv[8:pos]) & 0xFFFFFFFF != want:
            raise ValueError("damaged Hindsight registry header (checksum)")

    reg = Registry()
    report = _settings_from_doc(reg, doc, found)
    max_seq = [0]
    strings = {}                     # per load: label, mode, target and kind values shared between steps
    truncated = False
    size = len(mv)
    for hd in doc.get("histories", []):
        h = History(hd["uid"], list(hd.get("members", [])))
        metas = hd.get("metas", [])
        crcs = hd.get("crcs")
        want = int(hd.get("n_entries", 0))
        slots = []       # per stored step: its Entry, or None when it is damaged or missing
        for i in range(want):
            if truncated or pos + 8 > size:
                truncated = True
                slots.append(None)
                continue
            (n,) = _U64.unpack(mv[pos:pos + 8])
            pos += 8
            if pos + n > size:
                truncated = True
                slots.append(None)
                continue
            blob = bytes(mv[pos:pos + n])
            pos += n
            crc = crc32(blob) & 0xFFFFFFFF
            if crcs is not None and i < len(crcs) and crc != int(crcs[i]):
                slots.append(None)
                continue
            slots.append(_entry(blob, metas[i] if i < len(metas) else None, crc, strings, max_seq))
        _put_history(reg, h, hd, slots, report)
    if reg.next_seq <= max_seq[0]:
        reg.next_seq = max_seq[0] + 1
    reg.load_report = report
    return reg


def _settings_from_doc(reg, doc, found) -> dict:
    """The registry's settings from a saved header (format 1 to 5); the load report to fill in."""
    report = {"format": found, "writer": doc.get("writer", "Hindsight 1.0.0-beta.1 or older"),
              "migrated": found < FORMAT_VERSION, "damaged": []}
    reg.next_seq = int(doc.get("next_seq", 1))
    reg.use_global = bool(doc.get("use_global", False))
    reg.preserve_modes = bool(doc.get("preserve_modes", True))
    reg.by_object = dict(doc.get("by_object", {}))
    saved = doc.get("saved")
    files = doc.get("files")            # damaged, it costs at most the names
    reg.files = {t: q for t, q in files.items() if t.startswith("hs:") and isinstance(q, str) and "\0" not in q} if isinstance(files, dict) else {}
    reg.whole_paths = "files" not in doc
    # notes that can't be read: one that can't be read for every object, so none counts as unchanged
    reg.saved = dict(saved) if isinstance(saved, dict) else {} if saved is None else dict.fromkeys(reg.by_object)
    reg.unnoted = {u: "saved" not in doc for u in reg.by_object if u not in reg.saved}
    sid = doc.get("save_id")
    reg.save_id = str(sid) if sid else None
    if hasattr(reg, "disabled"):
        reg.disabled = set(doc.get("disabled", []))
    if hasattr(reg, "everything"):
        reg.everything = set(doc.get("everything", []))
    reg.everything_chosen = bool(doc.get("everything_chosen", False))
    return report


def _entry(blob, meta, crc, strings: dict, max_seq: list, lost=None):
    """A saved step as an Entry, or None when it has no meta and its own bytes can't give one; a step in an
    unknown encoding gets the meta `lost()` gives instead, when there is a `lost`."""
    if meta is None:
        from .step import UnknownEncoding, step_from_bytes
        try:
            meta = step_from_bytes(blob[:]).meta()      # a Slice gives a copy
        except UnknownEncoding:
            if lost is None:
                return None
            meta = lost()
        except MemoryError:
            raise                       # not damage: the load fails and keeps every part (#11 review 1)
        except Exception:
            return None
    if type(meta) is dict:
        for k in _SHARED_META:      # equal strings become one object (json makes one per step)
            v = meta.get(k)
            if type(v) is str:
                meta[k] = strings.setdefault(v, v)
    try:
        max_seq[0] = max(max_seq[0], int(meta.get("seq", 0)))
    except (TypeError, ValueError, AttributeError):
        pass
    return Entry(blob=blob, meta=meta, crc=crc)


def _put_history(reg, h, hd, slots: list, report: dict) -> None:
    """History `h` from its saved header and its steps (None where one is damaged or missing), into `reg`."""
    want = len(slots)
    saved_cursor = max(0, min(int(hd.get("cursor", want)), want))
    bad = [i for i, e in enumerate(slots) if e is None]
    mt = hd.get("morph_target")
    mt = None if mt is None else int(mt)
    at, lo = hd.get("waits"), 0
    if not bad:
        entries, cursor = slots, saved_cursor
    else:
        # Every step undoes and redoes itself, so a damaged step cuts the history in two: the
        # object was saved after the steps up to the cursor, and only the steps between the last
        # damaged one before the cursor and the first damaged one after it can be reached from
        # there. That run is kept (as if the oldest steps had been dropped by the step cap).
        early = [i for i in bad if i < saved_cursor]
        late = [i for i in bad if i >= saved_cursor]
        lo = early[-1] + 1 if early else 0
        hi = late[0] if late else want
        entries, cursor = slots[lo:hi], saved_cursor - lo
        if mt is not None:
            mt = mt - lo if lo <= mt <= hi else None
        report["damaged"].append({"uid": h.uid, "members": list(h.members), "kept": len(entries),
                                  "lost": want - len(entries), "before_saved": bool(early),
                                  "lost_before": lo})
    h.entries = entries
    h.cursor = cursor
    h.gone += lo
    h.enabled = bool(hd.get("enabled", True))
    h.morph_target = mt
    h.waits = entries[at - lo] if type(at) is int and lo <= at < lo + len(entries) else False
    _clamp_hist(h)
    reg.histories[h.uid] = h


# ---------------------------------------------------------------------------
# sidecar folder
# ---------------------------------------------------------------------------
def sidecar_dir(blend_path: str) -> str:
    d = os.path.dirname(os.path.abspath(blend_path))
    stem = os.path.splitext(os.path.basename(blend_path))[0]
    return os.path.join(d, stem + "_hindsight")


def load_sidecar(blend_path: str):
    path = os.path.join(sidecar_dir(blend_path), HSR_NAME)
    if not os.path.isfile(path):
        return None
    with open(path, "rb", buffering=1 << 20) as fh:   # the steps are read one by one
        return registry_from_bytes(_FileBytes(fh))


def sidecar_file(blend_path: str) -> str:
    return os.path.join(sidecar_dir(blend_path), HSR_NAME)


def set_aside(path: str) -> str | None:
    """Rename an unreadable history file so the next save can't overwrite it. Returns the new name."""
    if not os.path.isfile(path):
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = f"{path}.unreadable-{stamp}"
    n = 1
    while os.path.exists(dst):
        n += 1
        dst = f"{path}.unreadable-{stamp}-{n}"
    os.replace(path, dst)
    return dst


def sidecar_missing(blend_path: str, expected: bool) -> bool:
    return bool(expected) and not os.path.isdir(sidecar_dir(blend_path))


# ---------------------------------------------------------------------------
# journal replay
# ---------------------------------------------------------------------------
def damage_seen(records: list, crc: int = 0) -> int:
    """A checksum of the damaged bytes in these records, 0 without any (#646). crc: of those before them."""
    for _t, header, _p in records:
        if type(raw := (header or {}).get("raw")) is bytes:         # no header read from JSON has bytes
            crc = crc32(raw, crc)
    return crc


def _save_ids(reg) -> list:
    """What a SAVE record of this save names: its id, or the sample of a file saved without any step."""
    return [getattr(reg, "save_id", None) or (getattr(reg, "file", None) or [None])[-1]]


def journal_belongs(reg, records: list) -> bool:
    """Whether the journal records were written on top of this very save of the file.

    Every save gives the history a new ``save_id`` and writes it into the SAVE record that starts the
    journal again. A journal whose last SAVE names another save (the .blend was replaced by another
    save of the same path: a .blend1 renamed back, a copy, a crash between writing the file and
    resetting the journal) describes positions in a different history and must not be replayed.
    Files and journals of builds without save ids have none on either side and match as before.
    A file saved without any step has no history to hold an id: its size, time and a sample of it stand for one (``file``, #592).
    A marker that the parts of this save hold every step journaled before it (#124) counts as its SAVE."""
    rid = getattr(reg, "save_id", None) or None
    at = _save_point(records, rid, _save_ids(reg))
    if at < 0:
        return not records or rid is None
    rtype, header, _p = records[at]
    header = header or {}
    if rtype == "DAMAGED":
        return True                                 # _save_point: it names this save
    return ((header.get("parts" if rtype == "META" else "save_id") or None) == rid
            and _same_file(header.get("file"), getattr(reg, "file", None)))


def _same_file(a, b) -> bool:
    """[size, time, sample]: some disks (FAT) keep the time in steps of 2 seconds."""
    return a == b or bool(a and b and a[0] == b[0] and a[2:] == b[2:] and abs(a[1] - b[1]) <= 2_000_000_000)


def _save_point(records: list, rid, names=()) -> int:
    """Where the journal starts again on top of save `rid`: its last SAVE, or a later marker that the parts of save
    `rid` hold every step journaled before it (put on the Text when Hindsight was turned off, #124; #11 review 7).
    -1 when there is neither. A damaged one counts if it still names one of `names`."""
    at = -1
    for i, (rtype, header, _p) in enumerate(records):
        if (rtype == "SAVE" or (rtype == "DAMAGED" and _names_one(header, names))
                or (rid and rtype == "META" and not header.get("hist") and header.get("parts") == rid)):
            at = i
    return at


def _names_one(header, ids):
    """Which of ids (of 12 characters or more) a damaged record's header names, None if nobody can say: half of an id
    is as good as the whole, and one changed byte leaves a half."""
    head = header.get("head") or b""
    found = [(i, u) for u in ids if isinstance(u, str) and len(u) >= 12 for part in (u[:len(u) // 2], u[len(u) // 2:])
             if (i := head.find(part.encode())) >= 0]
    return min(found)[1] if found else None


def unsaved_steps(reg, records: list) -> int:
    """How many steps of these records the saved history `reg` doesn't hold, one operation on several objects counted
    once. 0 for the records of another save. Reads only: reg stays as it is."""
    if not journal_belongs(reg, records):
        return 0
    from .step import CorruptStep, UnknownEncoding, step_from_bytes
    had = {e.seq for h in reg.all() for e in h.entries}
    steps, strings = {}, {}             # history -> {position: operation}
    for rtype, header, payload in records[_save_point(records, getattr(reg, "save_id", None) or None, _save_ids(reg)) + 1:]:
        uid, at = header.get("hist"), {"STEP": "at", "TRUNC": "keep", "RESET": "", "DROP": "n"}.get(rtype)
        if not uid or at is None:
            continue
        n, there = int(header.get(at) or 0), steps.get(uid, {})
        if rtype == "DROP":
            steps[uid] = {i - n: op for i, op in there.items() if i >= n}
            continue
        steps[uid] = {i: op for i, op in there.items() if i < n}
        if rtype == "STEP":
            try:
                entry = _journal_entry(payload, strings, step_from_bytes)
            except (CorruptStep, UnknownEncoding):
                steps[uid][n] = uid, n              # nobody can read it here, but it is one
                continue
            if entry.seq not in had:
                steps[uid][n] = _group(entry)
    return len({op for there in steps.values() for op in there.values()})


def _journal_entry(payload, strings: dict, decode) -> Entry:
    """R064: a journaled step as an Entry holding its bytes, with the meta read from the step's header (no
    decompression, as for a step loaded from a history file; the journal's checksum covers the bytes). A
    step whose header can't be read that way (an older step format) is decoded as before."""
    from .step import is_wall, read_header, with_encoding
    blob = payload if type(payload) is bytes else bytes(payload)
    try:
        meta = read_header(with_encoding(blob, 3) if is_wall(blob) else blob).get("meta")   # a wall has 3's header
    except Exception:
        meta = None
    if type(meta) is not dict or "seq" not in meta or "target" not in meta:
        return Entry(step=decode(blob))
    for k in _SHARED_META:
        v = meta.get(k)
        if type(v) is str:
            meta[k] = strings.setdefault(v, v)
    return Entry(blob=blob, meta=meta)


def _sound(payload) -> bool:
    """Whether a step's own checksum says that it is whole."""
    return bool(payload) and payload[:4] == b"HSS3" and (
        int.from_bytes(payload[4:8], "little") == crc32(payload[8:]) & 0xFFFFFFFF)


# records without a step in them, by the first key of their header (one byte of it may be damaged)
_KEYS = [b'{"%s":' % k for k in (b"resync", b"saved", b"uid", b"unnamed", b"left", b"ids", b"parts", b"last")]


# where a header names ties, one byte of the key may be wrong: the names behind it can't be read then
_HIDDEN = {k: re.compile(b"|".join(re.escape(t[:i]) + b"." + re.escape(t[i + 1:]) for t in [b'"%s":[' % k.encode()] for i in range(len(t))), re.S)
           for k in ("tied", "was")}


def _said(raw):
    """The header of a damaged record if it can still be read, else None."""
    try:
        said = raw if type(raw) is dict else json.JSONDecoder().raw_decode(raw[raw.index(b'{"'):].decode("utf-8", "replace"))[0]
        tied, op = _names(said), said.get("op", 0)
        return said if all(type(t) is str for t in tied) and {type(said.get(k, [])) for k in ("tied", "was")} == {list} and type(op) is int else None
    except (ValueError, RecursionError, TypeError):
        return None


def _proven(rtype, header, payload):
    """A record whose checksum says that it is whole plays as what it is, also when only its type or lengths were damaged
    ("type", journal.damaged) or a step's names are no names: then nobody knows what it is tied to ("data unknown": any
    damage stops all). "raw" stays in its header: damage all the same (damage_seen)."""
    header = header or {}
    raw = header.get("raw") if rtype == "DAMAGED" else None
    if raw and header.get("type", "SAVE") != "SAVE" and header["head"][:1] == b"{":      # a SAVE: _save_point looks for it
        rtype, header = header["type"], json.loads(header["head"].decode("utf-8", "replace"))
    if rtype == "STEP" and _said(header) is None:
        raw = raw or json.dumps(header, separators=(",", ":")).encode()
        header = {**{k: v for k, v in header.items() if k not in ("was", "op")}, "tied": ["data unknown"]}
    return rtype, {**header, "raw": raw} if raw else header, payload


def _names(header) -> list:
    """What a step's objects are tied to after it and were before it."""
    return [*header.get("tied", ()), *header.get("was", ())]


def _starts(head, keys):
    """Which of keys these bytes start with, one of them may be wrong. None without one."""
    return next((k for k in keys if len(head) > len(k) and sum(map(operator.ne, head, k)) < 2), None)


def _group(e) -> int:
    """The global position (one operation) a step belongs to: extra "op", or its own number."""
    meta = getattr(e, "meta", None)
    ex = (meta.get("extra") if isinstance(meta, dict) else getattr(e, "extra", None)) or {}
    try:
        return int(ex.get("op", e.seq))
    except (TypeError, ValueError):
        return e.seq


# As "members" of a crash record's META: from there on an older Hindsight would show wrong shapes (a branch was taken, a
# record is missing). It wants a list, fails, keeps the record whole and asks for an update (its on_load_post).
NEWER = 2

# The fields #637 gave the records -> whether a value is one this version writes there (replay)
_WRITTEN = {
    "last": lambda v: v is None or type(v) is str and v.isdecimal() and len(v) == 6,
    "end": lambda v: v in ("0", "1", "2"),
    "lost": lambda v: type(v) is dict and all(type(at) is int for at in v.values()),
    **dict.fromkeys(("had", "no", "after", "under"), lambda v: type(v) is int),
    **dict.fromkeys(("left", "alone"), lambda v: v is True)}


def replay(reg, records: list) -> int:
    """Apply journal records after the last SAVE onto reg. Returns records applied.

    Never touches meshes. The file on disk holds every mesh as it was at the last save, so each
    history has to come out with that state at its cursor and the steps recorded since then as steps
    ahead of it. The records describe what the session did to its own history, which can leave the
    saved state behind. Three cases get special care:
    - The session dropped more of the oldest steps than lie before the saved state (step cap, memory
      limit, Delete earlier steps). Those before it are dropped; the rest stay, and later positions in
      the records are shifted by their count (``skew``).
    - The session went back past the saved state and recorded a new step, which replaced the steps
      leading to the saved state (#637). The saved mesh gets there by going back through those steps, so
      the history keeps them and what the session went on with is in ``h.branch``, for the caller to
      take (persistence._take_branches, which writes META "branch"; not taken, a "resync" ends it with
      the next step). Steps dropped there are kept. A clear or join on such a branch isn't followed: ``stopped``. Neither is one of a
      session that ended without saving (META "left" is its last record): that was the person's choice, and a script's
      ("script") ends only what it went on with itself, not the branch of the crash before it (``leave``).
    - The session cleared the history while it stood somewhere else than at the saved state. Nothing
      recorded from there on can be reached from the saved mesh: that history stops being replayed
      (``stopped``) and stays empty.
    - A cut (TRUNC) counts from the next step on: a crash between the two leaves the steps it cut. One that is
      all the person did ("alone") counts by itself.
    - A record is missing (no room on the disk for it): a step names the one it stands on ("after", 0 for the first; older
      builds only count, "at"). It goes where that step is, here or on a branch offered before. When that step isn't
      there the history stops, until a step names one that is. The next record written also says at which place one is
      missing ("lost"; -1: before the first step, -2: where the file's mesh is, 10**9: that a branch was taken), for what no name can tell.
      The disk stayed full: "last" in the META after the SAVE or "resync" of the session has the number of the newest step it couldn't write;
      with "end" 1 or 2 the session was left without saving (2: a script) after that number, and META "left" had no room.
    - Places are counted in the file: a record says how many of the file's steps lay "under" the first one its session had
      (unreadable, deleted, cleared), ``History.gone`` how many do now, whenever a step was damaged. A step whose "after" is
      gone plays only at the lowest place that is here, when that is its own and the step below it was one of the file's.
    - A join rewrites the target's history as RESET plus every step again. Steps known from before
      are recognised by their number, and the cursor goes after the ones that are part of the file.
    - A join whose merged history lacks steps that lead from the file's state of one of its objects
      (that object's history was stopped, or the session had dropped steps recovery kept) has no
      position for the file's state either: it is left out too.
    - The steps of one operation in several histories are one global position (extra "op"). When one
      of them is left out, the others go too, with what follows them, so the global timeline never
      plays half an operation.
    - A damaged record (#646) stops its own history until the next "resync", the join it is part of, and the histories
      tied to it ("tied" in the records: the same data, a parent), not the other objects of its operation. One that
      nobody can place stops them all, and so does any in a record that doesn't tell ties ("ties" in SAVE and
      "resync": 2.0.0 and later say them). A "resync" counts only if its session
      knew of the damage ("damaged", damage_seen): else its steps start from steps that are lost.
    - A whole record whose step can't be read (damaged before it was written) counts as one. A newer version's step is no
      damage: UnknownEncoding, and the caller keeps the whole record for that version (reg may be half changed then).
    - A record whose checksum is right plays whatever is wrong with its type, its lengths or its names (``_proven``).
    - Both rules at once: a step plays when no damage stopped its history and the step it names is there. A whole step whose
      record has one wrong byte in its header plays if the rest is what the records before it say it must be (``meant``);
      else it names none: it is left out and said. It stops the others only if its header may have named ties.
    A changed record can have anything in these fields: what no Hindsight writes there reads as a missing record
    (``_WRITTEN``), and what is there plays.
    A META record with "resync" and no history (written when a recovered file is opened) says that the
    session went on from the recovered state, so all of this bookkeeping starts again there.
    Records carry the id of the session that wrote them ("s"). The session named by the last SAVE (or a
    later "resync") owns the journal; records of another session (the same file open in a second
    Blender) are not replayed. Records without one (older builds) are. Opening a
    file that was changed without Hindsight writes what recovery needs to know about it: "mesh" in the
    RESET of a history left out (the fingerprints its later steps start from), "file_at" for a history
    that got a step for changed values (the file's state is after that step), "saved" for the values.

    ``reg.replay_report`` is {"stopped": {history uid: steps left out}, "damaged": the same for damage ("": some may be
    missing, nobody can say whose)}. ``reg.replay_hurt`` is the checksum of all damage, 0 without any. ``h.stood``: the number of the step
    a history stood on when the session crashed, 0 before the first; None: the session didn't touch it."""
    from .history import History
    from .step import CorruptStep, UnknownEncoding, is_unknown, is_wall, step_from_bytes

    records = [_proven(*r) for r in records]
    # a step that could not be encoded at first and was written whole later (bl.persistence._write) stands in its place
    whole = {}
    for i, (t, h, p) in reversed(list(enumerate(records))):     # from the end: numbers start again at a save, so it is the next one after it
        if t == "META" and h and "whole" in h:
            whole[f"{h.get('s')} {h['whole']}"] = p
        elif t == "STEP" and h and isinstance(p, bytes) and is_wall(p):      # anything else: play() counts it as damaged
            records[i] = t, h, whole.pop(f"{h.get('s')} {h.get('no')}", p)
    strings = {}                     # label, mode, target and kind values shared between the steps
    start = _save_point(records, getattr(reg, "save_id", None), _save_ids(reg)) + 1
    owner = (records[start - 1][1] or {}).get("s") if start else None
    if start and records[start - 1][0] == "DAMAGED":
        after = [h["s"] for _t, h, _p in records[start:] if h and h.get("s")]
        owner = _names_one(records[start - 1][1], after) or (after[0] if after else None)
    last = 0                         # the owner's: a STEP there was no room for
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
        sure[uid] = holes
        for m in members:     # only real object uids (History may default members to [uid])
            reg.by_object.setdefault(m, uid)
        return h

    skew = {}        # uid -> steps kept at the head that the session had dropped
    stopped = {}     # uid -> steps left out since replaying this history stopped
    went_back = set()       # those of them whose first one was made below the file's place: the words say so
    live = {}        # uid -> the session's own cursor, as a position in the recovered history
    resets = {}      # uid -> [was the session at the saved state?, steps put back, sources replayed
                     #         in full?, numbers of the file's steps that must come back]
    home = {}        # step number -> (part of the file's state?, from a history replayed in full?)
    stood = {}       # uid -> h.stood, of the last session that crashed (#671)
    absorbed = []    # (history, replayed in full?, file's steps) of those a join cleared just before
    left_ops = set()  # operations (global positions) that lost a step
    cuts = {}        # uid -> steps to keep, of the cuts no step has followed yet
    filed = {}       # uid -> the history as the file's mesh needs it, while it is replayed on a branch below that (#637)
    deleted = {}     # uid -> the branch as it was when the person had deleted the file's later steps, in the session that writes now or on the branch it took
    lost = {}        # uid -> place of a record that is missing: nothing beyond it follows what is there (#644)
    gaps = set()     # those of `stopped` that a step can go on with: it names one that is there
    offered = {}     # uid -> (where the branch starts, the branch, its `deleted`), not taken when the file was opened
    number, missing = 0, 0      # of the last STEP, DROP or RESET; how many are missing that no writer knew of
    seen, named = set(), {}  # numbers of the steps read; number of a step whose record is missing -> uid, as the next one of that history says
    known = False    # a record since then said "lost": the next number left out is that one
    holes, sure = 0, {}      # times a number was left out; uid -> how many of them can't have changed that history: what
    #                          stands on the start of another may not fit
    waiting = {}     # `offered` as the session that writes now found it
    first = reg.next_seq     # the file's own steps have lower numbers
    ended = None     # `left` as "last" says it, for the session `last` is of
    left = None      # the last record of the session that writes now, if it says that it ended without saving
    spot = {}        # uid -> [steps dropped, {step number: its place, those counted}], see place()

    damaged = {}      # uid -> steps left out since a damaged record of this history (#646)
    # until #722 is in: a stroke on a mesh with more users is two steps, so where a step was on one, any damage stops all
    as_ever = any(t.startswith("data ") for rt, h, _p in records[start:]
                  for t in _names((_said(h["raw"]) if rt == "DAMAGED" else h) or {}))
    everything = [as_ever and damage_seen(records[:start]) != 0]    # a damaged record nobody can place: nothing after it is played
    before = {}       # uid -> (view(), gone, members, steps left out) before the join that is being replayed
    took = {}         # uid -> the histories a join put into it
    crc = damage_seen(records[:start])
    told = {}         # damaged before a "resync": said at every opening until the next save
    astray = set()      # histories whose last CURSOR or TRUNC is damaged: their next step says where they were
    uids = {*reg.histories, *(h["hist"] for _t, h, _p in records if h and h.get("hist"))}

    ties = {}         # uid -> what its last step said ties it to others: the top parent's history, shared data
    by = {}           # name -> the histories that ever said it: hurt() asks ties whether they still do
    was = {}          # (uid, operation) -> what its steps there tied it to before: it is again when they are taken back
    severed = set()       # the same of all histories that lost steps
    knows = [start and (records[start - 1][1] or {}).get("ties")]     # older records don't say it: all stop, as before
    played = [None]     # the operation of the last step played
    origin = None       # "from" in the records of the session that writes now

    uncut = {}        # uid -> its ties, while the record of a cut of it is damaged: until its next step it isn't where it was

    def view(h):
        return h.entries, h.cursor, h.morph_target, h.unknown

    def show(h, v):
        h.entries, h.cursor, h.morph_target, h.unknown = v

    as_is = lambda *us: {u: ((h.entries[:], *view(h)[1:]), h.gone, h.below, h.members[:], [m for m in h.members if reg.by_object.get(m) == u])
                         for u in us or reg.histories for h in [reg.histories[u]]}
    asfile, found = as_is(), as_is()        # as the file was saved; as the session that writes now found it (#670)

    def cut(h, keep):
        if keep < h.cursor:                          # replaces steps that lead to the saved state
            filed[h.uid] = (keep, filed[h.uid][1] if h.uid in filed else view(h))
            h.cursor = keep
        h.entries = h.entries[:keep]
        _clamp_hist(h)

    def cut_all():
        for u, keep in cuts.items():
            if u not in stopped:
                cut(reg.histories[u], keep)
        cuts.clear()

    def off_branch(h, but=()):
        """What comes now isn't followed on a branch: back to the file's own steps. but: these aren't given up."""
        if h.uid in filed:
            at, v = filed.pop(h.uid)
            new = [e for e in h.entries[at:] if e.seq not in but]
            stopped[h.uid] = stopped.get(h.uid, 0) + len(new)
            left_ops.update(_group(e) for e in new)
            show(h, v)

    def first_version():
        """1.x, whose SAVE names no session, wrote no mark when it opened a file again after a crash, and went on from
        another shape: nobody can say what its branch stands on. Told, not brought back."""
        if start and owner is None:
            for u in list(filed):
                off_branch(reg.histories[u])

    def closed():
        """Take `ended` for `left`, unless that session went on after it."""
        nonlocal left, ended
        if ended and number <= last:
            left = ended
        ended = None

    def leave():
        """The session ended without saving: a branch it went on with is gone for good (#637)."""
        its = waiting if left.get("script") else {}
        for u in list(filed):
            off_branch(reg.histories[u], {e.seq for e in its[u][1][0][its[u][0]:]} if u in its else ())
        saved = {e.seq for v, *_ in asfile.values() for e in v[0]}
        for u, saved_as in asfile.items():
            h = reg.histories[u]
            for v, gone, below, members, own in (saved_as, found[u]) if left.get("script") else (saved_as,):    # what a crash left before a script stays
                tail = v[0][v[1]:]
                joined = h.members != members or any(reg.by_object.get(m) != u for m in own)
                if not joined and h.entries[h.cursor:][:len(tail)] == tail:        # what follows the last step stays ahead
                    v = v[0] + h.entries[h.cursor + len(tail):], v[1], v[2], max(v[3], h.unknown)
                    break
            filed[u] = 0, (v[0][:], *v[1:])
            off_branch(h, saved.union(e.seq for e in v[0]))
            h.gone, h.below, h.members = gone, below, members[:]
            reg.by_object.update(dict.fromkeys(own, u))
            spot.pop(u, None)
        offered.clear()
        offered.update(its)
        gaps.update(its)

    def take(h):
        at, (entries, *rest), deleted[h.uid] = offered.pop(h.uid)
        filed[h.uid] = (at, view(h))
        show(h, (list(entries), *rest))              # `waiting` keeps its own

    def place(h, seq):
        """How many steps lead up to and with step `seq`, on the branch or the file's own steps if it is there. None: missing."""
        if h.uid not in spot:        # a branch starts with the file's steps, so one place for each number does for both
            known = [d[h.uid][1][0] for d in (offered, filed) if h.uid in d]
            spot[h.uid] = [0, {e.seq: n for entries in (*known, h.entries) for n, e in enumerate(entries, 1)}]
        dropped, places = spot[h.uid]
        n = places.get(seq, 0) - dropped

        def there(entries):
            return 0 < n <= len(entries) and entries[n - 1].seq == seq
        if there(h.entries):
            return n
        if h.uid in offered and there(offered[h.uid][1][0]):     # it was taken when the file was opened
            take(h)
            return n
        if h.uid in filed and there(filed[h.uid][1][0]):
            show(h, filed.pop(h.uid)[1])
            return n
        return None

    def own(uid, seq):
        """Step `seq` of the file is gone: was it this history's? Not when another object has, had or may have had it (a join whose records are missing)."""
        return (seq > 0 and seq not in home and not any(e.seq == seq for h in reg.histories.values() for e in h.entries)
                and all(d["uid"] == uid for d in (getattr(reg, "load_report", None) or {}).get("damaged", ())))

    def meant(uid, head, payload):
        """The header of a whole step whose record has one wrong byte in it: what the records before it say it must be
        (its object, the step it stands on, its number, ties and operation). None: it differs, so nobody can say (#646)."""
        if not uid or uid in astray or not _sound(payload):
            return None
        try:
            op = _group(_journal_entry(payload, {}, step_from_bytes))
        except (CorruptStep, UnknownEncoding):
            return None
        h, k = reg.histories.get(uid) or History(uid, []), skew.get(uid, 0)
        at = cuts.get(uid, len(h.entries))
        if not 0 <= at <= len(h.entries):
            return None                 # a cut among steps that aren't here
        want = {"hist": uid, "at": at - k, **({"s": owner} if owner else {})}
        new = {**want, **({"from": origin} if origin else {}), "no": number + 1, "under": h.gone + k,
               "after": h.entries[at - 1].seq if at else h.below}
        tied = {"tied": list(ties[uid])} if ties.get(uid) else {}
        for base in (new, want):                                 # older builds write no number and no name
            for ends in ({**tied, "op": op}, {"op": op}, {}):    # nor the operation of a step without ties
                said = {**base, **ends}
                for more in ({"len": len(payload)}, {}):         # Journal.append's, the oldest have none
                    text = json.dumps({**said, **more}, separators=(",", ":")).encode()
                    if len(text) == len(head) and sum(map(operator.ne, text, head)) < 2:
                        return said
        return None

    def as_before(h):
        before[h.uid] = view(h), h.gone, list(h.members), stopped.get(h.uid, 0)

    def half(u, op):
        """Take back what u already has of the operation whose step in a history tied to it is damaged."""
        h = reg.histories.get(u)
        while h is not None and len(h.entries) > h.cursor and _group(h.entries[-1]) == op:
            h.entries.pop()
            damaged[u] = damaged.get(u, 0) + 1
            _clamp_hist(h)
        if u in filed and len(h.entries) <= filed[u][0] and not deleted.get(u):        # nothing of the branch is left: the file's steps stay
            show(h, filed.pop(u)[1])

    def hurt(uid, said=None):
        """A record of uid is damaged: nothing after it is played, nor of the histories tied to it, and a join it is
        part of never happened. said: the record's header."""
        if as_ever:
            everything[0] = True
            damaged.setdefault(uid, 0)
            return
        halfway = uid in resets or bool(absorbed)
        if not knows[0] or (said is None and not ties.get(uid)):
            everything[0] = True
        h = reg.histories.get(uid)                  # one that has its step of the last operation is past it
        op = (said or {}).get("op", None if h and h.entries and _group(h.entries[-1]) == played[0] else played[0])
        tied = functools.cache(lambda u: {n for n in ties.get(u, ()) if n[:3] != "op " or n == f"op {op}"})      # not by one that is over
        done, names, more = set(), set(), {uid, *({*tied(uid), *([f"op {op}"] if said is None else _names(said))} - severed)}
        while more:                                 # also through others; what is in severed has all of its own there
            names |= more
            us = {u for m in more for u in (m, *by.get(m, ())) if u in ties and (u == m or m in tied(u))} - done
            done |= us
            more = {n for u in us for n in (u, *tied(u), *was.pop((u, op), ()))} - names - severed
        severed.update(names)
        for u in {uid, *(names & uids), *(took.get(uid, ()) if halfway else ()), *(a[0] for a in absorbed)}:
            if u in damaged:
                continue
            damaged[u] = before[u][3] if halfway and u in before else stopped.get(u, 0)       # still said
            if u != uid and u in names:
                half(u, op)
            stopped.pop(u, None)
            gaps.discard(u)
            cuts.pop(u, None)                    # no step has followed it
            uncut.pop(u, None)
            resets.pop(u, None)
            if halfway and u in before:
                spot.pop(u, None)                    # those were the join's places
                h = get_hist(u)
                v, h.gone, h.members, _n = before.pop(u)
                show(h, v)
                for m in h.members:
                    reg.by_object[m] = u
        absorbed.clear()

    def settle(h):
        """Decide what the last RESET of h was, once the records after it show it."""
        st = resets.pop(h.uid, None)
        if st is None:
            return
        before.pop(h.uid, None)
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

    def stand():
        """Where the session that ends here stood. A script that ended leaves the crash before it as it was."""
        if left:
            if not left.get("script"):
                stood.clear()
            return
        for u, n in live.items():
            if u in stopped or u in astray or everything[0]:
                stood[u] = -1                        # its steps don't all fit: nobody can say
            elif u not in offered:                   # a branch it hadn't gone back to yet: as before
                entries = reg.histories[u].entries
                stood[u] = entries[min(n, len(entries)) - 1].seq if n > 0 and entries else 0
        stood.update((u, -1) for u in damaged)

    def resync():
        """The session went on from the recovered state."""
        nonlocal holes
        for u in list(resets):
            settle(reg.histories[u])
        stand()
        if left:
            leave()
        astray.clear(); uncut.clear()
        skew.clear(); stopped.clear(); went_back.clear(); live.clear(); cuts.clear(); lost.clear(); gaps.clear(); sure.clear()
        holes = 0
        for u, (at, v) in filed.items():        # opened as the file is; a branch taken before stays offered
            offered[u] = (at, view(reg.histories[u]), deleted.get(u))
            show(reg.histories[u], v)
        filed.clear(); deleted.clear()
        waiting.clear()
        waiting.update(offered)
        found.update(as_is())

    max_seq = None
    applied = 0

    def play(rtype, header, payload):
        nonlocal owner, number, known, missing, last, ended, left, origin, crc, holes, max_seq, applied
        header = header or {}
        odd = [k for k, ok in _WRITTEN.items() if k in header and not ok(header[k])]
        if odd:                     # a changed record: read without them, and told like a missing one (#637)
            header = {k: 0 if k in odd else v for k, v in header.items() if k == "had" or k not in odd}
        uid = header.get("hist")
        if rtype == "META" and not uid and header.get("resync"):
            first_version()
            missing += max(0, header.get("had", 0) - number)      # there when the file was opened, gone since (#657)
            closed()
            owner, number, known = header.get("s", owner), 0, False       # a recovered session took the journal over
            last = 0
        elif owner is not None and header.get("s", owner) != owner:
            if header.get("from") != [owner, getattr(reg, "save_id", None)]:
                return                            # written by another Blender with the file open
            closed()
            owner, number, known = header["s"], 0, False          # it did, and the record that says so is missing
            last = 0
            resync()
        if payload and is_unknown(payload) and not is_wall(payload) and _sound(payload):
            raise UnknownEncoding("a step of a newer version")
        if rtype == "META" and isinstance(header.get("members"), int) and header["members"] > NEWER:
            raise UnknownEncoding("a mark of a newer version")
        knew = crc                  # what a "resync" can have known of: not its own damage
        crc = damage_seen([(rtype, header, None)], crc)
        if rtype == "DAMAGED":
            head = header["head"] or b""
            key = _starts(head, _KEYS)
            if key == b'{"last":' and not head.startswith(key) and b'"end":' not in head:
                key = None                             # {"hist": with one wrong byte can look the same
            uid = None if key else _names_one({"head": head[:26]}, uids)        # behind {"hist":", not an object it is tied to
            if not (key or uid) and _sound(payload):
                uid = _journal_entry(payload, strings, step_from_bytes).target      # the step itself says whose it is
                uid = reg.by_object.get(uid, uid if uid in uids else None)
            whole = meant(uid, head, payload)
            everything[0] = everything[0] or as_ever and not whole
            left = None
            if key == _KEYS[0]:
                damaged.setdefault("", 0)                 # said: a change made without Hindsight may have been behind it
                first_version()
                closed()
                owner = _names_one(header, {h.get("s") for _t, h, _p in records if h})
                everything[0] = everything[0] or owner is None
                number, known, last = 0, False, 0
                resync()
            elif key == b'{"left":':
                left = {"left": True, "script": b'"script"' in head}
            elif key == b'{"last":':
                damaged.setdefault("", 0)              # it may have told of steps there was no room for
            elif uid and _starts(head[len(uid) + 11:], (b'"cursor":', b'"keep":')):       # behind {"hist":"UID",
                astray.add(uid)
                if b'"keep"' in head[:len(uid) + 20]:
                    uncut[uid] = {uid, *ties.get(uid, ())}
            elif whole:
                rtype, header = "STEP", whole           # only its header is damaged
            elif uid:
                number += b'"no"' in head or not _said(header["raw"])       # it had one: not missing too
                said = _said(header["raw"]) or {}
                hurt(uid, None if any(k not in said and _HIDDEN[k].search(head) for k in _HIDDEN) else said)
                damaged[uid] += bool(payload)
            elif not key:
                number += 1
                for u in [u for u in resets if took.get(u)] + [a[0] for a in absorbed[:1]]:
                    hurt(u)                         # a join half way through
                if said := _said(header["raw"]):
                    hurt("", said)                  # nobody can say whose, but what it was tied to
                for u in {n for u, t in ties.items() if t for n in (u, *t)} & uids if not said else ():
                    half(u, played[0])
                everything[0] = True
            if not whole:
                applied += 1
                return
        if "s" in header:
            origin = header.get("from")
        if odd:
            missing, known = missing + 1, True
        if "last" in header:
            last = inf if header["last"] is None else int(header["last"])       # None: cut short, so there is one
            ended = {"1": {"left": True}, "2": {"left": True, "script": True}}.get(header.get("end"))
            return
        if rtype != "META" or uid or not header.get("resync"):
            left = header if rtype == "META" and header.get("left") else None
        known = known or bool(header.get("lost"))
        if "no" in header:
            if header["no"] > number + 1 and not known:
                missing += header["no"] - number - 1
                holes += 1
            number, known = header["no"], False
        for u, at in header.get("lost", {}).items():
            lost[u] = min(at, lost.get(u, at))
        if rtype == "STEP" and uid:
            try:
                entry = _journal_entry(payload, strings, step_from_bytes)
            except (CorruptStep, UnknownEncoding):
                crc = crc32(json.dumps(header, default=repr).encode() + payload[:2 ** 16], crc)
                hurt(uid, header)
                damaged[uid] += 1
                applied += 1
                return
            seen.add(entry.seq)
            max_seq = entry.seq if max_seq is None else max(max_seq, entry.seq)
            ties[uid] = header.get("tied", ())
            for n in ties[uid]:
                by.setdefault(n, set()).add(uid)
            was.setdefault((uid, header.get("op")), []).extend(header.get("was", ()))
            if not severed.issuperset(_names(header)) if uid in damaged else not severed.isdisjoint((uid, entry.target, *_names(header))):
                hurt(uid, header)
            uncut.pop(uid, None)
            for u in [u for u, names in uncut.items() if not names.isdisjoint((uid, entry.target, *_names(header)))]:
                if u in uncut:
                    hurt(u, header)             # it was somewhere else when this step was made
            played[0] = _group(entry)
        if rtype in ("STEP", "CURSOR"):
            astray.discard(uid)
        elif rtype == "RESET" and uid in astray:
            hurt(uid, header)                       # a join starts from where it was
        if rtype == "META" and uid and any(reg.by_object.get(m) in damaged for m in (header.get("members") if header.get("members") != NEWER else None) or ()
                                           if reg.by_object.get(m) != uid):
            hurt(uid, header)                       # joins a history that lost steps
        again = rtype == "META" and not uid and header.get("resync")
        if (everything[0] or uid in damaged) and not again:
            if everything[0]:
                damaged.setdefault("", 0)
            if rtype == "STEP" and uid:
                damaged["" if everything[0] else uid] += 1
            return
        if rtype not in ("RESET", "META", "STEP"):
            absorbed.clear()
        if uid and "under" in header:                # a history that isn't here (its records are missing) has nothing in the file
            skew[uid] = header["under"] - (reg.histories[uid].gone if uid in reg.histories else 0)
        at = header.get({"STEP": "at", "TRUNC": "keep"}.get(rtype), inf if rtype in ("RESET", "DROP") else -1)
        after = header.get("after") if rtype in ("STEP", "TRUNC") and uid in reg.histories and lost.get(uid, 0) > -2 else None
        counted = uid not in lost and sure.get(uid, 0) == holes       # no record is missing that its places hang on
        if after is not None and (after or counted):
            h = reg.histories[uid]
            n = place(h, after) if after else None
            if n is None and at + skew.get(uid, 0) == 0 and after < first and (counted or "under" in header and own(uid, after)):
                n = 0
            if n is None:
                if after >= first and after not in seen:
                    named[after] = uid
                if uid not in stopped:
                    gaps.add(uid)
                stopped.setdefault(uid, 0)
            elif uid not in stopped or uid in gaps:
                if uid in gaps:
                    gaps.discard(uid)
                    stopped.pop(uid)
                lost.pop(uid, None)
                sure[uid] = holes
                skew[uid] = n - at
        elif rtype == "STEP" and sure.get(uid, 0) < holes and uid in reg.histories:
            stopped.setdefault(uid, 0)               # the first step of a history that may have been cleared
        elif at > lost.get(uid, inf) or rtype == "STEP" and at + skew.get(uid, 0) > cuts.get(uid, inf):
            stopped.setdefault(uid, 0)               # before the cut: the steps whose replacement is missing stay
        elif rtype == "STEP":
            lost.pop(uid, None)
        if rtype in ("STEP", "RESET", "DROP"):
            cut_all()
            if uid not in gaps:
                offered.pop(uid, None)               # the session went on without that branch
        if rtype == "STEP":
            if not uid:
                return
            if absorbed:
                # the first step after a join cleared the histories it took in. Without a RESET of
                # this one (they had no steps left) this is the join itself: it starts from their
                # objects as the session had them, which is the file's state only if they were
                # replayed in full
                if absorbed[-1][0] != uid and not all(c for _u, c, _s in absorbed) and uid not in stopped:
                    stopped[uid] = 0
                took[uid] = [u for u, _c, _s in absorbed]
                absorbed.clear()
            h = get_hist(uid, entry.target)
            st = resets.get(uid)
            if st is not None:
                if entry.seq in home and uid not in stopped:
                    st[1] += 1                       # a step the history had before: put back
                else:
                    settle(h)
            k = skew.get(uid, 0)
            at = int(header.get("at", len(h.entries) - k)) + k
            if not 0 <= at <= len(h.entries):
                stopped.setdefault(uid, 0)           # the step before it is missing, or the file's first one is
            if uid in stopped:
                if not stopped[uid] and 0 <= at < h.cursor:
                    went_back.add(uid)
                stopped[uid] += 1
                left_ops.add(_group(entry))
                return
            if at < len(h.entries):
                cut(h, at)
            h.entries.append(entry)
            if uid in spot:
                spot[uid][1][entry.seq] = len(h.entries) + spot[uid][0]
            h.unknown += entry.step is None and is_wall(entry._bc[0])      # #309: reach() stops there again
            live[uid] = len(h.entries)
            _clamp_hist(h)
        elif rtype == "CURSOR":
            if not uid:
                return
            h = get_hist(uid)
            live[uid] = int(header.get("cursor", 0)) + skew.get(uid, 0)
        elif rtype == "TRUNC":
            if not uid:
                return
            h = get_hist(uid)
            settle(h)
            keep = max(0, int(header.get("keep", len(h.entries)))) + skew.get(uid, 0)
            if keep < 0:                             # below the first step that is here: the others stay
                stopped.setdefault(uid, 0)
                return
            cuts[uid] = min(keep, cuts.get(uid, keep))
            if header.get("alone"):
                cut_all()
                if keep == h.cursor:
                    deleted[uid] = keep, h.entries[:], h.morph_target, h.unknown
        elif rtype == "DROP":
            if not uid:
                return
            h = get_hist(uid)
            settle(h)
            if uid in stopped:
                return
            n = skew.get(uid, 0) + (0 if "under" in header else int(header.get("n", 0)))      # "under" counts them already
            n = max(0, min(n, len(h.entries)))
            d = 0 if uid in filed else min(n, h.cursor)      # only steps before the saved state may go, none on a branch
            mt = h.morph_target
            if d:
                h.drop_oldest(d)
                if uid in spot:
                    spot[uid][0] += d
            if mt is not None and mt < n:
                h.morph_target = None                # the session dropped its morph target
            skew[uid] = n - d
            if uid in live:
                live[uid] = max(0, live[uid] - d)
            _clamp_hist(h)
        elif rtype == "RESET":
            if not uid:
                return
            h = get_hist(uid)
            settle(h)
            off_branch(h)
            if not (absorbed and uid in before):
                as_before(h)
            at = header.get("at")
            if at is not None and "under" in header:
                skew[uid] -= int(at)             # as it was before the clear
            clean = uid not in stopped and not skew.get(uid)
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
            h.cursor, h.gone = 0, header.get("under", 0)
            h.morph_target = None
            spot.pop(uid, None)
            skew.pop(uid, None)
            live[uid] = 0
        elif rtype == "META_EVERYTHING":
            t = header.get("uid")
            if "unnamed" in header:
                # #104: ids given since the save are not in the .blend, so their records find nothing:
                # on or off for those objects (the default ended, or the whole file was switched)
                reg.unnamed_on = bool(header["unnamed"])
                reg.file_default = False
            elif t and hasattr(reg, "everything"):
                on = bool(header.get("on"))
                (reg.everything.add if on else reg.everything.discard)(t)
                if header.get("default"):       # #621: added while everything was on by default, no choice
                    reg.file_default = True
                if hasattr(reg, "named_off"):
                    (reg.named_off.discard if on else reg.named_off.add)(t)
                if not on:                      # #104: switched off is a choice the file keeps (#61)
                    reg.everything_chosen = True
        elif rtype == "META":
            if not uid:
                if header.get("resync"):
                    resync()
                    if header.get("damaged", 0) == knew:
                        if everything[0]:
                            damaged.setdefault("", 0)
                        told.update({u: n for u, n in damaged.items() if n or not u})
                        damaged.clear()
                        severed.clear()
                        everything[0] = False
                    ties.clear()
                    knows[0] = header.get("ties")
                    if "had" not in header:          # an older version: it left the branch out and went on without it
                        offered.clear()
                        waiting.clear()
                    left = None
                    applied += 1
                elif isinstance(header.get("saved"), dict):      # objects as the file holds them now
                    if isinstance(getattr(reg, "saved", None), dict):
                        reg.saved.update(header["saved"])
                    applied += 1
                return
            if header.get("members") == NEWER and "branch" not in header:
                return                         # only for older builds
            h = get_hist(uid)
            if header.get("branch") and uid in offered:
                take(h)
            if "branch" in header or "stuck" in header:       # on the way to where it stood: that still counts
                live.pop(uid, None)
            if "file_at" in header and uid not in stopped:
                # a step made when the file was opened, for changes the file already holds
                settle(h)
                h.cursor = int(header["file_at"]) + skew.get(uid, 0)
                live[uid] = h.cursor
            if header.get("members") not in (None, NEWER):
                if absorbed and uid not in resets:      # the history a join puts the others into
                    as_before(h)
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
            return
        if "file_at" in header or "mesh" in header:         # the file was changed: the steps it was saved with don't lead to its mesh
            asfile[uid] = found[uid] = as_is(uid)[uid]
        applied += 1

    for r in records[start:]:
        try:
            play(*r)
        except (UnknownEncoding, MemoryError):
            raise
        except Exception as e:                       # nobody foresaw it: like a damaged record, the other histories go on
            header, uid = r[1] or {}, (r[1] or {}).get("hist")
            traceback.print_exception(e)
            crc = crc32(json.dumps(header, default=repr).encode(), crc)
            hurt(uid, header) if uid else damaged.setdefault("", 0)
            if not uid and (r[0] == "DAMAGED" or header.get("resync")) and (as_ever or not header.get("ties", r[0] == "DAMAGED" and knows[0])):
                everything[0] = True                 # an older build's steps don't say what they stand on
            damaged[uid or ""] += r[0] == "STEP"
            applied += 1
    closed()
    for u in list(resets):
        settle(reg.histories[u])
    stand()
    if left:
        leave()
    # A crash in the middle of a join can leave an object pointing at a history that no longer lists
    # it (the join cleared it and was cut off before the merged history was written). It stays that
    # object's history, or jumps would move the cursor without moving its mesh.
    for m, u in list(reg.by_object.items()):
        h = reg.histories.get(u)
        if h is None:
            del reg.by_object[m]
        elif m not in h.members:
            h.members.append(m)
    first_version()
    for u in list(offered):                          # a branch nobody took yet
        if u not in filed and (u not in stopped or u in gaps):
            take(reg.histories[u])
            if lost.get(u) == 10**9:                  # only that it was taken is missing
                del lost[u]
    for u in lost:
        u = u if u in reg.histories else None        # its history was never written: nobody can say of which object
        stopped[u] = stopped.get(u, 0) + 1
    if not left and not known:                       # `left`: closed without saving, so nothing is missing
        missing += max(0, last - number) if last < inf else 1
    if len(reg.histories) > 1:
        missing -= sum(bool(stopped.get(u)) for u in named.values())
    elif any(stopped.values()) or any(damaged.values()):
        missing = 0
    if missing > 0:
        stopped[None] = missing                      # nobody can say of which object
    reg.journal_owner, reg.journal_no = owner, number
    # One operation is one global position: no history keeps a step of an operation that lost a step
    # elsewhere, nor what comes after it (its later steps start from that step's result). Steps of the
    # file's state (before the cursor) are never touched: an operation is either all in the file or not.
    while left_ops:
        more = set()
        for h in reg.histories.values():
            for i in range(h.cursor, len(h.entries)):
                if _group(h.entries[i]) in left_ops:
                    gone = h.entries[i:]
                    more.update(_group(e) for e in gone)
                    h.entries = h.entries[:i]
                    stopped[h.uid] = stopped.get(h.uid, 0) + len(gone)
                    _clamp_hist(h)
                    break
        if not more - left_ops:
            break
        left_ops |= more
    for u, (at, v) in filed.items():
        entries, _cursor, mt, unknown = view(reg.histories[u])
        show(reg.histories[u], v)
        # nothing of its own: what replaced the file's steps is missing. They stay, but those the person deleted
        reg.histories[u].branch = (at, entries, mt, unknown) if len(entries) > at else deleted.get(u)
    for u, h in reg.histories.items():
        h.stood = stood.get(u)
    if everything[0]:
        damaged.setdefault("", 0)
    reg.replay_report = {"stopped": {u: n for u, n in stopped.items() if n}}
    reg.replay_back = went_back
    if crc:
        reg.replay_report["damaged"] = {**told, **{u: n for u, n in damaged.items() if n or not u}}
    reg.replay_hurt = crc
    if max_seq is not None and reg.next_seq <= max_seq:
        reg.next_seq = int(max_seq) + 1
    return applied
