# SPDX-License-Identifier: GPL-3.0-or-later
"""Save / load glue: sidecar folder, embedded Text datablock and the crash journal.

Every save stores the history inside the .blend (Text ``.hindsight_history``, bytes ID property
``hindsight_data_bin``; files saved by 1.0.0-beta.2 and earlier hold base64 text in ``hindsight_data``, still
read); there is no other place to save it (#48, #51). A history folder ``<stem>_hindsight`` left by V1
(its Save history setting, SIDECAR or BOTH) is still read until the next save.

Crash Recovery (``SETTINGS.crash_recovery``):
  LAST_SAVED   loading a file restores only what was saved
  INTERRUPTED  (the default, #128) steps recorded after the last save of an interrupted session are recovered
               from the journal (the mesh stays at the saved cursor; scrub forward to see them)
"""
from __future__ import annotations

import atexit
import contextlib
import binascii
import errno
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
import time
import uuid

import bpy

from ..core import persist
from ..core import journal as J
from ..core.journal import Journal
from ..core.native import ENGINE as _ENGINE
from ..core.registry import Registry
from ..core.types import SETTINGS
from . import adapters, guard, idmap, log, runtime

TEXT_NAME = ".hindsight_history"
DATA_PROP = "hindsight_data"            # base64 text: earlier builds (read; never written since R061)
DATA_BIN_PROP = "hindsight_data_bin"    # R061: the registry's bytes as they are (no base64)
SIDECAR_PROP = "sidecar"
ADDONS_PROP = "hindsight_addons"        # #15: JSON, the add-ons whose settings the history has (adapters.addons)
PARTS_PROP = "hindsight_parts"          # format 5: the index part and the step parts (dev/FORMAT5_LAYOUT.md)
UNREADABLE_PARTS_PROP = "hindsight_parts_unreadable"
MISSING_TEXT = "History folder missing. Keep '{folder}' next to the .blend to see this file's history"
NEWER_TEXT = ("This history was saved by a newer Hindsight (format {found}). Update Hindsight to see it. "
              "It is left untouched until then")
UNREADABLE_TEXT = ("The saved history could not be read, so it was not loaded. Your .blend is fine. "
                   "The unreadable copy was kept as '{name}'")
UNREADABLE_EMBED_TEXT = ("The history stored in this .blend could not be read, so it was not loaded. "
                         "It is kept in the file in case it can be recovered")
DAMAGED_TEXT = "{lost} damaged step{s} of '{obj}' could not be loaded. The {kept} steps before them are fine"
DAMAGED_PART_TEXT = ("{lost} step{s} of '{obj}' could not be kept because part of its history is damaged. "
                     "The {kept} steps next to where it was saved are fine")
DAMAGED_ALL_TEXT = ("The history of '{obj}' is damaged before the step it was saved at, so none of it could be "
                    "kept ({lost} step{s}). '{obj}' itself is as you saved it")
UNKNOWN_TEXT = ("{n} step{s} of '{obj}' {were} saved by a newer Hindsight, so {they} kept untouched. Update "
                "Hindsight to go back past {them}")
HELD_TEXT = ". Until then '{obj}' isn't recorded, as recording would cut {them}"
LEFT_OUT_TEXT = ("{n} step{s} of '{obj}' from the interrupted session could not be brought back. "
                 "They were made after going back past the last save. '{obj}' is as you saved it")
UNREADABLE_PROP = "hindsight_data_unreadable"
SAVE_ID_PROP = "save_id"         # which save of the history this .blend goes with (older builds ignore it)
KEPT_LAST_SAVE_TEXT = ("The history could not be stored, so the .blend keeps the history of the save before "
                       "this one: objects changed since that save may open without their history. Free some "
                       "memory and save again to keep your history")
NOT_STORED_TEXT = ("The history could not be stored in the .blend. Free some memory and save again to keep "
                   "your history")
FULL_TEXT = ("The crash recovery file could not be written (is the disk full?). New steps are not protected against a "
             "crash until you save")
SHORT_TEXT = ("The last steps could not be written before the crash (was the disk full?). The steps before them came "
              "back")
GAP_TEXT = ("An unsaved step could not be written before the crash (was the disk full?). The steps before it came back. "
            "The steps after it don't fit without it, and are kept for 90 days")
_SAVE_NOTES = (KEPT_LAST_SAVE_TEXT, NOT_STORED_TEXT, FULL_TEXT)      # the next save replaces them
KEPT_DAYS = 90
OTHER_SAVE_TEXT = ("Unsaved steps were found, but they belong to another save of this file. They are kept for "
                   f"{KEPT_DAYS} days and come back when you open that save (it may be the .blend1)")
BOTH_TEXT = ("Two Blenders had unsaved steps on the same object. The newest ones came back. The others are kept for "
             f"{KEPT_DAYS} days: save, then open the .blend1 to see them")
SEVERAL_TEXT = ("Unsaved steps from more than one session belong to this file. The newest ones came back. The others "
                f"are kept for {KEPT_DAYS} days")
CUT_TEXT = "The last steps before the power went could not be brought back"
NO_PARTS_TEXT = ("This file holds no history: Blender saved it on its own (an autosave). Open the .blend you saved "
                 "to get its history back, with the steps since its last save. Saving this file over it replaces "
                 "that history")
STALE_SIDECAR_TEXT = "The history folder is from another save of this file"
MOVED_IN_TEXT = "The history is now inside the .blend. The folder '{folder}' beside it is no longer used"

# Set while loading a file whose history this version must not overwrite (newer format); "sidecar" also
# when the history folder it points at is missing: saving keeps pointing at that folder.
_PROTECT = {"sidecar": False, "embed": False}

# The scenes of the file Hindsight was turned off in (session_uid is new for every file opened): see register()
_OFF_IN = [set()]

_ROOT_PACKAGE = (__package__ or "hindsight").rsplit(".bl", 1)[0]

# The live journal of the session file. "unsaved" (#128): until the next save the session journals as an unsaved
# file (a file without its parts was opened, or a save's step parts did not all come back), and the journal of the
# file's path is left as it was
# "key": journal_path of the .blend the journal is for; "path": its own file; "lock": says that this Blender runs;
# "mine": (session, key, path) of the last one, which goes on after Hindsight was off
_J = {"journal": None, "path": None, "sid": uuid.uuid4().hex[:12], "unsaved": False, "key": None, "lock": None,
      "mine": None, "short": False,         # "short": a write failed, nothing more goes in until the next save (#340)
      "q": 0, "marked": None}               # the number of the last record (_whole); what _unmark takes back
# #335: [the journal, the saves it goes with] of a session Hindsight was turned off in, as quitting does (_at_exit)
_LEFT: list = []
# the history couldn't be stored in the .blend, which keeps the last save's: on_save_post keeps the journal
_FALLBACK = {"kept": False}
# this save moves a V1 folder's history into the .blend (dev/FORMAT5_V1.md): on_save_post says so, once
_MOVED_IN = {"folder": False}
# #127 review 2: saves started from a save handler while Blender's copy of the step parts was the only one
_NESTED = [0]


# ----------------------------------------------------------------------------- journal
def journal_dir() -> str:
    try:
        d = bpy.utils.extension_path_user(_ROOT_PACKAGE, path="journal", create=True)
        if not d:
            raise ValueError("no extension user path")
    except Exception:
        d = os.path.join(tempfile.gettempdir(), "hindsight_journal")
    os.makedirs(d, exist_ok=True)
    return d


def _session_key(blend_path: str) -> str:
    return os.path.normcase(os.path.abspath(blend_path)) if blend_path else f"untitled-{os.getpid()}"


def _named(key: str) -> str:
    return os.path.join(journal_dir(), hashlib.sha1(key.encode("utf-8")).hexdigest()[:16] + ".hsj")


def journal_path(blend_path: str) -> str:
    """Journal file of a .blend path ("" = the unsaved session of this process)."""
    return _named(_session_key(blend_path))


