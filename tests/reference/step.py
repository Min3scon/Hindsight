"""REFERENCE COPY (tests only; nothing under hindsight/ may import it). The Python step container as it
was before the Rust engine took it over (hindsight/core/step.py at 5a909c5): the bit-exact oracle.

Step (de)serialisation. Pure Python + numpy, no bpy.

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
"""
from __future__ import annotations

from . import exactjson as json  # json itself, floats exact under DAZ too (#215)
import os
import re
import struct
import zlib

import numpy as np

from . import codec as _codec
from .delta import NORMAL, QUICK, CorruptDelta, pack_delta, unpack_at, unpack_delta
from .types import DATA, DELTA, JOIN, MISSING, TOPO, DataChange, Snapshot, Step

STEP_MAGIC_V1 = b"HSS1"
STEP_MAGIC = b"HSS3"
SNAP_MAGIC = b"HSN1"
_U32 = struct.Struct("<I")
_FIXED = struct.Struct("<BBBBQdI")
SNAPSHOTS_KEY = "_snapshots"
_KINDS = {DELTA: 0, TOPO: 1, JOIN: 2, DATA: 3}
RECORDS_FLAG = 16
_MISSING_JSON = {"$": "missing"}
QUICK_FLAG = 8
# Tests set this (or HINDSIGHT_VERIFY=1): every written step is read back and compared.
VERIFY = bool(os.environ.get("HINDSIGHT_VERIFY"))
_KIND_NAMES = {v: k for k, v in _KINDS.items()}


class CorruptStep(ValueError):
    """A step blob is damaged or not a step at all."""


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


def snapshot_from_bytes(b) -> Snapshot:
    mv = memoryview(b)
    if bytes(mv[:4]) != SNAP_MAGIC:
        raise ValueError("snapshot_from_bytes: not a Hindsight snapshot (wrong header)")
    (hl,) = _U32.unpack_from(mv, 4)
    head = json.loads(bytes(mv[8:8 + hl]).decode("utf-8"))
    off = 8 + hl
    arrays = {}
    for key, dstr, length in head["arrays"]:
        dt = np.dtype(dstr)
        n = int(length) * dt.itemsize
        if n < 0 or off + n > len(mv):
            raise ValueError("snapshot_from_bytes: cut short")
        # copy -> owned, aligned, writeable
        arrays[key] = np.frombuffer(mv[off:off + n], dtype=dt).copy()
        off += n
    return Snapshot(dict(head["counts"]), arrays)


# --------------------------------------------------------------------------- data records
def _enc_value(v):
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
    return v


def records_to_bytes(records: list) -> bytes:
    out = [[r.adapter, r.target, [[p, _enc_value(o), _enc_value(n)] for p, (o, n) in r.changes.items()]]
           for r in records]
    return json.dumps(out, separators=(",", ":"), allow_nan=True).encode("utf-8")


def records_from_bytes(b) -> list:
    out = []
    for adapter, target, changes in json.loads(bytes(b).decode("utf-8")):
        if not isinstance(adapter, str) or not isinstance(target, str):
            raise ValueError("records: bad adapter or target")
        out.append(DataChange(adapter, target, {str(p): (_dec_value(o), _dec_value(n)) for p, o, n in changes}))
    return out


# --------------------------------------------------------------------------- writing
def _str8(s: str) -> bytes:
    b = s.encode("utf-8")
    if len(b) > 255:
        raise ValueError(f"step field too long: {s[:40]!r}")
    return bytes((len(b),)) + b


def _str16(s: str) -> bytes:
    b = s.encode("utf-8")[:65535]
    return struct.pack("<H", len(b)) + b


def _parts(step: Step, effort: int):
    extra = dict(step.extra or {})
    snaps = extra.pop(SNAPSHOTS_KEY, None)
    parts = [pack_delta(d, effort) for d in step.deltas]
    # snapshots stay lists of buffers until the one join of the body (no full-size copies before it)
    before = _snapshot_parts(step.before) if step.before is not None else None
    after = _snapshot_parts(step.after) if step.after is not None else None
    snap_parts = None
    if snaps is not None:
        snap_parts = [(str(uid), _snapshot_parts(s)) for uid, s in snaps.items()]
    return extra, parts, before, after, snap_parts


