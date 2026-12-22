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

import contextlib
import binascii
import hashlib
import os
import queue
import shutil
import struct
import tempfile
import threading
import uuid

import bpy

from ..core import persist
from ..core.journal import Journal
from ..core.registry import Registry
from ..core.types import SETTINGS
from . import guard, idmap, log, runtime

TEXT_NAME = ".hindsight_history"
DATA_PROP = "hindsight_data"            # base64 text: earlier builds (read; never written since R061)
DATA_BIN_PROP = "hindsight_data_bin"    # R061: the registry's bytes as they are (no base64)
SIDECAR_PROP = "sidecar"
PARTS_PROP = "hindsight_parts"          # format 5: the index part and the step parts (dev/FORMAT5_LAYOUT.md)
UNREADABLE_PARTS_PROP = "hindsight_parts_unreadable"
MISSING_TEXT = ("History folder missing. Put '{folder}' back next to the .blend and open the file again to see "
                "its history.")
NEWER_TEXT = ("This history was saved by a newer Hindsight (format {found}). Update Hindsight to see it. It is "
              "left untouched until then.")
UNREADABLE_TEXT = ("The saved history could not be read, so it was not loaded. Your .blend is fine. The "
                   "unreadable copy was kept as '{name}'.")
UNREADABLE_EMBED_TEXT = ("The history stored in this .blend could not be read, so it was not loaded. It is kept "
                         "in the file in case it can be recovered.")
LOST_PROP = "hindsight_file_unreadable"     # the blocks of a damaged file that held the history, as they were on disk
LOST_TEXT = "This file held a history, but the file is damaged and the history could not be read"
LOST_KEPT = ". What is left of it is kept in the file"
UNLINKED_TEXT = ("{n} saved histor{y} no object in this file any more, as the file is damaged. {they} kept in the "
                 "file")
DAMAGED_TEXT = "{lost} damaged step{s} of '{obj}' could not be loaded. Steps kept from before the damage: {kept}."
DAMAGED_PART_TEXT = ("{lost} step{s} of '{obj}' could not be kept because part of its history is damaged. Steps "
                     "kept, next to where it was saved: {kept}.")
DAMAGED_ALL_TEXT = ("The history of '{obj}' is damaged before the step it was saved at, so none of it could be "
                    "kept ({lost} step{s}). '{obj}' itself is as you saved it.")
UNKNOWN_TEXT = ("{n} step{s} of '{obj}' {were} saved by a newer Hindsight, so {they} kept untouched. Update "
                "Hindsight to go back past {them}.")
HELD_TEXT = " Until then '{obj}' isn't recorded, as recording would delete {them}."
LEFT_OUT_TEXT = ("{n} step{s} of '{obj}' from the interrupted session could not be brought back. They were made "
                 "after going back past the last save. '{obj}' is as you saved it.")
UNREADABLE_PROP = "hindsight_data_unreadable"
SAVE_ID_PROP = "save_id"         # which save of the history this .blend goes with (older builds ignore it)
KEPT_LAST_SAVE_TEXT = ("The history could not be saved, so the .blend still has the history of the save before. "
                       "Save again (free some memory first if it is low), or objects changed since then may open "
                       "without their history.")
NOT_STORED_TEXT = ("The history could not be saved in the .blend. Save again to keep it (free some memory first "
                   "if it is low).")
MISSED_TEXT = ("Something went wrong during this save, so your last change may be missing from the history. Every "
               "step before it is saved. Save again, or open the file again, to add it")
MISSED_OPEN_TEXT = ("The last save of this file could not make a step of your last change, and neither could opening it. "
                    "Going back from here gives wrong shapes. Your mesh itself is as you saved it")
UNRECORDED_PROP = "hindsight_unrecorded"      # {object id: its mesh at the cursor}, for a change no step holds yet
PRINTS_TEXT = ("Every step is saved, but Hindsight could not note how your objects look in this save. If the file is "
               "changed without Hindsight, that won't be noticed. Save again to put this right")
