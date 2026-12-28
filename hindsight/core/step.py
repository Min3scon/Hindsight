"""Step (de)serialisation. The container (header, checksum, codecs, every record of every kind of
step, formats 1 to 4) is done by the Rust engine (native/src/step.rs); this module turns Python
objects (Step, ChannelDelta, Snapshot, DataChange, extras) into buffers for it and back. Pure Python +
numpy, no bpy.

Step blob, formats 3 and 4 (written since beta 2):
  b"HSS3" | u32 CRC-32 of everything after this field | u16 header length | header | body
  header = <BBBBQdI>: version (3, or 4 when the step has data records), kind, flags (1 before,
           2 after, 4 snaps, 8 written quickly, values stored as they are, 16 data records),
           reserved, seq, time, raw body length; then label (u16 length + utf-8), mode and target
           (u8 length + utf-8 each), extra (u32 length + JSON, 0 when empty), deltas (u16 count),
           before / after sizes (u32 each, when flagged), snaps (u16 count, then per snapshot
           uid (u8 length + utf-8) and u32 size, when flagged), records (u32 size, when flagged)
  body   = codec.compress(packed deltas, then before / after / extra snapshot blobs, then the data
           records as JSON: [[adapter, target, [[path, old, new], ...]], ...], with {"$": "missing"}
           for MISSING and {"$d": {...}} for a dictionary value)
  A damaged blob fails its checksum and is never applied. Steps written quickly (journal, save)
  and steps from older formats are re-packed in the background by recompress().

Step blob, formats 1 and 2 (still read, never written):
  b"HSS1" | u32 json_len | header JSON (utf-8) | codec.compress(body)

Snapshot blob: b"HSN1" | u32 json_len | JSON {"counts", "arrays": [[key, dtype_str, length], ...]}
              | raw array bytes concatenated (uncompressed).

The JSON of extras and data records stays here (their values are Python objects); the engine
handles it as bytes.
"""
from __future__ import annotations

import json
import os
import re
import struct
from dataclasses import replace

import numpy as np

from . import native as _native
from .crc import crc32
from .delta import NORMAL, QUICK
from .types import key_width, ADD, DATA, DELTA, JOIN, MISSING, TOPO, XOR, ChannelDelta, DataChange, Snapshot, Step

_N = _native.ENGINE

STEP_MAGIC_V1 = b"HSS1"
STEP_MAGIC = b"HSS3"
WALL = 254      # reserved encoding of the step that can't be crossed (#309, dev/FORMAT5_ENCODINGS.md): no build decodes it
SNAP_MAGIC = b"HSN1"
_U32 = struct.Struct("<I")
_FIXED = struct.Struct("<BBBBQdI")
SNAPSHOTS_KEY = "_snapshots"
UNJOIN = "unjoin"        # in a JOIN step's extra: played the other way round
UNJOIN_ENCODING = 32     # such a step's encoding number, so an older build keeps it and never plays it
LONG_ENCODING = 33       # a step whose extra and snapshots don't fit the header (64 KB): they stand in its body, before the records
_KINDS = {DELTA: 0, TOPO: 1, JOIN: 2, DATA: 3}
RECORDS_FLAG = 16
_MISSING_JSON = {"$": "missing"}
QUICK_FLAG = 8
# Tests set this (or HINDSIGHT_VERIFY=1): every written step is read back and compared.
VERIFY = bool(os.environ.get("HINDSIGHT_VERIFY"))

_BITS = {1: np.uint8, 2: np.uint16, 4: np.uint32, 8: np.uint64}

CorruptStep = _N.CorruptStep
UnknownEncoding = _N.UnknownEncoding      # intact, but a later build's encoding (dev/FORMAT5_ENCODINGS.md)


def _json_default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    raise TypeError(f"not JSON serialisable: {type(o).__name__}")


def _dumps(obj) -> bytes:
    return json.dumps(obj, separators=(",", ":"), default=_json_default).encode("utf-8")