def _nbytes(parts: list) -> int:
    return sum(memoryview(p).nbytes for p in parts)


def step_to_bytes(step: Step, codec: str = "auto", effort: int = NORMAL, strong: bool = False) -> bytes:
    """Format 3 blob. effort QUICK (0) is for the crash-recovery journal, on the main thread."""
    if step.kind not in _KINDS:
        raise ValueError(f"unknown step kind {step.kind!r}")
    extra, parts, before, after, snap_parts = _parts(step, effort)

    def layout(before, after, snap_parts):
        body_parts = list(parts)
        flags = 0
        tail = b""
        if before is not None:
            flags |= 1
            body_parts += before
            tail += _U32.pack(_nbytes(before))
        if after is not None:
            flags |= 2
            body_parts += after
            tail += _U32.pack(_nbytes(after))
        if snap_parts is not None:
            flags |= 4
            tail += struct.pack("<H", len(snap_parts))
            for uid, sparts in snap_parts:
                body_parts += sparts
                tail += _str8(uid) + _U32.pack(_nbytes(sparts))
        if step.records:
            flags |= RECORDS_FLAG
            rec_b = records_to_bytes(step.records)
            body_parts.append(rec_b)
            tail += _U32.pack(len(rec_b))
        if effort == QUICK and step.deltas:
            flags |= QUICK_FLAG
        return b"".join(body_parts), tail, flags

    raw, tail, flags = layout(before, after, snap_parts)
    ver = 4 if step.records else 3
    if effort != QUICK and codec != "none" and flags & 7:
        five = _enc5(before, after, snap_parts)
        if five is not None:        # #175: encoding 5, its snapshot sections coded
            raw5, tail5, _flags = layout(*five)
            if len(raw) > BOTH_WAYS or _smaller(raw5, raw, codec, strong):
                ver, raw, tail = 5, raw5, tail5
    del before, after, snap_parts
    extra_b = _dumps(extra) if extra else b""
    head = b"".join((
        _FIXED.pack(ver, _KINDS[step.kind], flags, 0, int(step.seq),
                    float(step.time or 0.0), len(raw)),
        _str16(step.label or ""), _str8(step.mode or ""), _str8(step.target or ""),
        _U32.pack(len(extra_b)), extra_b, struct.pack("<H", len(parts)), tail))
    body = _codec.compress(raw, codec, strong=strong)
    del raw
    prefix = struct.pack("<H", len(head)) + head
    blob = b"".join((STEP_MAGIC, _U32.pack(zlib.crc32(body, zlib.crc32(prefix))), prefix, body))
    if VERIFY and not same_step(step, step_from_bytes(blob)):
        raise AssertionError(f"step {step.seq}: written blob does not read back the same")
    return blob