NO_JOURNAL_TEXT = ("Every step is saved in the .blend, but crash recovery could not start again. Save again to protect "
                   "the steps you make from here on")
_SAVE_NOTES = (KEPT_LAST_SAVE_TEXT, NOT_STORED_TEXT, MISSED_TEXT, PRINTS_TEXT, NO_JOURNAL_TEXT)      # what a save says; the next save replaces it
OTHER_SAVE_TEXT = ("Steps from an interrupted session were found, but they belong to another save of this file. "
                   "They were not brought back.")
NO_PARTS_TEXT = ("Blender saved this file on its own (an autosave), so it holds no history. Open the .blend you "
                 "saved to get the history back, with the steps since its last save. Saving this file over that "
                 ".blend replaces its history.")
STALE_SIDECAR_TEXT = "The history folder is from another save of this file, so some steps may be missing."
MOVED_IN_TEXT = "The history is now inside the .blend. The folder '{folder}' beside it is no longer used."

# Set while loading a file whose history this version must not overwrite (newer format); "sidecar" also
# when the history folder it points at is missing: saving keeps pointing at that folder.
_PROTECT = {"sidecar": False, "embed": False}

# The scenes of the file Hindsight was turned off in (session_uid is new for every file opened): see register()
_OFF_IN = [set()]

_ROOT_PACKAGE = (__package__ or "hindsight").rsplit(".bl", 1)[0]

# The live journal of the session file. "unsaved" (#128): until the next save the session journals as an unsaved
# file (a file without its parts was opened, or a save's step parts did not all come back), and the journal of the
# file's path is left as it was
_J = {"journal": None, "path": None, "sid": uuid.uuid4().hex[:12], "unsaved": False}
# the history couldn't be stored in the .blend, which keeps the last save's: on_save_post keeps the journal.
# "missed": it was stored, but a change made just before the save could not be made a step: on_save_post says so
# "prints": saved without them. "stores": this save writes history (on_save_post must not have to ask again)
_FALLBACK = {"kept": False, "missed": False, "prints": False, "stores": False}
# this save moves a V1 folder's history into the .blend (dev/FORMAT5_V1.md): on_save_post says so, once
_MOVED_IN = {"folder": False}
# #127 review 2: saves started from a save handler while Blender's copy of the step parts was the only one
_NESTED = [0]
_HANDED = [False]      # a save is running and Blender holds the step parts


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
    return os.path.abspath(blend_path) if blend_path else f"untitled-{os.getpid()}"


def journal_path(blend_path: str) -> str:
    """Journal file of a .blend path ("" = the unsaved session of this process)."""
    h = hashlib.sha1(_session_key(blend_path).encode("utf-8")).hexdigest()[:16]
    return os.path.join(journal_dir(), h + ".hsj")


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
_JW = {"q": None, "thread": None, "error": None}
_JLOCK = threading.Lock()        # one writer at a time into the journal file


def _writer_loop(q) -> None:
    while True:
        item = q.get()
        try:
            if item is None:
                return
            j, rtype, header, fn = item
            payload = fn() if fn is not None else b""
            with _JLOCK:
                if not j.closed:
                    j.append(rtype, header, payload)
                    j.flush(fsync=False)
        except Exception as e:
            _JW["error"] = e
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


def drain_journal_writer() -> None:
    """Wait until every record handed to the helper is in the journal (main thread)."""
    q = _JW["q"]
    if q is not None:
        q.join()
    e, _JW["error"] = _JW["error"], None
    if e is not None:
        log.error_once(("journal_writer", str(e)), f"crash recovery file error: {e}", e)


def _stop_journal_writer() -> None:
    q, t = _JW["q"], _JW["thread"]
    if q is not None and t is not None and t.is_alive():
        drain_journal_writer()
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
            guard.fail("saving", e, "could not close the crash recovery file")
        if remove_untitled and path == journal_path(""):
            with contextlib.suppress(OSError):
                os.remove(path)