# --------------------------------------------------------------------------- snapshots
def _snapshot_parts(s: Snapshot) -> list:
    """The snapshot blob as a list of buffers (the arrays themselves, not copies of them)."""
    descr, parts = [], []
    for key, arr in s.arrays.items():
        a = np.ascontiguousarray(arr).reshape(-1)
        descr.append([key, a.dtype.str, int(a.size)])
        parts.append(a.view(np.uint8))
    head = _dumps({"counts": {k: int(v) for k, v in s.counts.items()}, "arrays": descr})
    return [SNAP_MAGIC, _U32.pack(len(head)), head] + parts


def snapshot_to_bytes(s: Snapshot) -> bytes:
    return b"".join(_snapshot_parts(s))


def _snapshot(parsed) -> Snapshot:
    counts, arrays = parsed
    return Snapshot(dict(counts), {key: np.frombuffer(buf, dtype=dstr) for key, dstr, buf in arrays})


def snapshot_from_bytes(b) -> Snapshot:
    return _snapshot(_N.snapshot_decode(b))


# --------------------------------------------------------------------------- data records
class Path(str):
    """A setting's text that Blender marks as a file's place: whole in memory, a token (bl/paths.py) in all that is written (#1075)."""


class Folder(Path):
    """The same for a folder: its token has no name."""


class Unknown(Path):
    """A path of another PC, .token its token: its text is the file's name only."""


PATH_KINDS = {"FILE_PATH": Path, "DIR_PATH": Folder}      # by the property's subtype
write_path = read_path = str       # bl/paths.py: the token of a Path, and back
_TOKEN = re.compile("hp:[0-9a-f]{16}/")


def paths_in(v, f=None):
    """v as it is written (f: read_path, as it is read), with a token for every path in it."""
    if isinstance(v, Path if f is None else str):
        return write_path(v) if f is None else f(v) if _TOKEN.match(v) else v
    if isinstance(v, dict):
        return {k: paths_in(x, f) for k, x in v.items()}
    return type(v)(paths_in(x, f) for x in v) if isinstance(v, (list, tuple)) else v


def _enc_value(v):
    if isinstance(v, Path):
        return write_path(v)
    if v is MISSING:
        return _MISSING_JSON
    if isinstance(v, (tuple, list)):
        return [_enc_value(x) for x in v]
    if isinstance(v, dict):
        return {"$d": {str(k): _enc_value(x) for k, x in v.items()}}
    return v


def _dec_value(v):
    if isinstance(v, dict):
        if v == _MISSING_JSON:
            return MISSING
        if len(v) == 1 and isinstance(v.get("$d"), dict):
            return {k: _dec_value(x) for k, x in v["$d"].items()}
        raise ValueError("records: unexpected object value")
    if isinstance(v, list):
        return [_dec_value(x) for x in v]
    return read_path(v) if isinstance(v, str) and v[:3] == "hp:" and _TOKEN.match(v) else v


def records_to_bytes(records: list) -> bytes:
    out = [[r.adapter, r.target, [[p, _enc_value(o), _enc_value(n)] for p, (o, n) in r.changes.items()]]
           for r in records]
    return json.dumps(out, separators=(",", ":"), allow_nan=True).encode("utf-8")


_LIB = re.compile(r'(?<!\\)"lib:(?:[^"\\]|\\.)*"')
read_ref = str       # bl/idmap.py: a reference to data from another file, as this build writes it


def text_of(b) -> str:
    """JSON as text. A reference recorded before #1067 holds a whole path: never compared with a token as another file."""
    s = bytes(b).decode("utf-8")
    return _LIB.sub(lambda m: json.dumps(read_ref(json.loads(m[0]))), s) if '"lib:' in s else s


def records_from_bytes(b) -> list:
    out = []
    for adapter, target, changes in json.loads(text_of(b)):
        if not isinstance(adapter, str) or not isinstance(target, str):
            raise ValueError("records: bad adapter or target")
        out.append(DataChange(adapter, target, {str(p): (_dec_value(o), _dec_value(n)) for p, o, n in changes}))
    return out