# --------------------------------------------------------------------------- reading
def _parse_v3(b):
    """-> (meta dict, header info dict, body memoryview). Checks the checksum."""
    mv = memoryview(b)
    if len(mv) < 10:
        raise CorruptStep("step blob: too short")
    (crc,) = _U32.unpack_from(mv, 4)
    if zlib.crc32(mv[8:]) != crc:
        raise CorruptStep("step blob: checksum mismatch")
    try:
        (hl,) = struct.unpack_from("<H", mv, 8)
        h = mv[10:10 + hl]
        if len(h) != hl:
            raise CorruptStep("step blob: header cut short")
        ver, kind, flags, _r, seq, t, raw_len = _FIXED.unpack_from(h, 0)
        if (ver not in (3, 4, 5) or kind not in _KIND_NAMES or flags & ~31
                or (ver != 5 and (ver == 4) != bool(flags & RECORDS_FLAG)) or (ver == 5 and not flags & 7)):
            raise CorruptStep("step blob: bad header")
        off = _FIXED.size

        def s8():
            nonlocal off
            n = h[off]
            v = bytes(h[off + 1:off + 1 + n]).decode("utf-8")
            off += 1 + n
            return v

        (n,) = struct.unpack_from("<H", h, off)
        label = bytes(h[off + 2:off + 2 + n]).decode("utf-8")
        off += 2 + n
        mode = s8()
        target = s8()
        (n,) = _U32.unpack_from(h, off)
        extra = json.loads(bytes(h[off + 4:off + 4 + n]).decode("utf-8")) if n else {}
        off += 4 + n
        (nd,) = struct.unpack_from("<H", h, off)
        off += 2
        info = {"deltas": nd, "before": None, "after": None, "snaps": None, "raw": raw_len,
                "quick": bool(flags & QUICK_FLAG), "records": None}
        if flags & 1:
            (info["before"],) = _U32.unpack_from(h, off)
            off += 4
        if flags & 2:
            (info["after"],) = _U32.unpack_from(h, off)
            off += 4
        if flags & 4:
            (ns,) = struct.unpack_from("<H", h, off)
            off += 2
            snaps = []
            for _ in range(ns):
                uid = s8()
                (sz,) = _U32.unpack_from(h, off)
                off += 4
                snaps.append([uid, sz])
            info["snaps"] = snaps
        if flags & RECORDS_FLAG:
            (info["records"],) = _U32.unpack_from(h, off)
            off += 4
        if off != hl:
            raise CorruptStep("step blob: header length mismatch")
    except CorruptStep:
        raise
    except (struct.error, IndexError, UnicodeDecodeError, ValueError) as e:
        raise CorruptStep(f"step blob: bad header ({e})") from e
    meta = {"seq": seq, "label": label, "mode": mode, "target": target, "time": t,
            "kind": _KIND_NAMES[kind], "extra": extra}
    return meta, info, mv[10 + hl:]


def read_header(b) -> dict:
    """Step metadata without decompressing the body."""
    mv = memoryview(b)
    magic = bytes(mv[:4])
    if magic == STEP_MAGIC:
        meta, info, _body = _parse_v3(mv)
        return {"v": 3, "meta": meta, **info}
    if magic == STEP_MAGIC_V1:
        (hl,) = _U32.unpack_from(mv, 4)
        return json.loads(bytes(mv[8:8 + hl]).decode("utf-8"))
    raise CorruptStep("step blob: not a Hindsight step (wrong header)")


_DTYPE5 = re.compile(r"[<>|=](b1|[iu][1248]|f[248])")
TRY_ITEMS = 16384       # the first items of an array the writer compresses both ways to choose its tag


