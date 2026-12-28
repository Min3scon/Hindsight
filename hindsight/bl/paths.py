"""#1067: people give their .blend files away. A step never holds a file's path but a token; reg.files says which path
it stands for. Only that table is cleaned at a save: "//" as Blender itself writes it, else nothing: the token ends in
the file's name. The whole path stays on this PC, in a private file beside the crash records."""
import contextlib
import functools
import glob
import json
import os
import time
import uuid
from ntpath import basename, isabs         # (a path can come from the other system: both separators)

import bpy

from ..core import journal, step
from . import log, multires, persistence, runtime
from .adapters.keys import DNA_PREFIX, SNAP_PREFIX
from .adapters.snapdigest import REL as _REL, _DINFO, _dna_of, _heads

MARK = "hs:"
_PC: dict = {}          # token -> whole path, from that private file
_READ = [-1]            # that file's size when it was read
_BY: list = [None, None, {}]        # whole path -> token, and what that was built from
_SET: dict = {}         # a setting's path as it was typed -> its token "hp:0123456789abcdef/a.mdd" (#1075)
_WANT: dict = {}        # whole path with "./" -> the text it gets once it is loaded (loaded, named_again)
_LOST: dict = {}        # token -> the path its id has since Blender saved it elsewhere without "Remap Relative": no file there


def _pc() -> str:
    """The private file, read again when it grew (each open Blender writes it). shortcut: a line for every file ever
    used, never dropped; a limit when it is slow to read."""
    f = ""
    with contextlib.suppress(OSError):              # (no folder to be had: this session's names are in _PC)
        f = os.path.join(persistence.journal_dir(), "files.txt")
        if (n := os.path.getsize(f)) != _READ[0]:
            with open(f, encoding="utf-8", errors="surrogateescape") as fh:
                _PC.update((t, w) for t, _, w in (x.rstrip("\n").partition("\t") for x in fh)
                           if t[:3] == "hp:" and w[-1:] == "\t" or t.startswith(MARK) and t.rpartition("/")[2].lower() == basename(w).lower())      # (else cut short)
            _READ[0] = n
    return f


def _plain(t: str) -> str:
    """A file's token "hs:0123456789abcdef/a.png" out of one of its spellings', "hs:0123456789abcdef.012345/a.png" (spelled)."""
    return t[:19] + t[t.find("/", 19):] if t[19:20] == "." else t


def _line(t: str, w: str) -> None:
    with contextlib.suppress(OSError), open(_pc(), "ab") as fh:
        any(journal._lock(fh.fileno()) is not False or time.sleep(.001) for _ in range(100))   # another Blender's line first
        _READ[0] += fh.write(f"\n{t}\t{w}\n".encode("utf-8", "surrogateescape"))     # (a line a crash cut short ends here)
    _PC[t] = w


def typed_token(p: str) -> str:
    """The token of a setting's path. The text as it was typed stands in the private file only, a tab behind it (else cut short)."""
    if t := getattr(p, "token", ""):
        return t
    if not (".." in p if p[:2] == "//" else isabs(p) or p[:1] in ("/", "\\")):       # (below the .blend: nothing of this PC)
        return str(p)
    if p not in _SET:
        _pc()
        _SET.update((w[:-1], t) for t, w in list(_PC.items()) if t[:3] == "hp:")
    if p not in _SET:
        _SET[str(p)] = t = f"hp:{uuid.uuid4().hex[:16]}/{'' if type(p) is step.Folder else basename(p)}"
        _line(t, f"{p}\t")
    return _SET[p]


def typed(t: str) -> str:
    if t not in _PC:
        _pc()
    if t in _PC:
        return step.Path(_PC[t][:-1])
    u = step.Unknown(t.partition("/")[2])
    u.token = t
    return u


step.write_path, step.read_path = typed_token, typed


def show(p: str, ask=False) -> str:
    """The path a token stands for. ask: where the .blend and this PC's private file name two, the one with a file there. Only
    the slider asks, as it loads that file: a server that is gone answers after 2 to 20 s, no save or opening waits for it."""
    p = _plain(p.lstrip("/")) if MARK in p[:5] else p
    if not p.startswith(MARK):
        return p
    if q := (files := runtime.reg().files).get(p):
        if ask and _PC.get(p, q) != q and not os.path.exists(q.replace("<UDIM>", "1001").replace("<UVTILE>", "u1_v1")):
            files[p], _LOST[p], _BY[0] = _PC[p], os.path.normcase(q), None
        return files[p]
    if p not in _PC:
        _pc()
    return _PC.get(p) or p.rpartition("/")[2]


