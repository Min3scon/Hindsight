"""Append-only crash journal + atomic file helpers (pure Python, no bpy).

Record layout (little endian):

    MAGIC(4s) | type(u8) | header_len(u32) | payload_len(u64)
    | header JSON (utf-8) | payload | crc32(u32 over everything before it)

A crash in the middle of an append never loses the records written before it:
on open, a trailing partial/corrupt record is cut off so new appends follow the
last valid record. Damaged bytes are passed over, read as "DAMAGED" and stay in the
file (#646): new records go behind them, and starting again renames such a file
(<record>-damaged-<checksum>.hsj, the newest three of a .blend are kept). The header of a record with
a payload has the payload's length a second time ("len"): read() leaves it out.
"""
from __future__ import annotations

import contextlib
import errno
import glob
import hashlib
import json
import os
import platform
import struct
import tempfile
from .crc import crc32

MAGIC = b"HSJ1"

RTYPES = {"STEP": 1, "CURSOR": 2, "TRUNC": 3, "DROP": 4, "RESET": 5, "META": 6, "SAVE": 7, "META_EVERYTHING": 8}
RTYPE_NAMES = {v: k for k, v in RTYPES.items()}

_HEAD = struct.Struct("<4sBIQ")
_CRC = struct.Struct("<I")
_LAST = _HEAD.pack(MAGIC, RTYPES["META"], 27, 0) + b'{"last":"000000","end":"0"}'      # Journal.last writes here
_MAX_HEADER = 64 * 2 ** 20          # sanity bound for header JSON length
_CHUNK = 4 * 2 ** 20
# R065: reading a journal goes through a 1 MB buffer: a record's parts (head, header, payload, checksum)
# are read from memory instead of one read of the file each (a payload of a few KB bypassed the 8 KB one)
_READ_BUF = 2 ** 20
# fsync errors that mean "this file system has nothing to sync" (some network and FUSE file
# systems), not "the data didn't reach the disk"
_NO_SYNC = {errno.EINVAL, getattr(errno, "ENOTSUP", errno.EINVAL), getattr(errno, "EOPNOTSUPP", errno.EINVAL)}


def _one(fh, pos: int, limit: int, want_payload: bool):
    """(start, end, type_code, header_bytes, payload_or_None) of the record at pos, where fh stands; None if it is
    not whole and sound within `limit` bytes."""
    if pos + _HEAD.size > limit:
        return None
    raw = fh.read(_HEAD.size)
    if len(raw) < _HEAD.size:
        return None
    magic, code, hlen, plen = _HEAD.unpack(raw)
    if magic != MAGIC or code not in RTYPE_NAMES or hlen > _MAX_HEADER:
        return None
    end = pos + _HEAD.size + hlen + plen + _CRC.size
    if end > limit:
        return None
    hbytes = fh.read(hlen)
    if len(hbytes) < hlen:
        return None
    crc = crc32(hbytes, crc32(raw))
    payload = None
    if want_payload:
        payload = fh.read(plen)
        if len(payload) < plen:
            return None
        crc = crc32(payload, crc)
    else:
        left = plen
        while left:
            chunk = fh.read(min(left, _CHUNK))
            if not chunk:
                return None
            crc = crc32(chunk, crc)
            left -= len(chunk)
    tail = fh.read(_CRC.size)
    if len(tail) < _CRC.size:
        return None
    if _CRC.unpack(tail)[0] != (crc & 0xFFFFFFFF):
        if raw != _LAST[:_HEAD.size] or hbytes[:9] + hbytes[15:24] + hbytes[25:] != b'{"last":"","end":""}':
            return None
        hbytes = b'{"last":null}'       # Journal.last was cut short: only its number is gone, the rest plays (#637)
    return pos, end, code, hbytes, payload


def _next_sound(fh, pos: int, limit: int, work: int):
    """Where the first sound record after pos starts (None without one), and what is left of `work`, the bytes that
    may still be read."""
    at = pos + 1
    while at < limit and work > 0:
        fh.seek(at)
        chunk = fh.read(min(2 ** 12, limit - at))
        work -= len(chunk)
        i = chunk.find(MAGIC)
        while i >= 0 and work > 0:
            fh.seek(at + i)
            sound = _one(fh, at + i, limit, False)
            work -= max(0, fh.tell() - at - i)
            if sound:
                return at + i, work
            i = chunk.find(MAGIC, i + 1)
        if len(chunk) < len(MAGIC):
            break
        at += len(chunk) - len(MAGIC) + 1
    return None, work


