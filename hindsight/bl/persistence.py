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

import collections
import contextlib
import binascii
import errno
import glob
import hashlib
import itertools
import os
import queue
import shutil
import tempfile
import threading
import time
import uuid
import weakref

import bpy

from ..core import journal, persist
from ..core.journal import Journal
from ..core.registry import Registry
from ..core.step import Made, ids_in
from ..core.types import SETTINGS
from . import guard, idmap, log, runtime

TEXT_NAME = ".hindsight_history"
DATA_PROP = "hindsight_data"            # base64 text: earlier builds (read; never written since R061)
DATA_BIN_PROP = "hindsight_data_bin"    # R061: the registry's bytes as they are (no base64)
SIDECAR_PROP = "sidecar"
PARTS_PROP = "hindsight_parts"          # format 5: the index part and the step parts (dev/FORMAT5_LAYOUT.md)
UNREADABLE_PARTS_PROP = "hindsight_parts_unreadable"
MISSING_TEXT = "History folder missing. Copy the original file's history folder next to this .blend and name it '{folder}'"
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
HELD_TEXT = ". What you change on '{obj}' is recorded after {them}"
LEFT_OUT_TEXT = ("{n} unsaved step{s} of '{obj}' could not be brought back. {why}"
                 "The file on the disk is as it was last saved")
WENT_BACK_TEXT = "{They} made after going back past the last save. "
CRASH_DAMAGED_TEXT = ("Part of the crash record is damaged. Steps of '{obj}' from the damage on could not be brought back. "
                "The damaged record is kept in {folder}")
CRASH_SOME_TEXT = ("Part of the crash record is damaged; some unsaved steps may be missing. "
                     "The damaged record is kept in {folder}")
CRASH_UNREAD_TEXT = ("The crash record can't be read, so unsaved steps may be missing. "
                     "It is kept in {folder}")
UNREADABLE_PROP = "hindsight_data_unreadable"
KEPT_PROP = "hindsight_kept"     # data only the history still needs, in the file while it is saved: see _hold_unused
SAVED_IN_PROP = "saved_in"       # the Blender (5, 4) that wrote the history: see _may_be_older_copy
SAVE_ID_PROP = "save_id"         # which save of the history this .blend goes with (older builds ignore it)
KEPT_LAST_SAVE_TEXT = ("The history could not be stored, so the .blend keeps the history of the save before "
                       "this one: objects changed since that save may open without their history. Free some "
                       "memory and save again to keep your history")
NOT_STORED_TEXT = ("The history could not be stored in the .blend. Free some memory and save again to keep "
                   "your history")
NOT_ENCODED_TEXT = ("A step could not be stored in the .blend: {}. The file keeps its name and place, and every other "
                    "step. Once the file is opened again, the slider can't cross it")
_SAVE_NOTES = (KEPT_LAST_SAVE_TEXT, NOT_STORED_TEXT)      # what a save says; the next save replaces it
_KEPT = "They are kept on this computer and come back when {} is put back under this file's name"
# in the status bar, whole in a window 1000 px wide: the end says how the steps come back
OTHER_SAVE_TEXT = ("Unsaved steps of another save of this file are kept on this computer. To get them, open that save "
                   "under this name")
OTHER_SAVE_45_TEXT = OTHER_SAVE_TEXT + " in Blender 4.5"      # which read that save in the file
# whole in a window 1180 px wide: bringing the steps back after a crash failed (_not_back)
CUT_TEXT = "The crash record was cut short: {} missing"
NOT_NOW_TEXT = ("Unsaved steps did not come back, but are kept on this computer. Free memory or disk space, then "
                "open this file again before you save it")
NOT_READ_TEXT = ("Unsaved steps did not come back, but are kept on this computer. Update Hindsight, then open this "
                 "file again before you save it")
ELSEWHERE_TEXT = ("This file is also open in another Blender, with {n} unsaved step{s}. Save there first, or close "
                  "that Blender and open the file again here to get {them} back")
OLDER_COPY_TEXT = ("This file was last saved in Blender 5 by an older Hindsight, so steps made there may be missing here. "
                   "If any are, open it in Blender 5 with this Hindsight, save it there, then open it here again")
NEWER_SEEN_TEXT = OLDER_COPY_TEXT.replace("If any are, open", "Don't save it here yet: open")
LEFT_IN_5_TEXT = ("Steps made in Blender 5 after its last save were found too, from an interrupted session. They come back "
                  "when you open this file in Blender 5. Do that before you save it here")
KEPT_FROM_5_TEXT = ("The steps made in Blender 5 after its last save did not come back before this file was saved here. "
                    + _KEPT.format("the earlier saved file") + " and opened in Blender 5")
TWO_LEFT_TEXT = ("Steps from two interrupted sessions were found for this save of the file. Those of one of them were "
                 "not brought back. " + _KEPT.format("this save"))
_UNLISTED = [False]      # the last history read left step parts its index doesn't list: from a newer save (Blender 5's)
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
# file's path is left as it was. "beside" (#451): until the next save the session journals beside the journal of the
# file's path, see _pick_record (this .blend's path, else None). "path" is the name of the file's first record,
# journal.path the one this Blender writes (_names); "hold", "sure": core.journal.hold. "bare": see _bare_file, None for a
# file with a history; "named": see _named_file, None for a file without one; "told": the journal has the names of all
# ids but the newest (_tell_ids)
_J = {"walls": {}, "journal": None, "path": None, "sid": uuid.uuid4().hex[:12], "unsaved": False, "beside": None,
      "hold": None, "sure": False, "bare": None, "named": None, "told": False,
      "lost": {}, "left": False, "no": 0, "from": None}
MAX_OPEN = 256        # records of one file, one for each Blender that has it open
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


def _session_key(blend_path: str, beside=None) -> str:
    if not blend_path:
        return f"untitled-{os.getpid()}"
    return os.path.abspath(blend_path) + ("|older copy" if (_J["beside"] if beside is None else beside) else "")


def journal_path(blend_path: str, beside=None) -> str:
    """Journal file of a .blend path ("" = the unsaved session of this process). beside: the one beside the file's own
    (True) or the file's own (False), else the one this session uses."""
    h = hashlib.sha1(_session_key(blend_path, beside).encode("utf-8")).hexdigest()[:16]
    return os.path.join(journal_dir(), h + ".hsj")


def _names(blend_path: str, reg=None) -> list:
    """The names the crash records of a .blend can have: every Blender that has it open writes its own (#333). With
    reg the one to recover comes first: after a crash, then left without saving, the newest of them; then one a
    crash left with steps of another save. With reg a record that was set aside is among them while its save is the one on
    disk."""
    path = journal_path(blend_path)
    names = [path] + [f"{path[:-4]}-{n}.hsj" for n in range(1, MAX_OPEN)]
    if reg is None:
        return names
    there = [p for p in names if os.path.isfile(p)]
    aside = glob.glob(glob.escape(journal_path(blend_path, False)[:-4]) + "-kept*.hsj")
    if there in ([], [path]) and not aside:
        return names

    def rank(p):
        recs = _look(p)
        since = _since_save(recs, getattr(reg, "save_id", None))
        if not since:
            return 0, 0.0
        if not persist.journal_belongs(reg, recs):
            return 0 if _was_left(recs) else 1, 0.0
        if p in there and all(r[0] in ("CURSOR", "META") for r in since):
            return 1.2, os.path.getmtime(p)         # only the slider was moved: steps that were set aside go first
        # a record set aside for a longer one of the same save (_pick_record) comes after it, however that one ended
        return 1.5 if p not in there else 2 if _was_left(recs) else 3, os.path.getmtime(p)
    ranks = {p: rank(p) for p in there + aside}
    return sorted((p for p in ranks if p in there or ranks[p][0] > 1), key=ranks.get, reverse=True) + [
        p for p in names if p not in there]


def _set_aside(blend_path: str, record: str) -> None:
    """The record holds steps this opening doesn't bring back: it is kept under a name no Blender writes to, and they
    come back once their save is opened under the file's name again. Can't it be renamed (a scanner holds it), it stays
    where it is: _open_journal passes it over."""
    with contextlib.suppress(OSError):
        for n in itertools.count(1):
            kept = f"{journal_path(blend_path, False)[:-4]}-kept{n}.hsj"
            try:
                open(kept, "x").close()     # fails if it is there: two Blenders never take the same name
            except FileExistsError:
                continue
            try:
                os.replace(record, kept)
            except OSError:
                if not os.path.getsize(kept):
                    os.remove(kept)
            break


