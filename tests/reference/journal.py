"""Append-only crash journal + atomic file helpers (pure Python, no bpy).

Record layout (little endian):

    MAGIC(4s) | type(u8) | header_len(u32) | payload_len(u64)
    | header JSON (utf-8) | payload | crc32(u32 over everything before it)

The header of a record with a payload names the payload's length a second time ("len"; read()
leaves it out). A record the crash cut short at the end of the file is dropped: reading stops there,
and opening cuts it off so new appends follow the last whole record. Any other bytes that are no
sound record are damage: _scan gives them with type None, from where the last sound record ends
to where the next one starts (or the file ends), and goes on after them (#646).
"""
from __future__ import annotations

import contextlib
import errno
import json
import os
import struct
import tempfile
import zlib

MAGIC = b"HSJ1"

RTYPES = {"STEP": 1, "CURSOR": 2, "TRUNC": 3, "DROP": 4, "RESET": 5, "META": 6, "SAVE": 7, "META_EVERYTHING": 8}
RTYPE_NAMES = {v: k for k, v in RTYPES.items()}

_HEAD = struct.Struct("<4sBIQ")
_CRC = struct.Struct("<I")
_MAX_HEADER = 64 * 2 ** 20          # sanity bound for header JSON length
# fsync errors that mean "this file system has nothing to sync" (some network and FUSE file
# systems), not "the data didn't reach the disk"
_NO_SYNC = {errno.EINVAL, getattr(errno, "ENOTSUP", errno.EINVAL), getattr(errno, "EOPNOTSUPP", errno.EINVAL)}


def _sound(data: bytes, pos: int):
    """(end, type_code, header_bytes, payload) of the whole, sound record at pos, or None."""
    if data[pos:pos + 4] != MAGIC or pos + _HEAD.size > len(data):
        return None
    _magic, code, hlen, plen = _HEAD.unpack_from(data, pos)
    h = pos + _HEAD.size
    end = h + hlen + plen + _CRC.size
    if code not in RTYPE_NAMES or hlen > _MAX_HEADER or end > len(data):
        return None
    if _CRC.unpack_from(data, end - _CRC.size)[0] != zlib.crc32(data[pos:end - _CRC.size]):
        return None
    return end, code, data[h:h + hlen], data[h + hlen:end - _CRC.size]


def _is_json(text: bytes) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def _cut_short(raw: bytes) -> bool:
    """Whether append() could have written a longer record that starts with raw."""
    if not any((MAGIC + bytes([code])).startswith(raw[:5]) for code in RTYPE_NAMES):
        return False
    if len(raw) < _HEAD.size:
        return True
    _magic, _code, hlen, plen = _HEAD.unpack_from(raw)
    if hlen > _MAX_HEADER or len(raw) >= _HEAD.size + hlen + plen + _CRC.size:
        return False
    text = raw[_HEAD.size:_HEAD.size + hlen]
    if len(text) == hlen:
        return _is_json(text) and json.loads(text).get("len", 0) == plen
    # part of a header: json.dumps writes printable ASCII, and the object isn't closed yet
    return all(32 <= c < 127 for c in text) and not any(_is_json(text[:n]) for n in range(1, len(text) + 1))


def _scan(fh, limit: int, want_payload: bool):
    """Yield (start, end, type_code, header_bytes, payload_or_None) for each valid record in fh
    (positioned at 0), never reading past `limit` bytes; damaged bytes as (start, end, None, b"", bytes)."""
    data = fh.read(limit)
    pos = 0
    while pos < len(data):
        rec = _sound(data, pos)
        if rec:
            end, code, hbytes, payload = rec
            yield pos, end, code, hbytes, payload if want_payload else None
        else:
            end = next((q for q in range(pos + 1, len(data)) if _sound(data, q)), None)
            if end is None and _cut_short(data[pos:]):
                return
            end = end or len(data)
            yield pos, end, None, b"", data[pos:end]
        pos = end