# Every session writes a journal of its own (#333). A stem is a journal's path without ".hsj": the path's own name,
# that name and ".<session>" while the first is taken, or "kept<time>" for steps of another save (#332).
def _stems(blend_path: str) -> list:
    """The journals at blend_path. Up to 0.26 the name came from the path as it was typed (#334)."""
    keys = {journal_path(blend_path), _named(os.path.abspath(blend_path))}
    return sorted({re.sub(r"-\d{20}$", "", f[:-len(".hsj")])
                   for k in keys for f in glob.glob(glob.escape(k[:-len(".hsj")]) + "*.hsj")})


def _lock(stem: str):
    """Hold the journal at stem: an open file, or None while another running Blender holds it. The system lets go of
    it when a Blender ends, however it ends."""
    f = open(stem + ".lock", "ab")  # noqa: SIM115
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            f.close()
            return None         # any other error: this drive has no locks, and nobody can hold one
    return f


def _unlock(stem: str, lock) -> None:
    if lock is not None:
        lock.close()
        if not os.path.isfile(stem + ".hsj"):
            with contextlib.suppress(OSError):
                os.remove(stem + ".lock")


def _files(stem: str) -> list:
    return [p for p in set_aside(stem) + [stem + ".hsj"] if os.path.isfile(p)]


def _move(stem: str, new: str, copy: bool = False) -> None:
    if copy:
        for p in _files(stem):
            shutil.copyfile(p, p + ".tmp")
    for p in _files(stem):
        os.replace(p + ".tmp" if copy else p, new + p[len(stem):])


def _keep(stem: str, copy: bool = False) -> None:
    """Move the journal at stem out of the way of its .blend's path. The save it belongs to finds it by its id."""
    now = time.time_ns()
    with contextlib.suppress(OSError):          # it stays where it is, and this session takes another name (_claim)
        _move(stem, os.path.join(journal_dir(), f"kept{now:020d}"), copy)
    for p in glob.glob(os.path.join(glob.escape(journal_dir()), "kept*.hsj")):
        if os.path.basename(p)[4:24] < f"{now - KEPT_DAYS * 86400 * 10**9:020d}":
            with contextlib.suppress(OSError):
                os.remove(p)


def _drop(stem: str) -> None:
    for p in _files(stem):
        with contextlib.suppress(OSError):
            os.remove(p)


def forget_journals(blend_path: str) -> None:
    """Delete the journals of blend_path that no running Blender holds."""
    for stem in _stems(blend_path):
        lock = _lock(stem)
        if lock is not None:
            _drop(stem)
            _unlock(stem, lock)


def _claim(blend_path: str) -> None:
    """Name this session's journal of blend_path."""
    key = journal_path(blend_path)
    stem, lock = key[:-len(".hsj")], None
    if _J["mine"] is not None and _J["mine"][:2] == (_J["sid"], key):
        stem = _J["mine"][2][:-len(".hsj")]
        lock = _lock(stem)
    elif blend_path:
        lock = _lock(stem)
        if lock is not None and os.path.isfile(stem + ".hsj"):
            _unlock(stem, lock)
            lock = None
    if blend_path and lock is None:
        stem = f"{key[:-len('.hsj')]}.{_J['sid']}"
        lock = _lock(stem)
    _J.update(key=key, path=stem + ".hsj", lock=lock, mine=(_J["sid"], key, stem + ".hsj"))


def current_journal():
    """The live Journal (or None if none has been opened yet), with every record handed to the helper in it."""
    drain_journal_writer()
    return _J["journal"]


# R079: the records of big steps (a topology change at 1M vertices is about 120 MB to encode and write) are
# encoded and written on a helper thread, in order: once one is waiting, every later record waits behind it.
# Whatever reads, empties, switches or closes the journal waits for the helper first. A crash can lose only the
# newest records still waiting, so the journal recovery reads is always a prefix of what was written. The helper is
# the engine's writer thread (24.2b, #153): it gets bytes and pinned arrays, never a Python object.
BIG_RECORD_DEFAULT = 4 << 20     # a step held with this many bytes or more is journaled by the helper
BIG_RECORD = [BIG_RECORD_DEFAULT]


def drain_journal_writer() -> None:
    """Wait until every record handed to the helper is in the journal (main thread)."""
    try:
        J.writer_drain()
    except Exception as e:
        log.error_once(("journal_writer", str(e)), f"crash-recovery journal error: {e}", e)
        if isinstance(e, OSError):
            _cut_short()


def _cut_short() -> None:
    """#340: the journal could not be written. Say so once, and mark its lock file with the time 0, which needs no room
    on a full disk, so the next opening says it too.
    shortcut: nothing more is written until the next save, as replay would put a later step on the wrong shape; when
    room comes back without a save, write the missed steps first."""
    if _J["short"]:
        return
    _J["short"] = True
    if _J["path"]:
        with contextlib.suppress(OSError):
            os.utime(_J["path"][:-len(".hsj")] + ".lock", (0, 0))
    _note("ERROR", FULL_TEXT)
    with contextlib.suppress(Exception):
        from .selfcheck import flash_status
        flash_status("Hindsight: " + FULL_TEXT, 15.0)


def _on_disk() -> set:
    """The ids of the save the open journal goes with: as the journal names it, and as the session does."""
    return {_first(_J["path"]).get("save_id"), getattr(runtime.reg(), "save_id", None)} - {None, ""}


def _mark(ids) -> None:
    """Journal that the saves `ids` hold every step so far (#124)."""
    j = _J["journal"]
    _J["marked"] = None
    if j is None or j.closed:
        return
    drain_journal_writer()
    j.flush(fsync=False)
    _J["marked"] = (_J["path"], os.path.getsize(_J["path"]), _J["q"])
    for save_id in ids:
        runtime._journal("META", {"parts": save_id})


def _unmark() -> None:
    """The save or the opening that _mark was for failed: the steps are unsaved again."""
    marked, _J["marked"] = _J["marked"], None
    _close_journal()
    if marked is not None:
        path, size, _J["q"] = marked
        with contextlib.suppress(FileNotFoundError):
            os.truncate(path, size)


def _at_exit() -> None:
    """#335: Blender quits, so the user threw the unsaved steps away; a crash or a kill never gets here.
    shortcut: on a full disk the mark can't be written and they come back; empty the journal instead if users meet it."""
    with contextlib.suppress(Exception):
        if _J["journal"] is not None:
            _LEFT[:] = [_J["path"], _on_disk()]
            _close_journal()
        if _LEFT and os.path.isfile(_LEFT[0]):
            with Journal(_LEFT[0], keep=True) as j:
                for save_id in _LEFT[1]:
                    j.append("META", {"parts": save_id, "s": _J["sid"]})


atexit.register(_at_exit)


def _stop_journal_writer() -> None:
    drain_journal_writer()
    J.writer_stop()


def _close_journal(remove_untitled: bool = False) -> None:
    drain_journal_writer()
    j = _J["journal"]
    path, lock = _J["path"], _J["lock"]
    _J.update(journal=None, path=None, key=None, lock=None)
    if j is not None:
        try:
            j.close()
        except Exception as e:
            guard.fail("saving", e, "journal close error")
        if remove_untitled and path == journal_path(""):
            _remove_later(path)
    if path:
        _unlock(path[:-len(".hsj")], lock)


_REMOVING: list = []


def _remove_later(path: str) -> None:
    """#19 R119: the untitled journal holds every step since the session began, and unlinking it took 0.65 s of
    the first save at 100,000 steps. It is renamed out of the way here (recovery only looks for its own name) and
    a thread deletes it; the name is fixed, so at most one copy is ever left if Blender dies before that."""
    gone = path + ".del"
    try:
        os.replace(path, gone)
    except OSError:
        return

    def remove():
        with contextlib.suppress(OSError):
            os.remove(gone)
    t = threading.Thread(target=remove, name="hindsight-journal-remove")   # not a daemon: quitting finishes it
    _REMOVING[:] = [x for x in _REMOVING if x.is_alive()] + [t]
    t.start()


def set_aside(stem: str) -> list:
    """The journals of earlier saves of the one at stem, oldest first, kept until the save after them is on the disk."""
    return sorted(glob.glob(glob.escape(stem) + "-*.hsj"))