def damaged(raw: bytes) -> list:
    """The damaged records in raw, the bytes between two sound records, as ("DAMAGED", {"head": its header's bytes,
    "raw": its first bytes}, its payload). head and payload are None where nobody can say that it is one record.
    "type" is there too where the checksum says that only its type or its lengths are damaged: the rest is whole."""
    out, p = [], 0
    while p < len(raw):
        head = body = whole = None
        if p + _HEAD.size <= len(raw):
            _m, code, hlen, plen = _HEAD.unpack_from(raw, p)
            end = p + _HEAD.size + hlen + plen + _CRC.size
            if code in RTYPE_NAMES and hlen <= _MAX_HEADER and (end == len(raw) or raw[end:end + 4] == MAGIC):
                cut = p + _HEAD.size + hlen
                head, body = raw[p + _HEAD.size:cut], raw[cut:end - _CRC.size]
        if head is None:
            end = raw.find(MAGIC, p + 1) if len(out) < 10000 else -1       # so many: the rest is one
            end = len(raw) if end < 0 else end
            # its type or lengths are damaged: the ones its size gives are right if the checksum says so
            with contextlib.suppress(ValueError, struct.error, RecursionError):
                text = raw[p + _HEAD.size:min(end, p + 2 ** 20)].decode("latin-1")
                cut = p + _HEAD.size + json.JSONDecoder().raw_decode(text)[1]
                rest, crc = raw[p + _HEAD.size:end - _CRC.size], _CRC.unpack(raw[end - _CRC.size:end])[0]
                for code in [code] if code in RTYPE_NAMES else RTYPE_NAMES:
                    first = _HEAD.pack(MAGIC, code, cut - p - _HEAD.size, end - _CRC.size - cut)
                    if crc32(rest, crc32(first)) & 0xFFFFFFFF == crc:
                        head, body, whole = raw[p + _HEAD.size:cut], raw[cut:end - _CRC.size], RTYPE_NAMES[code]
                        break
        out.append(("DAMAGED", {"head": head, "raw": raw[p:min(end, p + 2 ** 16)], **({"type": whole} if whole else {})}, body))
        p = end
    return out


def _half(raw: bytes) -> bool:
    """Whether raw is the start of a record the crash cut short: the normal end of a crash record, no damage. Only
    where its bytes stop and nothing in them speaks against its lengths: anything else may be a whole one."""
    if len(raw) < _HEAD.size:
        return raw[:4] == MAGIC[:len(raw)] and (len(raw) < 5 or raw[4] in RTYPE_NAMES)
    magic, code, hlen, plen = _HEAD.unpack_from(raw)
    if (magic != MAGIC or code not in RTYPE_NAMES or hlen > _MAX_HEADER
            or _HEAD.size + hlen + plen + _CRC.size <= len(raw)):
        return False
    text = raw[_HEAD.size:_HEAD.size + hlen].decode("latin-1")
    try:
        header, end = json.JSONDecoder().raw_decode(text or " ")
        # a record from before "len" with a payload: nobody can say, so it is kept
        return end == hlen and header.get("len", 0) == plen
    except (ValueError, AttributeError, RecursionError):
        return len(text) < hlen and text.isascii() and (text.isprintable() or not text)     # json.dumps writes no other


def _scan(fh, limit: int, want_payload: bool):
    """Yield (start, end, type_code, header_bytes, payload_or_None) for each
    valid record in fh (positioned at 0), never reading past `limit` bytes.
    Damaged bytes (#646): type_code None, the bytes as payload."""
    pos = 0
    at = None                     # where fh is (records are read in order: no seek between them)
    work = 8 * limit + 2 ** 28    # bytes to read behind all damage together; what is left after them is one damaged piece
    while True:
        if pos != at:
            fh.seek(pos)
        rec = _one(fh, pos, limit, want_payload)
        if rec is None:
            end, work = _next_sound(fh, pos, limit, work - max(0, fh.tell() - pos))
            fh.seek(pos)
            raw = fh.read((end or limit) - pos)
            if not raw or end is None and work > 0 and _half(raw):
                return
            rec = pos, pos + len(raw), None, b"", raw
        yield rec
        pos = at = rec[1]