def _code5(tag: int, x: bytes, w: int, ref: bytes) -> bytes:
    v = np.frombuffer(x, f"<u{w}").copy()
    if tag == 1:
        v = np.diff(v, prepend=v.dtype.type(0))       # wrapping: unsigned
    else:
        r = np.frombuffer(ref[:len(ref) // w * w], f"<u{w}")
        m = min(len(r), len(v))
        v[:m] ^= r[:m]
    return v.view(np.uint8).reshape(-1, w).T.tobytes()


def _snap5(s: bytes, refs):
    """A plain snapshot as an encoding 5 section and whether any array is coded; None when it isn't a snapshot.
    An array is coded when its first TRY_ITEMS items compress smaller so (zstd level 3, the engine's libzstd)."""
    try:
        head, arrays = _snap_arrays(s, False)
        json.loads(s[8:head])["counts"].items()
    except (ValueError, KeyError, TypeError, AttributeError, struct.error):
        return None
    from hindsight.core.native import ENGINE
    out, end, coded = [s[:head]], head, False
    for key, dstr, o, n in arrays:
        x, t, w = s[o:o + n], _tag5(dstr), np.dtype(dstr).itemsize
        r = refs.get(key)
        ref = r[1] if t == 2 and r and r[0] == dstr else b""
        tag = 0
        if t and n:
            m = min(n, TRY_ITEMS * w)
            if len(ENGINE.codec_compress(_code5(t, x[:m], w, ref), "zstd")) < len(ENGINE.codec_compress(x[:m], "zstd")):
                tag = t
        out += [bytes([tag]), _code5(tag, x, w, ref) if tag else x]
        coded |= tag != 0
        end = o + n
    out.append(s[end:])
    return b"".join(out), coded


BOTH_WAYS = 1 << 18     # a step with a body up to this size is written in encodings 5 and 3 (or 4), the smaller kept


def _smaller(a: bytes, b: bytes, codec: str, strong: bool) -> bool:
    """`a` compresses smaller than `b` with the engine's codec (its libzstd, so the choice is the engine's)."""
    from hindsight.core.native import ENGINE
    return len(ENGINE.codec_compress(a, codec, strong)) < len(ENGINE.codec_compress(b, codec, strong))


def _enc5(before, after, snap_parts):
    """The snapshot sections of a step in encoding 5, or None (it stays encoding 3 or 4)."""
    b = b"".join(before) if before is not None else None
    secs = [b] + [b"".join(after) if after is not None else None] + [b"".join(p) for _u, p in snap_parts or []]
    refs = _refs5(b) if b is not None else {}
    got = [None if x is None else _snap5(x, refs if i == 1 else {}) for i, x in enumerate(secs)]
    if any(x is not None and g is None for x, g in zip(secs, got)) or not any(g and g[1] for g in got):
        return None
    c = [[g[0]] if g else None for g in got]
    return c[0], c[1], None if snap_parts is None else [(u, x) for (u, _p), x in zip(snap_parts, c[2:])]


def _tag5(dstr: str) -> int:
    """Encoding 5 (#175): the tag a snapshot array of this dtype may be coded with (native/core/src/step.rs)."""
    if len(dstr) == 3 and dstr[0] in "<>|=" and dstr[2] in "48":
        return {"i": 1, "u": 1, "f": 2}.get(dstr[1], 0)
    return 0


def _snap_arrays(b, tagged: bool):
    """(header end, [(key, dtype string, offset, length in bytes)]) of a snapshot (or encoding 5 section)."""
    mv = memoryview(b)
    if bytes(mv[:4]) != SNAP_MAGIC:
        raise ValueError("snapshot_from_bytes: not a Hindsight snapshot (wrong header)")
    (hl,) = _U32.unpack_from(mv, 4)
    head = json.loads(bytes(mv[8:8 + hl]).decode("utf-8"))
    off, out = 8 + hl, []
    for key, dstr, length in head["arrays"]:
        if not _DTYPE5.fullmatch(dstr):         # the engine's dtype_size
            raise ValueError("snapshot_from_bytes: bad header (dtype)")
        n = int(length) * np.dtype(dstr).itemsize
        off += tagged
        if n < 0 or off + n > len(mv):
            raise ValueError("snapshot_from_bytes: cut short")
        out.append((key, dstr, off, n))
        off += n
    return 8 + hl, out


def _refs5(plain):
    refs = {}
    if plain is not None:
        for key, dstr, o, n in _snap_arrays(plain, False)[1]:
            refs.setdefault(key, (dstr, bytes(plain[o:o + n])))
    return refs


def _unsnap5(c, refs) -> bytes:
    """An encoding 5 snapshot section back to the plain snapshot: per array a tag byte, then its bytes as they are
    (0), as byte planes of the wrapping difference from the item before (1), or as byte planes xor the before
    snapshot's array of the same key and dtype (2)."""
    head, arrays = _snap_arrays(c, True)
    out, end = [bytes(c[:head])], head
    for key, dstr, o, n in arrays:
        tag, w = c[o - 1], np.dtype(dstr).itemsize
        if tag not in (0, _tag5(dstr)):
            raise ValueError(f"snapshot section: tag {tag} for a {dstr} array")
        x = bytes(c[o:o + n])
        if tag:
            v = np.frombuffer(x, np.uint8).reshape(w, n // w).T.copy().view(f"<u{w}").ravel()
            if tag == 1:
                v = np.cumsum(v, dtype=f"<u{w}")
            else:
                r = refs.get(key)
                r = np.frombuffer(r[1][:len(r[1]) // w * w], f"<u{w}") if r and r[0] == dstr else v[:0]
                m = min(len(r), len(v))
                v[:m] ^= r[:m]
            x = v.tobytes()
        out.append(x)
        end = o + n
    out.append(bytes(c[end:]))
    return b"".join(out)


def _from_v3(mv) -> Step:
    meta, info, payload = _parse_v3(mv)
    five = mv[10] == 5      # encoding 5 (#175): the snapshot sections are coded (_unsnap5)
    try:
        body = memoryview(_codec.decompress(payload, info["raw"]))
    except _codec.CorruptBlob as e:
        raise CorruptStep(str(e)) from e
    off = 0
    deltas = []
    try:
        for _ in range(info["deltas"]):
            d, off = unpack_at(body, off)
            deltas.append(d)

        plain_before = None

        def _snap(n, refs=None):
            nonlocal off, plain_before
            if n is None:
                return None
            if off + n > len(body):
                raise CorruptStep("step blob: snapshot cut short")
            b = body[off:off + n]
            if five:
                b = _unsnap5(b, refs or {})
            s = snapshot_from_bytes(b)
            off += n
            if plain_before is None and info["before"] is not None:
                plain_before = b
            return s

        before = _snap(info["before"])
        after = _snap(info["after"], _refs5(plain_before))
        extra = dict(meta["extra"])
        if info["snaps"] is not None:
            extra[SNAPSHOTS_KEY] = {uid: _snap(n) for uid, n in info["snaps"]}
        records = []
        if info["records"] is not None:
            n = info["records"]
            if off + n > len(body):
                raise CorruptStep("step blob: records cut short")
            records = records_from_bytes(body[off:off + n])
            off += n
    except CorruptStep:
        raise
    except (CorruptDelta, struct.error, ValueError, KeyError, TypeError, UnicodeDecodeError, RecursionError) as e:
        raise CorruptStep(f"step blob: damaged ({e})") from e
    if off != len(body):
        raise CorruptStep("step blob: unexpected data after the last record")
    return Step(seq=meta["seq"], label=meta["label"], mode=meta["mode"], target=meta["target"],
                time=meta["time"], kind=meta["kind"], deltas=deltas, before=before, after=after,
                extra=extra, records=records)


def _from_v1(mv) -> Step:
    (hl,) = _U32.unpack_from(mv, 4)
    head = json.loads(bytes(mv[8:8 + hl]).decode("utf-8"))
    body = memoryview(_codec.decompress(mv[8 + hl:]))
    off = 0
    deltas = []
    for dh in head["deltas"]:
        n = dh["n"]
        deltas.append(unpack_delta(body[off:off + n]))
        off += n

    def _snap(n):
        nonlocal off
        if n is None:
            return None
        s = snapshot_from_bytes(body[off:off + n])
        off += n
        return s

    before = _snap(head.get("before"))
    after = _snap(head.get("after"))
    m = head["meta"]
    extra = dict(m.get("extra") or {})
    if head.get("snaps") is not None:
        extra[SNAPSHOTS_KEY] = {uid: _snap(n) for uid, n in head["snaps"]}
    return Step(seq=m["seq"], label=m["label"], mode=m["mode"], target=m["target"],
                time=m.get("time", 0.0), kind=m.get("kind", "DELTA"), deltas=deltas,
                before=before, after=after, extra=extra)


def step_from_bytes(b) -> Step:
    mv = memoryview(b)
    magic = bytes(mv[:4])
    if magic == STEP_MAGIC:
        return _from_v3(mv)
    if magic == STEP_MAGIC_V1:
        return _from_v1(mv)
    raise CorruptStep("step blob: not a Hindsight step (wrong header)")


def version_of(b) -> int:
    """3 for format 3 blobs, 1 for formats 1 and 2, 0 if not a step."""
    magic = bytes(memoryview(b)[:4])
    return 3 if magic == STEP_MAGIC else (1 if magic == STEP_MAGIC_V1 else 0)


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
    form: XOR deltas only equal XOR deltas, ADD only ADD)."""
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
    and must give exactly the same data. None if there's nothing to gain."""
    mv = memoryview(b)
    v = version_of(mv)
    if v == 0:
        return None
    if v == 3:
        _meta, info, payload = _parse_v3(mv)
        if _codec.is_strong(payload) and not info["quick"]:
            return None
        codec = _codec.codec_of(payload)
    else:
        codec = "auto"
    step = step_from_bytes(mv)
    new = step_to_bytes(step, codec, NORMAL, strong=True)
    if len(new) >= len(b) or not same_step(step, step_from_bytes(new)):
        return None
    return new