def _open_journal(blend_path: str, keep: bool = False, discard: bool = False) -> Journal:
    """(Re)open the journal for blend_path, keeping the current one if it is the same file. keep: the
    records are read right after (crash recovery), so opening reads them already (R065). discard: the
    journal starts again right after (no recovery), so what is in it is let go unread (R067)."""
    path = journal_path(blend_path)
    j = _J["journal"]
    if j is not None and not j.closed and _J["path"] == path:
        if keep or discard:
            drain_journal_writer()
        return j
    _close_journal(remove_untitled=True)
    j = Journal(path, keep=keep, discard=discard)
    _J["journal"] = j
    _J["path"] = path
    return j


def _carry_journal(blend_path: str) -> None:
    """#56: a Save As whose history stayed with the last save. The journal since that save goes with the new
    .blend, so a crash after it brings those steps back; the old .blend's journal is left as it was."""
    j, old, new = _J["journal"], _J["path"], journal_path(blend_path)
    if j is None or j.closed or old == new:
        return
    drain_journal_writer()
    j.flush(fsync=True)
    shutil.copyfile(old, new)
    _open_journal(blend_path)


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
    j = _J["journal"]
    if j is None or j.closed:
        j = _open_journal("" if _J["unsaved"] else _current_blend())
    header = dict(header, s=_J["sid"])
    q = _JW["q"]
    if (q is not None and q.unfinished_tasks) or getattr(payload_fn, "size", 0) >= BIG_RECORD[0]:
        _writer_queue().put((j, rtype, header, payload_fn))       # R079: encoded and written by the helper
        return
    payload = payload_fn() if payload_fn is not None else b""
    with _JLOCK:
        j.append(rtype, header, payload)
        j.flush(fsync=False)


def _new_session() -> None:
    """A new id for the records this Blender writes from now on (a file was opened). The journal is
    keyed by the file's path, so the same file open in two Blenders shares one: replay keeps to the
    records of the session that saved or opened it last (core.persist.replay)."""
    _J["sid"] = uuid.uuid4().hex[:12]


def _mark_saved(j: Journal, blend_path: str, save_id=None) -> None:
    """Start the journal again at a save point: SAVE names the save of the history it follows
    (``save_id``, as the saved history holds it) and the session writing it."""
    drain_journal_writer()
    j.append("SAVE", {"blend": os.path.abspath(blend_path) if blend_path else "", "save_id": save_id or None,
                      "s": _J["sid"]})
    j.flush(fsync=True)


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


def _default_ids_off() -> None:
    """D29: in a file where nothing is recorded (this runs only when _writes_anything is False), every id is
    left out of the save. The ones the default (#10) gave out are put back after it by _default_ids_back (the
    default goes on recording), and so are the ones still in use (runtime.ids_in_use: a mode visit, an emptied
    history); any other id is a leftover that nothing refers to, so it is taken off for good."""
    default = getattr(runtime.reg(), "file_default", False)
    used = runtime.ids_in_use()
    for c in idmap.COLLECTIONS:
        for idb in getattr(bpy.data, c, ()):
            u = idb.get(idmap.UID_PROP) if idb.library is None else None
            if u is not None:
                if default or u in used:
                    _UNSAVED.append((idb, u))
                else:
                    idmap.unnote(idb)
                del idb[idmap.UID_PROP]
    if not default:
        idmap.forget()


@bpy.app.handlers.persistent
@guard.guarded("saving")
def _default_ids_back(*_a) -> None:
    while _UNSAVED:
        idb, u = _UNSAVED.pop()
        with contextlib.suppress(ReferenceError):       # deleted since: the others still get theirs
            idb[idmap.UID_PROP] = u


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


def _unrecorded(reg) -> dict:
    """{object id: its mesh as the history has it at the cursor}, for every recorded mesh that isn't that now: its
    change could not be made a step. Opening the file makes it one (_record_unrecorded), so going back is right."""
    from ..core.step import _same_snap, snapshot_to_bytes
    out = {}
    for h in reg.histories.values():
        for m in h.members if h.entries else ():
            ob, st = runtime.find_object(m), runtime._STATES.get(m)
            if ob is None or ob.type != "MESH" or st is None or not st.counts:
                continue
            was = st.to_snapshot()
            try:
                if _same_snap(was, runtime.read_mesh_snapshot(ob)):
                    continue
            except Exception as e:          # can't be compared: kept, and found to be no change when it is opened
                log.error_once(("unrecorded", str(e)), f"could not compare a mesh with its history: {e}", e)
            out[m] = bytes(snapshot_to_bytes(was))
    return out