class Journal:
    """Append-only record file. See module docstring for the record format."""

    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._size = 0
        if os.path.exists(self.path):
            file_size = os.path.getsize(self.path)
            with open(self.path, "rb") as fh:
                for _start, end, _c, _h, _p in _scan(fh, file_size, False):
                    self._size = end
            if file_size > self._size:
                os.truncate(self.path, self._size)
        self._good = self._size          # size up to which every record was written out whole
        self._fh = open(self.path, "ab")

    def _cut_back(self, size: int) -> None:
        """After a failed write (disk full, I/O error): drop whatever part of a record reached the
        file, so the records after it are not hidden behind a broken one. `size` is where the
        failed record started; if the records buffered before it can't be written out either, the
        file goes back to the last good flush."""
        try:
            self._fh.close()             # writes out what is still buffered, or fails again
        except OSError:
            size = self._good
        with contextlib.suppress(OSError):
            os.truncate(self.path, size)
        self._size = size
        self._good = min(self._good, size)
        self._fh = open(self.path, "ab")

    def append(self, rtype: str, header: dict, payload: bytes = b"") -> int:
        if self._fh is None:
            raise ValueError("journal is closed")
        code = RTYPES[rtype]
        if not isinstance(payload, (bytes, bytearray)):
            payload = bytes(payload)
        header = dict(header or {})
        if len(payload):
            header["len"] = len(payload)
        hbytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
        prefix = _HEAD.pack(MAGIC, code, len(hbytes), len(payload)) + hbytes
        crc = zlib.crc32(payload, zlib.crc32(prefix)) & 0xFFFFFFFF
        start = self._size
        try:
            self._fh.write(prefix)
            if len(payload):
                self._fh.write(payload)
            self._fh.write(_CRC.pack(crc))
        except OSError:
            self._cut_back(start)
            raise
        self._size = start + len(prefix) + len(payload) + _CRC.size
        return start

    def flush(self, fsync: bool = True) -> None:
        """Write the appended records out. Raises OSError if they could not be written (the records
        since the last good flush are dropped from the file again) or, with fsync, if the disk
        did not confirm them: a save point is only durable when this returns."""
        if self._fh is None:
            return
        try:
            self._fh.flush()
        except OSError:
            self._cut_back(self._good)
            raise
        self._good = self._size
        if fsync:
            try:
                os.fsync(self._fh.fileno())
            except OSError as e:
                if e.errno not in _NO_SYNC:
                    raise

    def size(self) -> int:
        return self._size

    # -- reading ---------------------------------------------------------
    def read(self, upto: int | None = None) -> list:
        if self._fh is not None:
            self._fh.flush()
        limit = self._size if upto is None else max(0, min(int(upto), self._size))
        out = []
        with contextlib.suppress(OSError):
            with open(self.path, "rb") as fh:
                for _s, _e, code, hbytes, payload in _scan(fh, limit, True):
                    try:
                        header = json.loads(hbytes.decode("utf-8")) if hbytes else {}
                    except (ValueError, UnicodeDecodeError):
                        break
                    header.pop("len", None)
                    out.append((RTYPE_NAMES[code], header, payload))
        return out

    # -- maintenance -----------------------------------------------------
    def truncate(self, size: int) -> None:
        size = max(0, min(int(size), self._size))
        if self._fh is not None:
            self._fh.close()
        os.truncate(self.path, size)
        self._size = size
        self._good = size
        self._fh = open(self.path, "ab")

    def close(self) -> None:
        if self._fh is None:
            return
        try:
            self.flush(True)
        finally:
            self._fh.close()
            self._fh = None

    @property
    def closed(self) -> bool:
        return self._fh is None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        with contextlib.suppress(Exception):
            if self._fh is not None:
                self._fh.close()


def atomic_write(path: str, data) -> None:
    """Write `data` (bytes, or a list of buffers written one after another) to `path` atomically:
    tmp file in the same directory, flush + fsync, then os.replace. The tmp file is removed on
    failure."""
    path = os.path.abspath(path)
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "wb", buffering=1 << 20) as fh:   # a list of parts: few large writes
            if isinstance(data, list):
                fh.writelines(data)
            else:
                fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    if hasattr(os, "O_DIRECTORY"):
        with contextlib.suppress(OSError):
            dfd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)


def atomic_write_json(path: str, obj) -> None:
    atomic_write(path, json.dumps(obj, indent=1, sort_keys=True).encode("utf-8"))