def _to_disk(path: str) -> None:
    """Returns once the file, and its name in its folder, are on the disk and not only in the system's memory
    (Blender doesn't wait for that when it saves)."""
    with open(path, "r+b") as f:
        if sys.platform == "darwin":
            import fcntl
            fcntl.fcntl(f, fcntl.F_FULLFSYNC)       # os.fsync leaves it in the drive's own memory there
        else:
            os.fsync(f.fileno())
    if os.name != "nt":
        d = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)


def _start_again(blend_path: str, save_id) -> None:
    """Start the journal of a file just saved. The one before it is set aside, and a thread deletes it when the saved
    file is on the disk: a power cut before that leaves the save before, which needs those steps."""
    key = journal_path(blend_path)
    if _J["key"] != key:
        _close_journal(remove_untitled=True)
        if _J["mine"] is None or _J["mine"][:2] != (_J["sid"], key):       # another file was here, or another session
            stem = key[:-len(".hsj")]
            lock = _lock(stem)
            if lock is not None:
                _keep(stem)
                _unlock(stem, lock)
        _claim(blend_path)
    drain_journal_writer()
    path, old, _J["journal"] = _J["path"], _J["journal"], None
    after = None
    if os.path.isfile(path):
        after = os.path.getsize(path)
        try:
            os.replace(path, f"{path[:-len('.hsj')]}-{time.time_ns():020d}.hsj")
        except OSError:
            with contextlib.suppress(OSError):      # can't be kept: the saved file is on the disk before it is emptied
                _to_disk(blend_path)
    _J["short"] = False
    try:
        with contextlib.suppress(OSError):
            os.utime(path[:-len(".hsj")] + ".lock")
        j = _J["journal"] = Journal(path, discard=True)
        _mark_saved(j, blend_path, save_id, after)
    except OSError as e:
        log.error_once(("journal", str(e)), f"crash-recovery journal error: {e}", e)
        _cut_short()
    _prove_saved(path[:-len(".hsj")], blend_path, old)


def _prove_saved(stem: str, blend_path: str, old=None) -> None:
    before = set_aside(stem)

    def prove():
        gone = before
        with contextlib.suppress(Exception):
            if old is not None:
                old.close()
        try:
            _to_disk(blend_path)
        except OSError:
            gone = before[:-1]          # a drive that can't say so: the next save lets the last one go
        for p in gone:
            with contextlib.suppress(OSError):
                os.remove(p)
    # REPLACE (v2/no-threads): a Python thread beside operators crashes Blender 4.2 to 5.0 (Python 3.11)
    t = threading.Thread(target=prove, name="hindsight-save-on-disk")      # not a daemon: quitting finishes it
    _REMOVING[:] = [x for x in _REMOVING if x.is_alive()] + [t]
    t.start()


def _steps_from_before(stem: str, save_id) -> list:
    """The records since save `save_id` when a power cut took the saves after it: from the journals set aside and the
    last one, as if those saves had never been. [] when that save isn't in them."""
    out, size = [], None
    for p in _files(stem):
        with Journal(p, keep=True) as j:
            recs, cut = _whole(j.read())
        if out:
            if not recs or recs[0][1].get("after") != size:     # the end of the journal before went with the power
                _note("WARNING", CUT_TEXT)
                break
            out += [r for r in recs if r[0] != "SAVE"]
        else:
            at = [i for i, r in enumerate(recs) if save_id and r[0] == "SAVE" and r[1].get("save_id") == save_id]
            out = recs[at[-1]:] if at else []
        if out and cut:
            _note("WARNING", CUT_TEXT)
            break
        size = os.path.getsize(p)
    return out


def wait_removals() -> None:
    """The threads of _remove_later and _prove_saved, finished. A save and a load wait for them: Windows doesn't let
    Blender rename a .blend that _to_disk holds open."""
    for t in list(_REMOVING):
        t.join()


def _open_journal(blend_path: str) -> Journal:
    """This session's journal for blend_path, opened if it isn't yet."""
    j = _J["journal"]
    if j is not None and not j.closed and _J["key"] == journal_path(blend_path):
        return j
    _close_journal(remove_untitled=True)
    _claim(blend_path)
    j = _J["journal"] = Journal(_J["path"])
    return j


def _carry_journal(blend_path: str) -> None:
    """#56: a Save As whose history stayed with the last save. The journal since that save goes with the new
    .blend, so a crash after it brings those steps back; the old .blend's journal is left as it was."""
    j, old = _J["journal"], _J["path"]
    if j is None or j.closed or _J["key"] == journal_path(blend_path):
        return
    drain_journal_writer()
    j.flush(fsync=True)
    shutil.copyfile(old, old + ".tmp")
    _close_journal(remove_untitled=True)
    _claim(blend_path)
    os.replace(old + ".tmp", _J["path"])
    _J["journal"] = Journal(_J["path"])


def _first(path: str) -> dict:
    """The header of a journal's first record when that is a SAVE, without reading the rest."""
    with contextlib.suppress(OSError, ValueError, struct.error), open(path, "rb") as f:
        magic, kind, size = struct.unpack("<4sBI8x", f.read(17))
        if magic == J.MAGIC and kind == J.RTYPES["SAVE"]:
            return json.loads(f.read(size))
    return {}


def _whole(recs) -> tuple:
    """recs without those behind a missing one (a write that failed), which replay would put on another shape, and
    whether the last ones went that way. A save or a recovery (resync) counts from 1 again."""
    out, last, cut = [], {}, False
    for r in recs:
        h = r[1]
        s, q = h.get("s"), h.get("q")
        if r[0] == "SAVE" or h.get("resync"):
            last[s], cut = 0, False
        elif q is not None:
            cut = cut or q != last.get(s, q - 1) + 1
            last[s] = q
        if not cut:
            out.append(r)
    return out, cut


def _changes(recs) -> bool:
    """Whether records change a history: looking at other steps (CURSOR) or a mark is nothing to lose."""
    return any(r[0] != "CURSOR" and (r[0] != "META" or r[1].get("hist")) for r in recs)


def _has_steps(stem: str, save_id) -> bool:
    """Whether the journal at stem holds steps made since save `save_id`."""
    on = False
    for p in _files(stem):
        on = on or _first(p).get("save_id") == save_id
        if on:
            with Journal(p, keep=True) as j:
                if _changes(_since_save(_whole(j.read())[0], save_id)):
                    return True
    return False


def _bytes(stem: str) -> bytes:
    out = b""
    for p in _files(stem):
        with open(p, "rb") as f:
            out += f.read()
    return out


def _fetch(reg, path: str) -> list:
    """#332, #334: the journal of the save that was opened isn't at its path (the file was renamed or moved, or another
    copy was opened since): copy it here. Returns its stem in a list, [] when there is none. The .blend it was written
    for keeps its own; if that is gone, it is kept for a time in case it comes back.
    shortcut: finds a journal by its first record and takes one, when a user needs the others: join them too."""
    save_id = getattr(reg, "save_id", None)
    found = {re.sub(r"-\d{20}$", "", p[:-len(".hsj")])
             for p in glob.glob(os.path.join(glob.escape(journal_dir()), "*.hsj"))
             if save_id and _first(p).get("save_id") == save_id}
    held = [(s, lock) for s, lock in ((s, _lock(s)) for s in sorted(found)) if lock is not None]
    try:
        left = []
        for stem, _l in held:
            if _has_steps(stem, save_id):
                blend = _first(_files(stem)[0]).get("blend") or ""
                here = _same_path(blend, path)
                # a journal whose own .blend is still there belongs to that one first
                left.append((here or not os.path.isfile(blend), os.path.getmtime(_files(stem)[-1]), stem, here))
        if not left:
            return []
        left.sort(reverse=True)
        free, _t, stem, here = left[0]
        rest = [p[2] for p in left[1:] if p[0]]
        if rest:
            taken = _bytes(stem)
            if any(not taken.startswith(_bytes(s)) for s in rest):      # not just what this one was copied from
                _note("WARNING", SEVERAL_TEXT)
        new = f"{journal_path(path)[:-len('.hsj')]}.{uuid.uuid4().hex[:12]}"
        _move(stem, new, copy=not here)
        if free and not here and not os.path.basename(stem).startswith("kept"):
            _keep(stem)
        return [new]
    finally:
        for stem, lock in held:
            _unlock(stem, lock)