# --------------------------------------------------------------------------- writing
def _delta_args(d) -> tuple:
    """A ChannelDelta as the engine takes it: its arrays are borrowed, packed in the engine."""
    idx = np.ascontiguousarray(d.idx, dtype=np.uint32).reshape(-1)
    v = np.ascontiguousarray(d.vals)
    w = v.shape[1] if v.ndim == 2 else key_width(d.key)
    return (d.key, idx, v.reshape(-1), v.dtype.itemsize, w, bool(d.exists[0]), bool(d.exists[1]), d.op == ADD)


def record_step(kind, seq, t, label, mode, target, channels, extra=None, codec="auto", effort=NORMAL,
                strong=False):
    """The blob of a stroke in one engine call (diff, packing and codec, GIL released), or None if no
    channel changed. channels: [(key, old, new, exists before, exists after)] with flat native
    arrays; old or new None for a channel that appears or goes. Same bytes as diffing each channel,
    building the Step and step_to_bytes (the stroke's DELTA step)."""
    chs = []
    for key, old, new, e0, e1 in channels:
        ref = new if new is not None else old
        w = key_width(key)
        o = None if old is None else np.ascontiguousarray(old).reshape(-1).view(np.uint8)
        n = None if new is None else np.ascontiguousarray(new).reshape(-1).view(np.uint8)
        chs.append((key, o, n, np.dtype(ref.dtype).itemsize, w, bool(e0), bool(e1)))
    return _N.record(kind, int(seq), float(t or 0.0), label or "", mode or "", target or "",
                     _dumps(extra) if extra else b"", chs, effort == QUICK, codec, strong)


class Made:
    """A blob that is made already, read like the engine's StepJob."""

    def __init__(self, blob: bytes):
        self._blob = blob

    def done(self) -> bool:
        return True

    def result(self) -> bytes:
        return self._blob


def step_to_bytes(step: Step, codec: str = "auto", effort: int = NORMAL, strong: bool = False, later: bool = False):
    """Format 3 blob. effort QUICK (0) is for the crash-recovery journal, on the main thread. later: a job (done(),
    result()) instead, its blob made on a thread of the engine's (#481); the step must not change until then."""
    if step.kind not in _KINDS:
        raise ValueError(f"unknown step kind {step.kind!r}")
    extra = dict(step.extra or {})
    snaps = extra.pop(SNAPSHOTS_KEY, None)
    parts = [_delta_args(d) for d in step.deltas]
    # snapshots stay lists of buffers until the engine joins the body (no full-size copies before it)
    name = (step.label or "").encode("utf-8", "replace")[:60000].decode("utf-8", "ignore")
    if name != (step.label or ""):        # half a character, or no room for it in the header: only the name changes
        step = replace(step, label=name)
    before = _snapshot_parts(step.before) if step.before is not None else None
    after = _snapshot_parts(step.after) if step.after is not None else None
    snap_parts = [(str(uid), _snapshot_parts(s)) for uid, s in snaps.items()] if snaps is not None else None
    extra_b, rec_b = _dumps(extra) if extra else b"", records_to_bytes(step.records) if step.records else None
    texts = [str(x or "").encode() for x in (step.label, step.mode, step.target)]
    long = 48 + sum(map(len, texts)) + len(extra_b) + sum(len(str(u).encode()) + 5 for u in snaps or ()) \
        - 4 * ((before is None) + (after is None) + (rec_b is None)) - 2 * (snaps is None) > 0xFFFF
    if long:
        extra_b, rec_b, snap_parts = b"", _long_parts(extra_b, rec_b, snaps), None
    late = later and _native.LATER and not VERIFY and not long and not extra.get(UNJOIN)     # those need the blob here
    blob = _N.step_encode(
        step.kind, int(step.seq), float(step.time or 0.0), step.label or "", step.mode or "", step.target or "",
        extra_b, parts, before, after, snap_parts, rec_b, effort == QUICK, codec, strong, *([True] if late else []))
    if late:
        return blob
    if long or extra.get(UNJOIN):
        blob = with_encoding(blob, LONG_ENCODING if long else UNJOIN_ENCODING)
    if VERIFY and not same_step(step, step_from_bytes(blob)):
        raise AssertionError(f"step {step.seq}: written blob does not read back the same")
    return Made(blob) if later else blob


