"""#1067: people give their .blend files away. A step never holds a file's path but a token; reg.files says which path
it stands for. Only that table is cleaned at a save: "//" as Blender itself writes it, else nothing: the token ends in
the file's name. The whole path stays on this PC, in a private file beside the crash records."""
import contextlib
import functools
import os
import uuid

import bpy

from ..core import step
from . import log, multires, persistence, runtime
from .adapters.keys import DNA_PREFIX, SNAP_PREFIX
from .adapters.snapdigest import _DINFO, _dna_of, _heads

MARK = "hs:"
_PC: dict = {}          # token -> whole path, from that private file
_READ = [-1]            # that file's size when it was read
_BY: list = [None, None, {}]        # whole path -> token, and what that was built from
_REL: set = set()       # tokens of files named from the .blend's folder ("//")


def _pc() -> str:
    """The private file, read again when it grew (each open Blender writes it). shortcut: a line for every file ever
    used, never dropped; a limit when it is slow to read."""
    f = os.path.join(persistence.journal_dir(), "files.txt")
    with contextlib.suppress(OSError):
        if (n := os.path.getsize(f)) != _READ[0]:
            with open(f, encoding="utf-8", errors="surrogateescape") as fh:
                _PC.update((t, w) for t, _, w in (x.rstrip("\n").partition("\t") for x in fh)
                           if t.startswith(MARK) and t.rpartition("/")[2] == os.path.basename(w))      # (else cut short)
            _READ[0] = n
    return f


def show(p: str) -> str:
    if not p.startswith(MARK):
        return p
    q = runtime.reg().files.get(p, "")
    if q:
        return os.path.normpath(bpy.path.abspath(q))
    if p not in _PC:
        _pc()
    return _PC.get(p) or p.rpartition("/")[2]


def hide(p: str) -> str:
    if p.startswith(MARK) or not (bpy.data.filepath if p.startswith("//") else os.path.isabs(p)):
        return p
    files, w = runtime.reg().files, os.path.normpath(bpy.path.abspath(p))
    if _BY[0] is not files or _BY[1] != (len(files), len(_PC), bpy.data.filepath):
        _pc()
        _BY[2] = {os.path.normcase(show(t)): t for t in (*_PC, *files)}
    t = _BY[2].get(os.path.normcase(w))
    if t is None:
        t = _BY[2][os.path.normcase(w)] = f"{MARK}{uuid.uuid4().hex[:16]}/{os.path.basename(w)}"
        with contextlib.suppress(OSError), open(_pc(), "ab") as fh:
            fh.write(f"\n{t}\t{w}\n".encode("utf-8", "surrogateescape"))        # (a line a crash cut short ends here)
            _READ[0] = fh.tell()
        _PC[t] = w
    files.setdefault(t, w)
    if p.startswith("//"):
        _REL.add(t)
    _BY[:2] = files, (len(files), len(_PC), bpy.data.filepath)
    return t


def each(raw: bytes, f, info=None) -> bytes:
    """raw with every path in it (the char[1024] fields of its structs) put through f. info: its DNA's, if raw has none."""
    blocks = multires.blend_blocks(raw)
    info = info or _dna_of(raw, blocks)[2]
    out = bytearray(raw)
    hs, so = _heads(raw)
    for p, c, n in blocks:
        size, _p, _r, txt = info[1].get(int.from_bytes(raw[p + so:p + so + 4], "little"), (0, (), (), ()))
        for at in (x for a, m in txt if m == 1024 and size for x in range(p + hs + int(a), p + n - 1023, size)):
            s = raw[at:raw.index(b"\0", at)].decode("utf-8", "surrogateescape")
            if s:
                out[at:at + 1024] = (f(s) if c != b"GLOB" else "").encode("utf-8", "surrogateescape")[:1023].ljust(1024, b"\0")
    return bytes(out)


