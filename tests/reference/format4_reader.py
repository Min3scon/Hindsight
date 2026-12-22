"""The reading of formats 1 to 4 and the history folder, as hindsight/core/persist.py had them before 24.6 (#134):
the oracle of the engine's registry_from_bytes, _settings_from_doc, _entry, _put_history, _clamp_hist, _FileBytes
and the history folder readers. Moved unchanged but for the imports (dev/RUST_PLAN.md rule 1).


Registry blob (``history.hsr`` / embedded ID property):

    b"HSR1" | u32 json_len | JSON | for each history, for each entry: u64 len | Entry.to_bytes()

JSON = {"version", "format", "writer", "next_seq", "use_global", "preserve_modes", "by_object",
        "disabled", "everything", "histories": [{"uid", "members", "cursor", "enabled", "morph_target",
                                   "n_entries", "metas": [entry.meta, ...], "crcs": [...]}]}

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

from . import exactjson as json  # json itself, floats exact under DAZ too (#215)
import os
import struct
import time
from zlib import crc32      # the value of the facade crc.py (rule 1: a reference never imports a facade)

from .types import Entry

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


_SHARED_META = ("label", "mode", "target", "kind")



def _clamp_hist(h) -> None:
    n = len(h.entries)
    if h.cursor > n:
        h.cursor = n
    if h.cursor < 0:
        h.cursor = 0
    mt = getattr(h, "morph_target", None)
    if mt is not None and (mt > n or mt < 0):
        h.morph_target = None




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
        doc = json.loads(bytes(mv[8:pos]).decode("utf-8"))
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
    reg.saved = dict(saved) if isinstance(saved, dict) else {}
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
        from hindsight.core.native import ENGINE   # the engine's exception class: the reference step.py has none
        from .step import step_from_bytes
        UnknownEncoding = ENGINE.UnknownEncoding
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
    h.enabled = bool(hd.get("enabled", True))
    h.morph_target = mt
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