def _read_left(reg, path: str, stems: list) -> list:
    """Those of the journals `stems` that no running Blender holds, held by this one from here: [stem, lock, open
    Journal, records, whether they go on from the save that was opened, whether some behind a missing one were left
    out]."""
    out = []
    for stem in stems:
        lock = _lock(stem)
        if lock is None:
            continue
        j = Journal(stem + ".hsj", keep=True)
        recs, cut = _whole(j.read())
        ours = any(r[0] == "SAVE" for r in recs) and persist.journal_belongs(reg, recs)
        if set_aside(stem):
            if ours:
                _prove_saved(stem, path)
            else:
                before = _steps_from_before(stem, getattr(reg, "save_id", None))
                recs, ours = before or recs, bool(before)
        out.append([stem, lock, j, recs, ours, cut])
    return out


def _touched(recs) -> set:
    """The histories and objects that records are about."""
    return {u for _t, h, _p in recs for u in [h.get("hist"), *(h.get("members") or ())] if u}


def _recover(reg, path: str, recover: bool) -> bool:
    """Bring the unsaved steps of the opened save back into reg. Several Blenders' are joined when they are about
    different objects. Steps that can't come back are kept and named. True: this session goes on in the journal they
    came from. False: it has none yet, and its path's name is free (or _claim takes another)."""
    if _recovery() != "INTERRUPTED":
        forget_journals(path)           # R067: Last saved doesn't read them first
        return False
    save_id = getattr(reg, "save_id", None)
    left = _read_left(reg, path, _stems(path))
    if recover and not any(p[4] for p in left):
        left += _read_left(reg, path, _fetch(reg, path))
    ours = [p for p in left if p[4] and recover]
    ours.sort(key=lambda p: (_changes(_since_save(p[3], save_id)), os.path.getmtime(p[0] + ".hsj")), reverse=True)
    done, seen = False, set()
    try:
        for n, (stem, lock, j, recs, _o, cut) in enumerate(ours):
            since = _since_save(recs, save_id)
            if n and not _changes(since):
                continue                                     # nothing in it: dropped below
            if n and seen & _touched(since):
                j.close()
                _keep(stem)
                _note("WARNING", BOTH_TEXT)
                continue
            seen |= _touched(since)
            persist.replay(reg, recs)
            _report_replay(reg)
            with contextlib.suppress(OSError):
                short = os.path.getmtime(stem + ".lock") < 1        # _cut_short
                if cut:
                    _keep(stem, copy=True)
                if cut or short:
                    _note("WARNING", GAP_TEXT if cut else SHORT_TEXT)
                    os.utime(stem + ".lock")
            if n == 0:
                key = journal_path(path)
                _J.update(journal=j, path=stem + ".hsj", key=key, lock=lock, mine=(_J["sid"], key, stem + ".hsj"))
            else:
                at = max(i for i, r in enumerate(recs)
                         if r[0] == "SAVE" or (save_id and r[1].get("parts") == save_id))
                owner = recs[at][1].get("s")
                for t, h, payload in recs[at + 1:]:
                    owner = h.get("s", owner) if h.get("resync") else owner
                    if h.get("s", owner) == owner:
                        ours[0][2].append(t, {**{k: v for k, v in h.items() if k != "q"}, "s": _J["sid"]}, bytes(payload))
            # This session goes on from the recovered state and owns the journal from here: a second recovery
            # starts again at this record.
            ours[0][2].append("META", {"resync": True, "s": _J["sid"]})
            ours[0][2].flush(fsync=n > 0)
            _J["q"] = 0
        done = bool(ours)
    finally:
        for p in left:
            stem, lock, j, recs, belongs, _cut = p
            if done and p is ours[0]:
                continue
            j.close()
            wanted = belongs and recover and not done                         # the recovery failed
            other = not belongs and any(r[0] == "SAVE" and r[1].get("save_id") for r in recs) and (
                set_aside(stem) or _since_save(recs))
            if wanted or other:
                _keep(stem)
            else:
                _drop(stem)
            if other:
                _note("WARNING", OTHER_SAVE_TEXT)
            _unlock(stem, lock)
        if ours and not done:
            _J.update(journal=None, path=None, key=None, lock=None, mine=None)
    return done


def _current_blend() -> str:
    try:
        return bpy.data.filepath or ""
    except Exception:
        return ""


def _on_journal(rtype, header, payload_fn=None) -> None:
    # Every journal record is something the user just did (a stroke, a jump, a change to a history):
    # the packer's idle recompression keeps off the CPU while they work.
    p = runtime.packer
    if p is not None:
        note = getattr(p, "note_activity", None)
        if note is not None:
            note()
    if not J.writer_pending():
        drain_journal_writer()          # doesn't wait: it says whether the helper's last record failed
    if _J["short"]:
        return
    try:
        _J["q"] += 1                    # also when the write fails: the number missing shows it
        _write(rtype, dict(header, s=_J["sid"], q=_J["q"]), payload_fn)
    except OSError as e:
        log.error_once(("journal", str(e)), f"crash-recovery journal error: {e}", e)
        _cut_short()


def _write(rtype, header, payload_fn) -> None:
    j = _J["journal"]
    if j is None or j.closed:
        j = _open_journal("" if _J["unsaved"] else _current_blend())
    if J.writer_pending() or getattr(payload_fn, "size", 0) >= BIG_RECORD[0]:
        later = getattr(payload_fn, "later", None) or ((payload_fn(),) if payload_fn is not None else ())
        j.append_later(rtype, header, *later)       # R079: encoded and written by the helper
        return
    payload = payload_fn() if payload_fn is not None else b""
    j.append(rtype, header, payload)
    j.flush(fsync=False)


def _new_session() -> None:
    """A new id for the records this Blender writes from now on (a file was opened). The journal is
    keyed by the file's path, so the same file open in two Blenders shares one: replay keeps to the
    records of the session that saved or opened it last (core.persist.replay)."""
    _J.update(sid=uuid.uuid4().hex[:12], short=False, q=0)


def _mark_saved(j: Journal, blend_path: str, save_id=None, after=None) -> None:
    """Start the journal again at a save point: SAVE names the save of the history it follows
    (``save_id``, as the saved history holds it) and the session writing it; ``after`` is the size of the journal
    set aside at this save."""
    drain_journal_writer()
    j.append("SAVE", {"blend": os.path.abspath(blend_path) if blend_path else "", "save_id": save_id or None,
                      "s": _J["sid"], **({"after": after} if after else {})})
    j.flush(fsync=True)
    _J["q"] = 0


# ----------------------------------------------------------------------------- helpers
def _handler_path(args) -> str:
    for a in args:
        if isinstance(a, str) and a:
            return a
    return _current_blend()