def _start_new(blend_path: str, j: Journal) -> Journal:
    """The steps in j don't come back now: it is set aside, and the session goes on in a new record."""
    with contextlib.suppress(OSError):
        j.close()                   # ours (_J["hold"]) until it has its name
    _set_aside(blend_path, j.path)
    _close_journal()
    return _open_journal(blend_path)


def _not_back(blend_path: str, reg, e: Exception) -> None:
    """Bringing steps back failed with e: say so if a record on this computer holds some."""
    if any(_others_steps(p) and not journal.held(p) for p in _names(blend_path, reg)):
        _warn_once(NOT_NOW_TEXT if isinstance(e, (MemoryError, OSError)) else NOT_READ_TEXT, "ERROR")


def _unsaved_elsewhere(blend_path: str, reg) -> int:
    """How many steps on top of this save other living Blenders have that are not saved."""
    own = _J["journal"].path
    return sum(persist.unsaved_steps(reg, _look(p, True)) for p in _names(blend_path, reg)
               if p != own and os.path.isfile(p) and journal.held(p))


def _look(p: str, payloads: bool = False) -> list:
    """The records of p, only to look at. One that can't be read is said, and nothing may be done to it."""
    try:
        return journal.headers(p, payloads)
    except OSError:
        if os.path.isfile(p):
            _warn_once(NOT_NOW_TEXT, "ERROR")
        return []


def _others_steps(p: str) -> bool:
    """Whether the record holds steps on top of its save that another session wrote: they may be nowhere else. One
    that can't be read may."""
    try:
        recs = journal.headers(p)
    except OSError as e:
        return not isinstance(e, FileNotFoundError) or os.path.isfile(p)
    # Journal.last's record names no session: the one before it does
    owner = next((r[1].get("s") for r in reversed(recs) if "last" not in r[1]), None)
    return bool(_since_save(recs) or _made_since_save(recs)) and owner != _J["sid"]


def _was_left(recs) -> bool:
    if recs[-1][0] == "META" and recs[-1][1].get("left") is True:
        return True
    no = 0
    for rtype, header, _p in reversed(recs):        # no room for that record: Journal.last
        if header.get("end") in ("1", "2"):
            return str(header.get("last")) >= f"{no:06d}"
        if rtype == "SAVE" or "end" in header or header.get("resync"):
            break
        no = max(no, header["no"] if type(header.get("no")) is int else 0)
    return False


def current_journal():
    """The live Journal (or None if none has been opened yet), with every record handed to the helper in it."""
    drain_journal_writer()
    return _J["journal"]


# R079: the records of big steps (a topology change at 1M vertices is about 120 MB to encode and write) are
# encoded and written on a helper thread, in order: once one is waiting, every later record waits behind it.
# Whatever reads, empties, switches or closes the journal waits for the helper first. A crash can lose only the
# newest records still waiting, so the journal recovery reads is always a prefix of what was written.
BIG_RECORD_DEFAULT = 4 << 20     # a step held with this many bytes or more is journaled by the helper
BIG_RECORD = [BIG_RECORD_DEFAULT]
# Up to Blender 5.0 (#481) no helper thread: the engine makes the bytes, the next tick writes them (write_ready).
_JW = {"q": None, "thread": None, "error": None, "jobs": collections.deque()}
_JLOCK = threading.Lock()        # one writer at a time into the journal file


def _writer_loop(q) -> None:
    while True:
        item = q.get()
        try:
            if item is None:
                return
            _write(*item)
        except Exception as e:
            _JW["error"] = e
            runtime.unwritten(e)
        finally:
            q.task_done()


def _writer_queue():
    q = _JW["q"]
    t = _JW["thread"]
    if q is None or t is None or not t.is_alive():
        q = _JW["q"] = queue.Queue()
        t = _JW["thread"] = threading.Thread(target=_writer_loop, args=(q,), name="hindsight-journal", daemon=True)
        t.start()
    return q


def write_ready(wait: bool = False) -> None:
    """Up to Blender 5.0: write the waiting records whose bytes are ready, in order (all of them with wait)."""
    jobs = _JW["jobs"]
    while jobs and (wait or jobs[0][3].done()):
        j, rtype, header, job, fn = jobs.popleft()
        def bytes_of(job=job, fn=fn):
            try:
                return job.result()
            except Exception:
                return fn()
        bytes_of.step = getattr(fn, "step", None)       # _write tries it again when it could not be encoded
        try:
            _write(j, rtype, header, bytes_of)      # notes one that is lost, like any other record (#644)
        except Exception as e:
            _JW["error"] = e
            runtime.unwritten(e)


def drain_journal_writer() -> None:
    """Wait until every record handed to the helper is in the journal (main thread)."""
    write_ready(wait=True)
    q = _JW["q"]
    if q is not None:
        q.join()
    e, _JW["error"] = _JW["error"], None
    if e is not None:
        log.error_once(("journal_writer", str(e)), f"crash-recovery journal error: {e}", e)


def _stop_journal_writer() -> None:
    drain_journal_writer()
    q, t = _JW["q"], _JW["thread"]
    if q is not None and t is not None and t.is_alive():
        q.put(None)
        t.join(timeout=10.0)
    _JW["q"] = _JW["thread"] = None


def _close_journal(remove_untitled: bool = False) -> None:
    drain_journal_writer()
    j = _J["journal"]
    path = _J["path"]
    _J["journal"] = None
    _J["path"] = None
    if j is not None:
        try:
            j.close()
        except Exception as e:
            guard.fail("saving", e, "journal close error")
        if remove_untitled and path == journal_path(""):
            with contextlib.suppress(OSError):
                os.remove(path)
    _let_go()


def _let_go() -> None:
    fd, _J["hold"] = _J["hold"], None
    if fd is not None:
        with contextlib.suppress(OSError):
            os.close(fd)


def _open_journal(blend_path: str, keep: bool = False, discard: bool = False, reg=None, copy_of=None) -> Journal:
    """(Re)open the journal for blend_path, keeping the current one if it is the same file. keep: the
    records are read right after (crash recovery), so opening reads them already (R065). discard: the
    journal starts again right after (no recovery), so what is in it is let go unread (R067). A record another
    living Blender writes is passed over, untouched (#496); so is one with steps of another session, unless it is
    opened to recover them. reg: see _names. copy_of: begin with that record."""
    path = journal_path(blend_path)
    j = _J["journal"]
    if j is not None and not j.closed and _J["path"] == path:
        if keep or discard:
            drain_journal_writer()
        return j
    _close_journal(remove_untitled=True)
    for p in _names(blend_path, reg):
        if blend_path and not keep and not discard and _others_steps(p):
            continue
        # an unsaved session's record is named after this process: nobody else looks for it
        held = journal.hold(p) if blend_path else (None, False)
        if held is None:
            continue
        _J["hold"], _J["sure"] = held
        try:
            if copy_of:
                shutil.copyfile(copy_of, p)
            j = Journal(p, keep=keep, discard=discard)
        except Exception:
            _let_go()
            raise
        _J["journal"] = j
        _J["path"] = path
        return j
    raise OSError(errno.EMFILE, "this file is open in too many Blenders")


def _carry_journal(blend_path: str) -> None:
    """#56: a Save As whose history stayed with the last save. The journal since that save goes with the new
    .blend, so a crash after it brings those steps back; the old .blend's journal is left as it was."""
    j, old, new = _J["journal"], _J["path"], journal_path(blend_path)
    if j is None or j.closed or old == new:
        return
    drain_journal_writer()
    j.flush(fsync=True)
    _close_journal()
    _open_journal(blend_path, copy_of=j.path)
    if old == journal_path(""):
        with contextlib.suppress(OSError):
            os.remove(j.path)


def _current_blend() -> str:
    try:
        return bpy.data.filepath or ""
    except Exception:
        return ""