def _record_unrecorded(reg, held: dict) -> None:
    """After opening a file whose last save could not make a step of a change (_unrecorded): it becomes one now. In the
    middle of the history it goes after the last step (commit_paused), so no later step is cut."""
    from ..core.history import MeshState
    from ..core.step import snapshot_from_bytes
    hists = {}
    for u, b in held.items():
        h = reg.history_for(u)
        if h is None or runtime.find_object(u) is None:
            continue
        snap, st = snapshot_from_bytes(b), runtime._STATES.get(u)
        runtime._STATES[u] = MeshState(snap.counts, snap.arrays, st.values if st is not None else None)
        hists[h.uid] = h
    for h in hists.values():
        on, h.enabled = h.enabled, True
        try:
            if runtime.commit_paused(h):
                _on_journal("META", {"hist": h.uid, "file_at": h.cursor})    # D83: the file is after this step
        finally:
            h.enabled = on


def _bridge_paused(reg) -> int:
    """Changes made to an object while its recording is paused become one step before the file is
    saved, the step Turn On would make (the history stays paused). Without it the file holds a mesh
    that isn't the history's state: opened again, that mesh is taken as the state at the cursor, and
    going back plays the steps onto a mesh they weren't made on."""
    return runtime.bridge_paused(list(reg.histories.values()))


def _before_save(fn, records=False) -> None:
    """One thing a save does before it stores the history. records: it makes a step of a change not recorded yet."""
    try:
        fn()
    except Exception as e:
        guard.fail("saving", e, "could not get everything ready for the save")
        _FALLBACK["missed"] |= records