def _same_path(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _drain_packer() -> None:
    p = runtime.packer
    if p is not None:
        with contextlib.suppress(Exception):
            p.drain(timeout=30.0)


def _recovery() -> str:
    return str(getattr(SETTINGS, "crash_recovery", "INTERRUPTED") or "INTERRUPTED").upper()


def _codec() -> str:
    return getattr(SETTINGS, "compression", "auto") or "auto"


# ----------------------------------------------------------------------------- handlers
def has_data(reg=None) -> bool:
    """Something to keep: a step, an object switched on or paused, or Record everything switched off by choice (#61)."""
    reg = reg or runtime.reg()
    return (any(h.entries for h in reg.histories.values())
            or (bool(getattr(reg, "everything", ())) and not getattr(reg, "file_default", False))
            or bool(getattr(reg, "disabled", ())) or getattr(reg, "everything_chosen", False))


def _writes_anything(path: str) -> bool:
    """D29: a file Hindsight never recorded gets nothing from it when saved (no Text, no folder, no
    journal). A file that already has Hindsight data (its Text) is kept up to date, also when it
    became empty. A history folder alone doesn't count: after Remove Hindsight data the folder can be
    kept as a backup without the file using it again."""
    return has_data() or bpy.data.texts.get(TEXT_NAME) is not None


_UNSAVED: list = []      # (datablock, id) left out of one save, put back after it (see _default_ids_off)


def _default_ids_off() -> list:
    """D29: in a file where nothing is recorded (this runs only when _writes_anything is False), every id is
    left out of the save. The ones the default (#10) gave out are put back after it by _default_ids_back (the
    default goes on recording); any other id is a leftover that nothing refers to (a mode visit, a reset
    registry), so it is taken off for good, as drop_unused_uids does."""
    keep = getattr(runtime.reg(), "file_default", False)
    out = []
    for c in idmap.COLLECTIONS:
        for idb in getattr(bpy.data, c, ()):
            u = idb.get(idmap.UID_PROP) if idb.library is None else None
            if u is not None:
                if keep:
                    out.append((idb, u))
                else:
                    idmap.unnote(idb)
                del idb[idmap.UID_PROP]
    if not keep:
        idmap.forget()
    return out


@bpy.app.handlers.persistent
@guard.guarded("saving")
def _default_ids_back(*_a) -> None:
    for idb, u in _UNSAVED:
        idb[idmap.UID_PROP] = u
    _UNSAVED.clear()


def drop_default_settings() -> int:
    """Blender stores a scene's Hindsight settings as soon as anything reads them (the sidebar, the
    recorder). If none of them was changed, take them off again before saving, so a file only keeps
    settings someone actually set."""
    n = 0
    for sc in bpy.data.scenes:
        if sc.library is not None:
            continue
        get = getattr(sc, "bl_system_properties_get", None)
        stored = get() if get is not None else sc
        if stored is None or "hindsight" not in stored.keys():
            continue
        p = sc.hindsight
        from .cleanup import _movie_fcurves          # layered actions (Blender 5) and older ones
        keyed = bool(_movie_fcurves(sc))
        default = not keyed and all(
            (len(getattr(p, prop.identifier)) == 0) if prop.type == "COLLECTION"
            else getattr(p, prop.identifier) == getattr(prop, "default", None)
            for prop in p.bl_rna.properties if prop.identifier != "rna_type" and prop.type != "POINTER")
        if default:
            sc.property_unset("hindsight")
            n += 1
    return n


def _bridge_paused(reg) -> int:
    """Changes made to an object while its recording is paused become one step before the file is
    saved, the step Turn On would make (the history stays paused). Without it the file holds a mesh
    that isn't the history's state: opened again, that mesh is taken as the state at the cursor, and
    going back plays the steps onto a mesh they weren't made on."""
    from . import datarec
    n = 0
    thr = SETTINGS.truncation_threshold
    for h in list(reg.histories.values()):
        if h.enabled or not h.entries:
            continue
        for m in list(h.members):
            ob = runtime.find_object(m)
            if ob is None or ob.type != "MESH" or ob.mode == "EDIT":
                continue
            h.enabled = True
            SETTINGS.truncation_threshold = 0     # never ask (and never put the mesh back) while saving
            try:
                if datarec.is_tracked(ob):
                    n += len(datarec.catch_up(ob, "Changes While Off") or ())
                elif m in runtime._STATES and runtime.commit(ob, label="Changes While Off", full=True):
                    n += 1
            finally:
                h.enabled = False
                SETTINGS.truncation_threshold = thr
    return n


@bpy.app.handlers.persistent
@guard.guarded("saving")
def on_save_pre(*args, turning_off=False) -> None:
    wait_removals()
    if any(p.bytes is None for ps in runtime.reg().parts.values() for p in ps):
        # #127 review 2: a save started from a save handler while Blender's copy of the step parts is the only one.
        # The Text holds this save's build, so the file gets every step as it is; the outer save takes them back
        _NESTED[0] += 1
        return
    runtime.multires.flush()          # a Multires visit that has just ended is a step before the save
    runtime.end_paused(now=True)      # D153: and a Dyntopo visit that paused recording
    runtime.drop_unused_uids()
    drop_default_settings()
    _FALLBACK["kept"] = False
    _MOVED_IN["folder"] = False
    if not _writes_anything(_handler_path(args)):
        _UNSAVED[:] = _default_ids_off()
        return
    reg = runtime.reg()
    try:
        _bridge_paused(reg)
    except Exception as e:
        guard.fail("saving", e, "could not record changes made while recording was paused")
    # Every save is a new state of the history: its id goes into the saved history, the .blend and the
    # SAVE record that starts the crash journal again, so recovery never replays a journal onto
    # another save of the file (core.persist.journal_belongs)
    reg.save_id = uuid.uuid4().hex
    try:
        reg.saved = runtime.saved_prints()          # D46
    except Exception as e:
        log.error_once(("saved_prints", str(e)), f"could not note the recorded objects for saving: {e}", e)
    text = None
    old = None           # #48: the last save's copy, held until the new one is in
    try:
        drain_journal_writer()             # R079: a crash while the save is built or written loses no step
        if not turning_off:         # #11 review 8: quitting turns Hindsight off; unpacked steps go quick
            _drain_packer()
        text = bpy.data.texts.get(TEXT_NAME)
        if text is None:
            text = bpy.data.texts.new(TEXT_NAME)
        text.use_fake_user = True
        if not _PROTECT["embed"]:          # else: history from a newer Hindsight, kept exactly as it was
            # Format 5 (dev/FORMAT5_LAYOUT.md): the stub, and the parts, which on_save_post takes back. Anything
            # that can go wrong in building them happens here, before the stored copy is touched.
            index, parts = persist.registry_to_format5(reg, _codec())
            group = {"index": index, "index_copy": index}
            group.update({uid: {} for uid in parts})
            del index                   # #125: the step parts go over one at a time (hand_over)
            # The held copy goes only once Blender holds the new one (#8 review): until then a failure puts it
            # back. Every key goes first: Blender cuts bytes at the first zero when it replaces a bytes property.
            old = {key: text.pop(key) for key in _STORED if key in text}
            text[DATA_PROP] = persist.STUB
            text[PARTS_PROP] = group
            del group
            group = text[PARTS_PROP]

            def put(uid, i, b):
                group[uid][str(i)] = b
            if turning_off:
                # #127 review 1: nothing takes the parts back while Hindsight is off, and the Text can lose them
                # (a script, Blender's undo): the session keeps its own copy, so the history is held twice until on
                for uid, ps in parts.items():
                    for i, b in enumerate(ps):
                        put(uid, i, b)
            else:
                persist.hand_over(reg, parts, put)  # Blender's copy is the only one until on_save_post takes it back
            del parts
        # #48: the history always goes in the .blend. A folder from a newer Hindsight, or one that
        # is missing, stays pointed at, so its history is still found there.
        _MOVED_IN["folder"] = (bool(text.get(SIDECAR_PROP)) and not _PROTECT["sidecar"]
                               and _same_path(_handler_path(args), _current_blend()))
        text[SIDECAR_PROP] = _PROTECT["sidecar"]
        text[ADDONS_PROP] = json.dumps(adapters.addons.ADDON_OF, sort_keys=True)
        old = None
        if not turning_off:
            _mark([reg.save_id])        # #342: if Blender ends before on_save_post
    except Exception as e:
        guard.fail("saving", e, "could not store undo history in the .blend")
        # #48 (option A), no folder: the .blend keeps the last save's history (put back if it was taken
        # out), its save id and where it pointed, and on_save_post keeps the crash journal that goes with it
        _FALLBACK["kept"] = True
        try:
            if old is not None:
                _take_parts_back()         # #125: the step parts handed over so far come back first
                for key in _STORED:            # this save's, as far as it got
                    if key in text:
                        del text[key]
                for key, value in old.items():
                    text[key] = value
            old = None
            if text is not None:
                _keep_last_saved(text)
            had = text is not None and (_holds_history(text) or text.get(SIDECAR_PROP))
            _drop_save_notes()
            _note("ERROR", KEPT_LAST_SAVE_TEXT if had else NOT_STORED_TEXT)
        except Exception as e2:
            guard.fail("saving", e2, "could not put the last save's history back in the .blend")


_STORED = (DATA_PROP, DATA_BIN_PROP, SAVE_ID_PROP, PARTS_PROP)      # what a save replaces on the Text


def _holds_history(text) -> bool:
    """The Text holds a saved history: format 5's parts, or a format 1 to 4 history (not format 5's stub)."""
    return (PARTS_PROP in text or DATA_BIN_PROP in text
            or (DATA_PROP in text and text[DATA_PROP] != persist.STUB))


def _keep_last_saved(text) -> None:
    """The Text gets the history its last save stored: the copy still on it, else the one in the session's .blend
    on disk (format 5's parts go from Blender as they are read, so they are read back only now, when needed)."""
    if _holds_history(text):
        return
    src = _current_blend()
    if not src or not os.path.isfile(src):
        return                          # never saved: the history stays in the session until a save works
    # Blender won't load the open file itself (4.2 crashes): a hard link under another name, else a copy
    link = os.path.join(os.path.dirname(src), f".{uuid.uuid4().hex[:12]}.hindsight.blend")
    known = set(bpy.data.libraries)
    try:
        try:
            os.link(src, link)
        except OSError:
            link = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}.blend")
            shutil.copyfile(src, link)
        with bpy.data.libraries.load(link) as (stored, into):
            into.texts = [TEXT_NAME] if TEXT_NAME in stored.texts else []
        for saved in into.texts:
            try:
                for key in (SIDECAR_PROP,) + _STORED:
                    if key in saved:
                        if key in text:
                            del text[key]
                        text[key] = saved.pop(key)
            finally:
                bpy.data.texts.remove(saved)
    finally:
        for lib in [lib for lib in bpy.data.libraries if lib not in known]:
            bpy.data.libraries.remove(lib)          # 4.2 keeps the library it appended from
        with contextlib.suppress(OSError):
            os.remove(link)