def _records(scan, out: list):
    """Pass _scan's records through, putting (type, header, payload) into out. A whole one whose
    header is no JSON object is damaged too: kept and said, and the ones after it are read."""
    for rec in scan:
        start, end, code, hbytes, payload = rec
        if code is None:
            out.extend(damaged(payload))
        else:
            try:
                header = json.loads(hbytes.decode("utf-8")) if hbytes else {}
                header.pop("len", None)     # append()'s own
            except (ValueError, UnicodeDecodeError, AttributeError, TypeError, RecursionError):
                out.append(("DAMAGED", {"head": None, "raw": hbytes}, None))
                rec = start, end, None, b"", hbytes
            else:
                out.append((RTYPE_NAMES[code], header, payload))
        yield rec


_LOCK_AT = 1 << 30                  # behind what the file holds: Windows lets nobody read a locked byte


def _lock(fd: int):
    """True: locked until fd is closed or this process ends (the system takes it back, after a crash or a power cut
    too). False: another living process holds it. None: this file system can't say."""
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, _LOCK_AT, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        return False if e.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK) else None
    return True


def hold(path: str):
    """Take the journal at path for this process: None if another living one writes it, else (fd, sure). fd is open
    for as long as the journal is ours (None: no lock to be had). sure: whoever wrote it before is gone. Not sure
    without locks, nor for a record another computer wrote (a synced folder brings the file, not the lock)."""
    here = hashlib.sha1(platform.node().encode("utf-8", "replace")).hexdigest()[:16].encode()
    try:
        fd = os.open(path + ".lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    except OSError:
        return None, False
    locked = _lock(fd)
    if locked is False:
        os.close(fd)
        return None
    sure = False
    with contextlib.suppress(OSError):
        os.lseek(fd, 0, os.SEEK_SET)
        wrote = os.read(fd, 64)
        sure = bool(locked) and wrote == here
        if wrote != here:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, here)
            os.fsync(fd)                 # still there after a power cut
    return fd, sure


def held(path: str) -> bool:
    """Whether another living process writes the journal at path. Changes nothing, unlike hold."""
    try:
        fd = os.open(path + ".lock", os.O_RDWR)
    except OSError:
        return False
    try:
        return _lock(fd) is False
    finally:
        os.close(fd)


def headers(path: str, payloads: bool = False) -> list:
    """The records of a journal, without their payloads unless asked. Only reads: it may be another Blender's.
    Raises OSError if it can't be read whole: that is neither empty nor damaged."""
    out = []
    with open(path, "rb", buffering=_READ_BUF) as fh:
        for _rec in _records(_scan(fh, os.path.getsize(path), payloads), out):
            pass
    return out