@bpy.app.handlers.persistent
@guard.guarded("saving")
def on_save_pre(*args, turning_off=False) -> None:
    if _HANDED[0] and any(p.bytes is None for ps in runtime.reg().parts.values() for p in ps):
        # #127 review 2: a save started from a save handler while Blender's copy of the step parts is the only one.
        # The Text holds this save's build, so the file gets every step as it is; the outer save takes them back
        _NESTED[0] += 1
        return
    _FALLBACK["stores"] = True
    text = None
    old = None           # #48: the last save's copy, held until the new one is in
    try:
        _FALLBACK.update(kept=False, missed=False, prints=False)
        _MOVED_IN["folder"] = False
        # Whatever fails here, the steps recorded so far are still stored below
        _before_save(runtime.multires.flush, True)      # a Multires visit that has just ended is a step before the save
        _before_save(lambda: runtime.end_paused(now=True), True)      # D153: and a Dyntopo visit that paused recording
        _before_save(runtime.drop_unused_uids)
        _before_save(drop_default_settings)
        if any(p.bytes is None for ps in runtime.reg().parts.values() for p in ps):
            _take_parts_back()             # the save before this one could not
        if not _writes_anything(_handler_path(args)):
            _FALLBACK["stores"] = False
            _default_ids_off()
            return
        reg = runtime.reg()
        # First the new history, complete, in memory: nothing in the file has changed until it is
        _before_save(lambda: _bridge_paused(reg), True)     # changes made while recording was paused
        drain_journal_writer()             # R079: a crash while the save is built or written loses no step
        if not turning_off:         # #11 review 8: quitting turns Hindsight off; unpacked steps go quick
            _drain_packer()
        unrecorded = _unrecorded(reg) if _FALLBACK["missed"] else None
        # Every save is a new state of the history: its id goes into the saved history, the .blend and the
        # SAVE record that starts the crash journal again, so recovery never replays a journal onto
        # another save of the file (core.persist.journal_belongs)
        reg.save_id = uuid.uuid4().hex
        try:
            reg.saved = runtime.saved_prints()          # D46
        except Exception as e:
            guard.fail("saving", e, "could not note the recorded objects")
            reg.saved = {}          # the last save's would make opening take every change since for one made outside
            _FALLBACK["prints"] = True
        if not _PROTECT["embed"]:
            # Format 5 (dev/FORMAT5_LAYOUT.md): the stub, and the parts, which on_save_post takes back
            index, parts = persist.registry_to_format5(reg, _codec())
        text = bpy.data.texts.get(TEXT_NAME)
        if text is None:
            text = bpy.data.texts.new(TEXT_NAME)
        text.use_fake_user = True
        if not _PROTECT["embed"]:          # else: history from a newer Hindsight, kept exactly as it was
            group = {"index": index, "index_copy": index}
            group.update({uid: {} for uid in parts})
            # The held copy goes only once Blender holds the new one (#8 review): until then a failure puts it
            # back. Every key goes first: Blender cuts bytes at the first zero when it replaces a bytes property.
            old = {key: text.pop(key) for key in _STORED if key in text}
            text[DATA_PROP] = persist.STUB
            text[PARTS_PROP] = group
            if unrecorded:
                text[UNRECORDED_PROP] = unrecorded
            group = text[PARTS_PROP]            # #125: the step parts go over one at a time (hand_over)
            if group["index"] != index:
                raise RuntimeError("Blender's copy of the history index isn't what was stored")
            del index

            def put(uid, i, b):
                group[uid][str(i)] = b
                # read back while Hindsight still holds it, so the last save's history can still go in instead. Not
                # compared with the index: a step part damaged earlier goes in as it is, opening cuts it finer
                if group[uid][str(i)] != parts[uid][i]:
                    raise RuntimeError("Blender's copy of a step part isn't what was stored")
            if turning_off:
                # #127 review 1: nothing takes the parts back while Hindsight is off, and the Text can lose them
                # (a script, Blender's undo): the session keeps its own copy, so the history is held twice until on
                for uid, ps in parts.items():
                    for i, b in enumerate(ps):
                        put(uid, i, b)
            else:
                _HANDED[0] = True
                persist.hand_over(reg, parts, put)  # Blender's copy is the only one until on_save_post takes it back
            del parts
        # #48: the history always goes in the .blend. A folder from a newer Hindsight, or one that
        # is missing, stays pointed at, so its history is still found there.
        _MOVED_IN["folder"] = (bool(text.get(SIDECAR_PROP)) and not _PROTECT["sidecar"]
                               and _same_path(_handler_path(args), _current_blend()))
        text[SIDECAR_PROP] = _PROTECT["sidecar"]
        old = None
    except Exception as e:
        guard.fail("saving", e, "could not store the history in the .blend")
        if not _FALLBACK["stores"]:
            return                  # a file without history: nothing to keep, nothing to say
        # #48 (option A), no folder: the .blend keeps the last save's history (put back if it was taken
        # out), its save id and where it pointed, and on_save_post keeps the crash journal that goes with it
        _FALLBACK["kept"] = True
        try:
            if text is None:
                text = bpy.data.texts.get(TEXT_NAME)        # it failed before the Text was reached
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
        except Exception as e2:
            guard.fail("saving", e2, "could not put the last save's history back in the .blend")
        had = text is not None and (_holds_history(text) or text.get(SIDECAR_PROP))
        _drop_save_notes()
        _note("ERROR", KEPT_LAST_SAVE_TEXT if had else NOT_STORED_TEXT)