def _take_parts_back() -> None:
    """Once Blender has written the file, or failed to, Hindsight takes back each step part it handed over and
    deletes Blender's copy of it straight away, then the group (#125): Hindsight holds the history again."""
    if _PROTECT["embed"]:
        return                          # a newer Hindsight's history: kept on the Text exactly as it was
    text = bpy.data.texts.get(TEXT_NAME)
    group = text.get(PARTS_PROP) if text is not None else None

    def take(uid, i):
        g = group.get(uid) if group is not None else None
        if g is None or str(i) not in g:
            return None
        b = g[str(i)]
        del g[str(i)]
        return b
    try:
        lost = persist.take_back(runtime.reg(), take)
        if group is not None:
            del text[PARTS_PROP]
        if lost:
            raise RuntimeError(f"{lost} steps were lost: Blender's copy of their step part was gone after saving")
    except Exception as e:
        guard.fail("saving", e, "could not take the history back from Blender's copy")


def _parts_all_there() -> bool:
    """Every step part handed over is still in Blender's copy, checked before the journal starts again (#128).
    shortcut: a part there by name but with other bytes is only seen by take_back, after it; reading every part
    here would double the work of taking them back."""
    text = bpy.data.texts.get(TEXT_NAME)
    group = text.get(PARTS_PROP) if text is not None else None
    return _PROTECT["embed"] or all(
        p.bytes is not None or (group is not None and uid in group and str(i) in group[uid])
        for uid, ps in runtime.reg().parts.items() for i, p in enumerate(ps))


@bpy.app.handlers.persistent
@guard.guarded("saving")
def on_save_post(*args) -> None:
    if _NESTED[0]:
        _NESTED[0] -= 1
        return
    _default_ids_back()
    path = _handler_path(args)
    if not path or not _writes_anything(path):
        _take_parts_back()
        return
    kept = _FALLBACK["kept"]
    _FALLBACK["kept"] = False
    current = _current_blend()
    if current and not _same_path(path, current):
        _take_parts_back()
        return   # "Save Copy": the session file itself did not change
    _folder_message(path)
    if kept:
        # The .blend still holds the save before this one, and the journal goes with that save: keep it
        # (on a Save As, at the new path)
        try:
            if not _J["unsaved"]:       # else the journal of the path stays as it was, and the session unsaved (#128)
                _carry_journal(path)
        except Exception as e:
            guard.fail("saving", e, "journal error on save")
        _take_parts_back()
        return
    if not _parts_all_there():
        # #127 review 3: the file just written may hold the step parts the Text lost since: read back from it
        text = bpy.data.texts.get(TEXT_NAME) or bpy.data.texts.new(TEXT_NAME)
        text.use_fake_user = True
        held = text.pop(PARTS_PROP) if PARTS_PROP in text else None
        with contextlib.suppress(Exception):
            _keep_last_saved(text)
        if held is not None and PARTS_PROP not in text:
            text[PARTS_PROP] = held
    if not _parts_all_there():
        # #128: take_back cuts the history below, so the journal of the last good save stays as it is (its steps
        # come back onto that save) and this session journals as an unsaved file until the next save
        _unmark()
        _J["unsaved"] = True
        _take_parts_back()
        return
    # The journal starts again first (dev/FORMAT5_JOURNAL.md): the file on disk and the journal name different
    # saves only between Blender putting the file in place and this handler
    _J["unsaved"] = False
    try:
        _start_again(path, getattr(runtime.reg(), "save_id", None))
    except Exception as e:
        guard.fail("saving", e, "journal error on save")
    _take_parts_back()
    _drop_save_notes()                 # the history is stored: an earlier save's failure no longer holds
    if _MOVED_IN["folder"] and os.path.isdir(persist.sidecar_dir(path)):
        _note("INFO", MOVED_IN_TEXT.format(folder=os.path.basename(persist.sidecar_dir(path))))
    _MOVED_IN["folder"] = False


@bpy.app.handlers.persistent
@guard.guarded("saving")
def on_save_post_fail(*args) -> None:
    if _NESTED[0]:
        _NESTED[0] -= 1
        return
    # Blender couldn't write the file: the .blend on disk is as it was and its crash journal stays with it
    _FALLBACK["kept"] = False
    _take_parts_back()


def _drop_save_notes() -> None:
    moved = MOVED_IN_TEXT.split("{")[0]          # shown once, after the save that moved the history in
    runtime.load_notes[:] = [n for n in runtime.load_notes if n[1] not in _SAVE_NOTES and not n[1].startswith(moved)]


def _folder_message(path) -> None:
    """The sidebar message while the .blend points at a history folder that isn't next to it (#8 review)."""
    missing = _PROTECT["sidecar"] and persist.sidecar_missing(path, True)
    runtime.missing_message[0] = (MISSING_TEXT.format(folder=os.path.basename(persist.sidecar_dir(path)))
                                  if missing else None)


@bpy.app.handlers.persistent
@guard.guarded("loading")
def on_load_pre(*args) -> None:
    wait_removals()
    if _J["journal"] is not None and not _J["unsaved"]:
        _mark(_on_disk())           # #335: Blender asked "Save changes?" before this, so the steps are thrown away
    _close_journal(remove_untitled=True)
    runtime.missing_message[0] = None
    runtime.load_notes.clear()
    _PROTECT["sidecar"] = _PROTECT["embed"] = False


@bpy.app.handlers.persistent
@guard.guarded("loading")
def on_load_post_fail(*args) -> None:
    _unmark()                       # the file couldn't be opened: the session goes on with its unsaved steps


def _note(sev, text):
    runtime.load_notes.append((sev, text))
    (runtime.log.warn if sev != "INFO" else runtime.log.info)(text)