def bare(step: Step, codec: str) -> bytes:
    """In place of a step that can't be encoded: its name and place, and no jump crosses it."""
    op = {k: v for k, v in (step.extra or {}).items() if k == "op"}       # one place with the operation's other steps
    names = {k: str(getattr(step, k) or "").encode("utf-8", "replace")[:20000 if k == "label" else 255].decode("utf-8", "ignore") for k in ("label", "mode", "target")}
    return with_encoding(step_to_bytes(replace(step, **names, deltas=[], before=None, after=None, extra=op, records=[]), codec, 0), WALL)


def _long_parts(extra: bytes, records, snaps) -> bytes:
    """The records' place in a LONG_ENCODING step: u32 length + JSON, then the extra, the records and the snapshots, a
    mesh of several objects once."""
    made = {id(s): s for s in (snaps or {}).values()}
    at = {k: i for i, k in enumerate(made)}
    parts = [extra, records or b"", *map(snapshot_to_bytes, made.values())]
    doc = _dumps({"sizes": [len(p) for p in parts], "snaps": None if snaps is None else [[str(u), at[id(s)]] for u, s in snaps.items()]})
    return b"".join([_U32.pack(len(doc)), doc, *parts])


def _decoded(b) -> tuple:
    """_N.step_decode, the parts of a LONG_ENCODING step where every other step has them."""
    r = _N.step_decode(_plain(b))
    if not is_long(b):
        return r
    try:
        at = 4 + _U32.unpack_from(r[13])[0]
        doc, parts = json.loads(r[13][4:at]), []
        if any(type(n) is not int or n < 0 for n in doc["sizes"]) or at + sum(doc["sizes"]) != len(r[13]):
            raise ValueError("sizes")
        for n in doc["sizes"]:
            parts.append(r[13][at:at + n])
            at += n
        made = [_N.snapshot_decode(p) for p in parts[2:]]
        snaps = None if doc["snaps"] is None else [(u, made[i]) for u, i in doc["snaps"]]
        return (*r[:7], parts[0], *r[8:12], snaps, parts[1] or None)
    except (ValueError, KeyError, TypeError, IndexError, struct.error, RecursionError) as e:
        raise CorruptStep(f"step blob: damaged ({e})") from e


def is_long(b) -> bool:
    head = bytes(b[:11])
    return len(head) == 11 and head[:4] == STEP_MAGIC and head[10] == LONG_ENCODING


def _plain(b):
    """What the engine reads: an unjoin step (UNJOIN_ENCODING) is encoding 3 under another number, a long one 4."""
    if not is_unjoin(b) and not is_long(b):
        return b
    if crc32(bytes(b[8:])) != struct.unpack("<I", bytes(b[4:8]))[0]:
        raise CorruptStep("step blob: checksum mismatch")
    return with_encoding(b, 4 if is_long(b) else 3)


def is_unjoin(b) -> bool:
    head = bytes(b[:11])
    return len(head) == 11 and head[:4] == STEP_MAGIC and head[10] == UNJOIN_ENCODING


def _only_unjoin(b, kind, extra) -> None:
    """UNJOIN_ENCODING on any other step is damage: nothing writes it."""
    if is_unjoin(b) and not (kind == JOIN and extra.get(UNJOIN)):
        raise CorruptStep("step blob: the unjoin encoding on a step that isn't one")


# --------------------------------------------------------------------------- reading
def _extra(raw: bytes) -> dict:
    if not raw:
        return {}
    try:
        e = json.loads(raw.decode("utf-8"))
        return dict(e)
    except (ValueError, TypeError) as e:
        raise CorruptStep(f"step blob: bad header ({e})") from e