def clean_old(reg) -> None:
    """The steps and notes of a history from before #1067 name whole paths: tokens instead, once, as it is opened and
    before anything is read from them; the next save writes them so. One that can't be read stays as it is.
    shortcut: not the packed mesh of a Multires step; when "Record Multires" is no longer off by default."""
    from .adapters import loose
    dna: dict = {}

    @functools.lru_cache(16)        # a step's old value is the one before's new one
    def clean(s: str, did: str) -> str:
        raw = loose._unb64(s)
        if did not in _DINFO:
            whole = loose._with_dna(["", did, s], dna, None)
            _dna_of(whole, multires.blend_blocks(whole))
        new = each(raw, hide, _DINFO.get(did, ((), {})))
        return s if new == raw else loose._b64(new)

    def value(p, v):
        ours = p.startswith(SNAP_PREFIX) and isinstance(v, list) and len(v) > 4
        return [*v[:2], clean(v[2], v[1]), *v[3:5]] if ours else v

    def learn(p, v):
        if p.startswith(DNA_PREFIX) and isinstance(v, str):
            dna[p] = v

    notes = [n for m in reg.saved.values() if isinstance(m, dict) for n in m.get("values") or ()]
    for _a, p, v in notes:
        learn(p, v)
    for h in reg.histories.values():
        for e in h.entries:
            try:
                was = b"" if e.step is not None else step.packed_records(e.blob)
                if e.step is None and (b'"@ls:' not in was and b'"lib:' not in was or step.is_wall(e.blob)):
                    continue
                s = e.step or step.step_from_bytes(e.blob)      # (not the door: also what the slider can't get to)
                for p, (a, b) in ((p, v) for r in s.records or () for p, v in r.changes.items()):
                    learn(p, a), learn(p, b)
                new = [{p: (value(p, a), value(p, b)) for p, (a, b) in r.changes.items()} for r in s.records or ()]
                for r, c in zip(s.records or (), new):
                    r.changes.update(c)
                if e.step is None and step.records_to_bytes(s.records) != was:
                    e.blob = step.step_to_bytes(s)
            except Exception as err:
                log.error_once(("old_paths", str(err)), f"an older step keeps the paths in it: {err}", err)
    for n in notes:
        with contextlib.suppress(Exception):
            n[2] = value(n[1], n[2])


def _rel(w: str, base: str) -> str:
    near = os.path.splitdrive(w)[0].lower() == os.path.splitdrive(base)[0].lower()
    return "//" + os.path.relpath(w, base).replace("\\", "/") if near else w


def named_again(idb) -> None:
    """What the slider loaded has its file's whole path: "//" again below the .blend's folder, or if it was that before."""
    q = getattr(idb, "filepath", "")
    if bpy.data.filepath and os.path.isabs(q) and not q.startswith("//"):
        r = _rel(q, os.path.dirname(bpy.data.filepath))
        if not r.startswith("//../") or hide(q) in _REL:
            key = "filepath_raw" if hasattr(idb, "filepath_raw") else "filepath"
            setattr(idb, key, "_" * len(os.fsencode(q)))      # (else a shorter text leaves the rest of the old one behind it)
            setattr(idb, key, r)


def for_file(reg, path: str) -> dict:
    """The table as the .blend at path gets it; the session's names every file whole from now on ("//" may change)."""
    # What Blender writes: the files of ids with a user (their modifiers' and nodes' too; the map leaves packed ones out), a
    # library only if a local one of them uses something in it. Blender keeps more in memory.
    of = bpy.data.file_path_map() if hasattr(bpy.data, "file_path_map") else {}
    kept = {os.path.normcase(os.path.normpath(bpy.path.abspath(q))): q for x, us in bpy.data.user_map().items()
            if x.users and not isinstance(x, bpy.types.Library) and (not x.library or any(u.users and not u.library for u in us))
            for q in (getattr(x.library or x, "filepath", ""), *(() if x.library else of.get(x, ()))) if q}
    base = os.path.dirname(os.path.abspath(path))
    out, below = {}, os.path.normcase(os.path.join(base, ""))
    for t, q in reg.files.items():
        if q.startswith("//"):
            _REL.add(t)
            reg.files[t] = show(t)
        w = reg.files[t]
        k = os.path.normcase(w)
        if k.startswith(below):
            out[t] = "//" + w[len(below):].replace("\\", "/")
        elif k in kept:
            out[t] = _rel(w, base) if kept[k].startswith("//") or not bpy.data.filepath else w
    return out