def _bare_file(path: str):
    """#592: a file saved without any step holds nothing of Hindsight's (D29), so its crash record says what a history
    would: which file it is (size and time), and what each datablock is called in it, to give the ids back by."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    names = {}
    for c in idmap.COLLECTIONS:
        col = getattr(bpy.data, c, ())
        if len(col):                # whole lists, not one datablock at a time: this runs at every save and opening
            try:
                uids = [0] * len(col)
                col.foreach_get("session_uid", uids)
                names[c] = dict(zip(uids, col.keys()))
            except Exception:       # one name that isn't valid UTF-8 is enough: all the others, one at a time
                names[c] = {}
                for idb in col:
                    with contextlib.suppress(Exception):
                        names[c][idb.session_uid] = idb.name
            if len(bpy.data.libraries):         # a linked one can have the name of one of the file's own
                for idb in col:
                    if idb.library is not None:
                        names[c].pop(idb.session_uid, None)
    return {"file": [st.st_size, st.st_mtime_ns], "names": names}


def _named_file(path: str):
    """#607: in a file with a history only what was recorded has an id. The same as _bare_file. Which ids the file holds
    isn't looked up (35 to 60 ms of a save with 10,000 objects): the record names those too. Without it the record has
    no names; the history loads and the save goes on."""
    try:
        at = _bare_file(path)
        if at is not None:
            at["path"] = path
        return at
    except Exception as e:
        log.error_once(("names", str(e)), f"crash-recovery names error: {e}", e)
        return None


def _file_of(at) -> list:
    """[size, time, sample] of the file of _named_file. The sample is read when first asked for (about 10 ms that a save
    doesn't take); it is None when the file has been written again since: then nobody can say what is in it."""
    if len(at["file"]) < 3:
        now = None
        with contextlib.suppress(Exception):
            st = os.stat(at["path"])
            if [st.st_size, st.st_mtime_ns] == at["file"]:
                now = _sample(at["path"])
        at["file"].append(now)
    return at["file"]


def _sample(path: str) -> str:
    """64 pieces of the file, spread over it: another save of the same size and time is told apart, without reading a
    big file whole."""
    h = hashlib.blake2b(digest_size=16)
    with contextlib.suppress(OSError), open(path, "rb") as fh:
        size = os.fstat(fh.fileno()).st_size
        for at in range(0, size, max(65536, size // 64)):
            fh.seek(at)
            h.update(fh.read(65536))
    return h.hexdigest()


def _tell_ids(j: Journal) -> None:
    """Write down which datablocks of the saved file got an id since the last record."""
    at = _J["bare"] or _J["named"]
    new = {u: [c, called[s]] for s, u in idmap.given(not _J["told"]).items()
           for c, called in at["names"].items() if s in called}
    _J["told"] = True
    if new:
        drain_journal_writer()
        j.append("META", {"ids": new, "s": _J["sid"], **({"file": _file_of(at)} if at is _J["named"] else {})})


def _ids_from(recs) -> None:
    """Give the datablocks of the file the ids its crash record knows them by. A file with a history can have been saved
    again without Hindsight, with other names: then nobody can say whose they are (#607)."""
    want = {}
    for _t, header, _p in recs:
        if "ids" not in header or not _J["bare"] and not (
                _J["named"] and _file_of(_J["named"])[2] and persist._same_file(header.get("file"), _J["named"]["file"])):
            continue
        names = {tuple(n): u for u, n in header["ids"].items()
                 if u and type(n) is list and len(n) == 2 and n[0] in idmap.COLLECTIONS and type(n[1]) is str}
        if len(names) != len(header["ids"]):        # the steps would be in the history without their object
            raise ValueError("the crash record's names are damaged")
        want.update(names)
    if len(set(want.values())) != len(want):        # one id for two: nobody can say whose its steps are
        raise ValueError("the crash record's names are damaged")
    for c in {c for c, _name in want}:
        for idb in getattr(bpy.data, c, ()):
            with contextlib.suppress(Exception):        # a name that can't be read costs the others nothing
                u = want.get((c, idb.name)) if idb.library is None else None
                if u is not None:
                    idb[idmap.UID_PROP] = u
                    idmap.note(idb, u)


def _once(op) -> dict:
    """What the steps of one operation found out: looked up once, and named by the first of them only (#646)."""
    if (_J.get("op") or (None,))[0] != (_J["sid"], op):
        _J["op"] = (_J["sid"], op), {"gone": set(), "said": set(), "left": set(), "whole": False}
    return _J["op"][1]


def _leans_on(o, once) -> set:
    """What o's place or shape is made from: the objects and collections that its parent, modifiers, constraints and
    drivers point at, also in their settings and in a node group; of a collection its objects and collections.
    shortcut: not the targets of bones' constraints and shape keys' drivers, when a lost step shows there."""
    if o.session_uid not in once:
        out = once[o.session_uid] = {*getattr(o, "all_objects", ()), getattr(o, "parent", None)} - {None}
        out.update(o.children_recursive if isinstance(o, bpy.types.Collection) else ())
        rows = [*getattr(o, "modifiers", ()), *getattr(o, "constraints", ()),
                *(t for c in getattr(o, "constraints", ()) for t in getattr(c, "targets", ())),
                *(x for n in getattr(o, "nodes", ()) for x in (n, *n.inputs) if x.type in ("GROUP", "OBJECT", "COLLECTION")),
                *(t for f in getattr(getattr(o, "animation_data", None), "drivers", ()) for v in f.driver.variables for t in v.targets)]
        for r in rows:                             # grows: settings in settings
            at = [getattr(r, p.identifier) for p in r.bl_rna.properties if p.type == "POINTER" and p.identifier != "rna_type"]
            for v in (*at, *(r.values() if isinstance(r, bpy.types.NodesModifier) and not hasattr(r, "properties") else ())):
                if isinstance(v, bpy.types.ID):
                    out |= _leans_on(v, once) if isinstance(v, bpy.types.NodeTree) else {v}
                elif isinstance(v, bpy.types.bpy_struct) and v not in rows:
                    rows.append(v)
        out -= {v for v in out if not isinstance(v, (bpy.types.Object, bpy.types.Collection))}
    return once[o.session_uid]


def _called(o, member=False) -> set:
    """What ties call o: its history, and a number for one without an id (not in a collection, there are many)."""
    if isinstance(o, bpy.types.Collection):
        return {f"collection {o.session_uid}"}
    u = runtime.obj_uid(o) or idmap.uid_of(o)
    h = runtime.reg().history_for(u) if u else None
    return ({getattr(h, "uid", u)} if member else {f"object {o.session_uid}", getattr(h, "uid", u)}) - {None}


def _chain(ob, once, said) -> set:
    """What ties call all that ob leans on, also what those lean on; not of those in said, which this adds to."""
    out, todo = set(), [ob]
    for i, o in enumerate(todo):                   # grows
        if i and o.session_uid in said:
            continue
        said.add(o.session_uid)
        for n in _leans_on(o, once):
            todo.append(n)
            out |= _called(n, isinstance(o, bpy.types.Collection))
    return out


def _ended(v, once) -> set:
    """What ties call all that an old value of a modifier, constraint, driver or node group points at."""
    out = set()
    for x in v.values() if isinstance(v, dict) else v if isinstance(v, (list, tuple)) else ():
        out |= _ended(x, once)
    u = v.get("ref") if isinstance(v, dict) else None
    if type(u) is str and u not in once["gone"]:
        if ("old", u) not in once:
            o, kinds = idmap.find(u), (bpy.types.Object, bpy.types.Collection)
            once["old", u] = (_called(o) if isinstance(o, kinds) else set()) | (
                _chain(o, once, set()) if isinstance(o, (*kinds, bpy.types.NodeTree)) else set())
        out |= once["old", u]
    return out


def _tied(uid, op) -> list:
    """What ties a step's objects to others now: all they lean on (what an earlier step of the operation leans on too,
    that one says), data with other users, and the operation if it changed the scene too (#646)."""
    out, once, h = set(), _once(op), runtime.reg().histories.get(uid)
    for m in h.members if h is not None else ():
        ob = idmap.find(m) if m not in once["gone"] else None
        if isinstance(ob, bpy.types.Scene):
            once["whole"] = True                   # an operation's step of the scene comes first
        if not isinstance(ob, bpy.types.Object):
            continue
        if ob.data is not None and ob.data.users > 1:
            out.add(f"data {ob.data.session_uid}")
        out |= _chain(ob, once, once["said"])
    if once["whole"]:
        out.add(f"op {op}")
    return sorted(out)


def _was_tied(step, op) -> list:
    """What the objects of a step that ends a tie (parent, mesh, pointer, deletion) were tied to before it (#646). What
    many steps would say (the deleted, the parents of parents, a mesh's other users) the first says for its operation."""
    reg, once, out, ups, all_ = runtime.reg(), _once(op), set(), set(), set()
    hist = lambda u: getattr(reg.history_for(u), "uid", u)
    for p, v, new in [(p, *v[:2]) for r in (step.records if step else None) or () for p, v in getattr(r, "changes", {}).items()]:
        if p == "collections" or p.startswith("body:"):        # what it left and what it came into; of a scene its tree
            a, b = ({tuple(r) if isinstance(r, (list, tuple)) else (r,) for r in (x.get("collections") if isinstance(x, dict) else x if isinstance(x, (list, tuple)) else ()) or ()}
                    for x in (v, new))
            at = {c.session_uid for r in a ^ b for u in r[::2] if (c := idmap.find(u))} - once["left"]
            out.update(f"collection {n}" for n in at)
            once["left"] |= at if isinstance(v, dict) else set()        # a deletion says it once
        if p.startswith("body:") and isinstance(v, dict):
            once["gone"].add(p[5:])
            all_.add(hist(p[5:]))
            ups.add(v.get("parent"))
        elif p == "parent" and type(v) is str:
            ups.add(v)
        elif p == "data" and type(v) is str and v not in once and (d := idmap.find(v)):
            once[v] = True
            all_.update(hist(u) for ob in bpy.data.objects if ob.data == d and (u := idmap.uid_of(ob)))
        elif p.split(":")[0] in ("mod", "constraints", "anim", "@ng"):
            more = _ended(v, once)
            if len(more) <= 100:
                out |= more
            elif not once["whole"]:                # so many: once for the operation
                all_ |= more
    for u in ups - once["gone"] - {None}:
        out.add(hist(u))
        if (ob := idmap.find(u)) is not None:
            out |= _called(ob)
            while (ob := ob.parent) is not None and ("up", ob.session_uid) not in once:
                once["up", ob.session_uid] = True
                all_ |= _called(ob)
    once["whole"] = once["whole"] or bool(all_)
    return sorted(out | all_)


def _on_journal(rtype, header, payload_fn=None) -> None:
    # Every journal record is something the user just did (a stroke, a jump, a change to a history):
    # the packer's idle recompression keeps off the CPU while they work.
    p = runtime.packer
    if p is not None:
        note = getattr(p, "note_activity", None)
        if note is not None:
            note()
    j = _J["journal"]
    if j is None or j.closed:
        j = _open_journal("" if _J["unsaved"] else _current_blend())
        if _J["bare"] and not j.size():
            _mark_saved(j, _current_blend())
    if _J["bare"] or _J["named"]:
        try:
            _tell_ids(j)
        except Exception as e:          # the step is written all the same, and all names with the next one
            _J["told"] = False
            log.error_once(("names", str(e)), f"crash-recovery names error: {e}", e)
    header = dict(header, s=_J["sid"])
    if _J["from"]:
        header["from"] = _J["from"]             # the session this one went on from, if its "resync" is missing
    if "branch" in header:
        header["members"] = persist.NEWER
    if rtype in ("STEP", "DROP", "RESET", "TRUNC"):
        _J["left"] = True                       # the end of a script that made something is told (_left)
    if rtype in ("STEP", "DROP", "RESET"):
        _J["no"] += 1
        header["no"] = _J["no"]                 # a number left out: that record is missing
    if (h := runtime.reg().histories.get(header.get("hist"))) is not None:
        header["under"] = h.gone                # where its places start in the file (core.persist.replay)
        if rtype in ("STEP", "TRUNC"):
            at = header["at" if rtype == "STEP" else "keep"]
            header["after"] = h.entries[at - 1].seq if at else h.below      # the step it stands on
    if rtype == "STEP":
        try:
            was = _was_tied(payload_fn.step, payload_fn.op)       # first: it says whether the operation is tied
            ties = {"tied": _tied(header["hist"], payload_fn.op), "was": was}
            ties["was"] = sorted(set(was).difference(ties["tied"]))
            header.update({k: v for k, v in ties.items() if v}, op=payload_fn.op)
        except Exception as e:          # the step is written all the same
            _J["op"] = None             # the next step looks again
            header["tied"] = ["data unknown"]       # never free: like a shared mesh, any damage then stops all (as_ever)
            log.error_once(("ties", str(e)), f"crash-recovery ties error: {e}", e)
    q = _JW["q"]
    if getattr(payload_fn, "on_main", False):
        drain_journal_writer()                 # the records stay in order
    elif runtime.NO_THREADS and (_JW["jobs"] or getattr(payload_fn, "size", 0) >= BIG_RECORD[0]):
        job = payload_fn(later=True) if hasattr(payload_fn, "size") else Made(payload_fn() if payload_fn else b"")
        _JW["jobs"].append((j, rtype, header, job, payload_fn))
        return
    elif (q is not None and q.unfinished_tasks) or getattr(payload_fn, "size", 0) >= BIG_RECORD[0]:
        _writer_queue().put((j, rtype, header, payload_fn))       # R079: encoded and written by the helper
        return
    _write(j, rtype, header, payload_fn)


def _write(j: Journal, rtype, header, payload_fn) -> None:
    """One record into the journal. When one is lost (no room on the disk) the next that is written says where: what
    comes after it doesn't follow what was there, and a recovery stops in front of it (core.persist.replay, #644)."""
    from ..core.step import is_wall, step_to_bytes      # local: tests patch core.step.step_to_bytes
    lost = _J["lost"]
    try:
        payload = payload_fn() if payload_fn is not None else b""
        with _JLOCK:
            if j.closed:
                return
            for no, step in list(_J["walls"].items()):      # a step that could not be encoded: now, perhaps
                later = header.get("no", no) - no
                if not later or later & (later - 1):    # 1, 2, 4, 8 ... steps after it: a big one takes its time
                    continue
                try:
                    b = step_to_bytes(step, runtime.JOURNAL_CODEC, 0)
                except Exception:
                    continue
                j.append("META", {"s": header["s"], "whole": no}, b)
                del _J["walls"][no]
            if lost:
                j.append("META", {"s": header["s"], "hist": next(iter(lost)), "members": persist.NEWER})
            j.append(rtype, dict(header, lost=lost) if lost else header, payload)
            if rtype == "STEP" and getattr(payload_fn, "step", None) is not None and is_wall(payload):
                _J["walls"][header["no"]] = payload_fn.step
            j.flush(fsync=False)
    except Exception:
        if rtype in ("STEP", "DROP", "RESET") or "branch" in header or "file_at" in header:
            at = header["at"] if rtype == "STEP" else -2 if "file_at" in header else 10**9 if "branch" in header else -1
            lost[header["hist"]] = min(at, lost.get(header["hist"], at))
        if rtype == "STEP":
            with contextlib.suppress(Exception), _JLOCK:
                j.last(header["no"])            # there may be no next record
        elif header.get("left"):
            with contextlib.suppress(Exception), _JLOCK:
                j.last(_J["no"], 2 if header.get("script") else 1)
        raise
    lost.clear()
    runtime.UNWRITTEN["fails"] = False


def _new_session() -> None:
    """A new id for the records this Blender writes from now on (a file was opened). The journal is
    keyed by the file's path, so the same file open in two Blenders shares one: replay keeps to the
    records of the session that saved or opened it last (core.persist.replay)."""
    _J["sid"], _J["lost"], _J["left"] = uuid.uuid4().hex[:12], {}, False
    _J["walls"] = {}
    _J["no"], _J["from"] = 0, None
    runtime.UNWRITTEN.update(fails=False, why=None)


def _mark_saved(j: Journal, blend_path: str, save_id=None) -> None:
    """Start the journal again at a save point: SAVE names the save of the history it follows
    (``save_id``, as the saved history holds it) and the session writing it."""
    drain_journal_writer()
    header = {"blend": os.path.abspath(blend_path) if blend_path else "", "save_id": save_id or None, "s": _J["sid"], "ties": 1}
    if _J["bare"]:
        header["file"], _J["told"] = [*_J["bare"]["file"], _sample(blend_path)], False
    j.append("SAVE", header)
    j.flush(fsync=True)
    j.room_for_last()
    for h in runtime.reg().all():
        h.gone = h.below = 0        # the file starts with its first step now
    _J["lost"].clear()
    _J["walls"].clear()             # the save tried them again
    _J["no"], _J["from"] = 0, None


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
    default goes on recording), and so are the ones still in use (runtime.ids_in_use: a mode visit, an emptied
    history); any other id is a leftover that nothing refers to, so it is taken off for good."""
    default = getattr(runtime.reg(), "file_default", False)
    used = runtime.ids_in_use()
    out = []
    for c in idmap.COLLECTIONS:
        for idb in getattr(bpy.data, c, ()):
            u = idb.get(idmap.UID_PROP) if idb.library is None else None
            if u is not None:
                if default or u in used:
                    out.append((idb, u))
                else:
                    idmap.unnote(idb)
                del idb[idmap.UID_PROP]
    if not default:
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
    for h in reg.all():
        if h.branch is not None:        # a script saves: the file gets the interrupted session's steps too (#637)
            runtime.branch_in_memory(h)
    return runtime.bridge_paused(list(reg.histories.values()))


@bpy.app.handlers.persistent
@guard.guarded("saving")
def on_save_pre(*args, turning_off=False) -> None:
    if any(p.bytes is None for ps in runtime.reg().parts.values() for p in ps):
        # #127 review 2: a save started from a save handler while Blender's copy of the step parts is the only one.
        # The Text holds this save's build, so the file gets every step as it is; the outer save takes them back
        _NESTED[0] += 1
        return
    if _unread(bpy.data.texts.get(TEXT_NAME), _PAST_IDS) and not has_data():
        on_load_post()          # not read yet, or that failed: now
    runtime.multires.flush()          # a Multires visit that has just ended is a step before the save
    runtime.end_paused(now=True)      # D153: and a Dyntopo visit that paused recording
    if not (runtime._SUSPEND[0] or runtime.stroke_running() or runtime.datarec._operation_running(own=True)):   # half a drag is no step
        try:
            bpy.context.view_layer.update()     # Ctrl+S in the moment a stroke ends: its update hasn't come yet
            runtime.put_back_now()              # #619: the right mesh, when the timer hasn't put it back yet
            runtime.datarec.keep_shown()        # #1018: what Blender's undo showed: the file holds the scene it's in
            runtime.commit_waiting()
        except Exception as e:
            guard.fail("saving", e, "could not record the last change before saving")
    runtime.drop_unused_uids()
    drop_default_settings()
    _FALLBACK["kept"] = False
    _MOVED_IN["folder"] = False
    if not _writes_anything(_handler_path(args)):
        _UNSAVED[:] = _default_ids_off()
        return
    reg = runtime.reg()
    if _unread(text := bpy.data.texts.get(TEXT_NAME), _PAST_IDS):      # still not read, whatever the reason: it stays in the file
        key = next(k for k in (PARTS_PROP, DATA_PROP, DATA_BIN_PROP) if k in text)
        to = UNREADABLE_PARTS_PROP if key == PARTS_PROP else UNREADABLE_PROP
        text.pop(to, None)
        text[to] = text.pop(key)
        _warn_once(UNREADABLE_EMBED_TEXT, "ERROR")
    try:
        _bridge_paused(reg)
    except Exception as e:
        guard.fail("saving", e, "could not record changes made while recording was paused")
    # Every save is a new state of the history: its id goes into the saved history, the .blend and the
    # SAVE record that starts the crash journal again, so recovery never replays a journal onto
    # another save of the file (core.persist.journal_belongs)
    _PAST_IDS.add(getattr(reg, "save_id", None))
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
        _hold_unused(text)
        if not _PROTECT["embed"]:          # else: history from a newer Hindsight, kept exactly as it was
            # Format 5 (dev/FORMAT5_LAYOUT.md): the stub, and the parts, which on_save_post takes back. Anything
            # that can go wrong in building them happens here, before the stored copy is touched.
            from . import paths
            reg.files_out = paths.for_file(reg, _handler_path(args))
            index, parts = persist.registry_to_format5(reg, _codec())
            runtime.load_notes[:] = [x for x in runtime.load_notes if not x[1].startswith(NOT_ENCODED_TEXT.split("{")[0])]
            if persist.NOT_ENCODED:     # said by every save that leaves one out
                names = [(n or "").encode("utf-8", "replace").decode() for n, _why in persist.NOT_ENCODED]
                _note("ERROR", NOT_ENCODED_TEXT.format(", ".join(dict.fromkeys(names))))
                for n, why in persist.NOT_ENCODED:
                    log.error_once(("not encoded", n, why), f"save: step {n!r} could not be encoded: {why}")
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
        text[SAVED_IN_PROP] = bpy.app.version[0]
        old = None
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


_READ = weakref.WeakSet()       # the recorded steps _hold_unused has read (a step never changes)
_NAMED: dict = {}               # an id in them: one step it is in, not all (a list can name every object in every step)
READ_S = 0.004                  # how long a save may read steps for this; the next one reads on


def _hold_unused(text) -> None:
    """Blender leaves data without a user out of a save, also what an object the slider can bring back uses: the Text
    uses it while the file is written. Not meshes and volumes: the record holds them whole (and Blender would write a
    volume's empty file path as another one, #816)."""
    if _PROTECT["embed"]:
        return
    try:
        text.pop(KEPT_PROP, None)
        colls = {*idmap.COLLECTIONS, "grease_pencils_v3"} - {"objects", "scenes", "shape_keys", "meshes", "volumes"}
        left = {u: d for c in colls for d in getattr(bpy.data, c, ())
                if not d.users and not d.name.startswith(idmap.HELD)        # (set aside: its step makes it anew)
                and (u := idmap.uid_of(d) if d.library is None else getattr(d, "is_linked_packed", False) and idmap.ref_of(d))
                and idmap.find(u) == d}         # not a copy with its id. Linked data: only what is packed (Blender 5), its file can't go missing
        steps = [e for h in runtime.reg().all() for e in reversed(h.entries)] if left else []
        live = set(steps)
        if any(u in _NAMED and _NAMED[u]() not in live for u in left):      # that step is gone: another may name it
            _READ.clear()
            _NAMED.clear()
        extra = left.keys() - _NAMED.keys()     # what no step read so far names
        unread = [e for e in steps if e not in _READ] if extra else ()
        stop = time.perf_counter() + READ_S     # (after that: a slow computer reads on at every save too)
        for e in unread:
            if not extra:
                break
            try:
                ids = ids_in(e) if time.perf_counter() < stop else None
            except Exception:
                ids = None
            if ids is None:         # a step not read (yet) may name any of them
                extra = ()
                break
            _READ.add(e)
            _NAMED.update(dict.fromkeys(ids, weakref.ref(e)))       # the oldest one: a change made further back takes the newest
            extra -= ids
        need = {u: d for u, d in left.items() if u not in extra}
        if need:
            text[KEPT_PROP] = {str(i): d for i, d in enumerate(need.values())}      # (a name takes 63 characters, a path more)
        runtime.reg().saved[runtime.UNUSED_KEY] = sorted(left)
    except Exception as e:
        guard.fail("saving", e, "could not keep the data of objects the slider can bring back")


_STORED = (DATA_PROP, DATA_BIN_PROP, SAVE_ID_PROP, PARTS_PROP)      # what a save replaces on the Text
OWN_PROPS = (*_STORED, KEPT_PROP, SIDECAR_PROP, SAVED_IN_PROP, UNREADABLE_PROP, UNREADABLE_PARTS_PROP)        # all Hindsight keeps on it


def _drop_second_copies(imported=None) -> None:
    from . import cleanup
    try:
        cleanup.drop_second_copies(imported)
    except Exception as e:
        log.error_once(("second_copies", str(e)), f"could not remove Blender 5's second copy of the history: {e}", e)


def _may_be_older_copy(text, blender, saved_by) -> bool:
    """Blender 4.5 opens a file Blender 5 saved, and the history in it wasn't written there by a build that calls
    drop_second_copies: what 4.5 found can be the copy from before Blender 5."""
    wrote = text.get(SAVED_IN_PROP) if text is not None else None
    return (blender < (5, 0, 0) <= saved_by and text is not None and _holds_history(text)
            and not (isinstance(wrote, (int, float)) and wrote >= 5))


def _holds_history(text) -> bool:
    """The Text holds a saved history: format 5's parts, or a format 1 to 4 history (not format 5's stub)."""
    return (PARTS_PROP in text or DATA_BIN_PROP in text
            or (DATA_PROP in text and text[DATA_PROP] != persist.STUB))


_PAST_IDS: set = set()      # this session's earlier save ids: Ctrl+Z brings back a Text of when Hindsight was off


def _unread(text, past=()) -> bool:
    """The Text holds a history that isn't in this session (one Hindsight put there has the session's save id)."""
    if text is None or _PROTECT["embed"] or not _holds_history(text):
        return False
    g, sid = text.get(PARTS_PROP) or {}, None
    with contextlib.suppress(Exception):
        sid = (persist.index_doc(g.get("index"), g.get("index_copy")) or {}).get("save_id")
    return sid not in past and (not sid or sid != getattr(runtime.reg(), "save_id", None))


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
    if text is not None:
        text.pop(KEPT_PROP, None)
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
    current = _current_blend()
    if not path or not _writes_anything(path):
        _take_parts_back()
        if path and (not current or _same_path(path, current)):
            _saved_bare(path)
        return
    kept = _FALLBACK["kept"]
    _FALLBACK["kept"] = False
    from . import paths
    if not kept:
        paths.note(runtime.reg(), path)
    if current and not _same_path(path, current):
        _take_parts_back()
        return   # "Save Copy": the session file itself did not change
    _folder_message(path)
    _end_beside(path)
    reg = runtime.reg()
    if isinstance(reg.files_out, dict) and (ids := {t: q for t, q in reg.files_out.items() if str(q).startswith("bpy.data.")}):
        paths.opened(reg, ids)              # saved into another folder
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
        _close_journal()
        _J["unsaved"] = True
        _take_parts_back()
        return
    # The journal starts again first (dev/FORMAT5_JOURNAL.md): the file on disk and the journal name different
    # saves only between Blender putting the file in place and this handler
    _J["unsaved"], _J["bare"], _J["named"], _J["told"] = False, None, _named_file(path), False
    try:
        if _J["path"] != journal_path(path):
            _left()                  # Save As: the file before it was not left by a crash
        j = _open_journal(path)
        drain_journal_writer()
        j.truncate(0)            # everything before this point is in the saved file
        _mark_saved(j, path, getattr(runtime.reg(), "save_id", None))
    except Exception as e:
        guard.fail("saving", e, "journal error on save")
    _take_parts_back()
    _drop_save_notes()                 # the history is stored: an earlier save's failure no longer holds
    if _MOVED_IN["folder"] and os.path.isdir(persist.sidecar_dir(path)):
        _note("INFO", MOVED_IN_TEXT.format(folder=os.path.basename(persist.sidecar_dir(path))))
    _MOVED_IN["folder"] = False


def _saved_bare(path) -> None:
    """The file was saved without any step: the journal starts again at this save, under this file's name. One that
    isn't open yet waits for the first step (D29)."""
    _end_beside(path)
    _J["unsaved"], _J["bare"], _J["named"] = False, _bare_file(path), None
    j = _J["journal"]
    if j is None or j.closed:
        return
    if _J["path"] != journal_path(path):
        _left()                  # Save As: the file before it was not left by a crash
        _close_journal(remove_untitled=True)
        return
    drain_journal_writer()
    j.truncate(0)
    _mark_saved(j, path)


@bpy.app.handlers.persistent
@guard.guarded("saving")
def on_save_post_fail(*args) -> None:
    if _NESTED[0]:
        _NESTED[0] -= 1
        return
    # Blender couldn't write the file: the .blend on disk is as it was and its crash journal stays with it
    _FALLBACK["kept"] = False
    _take_parts_back()


def _read_record(path) -> list:
    if not os.path.isfile(path):
        return []
    return journal.headers(path, payloads=True)


def _pick_record(path, reg, older_here, older_there) -> None:
    """#451: Blender 4.5 can read an older save in a .blend than Blender 5 does (older_there; older_here: it just did),
    so a .blend can have two crash journals: its own, and the one beside it. The session goes on with the one that holds
    steps of the save it read. The other one stays only while the other Blender can still bring its steps back."""
    own, beside = journal_path(path, False), journal_path(path, True)
    rid = getattr(reg, "save_id", None)
    if not older_there:     # saved since: Blender 4.5 won't look for what its further windows left there either
        for p in glob.glob(glob.escape(beside[:-4]) + "-*.hsj"):
            if "-damaged-" in os.path.basename(p):
                continue                # kept as it is (Journal.truncate)
            recs = [] if journal.held(p) else _look(p)
            if _made_since_save(recs, rid):
                if not persist.journal_belongs(reg, recs):
                    _warn_once(OTHER_SAVE_45_TEXT)
                _set_aside(path, p)
    if not older_here and not os.path.isfile(beside):
        return
    # another Blender's (#496), or not there now: not read, moved or emptied
    alive = [r for r in (own, beside) if journal.held(r) or not os.path.isfile(r)]

    def look(record) -> tuple:
        recs = [] if record in alive else _read_record(record)
        made = _made_since_save(recs, rid)
        of_this_save = any(r[0] == "SAVE" for r in recs) and persist.journal_belongs(reg, recs)
        return len(made) if of_this_save else -1, made        # -1: another save's
    (here, left), (here_beside, left_beside) = look(own), look(beside)
    use_beside = here_beside > max(here, 0) or (older_here and here < 0)
    _J["beside"] = path if use_beside else None
    used = left_beside if use_beside else left
    other, of_other, left = (own, here, left) if use_beside else (beside, here_beside, left_beside)
    if older_there and use_beside == older_here and of_other < 0:
        if older_here and left:
            _note("WARNING", LEFT_IN_5_TEXT)
        return
    if other in alive:
        return
    if left and (of_other < 0 or left != used[:len(left)]):       # else the record in use holds them too
        _warn_once(TWO_LEFT_TEXT if of_other >= 0 else OTHER_SAVE_TEXT if use_beside else OTHER_SAVE_45_TEXT)
        _set_aside(path, other)
    elif use_beside:
        Journal(own, discard=True).close()          # emptied, not removed: another Blender may have it open
    else:
        with contextlib.suppress(FileNotFoundError):
            os.remove(beside)


def _end_beside(path) -> None:
    """A save while the session journals beside the file's journal: from here on the file's own is used again. Saved
    over that file, the steps in its journal belong to the save before: they are kept, and the user is told."""
    if not _J["beside"]:
        return
    runtime.load_notes[:] = [n for n in runtime.load_notes if n[1] != LEFT_IN_5_TEXT]
    own, j = journal_path(path), _J["journal"]
    if not _same_path(_J["beside"], path):
        _J["beside"] = None
        return              # a Save As: the first file and its journal are as they were
    kept, theirs = False, journal_path(path, False)
    try:
        if (j is None or j.closed) and os.path.isfile(own):
            _open_journal(path)                 # turned off and on since: its record goes with the file all the same
        _J["beside"] = None
        kept = not journal.held(theirs)
        with contextlib.suppress(OSError):      # one that can't be read is kept too
            kept = kept and bool(_made_since_save(_read_record(theirs)))
        if kept:
            _set_aside(path, theirs)
        _carry_journal(path)
        if not _others_steps(own):              # steps that didn't come back when the file was opened
            with contextlib.suppress(FileNotFoundError):
                os.remove(own)
    except Exception as e:
        guard.fail("saving", e, "journal error on save")
    if kept:
        _note("WARNING", KEPT_FROM_5_TEXT)


def _drop_save_notes() -> None:
    moved = MOVED_IN_TEXT.split("{")[0]          # shown once, after the save that moved the history in
    runtime.load_notes[:] = [n for n in runtime.load_notes if n[1] not in _SAVE_NOTES and not n[1].startswith(moved)
                             and runtime.SAVE_TO_KEEP not in n[1]]


def _folder_message(path) -> None:
    """The sidebar message while the .blend points at a history folder that isn't next to it (#8 review)."""
    missing = _PROTECT["sidecar"] and persist.sidecar_missing(path, True)
    runtime.missing_message[0] = (MISSING_TEXT.format(folder=os.path.basename(persist.sidecar_dir(path)))
                                  if missing else None)


def _left() -> None:
    """#496: the person leaves this file (another one, Revert, Blender closes): not saving was their choice, no crash.
    A script in the background that only read a crashed file says nothing: its steps wait for the next window; and what
    one made ends with it, not what that crash left (core.persist.replay, #637)."""
    if bpy.app.background and not _J["left"] and any(h.waits for h in runtime._REG.all()):
        return
    if _J["journal"] is not None and not _J["journal"].closed:
        runtime._journal("META", {"left": True, "script": True} if bpy.app.background else {"left": True})


@bpy.app.handlers.persistent
@guard.guarded("loading")
def on_load_pre(*args) -> None:
    _left()
    _close_journal(remove_untitled=True)
    runtime.missing_message[0] = None
    runtime.load_notes.clear()
    _PROTECT["sidecar"] = _PROTECT["embed"] = False


def _note(sev, text):
    runtime.load_notes.append((sev, text))
    (runtime.log.warn if sev != "INFO" else runtime.log.info)(text)


def _warn_once(text, sev="WARNING") -> None:
    if (sev, text) not in runtime.load_notes:
        _note(sev, text)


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
        _UNLISTED[0] = any(hasattr(g, "keys") and g.keys() for g in group.values())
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
        _PAST_IDS.add(None)     # formats 1 to 4 have no save id: Ctrl+Z may bring this one back, it is read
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
                if m in folder.unnoted:
                    reg.unnoted[m] = folder.unnoted[m]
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


def _take_branches(reg, steps: dict) -> set:
    """#637: the last session went back past the saved state and went on from there: the mesh goes back through the
    file's steps to that place, and what the session made there replaces them, as it did then. In the background the scene
    stays as it was saved and they wait (#496). Returns the steps left out: the mesh can't go back (not there, or changed
    without Hindsight: more than its `steps` now)."""
    from . import datarec
    left, reg.replay_report, reg.replay_back = set(), {"stopped": {}}, set()
    for h in reg.all():
        if h.branch is None:
            continue
        go = len(h.entries) == steps.get(h.uid)
        at, entries, _mt, _unknown = branch = h.branch
        if go and bpy.app.background:
            h.waits = next(iter(entries[at:]), True)        # its first step; True: the branch only cut steps off
            continue
        h.branch = None
        try:
            datarec.LOADING[0] = True       # Blender's undo starts after the load handlers, from what is there then
            if go:
                runtime._goto_history(h, at, True)
        except Exception as e:
            guard.fail("loading", e, "could not go back to where the interrupted session went on")
        finally:
            datarec.LOADING[0] = False
        if go and h.cursor == at:
            h.branch = branch
            h.take_branch()
            runtime._journal("META", {"hist": h.uid, "branch": True})
        elif new := {e.seq for e in entries} - {e.seq for e in h.entries}:       # none: it only cut, and the file's steps are all there
            left |= new
            reg.replay_report["stopped"][h.uid] = len(new)
            reg.replay_back.add(h.uid)
    _report_replay(reg)
    return left


def _report_replay(reg) -> None:
    """Sidebar notes for steps crash recovery had to leave out (persist.replay says which)."""
    report = getattr(reg, "replay_report", None) or {}
    for uid, n in [*report.get("stopped", {}).items(), *((u, None) for u in report.get("damaged", ()))]:
        h = reg.histories.get(uid)
        obj = None
        for m in (h.members if h is not None else []):
            ob = runtime.find_object(m)
            if ob is not None:
                obj = ob.name
                break
        if n is None:
            _note("WARNING", (CRASH_DAMAGED_TEXT if obj else CRASH_SOME_TEXT).format(obj=obj, folder=journal_dir()))
            continue
        why = WENT_BACK_TEXT.format(They="It was" if n == 1 else "They were") if uid in getattr(reg, "replay_back", ()) else ""
        _note("WARNING", LEFT_OUT_TEXT.format(n=n, s="" if n == 1 else "s", obj=obj or "an object", why=why))


def _tell_elsewhere(n: int, after: bool) -> None:
    """Once, now, and no note in the tab: it is no longer true once the other Blender closes the file. after: another
    message is in the status bar for 15 seconds. Opening another file ends the wait."""
    text = ELSEWHERE_TEXT.format(n=n, s="" if n == 1 else "s", them="it" if n == 1 else "them")
    runtime.log.info(text)
    from .selfcheck import flash_status
    bpy.app.timers.register(lambda: flash_status(text, 15.0), first_interval=16.0 if after else 0.0)


def _since_save(recs, save_id=None) -> list:
    """The records after the last SAVE (all of them without one), or after the last marker that the parts of save
    `save_id` hold every step before it (#124: put on the Text when Hindsight was turned off); resync, parts and
    left markers left out."""
    start = 0
    for i, r in enumerate(recs):
        if r[0] == "SAVE" or (save_id and r[0] == "META" and r[1].get("parts") == save_id):
            start = i + 1
    return [r for r in recs[start:]
            if not (r[0] == "META" and not r[1].get("hist")
                    and (r[1].get("resync") or r[1].get("parts") or r[1].get("left") or r[1].get("ids") or "last" in r[1]))]


def _made_since_save(recs, save_id=None) -> list:
    """The steps somebody made, to pick a record or to warn that work is lost: _since_save without what opening the file recorded by itself, a change made
    without Hindsight (runtime.check_outside_changes ends with META "saved"). The next opening finds that again."""
    out, opened = [], 0
    for r in recs:
        out.append(r)
        if r[0] in ("SAVE", "DAMAGED") or (r[0] == "META" and r[1].get("resync")):     # it may have been either
            opened = len(out)
        elif r[0] == "META" and "saved" in r[1]:
            del out[opened:]
    return _since_save(out, save_id) or [r for r in recs if r[0] == "DAMAGED"]      # damage is never "no steps"


@guard.guarded("loading")
def _offer_idle_work() -> None:
    """Steps from older files and steps saved in the quick form get re-packed when idle."""
    if runtime.packer is not None:
        runtime.packer.queue_recompress(e for h in runtime.reg().all() for e in h.entries)


@bpy.app.handlers.persistent
@guard.guarded("loading")
def on_load_post(*args) -> None:
    runtime.read_first = None
    _PAST_IDS.clear()
    _new_session()
    _J["unsaved"], _J["beside"], _J["bare"], _J["named"], _J["told"] = False, None, None, None, False
    runtime.set_registry(Registry())
    runtime.missing_message[0] = None
    _drop_second_copies()
    path = _current_blend()
    text = bpy.data.texts.get(TEXT_NAME)
    if path and text is None:
        if _same_path(_handler_path(args), path):
            _J["bare"] = _bare_file(path)
        if not _J["bare"]:
            # Blender's autosave of the file: later than the save its crash record goes with. Or nobody can say now
            # which save this is
            _J["unsaved"] = True
            if any(os.path.isfile(p) for p in _names(path)):
                _note(*(("ERROR", NOT_NOW_TEXT) if _same_path(_handler_path(args), path) else ("WARNING", NO_PARTS_TEXT)))
    elif path and _same_path(_handler_path(args), path):
        _J["named"] = _named_file(path)
    by_v2 = text is not None and (PARTS_PROP in text or SAVE_ID_PROP in text)     # read before the parts go
    older_copy = _may_be_older_copy(text, bpy.app.version, tuple(bpy.data.version))
    older_there = older_copy or _may_be_older_copy(text, (4,), tuple(bpy.data.version))      # when Blender 4.5 opens it
    _UNLISTED[0] = False
    reg = _load_registry(path, text)
    if text is not None and not _PROTECT["embed"]:
        text.pop(KEPT_PROP, None)
    if older_copy:
        _note("WARNING", NEWER_SEEN_TEXT if _UNLISTED[0] else OLDER_COPY_TEXT)
    if _J["bare"] and _recovery() == "INTERRUPTED":
        bare = Registry()
        bare.file = _J["bare"]["file"]
        if any(os.path.isfile(p) for p in _names(path, bare)):
            bare.file = [*bare.file, _sample(path)]
            reg = bare              # #592: nothing saved to put the steps on, and a crash record to look at

    # The folder's history wasn't read: none came from the .blend, or the .blend's was saved by this build while
    # the folder was missing (format 5's parts, or a main-branch build's save id: a beta 2 file saved both ways
    # holds the folder's own copy, and neither). Saving keeps pointing at the folder until it is back (#8 review).
    if (path and text is not None and text.get(SIDECAR_PROP) and (reg is None or by_v2)
            and persist.sidecar_missing(path, True)):
        _PROTECT["sidecar"] = True
    _folder_message(path)

    recover = reg is not None and bool(path) and _recovery() == "INTERRUPTED"
    # #57: a saved history that isn't in what was opened (Blender's autosave holds no copy of it, the folder is
    # missing) or can't be read now leaves the journal of that save alone, for when the .blend itself is opened;
    # replay skips this session's records
    held_elsewhere = reg is None and text is not None
    if path and (older_copy or not (held_elsewhere or _J["unsaved"])):
        try:
            _pick_record(path, reg, older_copy, older_there)
        except Exception as e:
            _J["beside"] = path if older_copy else None         # not read, so not emptied either
            _warn_once(NOT_NOW_TEXT, "ERROR")
            guard.fail("loading", e, "could not read the journal")
    j = failed = None
    # D29: a file without history gets no journal until something is recorded (opened on the first
    # step); one with history, or with a journal left by an interrupted session, gets it now
    if not _J["unsaved"] and (reg is not None or (not held_elsewhere and os.path.isfile(journal_path(path)))):
        try:
            # without recovery the journal is emptied below in any case (not kept): R067 lets it go now
            j = _open_journal(path, keep=recover, discard=not recover, reg=reg if recover else None)
        except Exception as e:
            failed = e
            guard.fail("loading", e, "could not open the journal")
    else:
        _close_journal(remove_untitled=True)

    back = set()          # steps brought back from the journal (#496)
    branch, on_it = False, set()      # a crash left a branch, however scripts ended after it (#637); its steps among `back`
    crashed = None        # False: the person left the file without saving; None: nobody can say (journal.hold)
    kept = False          # the journal goes on (recovered from it); otherwise it starts again here
    elsewhere = 0         # unsaved steps in another Blender that has the file open
    if reg is not None:
        if recover and j is not None:
            try:
                drain_journal_writer()
                recs = j.read()
                if j.cut:
                    _note("WARNING", CUT_TEXT.format("at least one unsaved step is" if j.cut == "STEP" else "unsaved steps may be"))
                    j.cut = ""
                hurt = persist.damage_seen(recs)            # and replay finds the steps nobody can read
                with contextlib.suppress(Exception):        # only messages: the steps here come back without them
                    elsewhere = _unsaved_elsewhere(path, reg)
                    # set aside (by an older Hindsight that couldn't read it, too), and a later session of this save goes first;
                    # with "had" this version brought that one back before, and said so
                    if not any("had" in r[1] for r in recs) and any("-kept" in os.path.basename(p) and p != j.path
                                                                    and not journal.held(p) for p in _names(path, reg)):
                        _warn_once(TWO_LEFT_TEXT)
                if any(r[0] in ("SAVE", "DAMAGED") for r in recs) and persist.journal_belongs(reg, recs):
                    _ids_from(recs)
                    had = {e.seq for h in reg.all() for e in h.entries}
                    persist.replay(reg, recs)
                    hurt = j._hurt = reg.replay_hurt        # Journal.truncate keeps such a record
                    crashed = False if _was_left(recs) else True if _J["sure"] and recs[-1][0] != "DAMAGED" else None
                    branch = any(h.branch for h in reg.all())
                    on_it = {e.seq for h in reg.all() if h.branch for e in h.branch[1]} - had
                    back = {e.seq for h in reg.all() for e in h.entries} - had | on_it
                    # This session goes on from the recovered state and owns the journal from here:
                    # a second recovery starts again at this record.
                    _J["from"] = [getattr(reg, "journal_owner", None), getattr(reg, "save_id", None)]     # not after another save
                    j.append("META", {"resync": True, "s": _J["sid"], "had": getattr(reg, "journal_no", 0), "ties": 1,
                                      **({"damaged": hurt} if hurt else {})})
                    j.flush(fsync=False)
                    kept = True
                    j.room_for_last()
                    _report_replay(reg)
                elif hurt and not any(r[0] == "SAVE" for r in recs):
                    _note("WARNING", CRASH_UNREAD_TEXT.format(folder=journal_dir()))    # whose steps, nobody can say
                elif any(r[0] not in ("CURSOR", "META") for r in _made_since_save(recs, getattr(reg, "save_id", None))):
                    _warn_once(OTHER_SAVE_45_TEXT if _J["beside"] else OTHER_SAVE_TEXT)
                    j = _start_new(path, j)
            except Exception as e:
                guard.fail("loading", e, "crash recovery failed")
                if not kept:
                    failed, back = e, set()
                    _new_session()                  # its "resync" may be written: the steps in it are not this session's
                    record, j = j, None             # #581: never emptied with steps in it
                    with contextlib.suppress(Exception):
                        j = _start_new(path, record) if _others_steps(record.path) else record
                    if j is None:
                        _close_journal()            # nobody can say: the next step opens another
                    # replay may have changed part of the history before it failed: start again
                    # from the file alone
                    notes = list(runtime.load_notes)
                    with contextlib.suppress(Exception):
                        _keep_last_saved(text)       # format 5's parts went from Blender as they were read
                    file = getattr(reg, "file", None)
                    reg = _load_registry(path, text) or Registry()
                    reg.file = file         # a file without a history: _not_back knows its records by this (#607)
                    runtime.load_notes[:] = notes
        if recover and failed is not None:
            with contextlib.suppress(Exception):
                _not_back(path, reg, failed)

    if j is not None and not kept:
        # A fresh session (Last saved, nothing to recover, or a journal of another save). When the
        # journal was recovered from it is kept with the records since the last real save: the .blend
        # on disk still matches that save, so a second interruption must recover them again. Either
        # way this comes before the check for changes made without Hindsight, whose records the
        # next recovery needs (D82, D83).
        try:
            drain_journal_writer()
            j.truncate(0)
            _mark_saved(j, path, getattr(reg, "save_id", None) if reg is not None else None)
        except Exception as e:
            guard.fail("loading", e, "journal error on load")

    lost = []
    if reg is not None:
        with contextlib.suppress(Exception):
            p = getattr(bpy.context.scene, "hindsight", None)
            if p is not None:
                if hasattr(p, "use_global"):
                    reg.use_global = bool(p.use_global)
                if hasattr(p, "preserve_modes"):
                    reg.preserve_modes = bool(p.preserve_modes)
        runtime.set_registry(reg)
        from . import paths
        paths.opened(reg, reg.files)
        if reg.whole_paths or back:         # (a crash journal can be an older Hindsight's)
            paths.clean_old(reg)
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
            back -= runtime.say_nowhere(back)
        except Exception as e:
            log.error_once(("nowhere", str(e)), f"could not tell which steps can't be shown: {e}", e)
        seen = len(runtime.load_notes)
        steps = {h.uid: len(h.entries) for h in reg.all()}
        try:
            runtime.check_outside_changes(getattr(reg, "saved", None))       # D46
        except Exception as e:
            guard.fail("loading", e, "could not compare the file with its history")
        back -= _take_branches(reg, steps)
        if back and bpy.app.background:
            runtime.keep_recovered(back)
        elif back and crashed:
            runtime.show_recovered(back)
        elif back:
            if crashed is False and on_it & back:       # what the script made itself stays ahead
                runtime.show_recovered(on_it & back)
                back -= on_it
            if back:
                runtime.say_left(back, crashed is None)
        lost = [t for sev, t in runtime.load_notes[seen:] if sev == "WARNING"]      # steps out of reach from now on
        if not bpy.app.timers.is_registered(_offer_idle_work):
            # not here: up to Blender 5.0 (Python 3.11) a thread woken while a script's operator still opens the
            # file can crash Blender, which takes that thread's hold on Python for its own (#448)
            bpy.app.timers.register(_offer_idle_work, first_interval=0.0, persistent=True)
    try:
        from . import datarec
        if reg is not None or text is None:     # a history that didn't load may hold "switched off" (#61)
            datarec.record_file_default()
    except Exception as e:
        guard.fail("loading", e, "could not switch on Everything in this file")
    if crashed is False and (bpy.app.background or not branch):        # opening the file doesn't change how it was left, however this Blender ends (#637)
        _J["left"] = True
        _left()

    runtime.tag_redraw_all()
    problems = ([runtime.missing_message[0]] if runtime.missing_message[0] else []) + [
        t for sev, t in runtime.load_notes if sev == "ERROR" or t.startswith(OTHER_SAVE_TEXT)] + lost
    if problems:
        more = f" ({len(problems) - 1} more in Undo History)" if len(problems) > 1 else ""
        with contextlib.suppress(Exception):
            from .selfcheck import flash_status
            flash_status("Hindsight: " + problems[0] + more, 15.0)
    if elsewhere:
        _tell_elsewhere(elsewhere, bool(problems or back))


@bpy.app.handlers.persistent
@guard.guarded("loading")
def on_import_post(context, *_a) -> None:
    _drop_second_copies([item.id for item in context.import_items if item.id is not None])


# ----------------------------------------------------------------------------- register
_HANDLERS = (
    ("save_pre", on_save_pre), ("save_post", on_save_post), ("save_post_fail", on_save_post_fail),
    ("load_pre", on_load_pre), ("load_post", on_load_post), ("save_post_fail", _default_ids_back),
    *([("blend_import_post", on_import_post)] if bpy.app.version >= (5, 0, 0) else []),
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
    if not hasattr(bpy.data, "texts"):      # closed in every register() of an installed add-on, also after an update (#396)
        runtime.read_first = register       # before the first step, at the next event at the latest
        bpy.app.timers.register(lambda: runtime.read_first and runtime.read_first(), first_interval=0)
        return
    runtime.read_first = None
    with contextlib.suppress(AttributeError):
        text = bpy.data.texts.get(TEXT_NAME)
        if not _OFF_IN[0] & {s.session_uid for s in bpy.data.scenes}:
            # #125: another file was opened while Hindsight was off (no load handler ran), or it was never on:
            # the session is that file's, never what is left of the one turned off in
            on_load_post()
        elif text is not None and PARTS_PROP in text and not _PROTECT["embed"]:
            if not _unread(text):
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
        if bpy.data.texts.get(TEXT_NAME) is not None or has_data():     # also steps no save has written yet
            on_save_pre(turning_off=True)
            j, sid = _J["journal"], getattr(runtime.reg(), "save_id", None)
            if j is not None and not j.closed and sid:
                runtime._journal("META", {"parts": sid})      # the parts of save `sid` hold every step journaled so far
    runtime.read_first = None
    _left()
    _stop_journal_writer()
    for name, fn in _HANDLERS:
        hl = getattr(bpy.app.handlers, name)
        while fn in hl:
            hl.remove(fn)
    if runtime.journal_hook is _on_journal:
        runtime.journal_hook = None
    _close_journal(remove_untitled=True)