def read_header(b) -> dict:
    """Step metadata without decompressing the body."""
    r = _N.step_info(_plain(b))
    if r[0] == 1:
        return json.loads(bytes(r[1]).decode("utf-8"))
    _v, kind, seq, t, label, mode, target, extra, nd, before, after, snaps, raw, quick, records = r
    if is_long(b):
        extra = _decoded(b)[7]
    meta = {"seq": seq, "label": label, "mode": mode, "target": target, "time": t, "kind": kind,
            "extra": _extra(extra)}
    _only_unjoin(b, kind, meta["extra"])
    return {"v": 3, "meta": meta, "deltas": nd, "before": before, "after": after,
            "snaps": None if snaps is None else [[u, n] for u, n in snaps], "raw": raw, "quick": quick,
            "records": records}


def step_from_bytes(b) -> Step:
    (ver, seq, t, kind, label, mode, target, extra_b, _quick, deltas, before, after, snaps,
     rec_b) = _decoded(b)
    extra = _extra(extra_b)
    _only_unjoin(b, kind, extra)
    out = []
    for key, add, e0, e1, k, w, isz, ib, vb in deltas:
        bdt = _BITS[isz]
        if k == 0:
            idx, vals = np.zeros(0, dtype=np.uint32), np.zeros((0, w), dtype=bdt)
        else:
            idx, vals = np.frombuffer(ib, dtype=np.uint32), np.frombuffer(vb, dtype=bdt).reshape(k, w)
        out.append(ChannelDelta(key, idx, vals, (e0, e1), ADD if add else XOR))
    try:
        before = _snapshot(before) if before is not None else None
        after = _snapshot(after) if after is not None else None
        if snaps is not None:
            made = {id(s): _snapshot(s) for _u, s in snaps}
            extra[SNAPSHOTS_KEY] = {uid: made[id(s)] for uid, s in snaps}
        records = records_from_bytes(rec_b) if rec_b is not None else []
    except (ValueError, KeyError, TypeError, UnicodeDecodeError, RecursionError) as e:
        raise CorruptStep(f"step blob: damaged ({e})") from e
    return Step(seq=seq, label=label, mode=mode, target=target, time=t, kind=kind, deltas=out,
                before=before, after=after, extra=extra, records=records)


def packed_records(b) -> bytes:
    """The records in a packed step as they stand in it (b"": none; a mesh step isn't unpacked for this)."""
    return (_decoded(b)[13] or b"") if not is_wall(b) and _N.step_info(_plain(b))[-1] else b""


def has_records(e) -> bool:
    """A packed step says it without being unpacked."""
    return e.step is not None or not is_wall(e.blob) and bool(_N.step_info(_plain(e.blob))[-1])


def ids_in(e) -> set:
    """The ids of data in the records of an entry's step, a packed one's not read: a save may ask it of all steps."""
    s = e.step                  # first: the packer sets the blob, then takes the step
    b = text_of(records_to_bytes(s.records or []) if s is not None else packed_records(e.blob))
    ids = {x for x in set(b.split('"')) if len(x) == 16}      # (and other texts that long, harmless)
    return ids.union(map(json.loads, _LIB.findall(b)))        # data from another file


def version_of(b) -> int:
    """3 for format 3 blobs, 1 for formats 1 and 2, 0 if not a step (the container; the encoding: is_unknown)."""
    magic = bytes(memoryview(b)[:4])
    return 3 if magic == STEP_MAGIC else (1 if magic == STEP_MAGIC_V1 else 0)


def with_encoding(b, n: int) -> bytes:
    """Format 3 step bytes with another encoding number (dev/FORMAT5_ENCODINGS.md), the prefix CRC made right again."""
    out = bytearray(b)
    out[10] = n
    out[4:8] = (crc32(bytes(out[8:])) & 0xFFFFFFFF).to_bytes(4, "little")
    return bytes(out)


def unpacked_size(b) -> tuple[int, int] | None:
    """(bytes the step's body unpacks to, the most the step can take once read), from its header; None for formats 1
    and 2, which don't say. The engine refuses a longer body. Values stand in it in full, but the index of each (4
    bytes) can take next to nothing, so values of one byte grow to five."""
    r = _N.step_info(_plain(b))
    return None if r[0] == 1 else (r[12], r[12] * (5 if r[8] else 1))