_STORED = (DATA_PROP, DATA_BIN_PROP, SAVE_ID_PROP, PARTS_PROP, UNRECORDED_PROP)      # what a save replaces on the Text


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
    _HANDED[0] = False
    if _PROTECT["embed"]:
        return                          # a newer Hindsight's history: kept on the Text exactly as it was
    text = bpy.data.texts.get(TEXT_NAME)
    group = text.get(PARTS_PROP) if text is not None else None

    def take(uid, i):
        g = group.get(uid) if group is not None else None
        if g is None or str(i) not in g:
            return None
        return g[str(i)]

    def drop(uid, i):
        del group[uid][str(i)]
    try:
        lost = persist.take_back(runtime.reg(), take, drop)
        if group is not None:
            del text[PARTS_PROP]
        if lost:
            raise RuntimeError(f"{lost} steps were lost: Blender no longer had them after saving")
    except Exception as e:
        guard.fail("saving", e, "could not take the history back from Blender's copy")
        if group is not None and PARTS_PROP in text and all(p.bytes is not None for ps in runtime.reg().parts.values() for p in ps):
            with contextlib.suppress(Exception):
                del text[PARTS_PROP]        # what is left of it: an autosave would store it as a damaged history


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
    try:
        _default_ids_back()
        _after_save(_handler_path(args))
    except Exception as e:
        guard.fail("saving", e, "crash recovery file error on save")
        # the journal on disk may belong to the save before: the session journals as an unsaved file until the next
        _J["unsaved"] = True
        if not _FALLBACK["kept"]:
            _drop_save_notes()
            _note("WARNING", MISSED_TEXT if _FALLBACK["missed"] else NO_JOURNAL_TEXT)
        _close_journal()
    finally:
        _HANDED[0] = False      # the save is over, also if this fails: the next one takes them back
        _take_parts_back()      # else every later save is taken for a nested one and stores this save's steps again


def _after_save(path) -> None:
    """The crash journal and the messages after Blender wrote the file at `path`."""
    if not path or not _FALLBACK["stores"]:
        return
    kept = _FALLBACK["kept"]
    if not _same_path(path, _current_blend()):
        return   # "Save Copy": the session file itself did not change (a never saved session has none, #341)
    _folder_message(path)
    if kept:
        # The .blend still holds the save before this one, and the journal goes with that save: keep it
        # (on a Save As, at the new path)
        try:
            if not _J["unsaved"]:       # else the journal of the path stays as it was, and the session unsaved (#128)
                _carry_journal(path)
                if not _FALLBACK["missed"]:
                    # D83: the .blend's meshes are at these positions, not at the last save's. Without this, opening
                    # takes the steps since for a change made without Hindsight and leaves the histories out
                    for h in runtime.reg().histories.values():
                        if h.entries:
                            _on_journal("META", {"hist": h.uid, "file_at": h.cursor})
                    _on_journal("META", {"saved": runtime.saved_prints()})
        except Exception as e:
            guard.fail("saving", e, "crash recovery file error on save")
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
        return
    # The journal starts again first (dev/FORMAT5_JOURNAL.md): the file on disk and the journal name different
    # saves only between Blender putting the file in place and this handler
    _J["unsaved"] = False
    j = _open_journal(path)
    drain_journal_writer()
    j.truncate(0)            # everything before this point is in the saved file
    _mark_saved(j, path, getattr(runtime.reg(), "save_id", None))
    _drop_save_notes()                 # the history is stored: an earlier save's failure no longer holds
    if _FALLBACK["missed"]:
        _note("WARNING", MISSED_TEXT)
    elif _FALLBACK["prints"]:
        _note("WARNING", PRINTS_TEXT)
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
    _HANDED[0] = False
    _take_parts_back()


def _drop_save_notes() -> None:
    moved = MOVED_IN_TEXT.split("{")[0]          # shown once, after the save that moved the history in
    runtime.load_notes[:] = [n for n in runtime.load_notes if n[1] not in _SAVE_NOTES and not n[1].startswith(moved)]


def _folder_message(path) -> None:
    """The sidebar message while the .blend points at a history folder that isn't next to it (#8 review)."""
    missing = _PROTECT["sidecar"] and persist.sidecar_missing(path, True)
    runtime.missing_message[0] = (MISSING_TEXT.format(folder=os.path.basename(persist.sidecar_dir(path)))
                                  if missing else None)


def _note(sev, text):
    runtime.load_notes.append((sev, text))
    (runtime.log.warn if sev != "INFO" else runtime.log.info)(text)