def _load_registry(path: str, text):
    """The saved registry for this file, or None. Never raises; problems become sidebar notes."""
    embedded = text is not None and (DATA_PROP in text or DATA_BIN_PROP in text)

    def from_text():
        # R061: base64 text when it is there (an earlier build wrote it, so it is the newer copy when both
        # are: such a build never touches the bytes), else the bytes
        key = DATA_PROP if DATA_PROP in text else DATA_BIN_PROP
        try:
            v = text[key]
            # a2b_base64 reads the stored text in place (b64decode would first copy it to bytes)
            raw = binascii.a2b_base64(v) if key == DATA_PROP else v
            del v
            return persist.registry_from_bytes(raw)
        except persist.NewerFormatError as e:
            if e.found == persist.FORMAT5:
                # format 5's stub without its parts (an autosave, quit.blend): no history (dev/FORMAT5_JOURNAL.md)
                _J["unsaved"] = True
                _note("WARNING", NO_PARTS_TEXT)
                return None
            _PROTECT["embed"] = True
            _note("ERROR", NEWER_TEXT.format(found=e.found))
        except Exception as e:
            runtime.log.error_once(("embed_unreadable", str(e)), f"embedded history unreadable: {e}", e)
            with contextlib.suppress(Exception):
                v = text[key]
                if UNREADABLE_PROP in text:
                    # Blender cuts bytes at the first zero when it replaces a bytes property: a new one only
                    del text[UNREADABLE_PROP]
                text[UNREADABLE_PROP] = v           # keep the data, out of the way
                del v, text[key]
            _note("ERROR", UNREADABLE_EMBED_TEXT)
        return None

    def from_sidecar():
        # only when the file says its history is in the folder (every build writes that on save):
        # a folder kept after Remove Hindsight data isn't loaded again
        if not path or text is None or not text.get(SIDECAR_PROP):
            return None
        try:
            return persist.load_sidecar(path)
        except persist.NewerFormatError as e:
            _PROTECT["sidecar"] = True
            _note("ERROR", NEWER_TEXT.format(found=e.found))
        except Exception as e:
            runtime.log.error_once(("sidecar_unreadable", str(e)), f"history file unreadable: {e}", e)
            try:
                moved = persist.set_aside(persist.sidecar_file(path))
            except OSError:
                moved = None
            _note("ERROR", UNREADABLE_TEXT.format(name=os.path.basename(moved or persist.HSR_NAME)))
        return None

    def from_parts():
        group, taken = text[PARTS_PROP], []

        def take(uid, i):
            g, k = group.get(uid), str(i)
            if g is None or k not in g:
                return None
            b = g[k]
            del g[k]            # Blender's copy goes as soon as Hindsight holds the part (#41)
            taken.append((g, k, b))         # until the registry is built: a failure puts it back (#11 review 1)
            return b
        try:
            reg = persist.registry_from_format5(group.get("index"), group.get("index_copy"), take)
        except persist.NewerFormatError as e:
            _PROTECT["embed"] = True        # kept exactly as it is, and saved back so
            _note("ERROR", NEWER_TEXT.format(found=e.found))
            return None
        except Exception as e:
            runtime.log.error_once(("parts_unreadable", str(e)), f"embedded history unreadable: {e}", e)
            with contextlib.suppress(Exception):
                for g, k, b in taken:
                    g[k] = b
            with contextlib.suppress(Exception):
                if UNREADABLE_PARTS_PROP in text:
                    del text[UNREADABLE_PARTS_PROP]
                text[UNREADABLE_PARTS_PROP] = text.pop(PARTS_PROP)      # kept, out of the way of the next save
            _note("ERROR", UNREADABLE_EMBED_TEXT)
            return None
        del text[PARTS_PROP]    # its step parts are gone already; parts the index part doesn't list go with it
        return reg

    if text is not None and PARTS_PROP in text:
        reg = from_parts()
        # Saved while a V1 folder was missing or newer, the .blend still points at it (#120 review): a newer one
        # stays protected, and one back again gives its histories to every object the parts have none for. So
        # does the folder of an older build that saved the file after this one (#68); the main-branch build's
        # has a save id of its own, never the parts'
        folder = from_sidecar()
        if reg is not None and folder is not None:
            _take_folder_histories(reg, folder)
        if reg is not None:
            _report_load(reg)
        return reg
    want = text.get(SAVE_ID_PROP) if text is not None else None
    # a V1 folder first, only while the .blend still points at it; then the .blend
    reg = from_sidecar()
    if reg is None and embedded:
        reg = from_text()
    elif reg is not None and want and getattr(reg, "save_id", None) != want:
        # the folder wasn't written by the last save of this .blend (writing it failed, or the
        # .blend is an older or newer save of it): the history stored in the .blend, if it is
        # the right one, goes first
        other = from_text() if embedded else None
        if other is not None and getattr(other, "save_id", None) == want:
            if getattr(reg, "save_id", None) is None:
                # a V1 folder back after this build saved the .blend without it (#120 review): the .blend's
                # histories are the newer ones, the folder's go on for every object the .blend has none for
                _take_folder_histories(other, reg)
            reg = other
        elif getattr(reg, "save_id", None) is not None:
            _note("WARNING", STALE_SIDECAR_TEXT)
    if reg is not None and embedded and not _PROTECT["embed"]:
        # Blender's copy goes (dev/FORMAT5_V1.md): the history is held once, and until the next save the Text
        # holds the stub, as after a format 5 save, so an autosave is a stub without parts
        for key in (DATA_PROP, DATA_BIN_PROP):
            if key in text:
                del text[key]
        text[DATA_PROP] = persist.STUB
    if reg is not None:
        _report_load(reg)
    return reg


def _take_folder_histories(reg, folder) -> None:
    """Into `reg` (the .blend's), the folder's histories of objects `reg` has no history for, nor turned off."""
    have = set(reg.by_object) | reg.disabled
    taken = {h.uid for h in folder.all() if have.isdisjoint(h.members)}
    for d in (folder.load_report or {}).get("damaged", []):
        if d.get("uid") in taken:                     # reported with the .blend's own (_report_load)
            reg.load_report["damaged"].append(d)
    for h in folder.all():
        if h.uid in taken:
            reg.histories[h.uid] = h
            for m in h.members:
                reg.by_object[m] = h.uid
                if m in folder.saved:
                    reg.saved[m] = folder.saved[m]
    reg.everything |= folder.everything - have
    # shortcut: step numbers aren't made unique, so the global timeline may take a folder step and a .blend
    # step as one operation; renumber the packed steps if that matters
    reg.next_seq = max(reg.next_seq, folder.next_seq)


def _obj_name(members) -> str:
    for m in members:
        ob = runtime.find_object(m)
        if ob is not None:
            return ob.name
    return "an object"


def _report_load(reg) -> None:
    rep = getattr(reg, "load_report", None) or {}
    for d in rep.get("unknown", []):          # #66: kept as their bytes, saved back as they are
        n, obj = int(d["n"]), _obj_name(d.get("members", []))
        one = n == 1
        words = dict(n=n, s="" if one else "s", obj=obj, were="was" if one else "were",
                     they="it is" if one else "they are", them="it" if one else "them")
        _note("WARNING", UNKNOWN_TEXT.format(**words) + (HELD_TEXT.format(**words) if d.get("held") else ""))
    for d in rep.get("damaged", []):
        obj = _obj_name(d.get("members", []))
        lost = int(d.get("lost", 0))
        kept = int(d.get("kept", 0))
        if not d.get("before_saved"):
            text = DAMAGED_TEXT
        else:
            text = DAMAGED_PART_TEXT if kept else DAMAGED_ALL_TEXT
        _note("ERROR", text.format(lost=lost, s="" if lost == 1 else "s", obj=obj, kept=kept))
    if rep.get("mended"):       # #69: damage that lost nothing gets a line in the log, not a note
        runtime.log.warn(f"damaged history parts read with no step lost, written again at the next save: "
                         f"{rep['mended']}")
    if rep.get("migrated"):
        runtime.log.info(f"loaded history format {rep.get('format')} ({rep.get('writer')}); "
                         f"it is saved as format {persist.FORMAT_VERSION} from now on")


def _report_replay(reg) -> None:
    """Sidebar notes for steps crash recovery had to leave out (persist.replay says which)."""
    for uid, n in (getattr(reg, "replay_report", None) or {}).get("stopped", {}).items():
        h = reg.histories.get(uid)
        obj = None
        for m in (h.members if h is not None else []):
            ob = runtime.find_object(m)
            if ob is not None:
                obj = ob.name
                break
        _note("WARNING", LEFT_OUT_TEXT.format(n=n, s="" if n == 1 else "s", obj=obj or "an object"))


