"""Registry serialisation, history folder and journal replay (no bpy), all in the engine: formats 1 to 4 and the
history folder are read there (24.6, #134), format 5 is saved and opened there (24.7, #135), the crash journal is
replayed there (24.8, #136); V2 writes only format 5.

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

import binascii
import os
import struct
import sys
from .crc import crc32  # noqa: F401  (the engine reads it from here)

from . import history as _history  # noqa: F401  (the engine's History is set up first)
from .native import ENGINE as _N
from .step import is_unknown as _is_unknown  # noqa: F401  (the engine reads it from here)
from .types import Slice  # noqa: F401  (the engine reads it from here)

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


# ---------------------------------------------------------------------------
# format 5: the index part and the step parts (dev/FORMAT5_LAYOUT.md), saved and opened in the engine (24.7, #135:
# native/src/persist5.rs; their Python is tests/reference/format5.py). The settings below are read at each call.
# ---------------------------------------------------------------------------
FORMAT5 = 5
PART_LIMIT = 4 << 20            # a step part is full at this many bytes of steps (a starting value, #41)
# The stub on V1's Text: a V1 history header with no steps, so older builds say "saved by a newer Hindsight"
# and keep the Text as it is. V2 writes it and never reads it: it knows format 5 by its parts.
_STUB_JSON = b'{"format":5,"version":5,"writer":"Hindsight 2.0.0"}'
STUB = binascii.b2a_base64(REG_MAGIC + _U32.pack(len(_STUB_JSON)) + _STUB_JSON, newline=False).decode("ascii")
SAVE_WORK = {"encoded": 0, "built": 0}     # tests (#65): raw steps the last format 5 save encoded, step parts built
# R066: the raw steps a save has to encode (the newest of each history are kept unpacked) are encoded on a few
# threads when there is much to encode (the engine packs and compresses without the GIL).
_ENCODE_THREADS = min(4, os.cpu_count() or 1)
_PAR_MIN_BYTES = 4 << 20        # raw bytes to encode before threads pay
ENCODED_ON_THREADS = [0]        # tests: raw steps the last save encoded on threads
NEWER_STEP_LABEL = "Saved by a newer Hindsight"     # an unknown step whose meta is lost

_N.format5_setup(sys.modules[__name__])
_json_default = _N.meta_json_default
_meta_for_json = _N.meta_for_json
_hist_doc = _N.hist_doc
_registry_doc = _N.registry_doc
_Part = _N._Part
_located = _N.located
_history_parts = _N.history_parts
_encode_raw = _N.encode_raw
registry_to_format5 = _N.registry_to_format5
hand_over = _N.hand_over
take_back = _N.take_back
index_doc = _N.index_doc
registry_from_format5 = _N.registry_from_format5
parts_to_bytes = _N.join_parts


# ---------------------------------------------------------------------------
# formats 1 to 4 and the history folder: the engine's (24.6, #134; their Python is tests/reference/format4_reader.py).
# V2 writes only format 5 (dev/FORMAT5_V1.md): the format 4 writer is tests/reference/format4_writer.py.
# ---------------------------------------------------------------------------
_N.registry_setup(NewerFormatError)
_FileBytes = _N._FileBytes             # a history file read in slices, each step once
registry_from_bytes = _N.registry_from_bytes
_settings_from_doc = _N.settings_from_doc
_entry = _N.registry_entry
_put_history = _N.put_history
_clamp_hist = _N.clamp_hist
sidecar_dir = _N.sidecar_dir
load_sidecar = _N.load_sidecar
sidecar_file = _N.sidecar_file
set_aside = _N.set_aside
sidecar_missing = _N.sidecar_missing


# ---------------------------------------------------------------------------
# journal replay: the engine's (24.8, #136; its Python is tests/reference/replay.py). replay(reg, records) applies the
# records after the last SAVE onto reg, journal_belongs(reg, records) says whether they were written on top of this
# save; reg.replay_report is {"stopped": {history uid: steps left out}, "gaps": [uids that end before a missing step], if any}.
# ---------------------------------------------------------------------------
journal_belongs = _N.journal_belongs
_save_point = _N.save_point
_journal_entry = _N.journal_entry
_group = _N.replay_group
replay = _N.replay