def _history_text():
    """The Text with the history: by its name, else (a damaged name) the one Text that holds one."""
    text = bpy.data.texts.get(TEXT_NAME)
    if text is None:
        # ".001" and so on is a copy appended from another file
        held = [t for t in bpy.data.texts if t.library is None and _holds_history(t)
                and not t.name.startswith(TEXT_NAME + ".")]
        if len(held) == 1:
            text = held[0]
            text.name = TEXT_NAME
    return text


def _history_blocks(path: str) -> bytes:
    """The .blend's blocks that hold the history, read past Blender: a datablock's own block and the data blocks
    after it. From a block with an impossible head on, all the rest counts as one. b"": none of it is there."""
    with contextlib.ExitStack() as stack:
        f = stack.enter_context(open(path, "rb"))
        head = f.read(12)
        if head[:4] == b"\x28\xb5\x2f\xfd":
            import zstandard            # comes with Blender
            f.seek(0)
            f = stack.enter_context(zstandard.ZstdDecompressor().stream_reader(f, read_across_frames=True))
            head = f.read(12)
        if head[:7] != b"BLENDER":
            return b""
        new = head[7:9] == b"17"        # Blender 5.0's file header and block heads
        if new:
            f.read(5)
        size, at, fmt = (32, 16, "<q") if new else (24, 4, "<i")
        run = []
        while True:
            h = f.read(size)
            n = struct.unpack_from(fmt, h, at)[0] if len(h) == size else -1
            data = f.read(n) if 0 <= n < 1 << 31 else None
            if h[:4] != b"DATA" or data is None:        # another datablock, or the end of what can be followed
                got = b"".join(run)
                if any(p.encode() in got for p in (PARTS_PROP, DATA_PROP)):
                    return got
                run = []
            if data is None:
                got = h + f.read()
                return got if PARTS_PROP.encode() in got or DATA_PROP.encode() in got else b""
            run += (h, data)


def _find_lost(path: str, text) -> None:
    """#355: nothing was loaded and nothing said. A file that held a history says so, and keeps what is left."""
    if text is not None:
        if _holds_history(text) or text.get(SIDECAR_PROP):
            return
    elif not any(runtime.obj_uid(ob) for ob in bpy.data.objects):
        return                          # no trace of Hindsight: an ordinary file isn't read twice
    left = b""
    try:
        left = _history_blocks(path)
    except Exception as e:
        runtime.log.error_once(("lost_blocks", str(e)), f"could not look for the history in the file: {e}", e)
    if text is None:
        if not left:
            return                      # objects appended from a file with a history
        text = bpy.data.texts.new(TEXT_NAME)
        text.use_fake_user = True
    kept = (LOST_PROP, UNREADABLE_PARTS_PROP, UNREADABLE_PROP)      # the last two: set aside by an earlier open
    if left and not any(p in text for p in kept):
        try:
            text[LOST_PROP] = left
        except Exception as e:
            runtime.log.error_once(("lost_keep", str(e)), f"could not keep the damaged history: {e}", e)
    _note("ERROR", LOST_TEXT + (LOST_KEPT if any(p in text for p in kept) else ""))


def _report_unlinked(reg) -> None:
    """Histories whose object was there at the save and can't be found now."""
    saved = getattr(reg, "saved", None) or {}
    n = sum(1 for h in reg.all() if h.entries and any(m in saved for m in h.members)
            and not any(runtime.find_object(m) or idmap.find(m) for m in h.members))
    if n:
        _note("ERROR", UNLINKED_TEXT.format(n=n, y="y has" if n == 1 else "ies have",
                                            they="It is" if n == 1 else "They are"))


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
            runtime.log.error_once(("embed_unreadable", str(e)), f"the history in the .blend could not be read: {e}", e)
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
            runtime.log.error_once(("sidecar_unreadable", str(e)), f"the history folder could not be read: {e}", e)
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
            runtime.log.error_once(("parts_unreadable", str(e)), f"the history in the .blend could not be read: {e}", e)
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


