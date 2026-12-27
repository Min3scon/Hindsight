"""#1067: people give their .blend files away. A snapshot of an image, sound, clip, volume or font in a step names its
file as it was then, often by a whole path with the person's name in it. While the file is saved, the copy of the step
that goes into it names that file as Blender would: relative in or below the .blend's folder; whole only if Blender
itself writes that path; else its name alone, with multires.file_mark's digest of the folder.
shortcut: references to linked files and typed paths (render output, cache folders) are still whole, see #1067."""
import os
import re
import weakref
from zlib import crc32

import bpy

from ..core.step import step_to_bytes
from ..core.types import DataChange, Step
from . import idmap, log, multires
from .adapters.keys import SNAP_PREFIX

_PATH = re.compile(rb"(?<=\0)(?:[A-Za-z]:[\\/]|[\\/])[^\0]{2,1022}(?=\0)")
_BLOCKS = (b"IM", b"SO", b"MC", b"VO", b"VF")
_HAS: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()     # step -> does it hold a snapshot (a step never changes)


def _named(p: str, old: str, new, kept: set, mark: list) -> str:
    """How the file p names (from the folder old) is named in a .blend in the folder new; new None: by its whole path."""
    if p.startswith("//") and not old:
        return p
    whole = os.path.normpath(os.path.join(old, p[2:]) if p.startswith("//") else p).replace("\\", "/")
    if new is None:
        return whole
    folder = new.replace("\\", "/").rstrip("/") + "/"
    if os.path.normcase(whole).startswith(os.path.normcase(folder)):
        return "//" + whole[len(folder):]
    if os.path.normcase(whole) in kept:
        return p if old == new else whole
    head, _, name = whole.rpartition("/")
    if not mark:
        mark.append(multires.folder_mark(head) + "/" + os.path.normcase(name))
    return name


def _snapshot(rec, old, new, kept):
    from .adapters.loose import _b64, _unb64
    if not (isinstance(rec, (list, tuple)) and len(rec) > 4 and isinstance(rec[2], str)):
        return rec
    raw, mark = bytearray(_unb64(rec[2])), list(rec[5:])
    was = bytes(raw)
    for at, code, n in multires.blend_blocks(was):
        if code[:2] in _BLOCKS and not code[2:].strip(b"\0"):
            m = _PATH.search(was, at, at + n)       # the block's one path, char[1024]; a longer older one's end stays behind it
            if m:
                p = _named(m[0].decode("utf-8", "surrogateescape"), old, new, kept, mark).encode("utf-8", "surrogateescape")
                end = min(m.start() + 1024, at + n)
                raw[m.start():end] = p[:1023].ljust(end - m.start(), b"\0")
    return rec if raw == was else [*rec[:2], _b64(bytes(raw)), *rec[3:5], *mark]


def _holds(e) -> bool:
    if e not in _HAS:
        _HAS[e] = any(p.startswith(SNAP_PREFIX) for r in e.load().records for p in r.changes)
    return _HAS[e]


def _step(e, args):
    """The step's bytes with its files named anew, and their CRC-32; None when that changes nothing."""
    s, same = e.load(), True
    recs = []
    for r in s.records:
        ch = {p: tuple(_snapshot(v, *args) for v in vs) if p.startswith(SNAP_PREFIX) else vs for p, vs in r.changes.items()}
        same = same and all(a is b for p, vs in ch.items() for a, b in zip(vs, r.changes[p], strict=True))
        recs.append(DataChange(r.adapter, r.target, ch))
    if same:
        return None
    b = step_to_bytes(Step(**{**{k: getattr(s, k) for k in s.__dataclass_fields__}, "records": recs}), effort=0)
    return b, crc32(b) & 0xFFFFFFFF


def for_file(reg, path: str) -> dict:
    """{id(step): (bytes, CRC-32) for the file, or None: as it is} of the steps with snapshots; reg.saved is named anew too."""
    old, new = (os.path.dirname(os.path.abspath(p)) if p else "" for p in (bpy.data.filepath, path))
    kept = {os.path.normcase(os.path.normpath(p).replace("\\", "/")) for p in bpy.utils.blend_paths(absolute=True, packed=True)}
    out = {}
    for h in reg.histories.values():
        for e in h.entries:
            try:
                if not _holds(e):
                    continue
                if old and old != new and (b := _step(e, (old, None, kept))):
                    e.step, e._bc = None, b     # "//" means another folder from now on: the open session finds the file
                out[id(e)] = _step(e, (old, new, kept))
            except Exception as x:      # an unknown or damaged step goes into the file as it is
                log.error_once(("paths", str(x)), f"could not name a step's files anew for saving: {x}", x)
    for rec in reg.saved.values():
        if isinstance(rec, dict) and rec.get("values"):
            rec["values"] = [[a, p, _snapshot(v, old, new, kept) if p.startswith(SNAP_PREFIX) else v] for a, p, v in rec["values"]]
    return out