class Journal:
    """Append-only record file. See module docstring for the record format."""

    def __init__(self, path: str, keep: bool = False, discard: bool = False):
        """keep (R065): the caller reads the journal right away (crash recovery). The scan that finds
        where the good records end reads them too, and the first read() gets them from it instead of
        reading the file a second time (if nothing was written in between).
        discard (R067): the caller starts the journal again (no recovery): what is in it is let go
        unread instead of being read through first."""
        self.path = os.path.abspath(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._size = 0
        self._kept = None                # (size, records) from that scan, until read() takes them
        self._hurt = 0                   # checksum of its damaged bytes, 0 without any
        self.cut = ""                    # type of the record at its end that was cut short ("?": nobody can say)
        if discard and not keep and os.path.exists(self.path):
            os.truncate(self.path, 0)
        elif os.path.exists(self.path):
            file_size = os.path.getsize(self.path)
            recs = [] if keep else None
            with open(self.path, "rb", buffering=_READ_BUF) as fh:
                scan = _scan(fh, file_size, keep)
                for _start, end, code, h, p in (_records(scan, recs) if keep else scan):
                    self._size = end
                    if code is None:
                        self._hurt = crc32(p, self._hurt)
                    elif h.startswith(b'{"resync":') and b'"damaged":' in h:       # a step nobody can read: its opening said so
                        self._hurt = self._hurt or json.loads(h)["damaged"]
                fh.seek(self._size)
                rest = fh.read(5)
                self.cut = RTYPE_NAMES.get(rest[-1], "?") if len(rest) == 5 else "?" if rest else ""
            if file_size > self._size:
                os.truncate(self.path, self._size)
            if keep:
                self._kept = (self._size, recs)
        self._good = self._size          # size up to which every record was written out whole
        self._last = None                # (start, bytes) of the record last() writes in: see room_for_last()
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
        self._kept = None
        code = RTYPES[rtype]
        if not isinstance(payload, (bytes, bytearray)):
            payload = bytes(payload)
        header = header if header is not None else {}
        if payload:
            header = {**header, "len": len(payload)}     # a second time: a damaged length is no half-written end (_half)
        hbytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
        prefix = _HEAD.pack(MAGIC, code, len(hbytes), len(payload)) + hbytes
        crc = crc32(payload, crc32(prefix)) & 0xFFFFFFFF
        start = self._size
        try:
            self._fh.write(prefix)
            if len(payload):
                self._fh.write(payload)
            self._fh.write(_CRC.pack(crc))
        except Exception:
            self._cut_back(start)
            raise
        self._size = start + len(prefix) + len(payload) + _CRC.size
        return start

    def room_for_last(self) -> None:
        """A record of its own for last(), at the start of a session: cut short in the middle of it, a number costs no
        other record. Without room for it, or memory, the session goes on without."""
        with contextlib.suppress(Exception):
            start = self.append("META", {"last": "000000", "end": "0"})
            self.flush(fsync=False)
            self._last = start, _LAST + _CRC.pack(crc32(_LAST) & 0xFFFFFFFF)

    def last(self, no: int, end: int = 0) -> None:
        """Put number `no` in the record of room_for_last, where it stands in the file: that needs no room on the disk,
        so a full one can still say which record it had no room for. end: META "left" had none after number `no` (1; a
        script's: 2)."""
        if self._last is None or no > 999999:
            return
        start, was = self._last
        new = _LAST[:_HEAD.size] + b'{"last":"%06d","end":"%d"}' % (no, end)
        new += _CRC.pack(crc32(new) & 0xFFFFFFFF)
        with open(self.path, "r+b") as fh:
            fh.seek(start)
            if fh.read(len(was)) == was:      # else the file isn't as this one wrote it
                fh.seek(start)
                fh.write(new)
                self._last = start, new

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
        kept, self._kept = self._kept, None
        if kept is not None and upto is None and kept[0] == self._size:
            return kept[1]
        if self._fh is not None:
            self._fh.flush()
        limit = self._size if upto is None else max(0, min(int(upto), self._size))
        out = []
        with open(self.path, "rb", buffering=_READ_BUF) as fh:
            for _rec in _records(_scan(fh, limit, True), out):
                pass
        return out

    # -- maintenance -----------------------------------------------------
    def truncate(self, size: int) -> None:
        self._kept = None
        size = max(0, min(int(size), self._size))
        if self._fh is not None:
            self._fh.close()
        if self._hurt and not size:
            # what can't be read is kept, under a name of its own: renaming needs no room on the disk
            stem = os.path.splitext(self.path)[0] + "-damaged-"
            name = f"{stem}{self._hurt & 0xFFFFFFFF:08x}.hsj"
            try:
                os.replace(self.path, name)
                self._hurt = 0
            except OSError:
                size = self._size        # another program holds it: the next records go behind it
            else:
                with contextlib.suppress(OSError):      # the newest three of a .blend stay, this one among them
                    one = os.path.join(os.path.dirname(stem), os.path.basename(stem).split("-")[0])   # <one>-<window>.hsj
                    olds = [p for p in glob.glob(glob.escape(one) + "*-damaged-*.hsj") if not os.path.samefile(p, name)]
                    for old in sorted(olds, key=os.path.getmtime)[:-2]:
                        os.remove(old)
        self._fh = open(self.path, "ab")
        self._fh.truncate(size)
        self._size = size
        self._good = size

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