def hide(p: str) -> str:
    if MARK in p[:5] or not (bpy.data.filepath if p.startswith("//") else isabs(p) or p[:1] in ("/", "\\")):
        return p
    other = os.name == "nt" and p[0] in "/\\" and p[1:2] not in ("/", "\\")       # another system's: kept as it is
    files, w = runtime.reg().files, p if other else os.path.normpath(bpy.path.abspath(p))
    if _BY[0] is not files or _BY[1] != (len(files), len(_PC), bpy.data.filepath):
        _pc()
        _BY[2] = {**{os.path.normcase(show(t)): t for t in (*_PC, *files) if t[19:20] != "."}, **{w: t for t, w in _LOST.items()},
                  **{(_plain(t), w): t for t, w in _PC.items() if t[19:20] == "."}}
    t = _BY[2].get(os.path.normcase(w))
    if t is None:
        t = _BY[2][os.path.normcase(w)] = f"{MARK}{uuid.uuid4().hex[:16]}/{basename(w)}"
        _line(t, w)
    files.setdefault(t, w)
    if p.startswith("//"):
        _REL.add(t)
    _BY[:2] = files, (len(files), len(_PC), bpy.data.filepath)
    return t


def spelled(p: str, old=False) -> str:
    """hide's token with how the path is spelled: "//hs:", "/hs:" whole though "//" was possible, "hs:" where it wasn't (or old:
    not known). Other slashes or letter case than Blender's own: a random number, its text only this PC's private file has."""
    t = hide(p)
    if t == p or not t.startswith(MARK):
        return t
    k = "//" if p.startswith("//") else "/" * (not old and os.path.isabs(p) and _near(show(t)).startswith("//"))
    if p != _text(k + t):
        if (v := _BY[2].get((t, p))) is None:
            v = _BY[2][t, p] = f"{t[:19]}.{uuid.uuid4().hex[:6]}{t[19:]}"
            _line(v, p)
            _BY[1] = (len(_BY[0]), len(_PC), bpy.data.filepath)
        t = v
    return k + t


def _text(q: str):
    """What the person wrote for spelled's q, while it names that file from here; else as Blender writes it; None: not known."""
    if q.endswith("./"):        # same's: it names no file to look for
        return None
    t, w = q.lstrip("/"), show(q)
    if t[19:20] == ".":
        if (s := _PC.get(t)) is None or os.path.normcase(os.path.normpath(bpy.path.abspath(s))) == os.path.normcase(w):
            return s
    return _near(w) if q.startswith("//") else w


def same(p: str, q: str) -> bool:
    """One file, and nobody but Blender spelled it anew. A save never makes "//" of a whole path that could be "//" before, nor
    the other way round: that is the person's. "hs:" stands on one side of all it does."""
    if p == q:
        return True
    for a, b in ((p, q), (q, p)):       # "//x" from before the first save: as it was typed, or as Blender writes it
        if MARK not in a[:5]:
            return MARK in b[:5] and b.startswith("//") and hide(a)[:19] == b[2:21] and _text(b) in (None, a, _near(show(b)))
    a, b = (f"//{x[:19]}./" if _plain(x) in _REL else x for x in (p, q))
    i, j = a.index(MARK), b.index(MARK)
    return a[i:i + 19] == b[j:j + 19] and (0 in (i, j) if i != j else None in (s := (_text(a), _text(b))) or s[0] == s[1])


def loaded(p: str, ask=False) -> str:
    """The path Blender loads for p: whole. "./" before the file's name: named_again gives it another text than its own."""
    q = show(p := p if MARK in p[:5] else spelled(p) if p.startswith("//") else hide(p), ask)
    d, s = _near(q) if os.path.isabs(q) else q, _text(p) if MARK in p[:5] else q
    if s in (None, d) or d == q and not os.path.isabs(q) or d != q and p.startswith(MARK):
        return q
    n = basename(q)
    return next(m for k in range(1, 99) if _WANT.setdefault(m := q[:len(q) - len(n)] + "./" * k + n, s) == s)


def each(raw: bytes, f, info=None) -> bytes:
    """raw with every path in it (the char[1024] fields of its structs) put through f. info: its DNA's, if raw has none."""
    blocks = multires.blend_blocks(raw)
    info = info or _dna_of(raw, blocks)[2]
    out = bytearray(raw)
    hs, so = _heads(raw)
    for p, c, n in blocks:
        size, _p, _r, txt = info[1].get(int.from_bytes(raw[p + so:p + so + 4], "little"), (0, (), (), ()))
        for at in (x for a, m in txt if m >= 1022 and size for x in range(p + hs + int(a), p + n - 1023, size) if m != 1023 or raw[x - 8] in (1, 2)):      # (a socket's text: only a file's or folder's)
            s = raw[at:raw.index(b"\0", at)].decode("utf-8", "surrogateescape")
            if s:
                out[at:at + 1024] = (f(s) if c != b"GLOB" else "").encode("utf-8", "surrogateescape")[:1023].ljust(1024, b"\0")
    return bytes(out)