# _since_save(recs, save_id=None): the records after the last SAVE (all of them without one), or after the last
# marker that the parts of save `save_id` hold every step before it (#124); resync and parts markers left out.
# The engine's (native/src/walks.rs, #169).
_since_save = _ENGINE.journal_since_save


@bpy.app.handlers.persistent
@guard.guarded("loading")
def on_load_post(*args) -> None:
    _new_session()
    _J["unsaved"] = False
    runtime.set_registry(Registry())
    runtime.missing_message[0] = None
    path = _current_blend()
    text = bpy.data.texts.get(TEXT_NAME)
    saved = None
    with contextlib.suppress(Exception):
        saved = json.loads(text[ADDONS_PROP])
    adapters.addons.reset(saved if isinstance(saved, dict) else None)
    by_v2 = text is not None and (PARTS_PROP in text or SAVE_ID_PROP in text)     # read before the parts go
    reg = _load_registry(path, text)

    # The folder's history wasn't read: none came from the .blend, or the .blend's was saved by this build while
    # the folder was missing (format 5's parts, or a main-branch build's save id: a beta 2 file saved both ways
    # holds the folder's own copy, and neither). Saving keeps pointing at the folder until it is back (#8 review).
    if (path and text is not None and text.get(SIDECAR_PROP) and (reg is None or by_v2)
            and persist.sidecar_missing(path, True)):
        _PROTECT["sidecar"] = True
    _folder_message(path)

    recover = reg is not None and bool(path) and _recovery() == "INTERRUPTED"
    # #57: a saved history that isn't in what was opened (Blender's autosave holds no copy of it, the folder is
    # missing) leaves the journal of that save alone, for when the .blend itself is opened; replay skips this
    # session's records
    held_elsewhere = reg is None and text is not None and bool(text.get(SAVE_ID_PROP))
    _close_journal(remove_untitled=True)
    # D29: a file without history gets no journal until something is recorded (opened on the first
    # step); one with history, or with a journal left by an interrupted session, gets it now
    if not _J["unsaved"] and path and (reg is not None or (not held_elsewhere and _stems(path))):
        kept = False          # the journal goes on (recovered from it); otherwise a new one starts here
        try:
            kept = _recover(reg if reg is not None else Registry(), path, recover)
        except Exception as e:
            guard.fail("loading", e, "crash recovery failed")
            if reg is not None:
                # replay may have changed part of the history before it failed: start again
                # from the file alone
                notes = list(runtime.load_notes)
                with contextlib.suppress(Exception):
                    _keep_last_saved(text)       # format 5's parts went from Blender as they were read
                reg = _load_registry(path, text) or Registry()
                runtime.load_notes[:] = notes
        if not kept:
            # A fresh session (Last saved, nothing to recover, or a journal of another save). When the
            # journal was recovered from it is kept with the records since the last real save: the .blend
            # on disk still matches that save, so a second interruption must recover them again. Either
            # way this comes before the check for changes made without Hindsight, whose records the
            # next recovery needs (D82, D83).
            try:
                _mark_saved(_open_journal(path), path, getattr(reg, "save_id", None) if reg is not None else None)
            except Exception as e:
                guard.fail("loading", e, "journal error on load")

    if reg is not None:
        with contextlib.suppress(Exception):
            p = getattr(bpy.context.scene, "hindsight", None)
            if p is not None:
                if hasattr(p, "use_global"):
                    reg.use_global = bool(p.use_global)
                if hasattr(p, "preserve_modes"):
                    reg.preserve_modes = bool(p.preserve_modes)
        runtime.set_registry(reg)
        try:
            runtime.restamp_overrides(getattr(reg, "saved", None))        # D109
        except Exception as e:
            guard.fail("loading", e, "could not find recorded library overrides again")
        try:
            runtime.prime_states()
        except Exception as e:
            guard.fail("loading", e, "could not read meshes after loading")
        try:
            from . import datarec
            datarec.prime()
        except Exception as e:
            guard.fail("loading", e, "could not read recorded data after loading")
        try:
            runtime.check_outside_changes(getattr(reg, "saved", None))       # D46
        except Exception as e:
            guard.fail("loading", e, "could not compare the file with its history")
        if runtime.packer is not None:
            # steps from older files and steps saved raw (not at the strong setting) get re-packed when idle
            runtime.packer.queue_recompress(e for h in reg.all() for e in h.entries)
    try:
        from . import datarec
        if reg is not None or text is None:     # a history that didn't load may hold "switched off" (#61)
            datarec.record_file_default()
    except Exception as e:
        guard.fail("loading", e, "could not switch on Everything in this file")

    runtime.tag_redraw_all()
    problems = ([runtime.missing_message[0]] if runtime.missing_message[0] else []) +         [t for sev, t in runtime.load_notes if sev == "ERROR"]
    if problems:
        more = f" ({len(problems) - 1} more in the Undo History tab)" if len(problems) > 1 else ""
        with contextlib.suppress(Exception):
            from .selfcheck import flash_status
            flash_status("Hindsight: " + problems[0] + more, 15.0)


# ----------------------------------------------------------------------------- register
_HANDLERS = (
    ("save_pre", on_save_pre), ("save_post", on_save_post), ("save_post_fail", on_save_post_fail),
    ("load_pre", on_load_pre), ("load_post", on_load_post), ("save_post_fail", _default_ids_back),
    ("load_post_fail", on_load_post_fail),
)


def register() -> None:
    with contextlib.suppress(Exception):
        from .selfcheck import addon_version
        persist.WRITER = f"Hindsight {addon_version()}"
    for name, fn in _HANDLERS:
        hl = getattr(bpy.app.handlers, name)
        if fn not in hl:
            hl.append(fn)
    runtime.journal_hook = _on_journal
    _LEFT.clear()
    with contextlib.suppress(AttributeError):      # bpy.data is restricted while Blender starts
        text = bpy.data.texts.get(TEXT_NAME)
        if not _OFF_IN[0] & {s.session_uid for s in bpy.data.scenes}:
            # #125: another file was opened while Hindsight was off (no load handler ran), or it was never on:
            # the session is that file's, never what is left of the one turned off in
            on_load_post()
        elif text is not None and PARTS_PROP in text and not _PROTECT["embed"]:
            g, sid = text[PARTS_PROP], None
            with contextlib.suppress(Exception):
                sid = (persist.index_doc(g.get("index"), g.get("index_copy")) or {}).get("save_id")
            if sid and sid == getattr(runtime.reg(), "save_id", None):
                _take_parts_back()  # #124: the session still holds the history unregister() put on the Text
            else:
                on_load_post()      # #11 review 2: a file opened while Hindsight was off: its parts are read
        elif not _PROTECT["embed"]:
            # #125: step parts unregister() handed over to a Text deleted since, in this file: their steps go
            persist.take_back(runtime.reg(), lambda uid, i: None)


def unregister() -> None:
    # #124: a save without Hindsight writes the Text as it is: the parts go back on it (a save's build, new save id)
    with contextlib.suppress(AttributeError):      # bpy.data is restricted while Blender starts
        _OFF_IN[0] = {s.session_uid for s in bpy.data.scenes}
        _LEFT[:] = [_J["path"], _on_disk()] if _J["journal"] is not None and not _J["unsaved"] else []
        if bpy.data.texts.get(TEXT_NAME) is not None:
            on_save_pre(turning_off=True)
            j, sid = _J["journal"], getattr(runtime.reg(), "save_id", None)
            if j is not None and not j.closed and sid:
                runtime._journal("META", {"parts": sid})      # the parts of save `sid` hold every step journaled so far
    _stop_journal_writer()
    for name, fn in _HANDLERS:
        hl = getattr(bpy.app.handlers, name)
        while fn in hl:
            hl.remove(fn)
    if runtime.journal_hook is _on_journal:
        runtime.journal_hook = None
    _close_journal(remove_untitled=True)