def old_size(b, most: int) -> int | None:
    """unpacked_size for formats 1 and 2: the bytes the header says the body holds, or None when that is more than `most`.
    The body is unpacked once to see that it is true: one that holds more raises."""
    b = bytes(b[:])
    end = 8 + _U32.unpack_from(b, 4)[0]
    head = json.loads(b[8:end])
    size = (sum(d["n"] for d in head["deltas"]) + (head.get("before") or 0) + (head.get("after") or 0)
            + sum(n for _uid, n in head.get("snaps") or ()))
    if size > most:
        return None
    _N.codec_decompress(b[end:], size)
    return size


def is_wall(b) -> bool:
    p = bytes(b[:11]) if b is not None else b""
    return len(p) == 11 and p[:4] == STEP_MAGIC and p[10] == WALL


def is_unknown(b) -> bool:
    """Do step bytes `b` say they use an encoding this build has no decoder for (a later build's)? Read from the
    step prefix alone (dev/FORMAT5_ENCODINGS.md); bytes that aren't a step are damage, not unknown."""
    try:
        return _N.step_encoding(b[:11]) not in (*_N.ENCODINGS, UNJOIN_ENCODING, LONG_ENCODING)  # the prefix alone (#125)
    except CorruptStep:
        return False


def _same_arrays(a: dict, b: dict) -> bool:
    if a.keys() != b.keys():
        return False
    return all(a[k].dtype == b[k].dtype and a[k].tobytes() == b[k].tobytes() for k in a)


def _same_snap(a, b) -> bool:
    if a is None or b is None:
        return a is b
    return a.counts == b.counts and _same_arrays(a.arrays, b.arrays)


def same_step(a: Step, b: Step) -> bool:
    """True if two steps hold exactly the same data (deltas compared after decoding to the same
    form: XOR deltas only equal XOR deltas, ADD only ADD). Used by HINDSIGHT_VERIFY and tests."""
    if (a.seq, a.label, a.mode, a.target, a.kind) != (b.seq, b.label, b.mode, b.target, b.kind):
        return False
    if float(a.time or 0.0) != float(b.time or 0.0) or len(a.deltas) != len(b.deltas):
        return False
    for x, y in zip(a.deltas, b.deltas):
        if (x.key, x.op, tuple(x.exists)) != (y.key, y.op, tuple(y.exists)):
            return False
        if not np.array_equal(np.asarray(x.idx, np.int64), np.asarray(y.idx, np.int64)):
            return False
        xv, yv = np.asarray(x.vals), np.asarray(y.vals)
        if xv.dtype != yv.dtype or xv.reshape(-1).tobytes() != yv.reshape(-1).tobytes():
            return False
    if not (_same_snap(a.before, b.before) and _same_snap(a.after, b.after)):
        return False
    if records_to_bytes(a.records) != records_to_bytes(b.records):
        return False
    ea, eb = dict(a.extra or {}), dict(b.extra or {})
    sa, sb = ea.pop(SNAPSHOTS_KEY, None), eb.pop(SNAPSHOTS_KEY, None)
    if json.loads(_dumps(ea)) != json.loads(_dumps(eb)):
        return False
    if (sa is None) != (sb is None):
        return False
    if sa is not None:
        if list(sa) != list(sb) or not all(_same_snap(sa[k], sb[k]) for k in sa):
            return False
    return True


def recompress(b) -> bytes | None:
    """A smaller blob for the same step: steps from older formats and steps written quickly are
    re-packed in full, and every step gets the strong codec setting. The new blob is read back
    inside the engine and must give exactly the same data. None if there's nothing to gain."""
    if is_unjoin(b):
        return None                # small as it is; the engine doesn't know the number
    new = _N.recompress(_plain(b))
    return with_encoding(new, LONG_ENCODING) if new is not None and is_long(b) else new