def clean_old(reg) -> None:
    """The steps and notes of a history from before #1067 name whole paths: tokens instead, once, as it is opened and
    before anything is read from them; the next save writes them so. One that can't be read stays as it is.
    shortcut: not the packed mesh of a Multires step; when "Record Multires" is no longer off by default."""
    from .adapters import loose
    multires.unnamed(multires.every())
    dna: dict = {}

    @functools.lru_cache(16)        # a step's old value is the one before's new one
    def clean(s: str, did: str) -> str:
        raw = loose._unb64(s)
        if did not in _DINFO:
            whole = loose._with_dna(["", did, s], dna, None)
            _dna_of(whole, multires.blend_blocks(whole))
        new = each(raw, lambda p: spelled(p, True), _DINFO.get(did, ((), {})))
        return s if new == raw else loose._b64(new)

    def value(p, v):
        ours = p.startswith(SNAP_PREFIX) and isinstance(v, list) and len(v) > 4
        return [*v[:2], clean(v[2], v[1]), *v[3:5]] if ours else marked(v)

    names = {p.identifier: p.subtype for n in dir(bpy.types) if hasattr(t := getattr(bpy.types, n), "bl_rna")
             for p in t.bl_rna.properties if getattr(p, "subtype", "") in step.PATH_KINDS and p.identifier != "default_value"}

    def marked(v, name=""):         # (an old record says no subtype: the names Blender's path properties have)
        if isinstance(v, dict):
            return {k: marked(x, k) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return type(v)(marked(x, name) for x in v)
        return step.PATH_KINDS[names[name]](v) if type(v) is str and name in names else v

    def learn(p, v):
        if p.startswith(DNA_PREFIX) and isinstance(v, str):
            dna[p] = v

    marks = (b"@ls:", b"lib:", *(n.encode() + b'"' for n in names))
    notes = [n for m in reg.saved.values() if isinstance(m, dict) for n in m.get("values") or ()]
    for _a, p, v in notes:
        learn(p, v)
    for h in reg.histories.values():
        for e in h.entries:
            try:
                was = b"" if e.step is not None else step.packed_records(e.blob)
                if e.step is None and (not any(b'"%s' % n in was for n in marks) or step.is_wall(e.blob)):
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
            n[2] = step.paths_in(value(n[1], n[2]))


def _rel(w: str, base: str) -> str:
    near = os.path.splitdrive(w)[0].lower() == os.path.splitdrive(base)[0].lower()
    return "//" + os.path.relpath(w, base) if near else w       # (with this system's slashes, as Blender writes it)


def _near(w: str) -> str:
    return _rel(w, os.path.dirname(bpy.data.filepath)) if bpy.data.filepath else w


def named_again(ids) -> None:
    """What the slider loaded has its files' whole paths: "//" again wherever it can, but for the ones the person wrote whole."""
    for o in (o for x in ids for m in (x, *getattr(x, "layers", ()), *getattr(x, "modifiers", ()), *getattr(getattr(x, "node_tree", None) or x, "nodes", ())) for o in (m, getattr(m, "domain_settings", None))):
        for key in ("filepath_raw" if hasattr(o, "filepath_raw") else "filepath", "cache_directory", "bake_directory", "directory", "base_path", "icon_filepath"):
            q = getattr(o, key, None)
            if isinstance(q, str) and os.path.isabs(q) and not q.startswith("//"):
                r = _WANT.get(q) or _near(q)
                if r != q:
                    setattr(o, key, "_" * len(os.fsencode(q)))      # (else a shorter text leaves the rest of the old one behind it)
                    setattr(o, key, r)


def _blenders() -> list:
    """Every file's path Blender writes, as it has it, and the id it writes it for."""
    # What Blender writes: the files of ids with a user (their modifiers' and nodes' too; the map leaves out packed ones and a cache file's layers), a
    # library only if a local one of them uses something in it. Blender keeps more in memory.
    of = bpy.data.file_path_map() if hasattr(bpy.data, "file_path_map") else {}
    return [(q, repr(x.library or x)) for x, us in bpy.data.user_map().items()
            if x.users and not isinstance(x, bpy.types.Library) and (not x.library or any(u.users and not u.library for u in us))
            for q in (getattr(x.library or x, "filepath", ""), *(() if x.library else (*of.get(x, ()), *(getattr(m, "filepath", "") for m in getattr(x, "layers", ()))))) if q]


def note(reg, path: str) -> None:
    """The .blend at path is written. Which text Blender gave a file our table names by its id only (for_file) this PC keeps
    in a small private file, by the random id of this save: the newest one of each .blend. In the .blend is nothing of it."""
    ids = reg.files_out if isinstance(reg.files_out, dict) else {}
    base, here = os.path.dirname(os.path.abspath(path)), persistence._same_path(path, bpy.data.filepath)
    with contextlib.suppress(OSError, ValueError):
        had = {(x, basename(q.lstrip("/"))): q for q, x in _blenders()} if any(str(x).startswith("bpy.data.") for x in ids.values()) else {}
        # (a copy: Blender doesn't say what it wrote: remapped to that folder, or as it is here)
        texts = {t: [q] if here else [_rel(os.path.normpath(bpy.path.abspath(q)), base), q]
                 for t, x in ids.items() if isinstance(x, str) and (q := had.get((x, basename(t))))}
        if texts:
            of = persistence.journal_path(path, False)[:-4]
            with open(new := f"{of}-{reg.save_id}.files", "w", encoding="utf-8") as fh:
                json.dump({t: [q.replace("\\", "/") for q in x] for t, x in texts.items()}, fh)
            for f in glob.glob(glob.escape(of) + "-*.files"):
                if f != new:
                    os.remove(f)


def _noted(reg) -> dict:
    """note's texts for the save reg comes from. shortcut: none for another PC's save, so a file changed there without
    Hindsight for one of the same name makes no step (only until the next save into the same folder): #1084."""
    with contextlib.suppress(Exception):        # (a damaged one counts as none)
        if (s := str(reg.save_id)).isalnum() and (f := glob.glob(os.path.join(glob.escape(persistence.journal_dir()), f"*-{s}.files"))):
            with open(f[0], encoding="utf-8") as fh:
                return {t: x for t, x in json.load(fh).items() if x and isinstance(x, list)
                        and all(isinstance(q, str) and "\0" not in q and basename(q.lstrip("/")) == basename(t) for q in x)}
    return {}


def opened(reg, table) -> None:
    """table is the one of the .blend just opened, or the ids in the one just saved: every file whole from now on ("//" may
    change), this PC's if it isn't there."""
    _pc()
    _BY[0] = None
    had, noted = {(x, basename(q.lstrip("/"))): q for q, x in _blenders()}, _noted(reg)     # ("//a/b.png" alone reads as a share's name)
    for t, q in list(table.items()):
        if t[19:20] == ".":
            _PC[t] = q
            reg.files.pop(t, None)
            continue
        byid = q.startswith("bpy.data.")
        q = had.get((q, basename(t)), q)
        if byid and t in noted and q.replace("\\", "/") not in noted[t]:       # another file since that save: a change
            q = noted[t][0]
        (_REL.add if q.startswith("//") else _REL.discard)(t)
        w = os.path.normpath(bpy.path.abspath(q.replace("\\", "/"))) if q.startswith("//") else q
        _LOST.pop(t, None)
        reg.files[t] = _PC.get(t, "") if q.startswith("bpy.data.") else w
    now = {q.replace("\\", "/"): q for q, _ in _blenders()}
    for t in [t for t in _PC if t[19:20] == "." and _plain(t) in reg.files]:
        q = _PC[t]
        if table is reg.files:          # Blender may turn the slashes as it opens a file
            _PC[t] = now.get(q.replace("\\", "/")) or q[:2] + q[2:].replace("/", os.sep)
        elif q.startswith("//") and q not in now.values():      # saved elsewhere: Blender wrote it anew (never a layer's)
            _line(t, basename(t))
    _BY[0] = None


def for_file(reg, path: str) -> dict:
    """The table as the .blend at path gets it. What Blender writes stands there word for word; saved into another folder
    Blender may still change it, and doesn't say so: then the id stands there, and its path is read as the file is opened."""
    kept = {os.path.normcase(os.path.normpath(bpy.path.abspath(q))): (q, x) for q, x in _blenders()}
    base = os.path.dirname(os.path.abspath(path))
    out, below = {}, os.path.normcase(os.path.join(base, ""))
    for t, w in reg.files.items():
        k = _LOST[t] if _LOST.get(t) in kept else os.path.normcase(w)
        if k in kept:
            out[t] = kept[k][base != os.path.dirname(bpy.data.filepath)]
        elif k.startswith(below):
            out[t] = "//" + w[len(os.path.join(base, "")):].replace("\\", "/")
    if base == os.path.dirname(bpy.data.filepath):
        out.update((t, q) for q, _ in kept.values() if (t := spelled(q).lstrip("/"))[19:20] == "." and MARK in t[:3])
    return out