def _since_save(recs, save_id=None) -> list:
    """The records after the last SAVE (all of them without one), or after the last marker that the parts of save
    `save_id` hold every step before it (#124: put on the Text when Hindsight was turned off); resync and parts
    markers left out."""
    start = 0
    for i, r in enumerate(recs):
        if r[0] == "SAVE" or (save_id and r[0] == "META" and r[1].get("parts") == save_id):
            start = i + 1
    return [r for r in recs[start:]
            if not (r[0] == "META" and not r[1].get("hist") and (r[1].get("resync") or r[1].get("parts")))]


@bpy.app.handlers.persistent
@guard.guarded("loading")
def on_load_post(*args) -> None:
    # Here and not in load_pre: Blender runs that one also for a file it then refuses, and the open file stays
    runtime.set_registry(Registry())        # first: whatever fails below, the last file's history isn't this one's
    _close_journal(remove_untitled=True)
    runtime.load_notes.clear()
    _PROTECT["sidecar"] = _PROTECT["embed"] = False
    _new_session()
    _J["unsaved"] = False
    runtime.missing_message[0] = None
    path = _current_blend()
    text = _history_text()
    by_v2 = text is not None and (PARTS_PROP in text or SAVE_ID_PROP in text)     # read before the parts go
    reg = _load_registry(path, text)
    if path and not runtime.load_notes:
        if reg is None:
            _find_lost(path, text)
        else:
            _report_unlinked(reg)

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
    j = None
    # D29: a file without history gets no journal until something is recorded (opened on the first
    # step); one with history, or with a journal left by an interrupted session, gets it now
    if not _J["unsaved"] and (reg is not None or (not held_elsewhere and os.path.isfile(journal_path(path)))):
        try:
            # without recovery the journal is emptied below in any case (not kept): R067 lets it go now
            j = _open_journal(path, keep=recover, discard=not recover)
        except Exception as e:
            guard.fail("loading", e, "could not open the crash recovery file")
    else:
        _close_journal(remove_untitled=True)

    kept = False          # the journal goes on (recovered from it); otherwise it starts again here
    if reg is not None:
        if recover and j is not None:
            try:
                drain_journal_writer()
                recs = j.read()
                if any(r[0] == "SAVE" for r in recs) and persist.journal_belongs(reg, recs):
                    persist.replay(reg, recs)
                    # This session goes on from the recovered state and owns the journal from here:
                    # a second recovery starts again at this record.
                    j.append("META", {"resync": True, "s": _J["sid"]})
                    j.flush(fsync=False)
                    kept = True
                    _report_replay(reg)
                elif _since_save(recs, getattr(reg, "save_id", None)):
                    _note("WARNING", OTHER_SAVE_TEXT)
            except Exception as e:
                guard.fail("loading", e, "crash recovery failed")
                if not kept:
                    # replay may have changed part of the history before it failed: start again
                    # from the file alone
                    notes = list(runtime.load_notes)
                    with contextlib.suppress(Exception):
                        _keep_last_saved(text)       # format 5's parts went from Blender as they were read
                    reg = _load_registry(path, text) or Registry()
                    runtime.load_notes[:] = notes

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
            guard.fail("loading", e, "crash recovery file error on load")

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
            held = text.get(UNRECORDED_PROP) if text is not None else None
            if held is not None and not (kept and any(r[0] == "META" and "file_at" in r[1] for r in recs)):
                _record_unrecorded(reg, held.to_dict())
        except Exception as e:
            guard.fail("loading", e, "could not make a step of a change the last save missed")
            _note("ERROR", MISSED_OPEN_TEXT)
        try:
            runtime.check_outside_changes(getattr(reg, "saved", None))       # D46
        except Exception as e:
            guard.fail("loading", e, "could not compare the file with its history")
        if runtime.packer is not None:
            # steps from older files and steps saved in the quick form get re-packed when idle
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
    ("load_post", on_load_post), ("save_post_fail", _default_ids_back),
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
        if runtime._TRACK["uid"] not in runtime._DIRTY:     # nothing waits to be recorded: the visit ends here
            runtime._TRACK.update(name=None, uid=None, mode=None)
        runtime.drop_unused_uids()                # #339: without Hindsight no save takes them off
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
