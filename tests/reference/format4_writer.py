"""The format 4 writer, as hindsight/core/persist.py had it before 24.6 (#134). V2 writes only format 5
(dev/FORMAT5_V1.md); tests and benchmarks make format 4 files with this. Moved unchanged but for the imports and
the writer's name (the add-on's, as persist.WRITER says, so the files are the same bytes as before the move).
"""
from __future__ import annotations

from . import exactjson as json  # json itself, floats exact under DAZ too (#215)
import os
import struct
from zlib import crc32      # the value of the facade crc.py (rule 1: a reference never imports a facade)

import numpy as np

from hindsight.core import persist as _persist    # WRITER only: set by the add-on at register time

REG_MAGIC = b"HSR1"
FORMAT_VERSION = 4
TRAILER = b"HSRT"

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




def _meta_for_json(meta: dict) -> dict:
    m = dict(meta or {})
    extra = m.get("extra")
    if isinstance(extra, dict) and "_snapshots" in extra:
        m["extra"] = {k: v for k, v in extra.items() if k != "_snapshots"}
    return m



def registry_to_bytes(reg, codec: str = "auto") -> bytes:
    return b"".join(registry_parts(reg, codec))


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
        b = e.to_bytes(codec, 0)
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
            "morph_target": None if mt is None else int(mt), "n_entries": len(h.entries)}


def _registry_doc(reg, fmt: int, hjson: list) -> bytes:
    doc = {
        "version": fmt,
        "format": fmt,
        "writer": _persist.WRITER,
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
