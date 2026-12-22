"""D154, D156: the digest of a file-level datablock's .blend snapshot: its own blocks, with addresses
replaced by block numbers and what Blender gives again on reading left out. It runs in the engine
(native/src/snapdigest.rs, #168); the Python it replaced is tests/reference/snapdigest.py.

  _heads(raw) -> (block head size, offset of the SDNA number in a head) of a .blend written by 4.2 to 5.x.
  _dna_info(raw, blocks) -> (the SDNA number of IDProperty, -1 when it isn't found; {SDNA number: (struct size, byte
      offsets of its pointers, byte offsets of its IDs' runtime fields and padding, (offset, length) of its names and
      paths)}, the SDNA number of LibraryWeakReference, whose blocks are left out), the arrays int64; (-1, {}) when the
      DNA block isn't read.
  _ptr_words(n, info, sdna) -> the numbers of the 8-byte words that are pointers in n bytes of struct sdna.
  _digest(raw, blocks, info) -> the hash of a snapshot's own blocks (not the file's: GLOB holds the .blend's path),
      every block address and pointer to one as the block's number, a pointer to nothing as 0; with info (_dna_info)
      the custom property blocks and the data they point to, IDs' runtime fields, padding and what is after the end
      of a name or path left out.
  _dna_digest(raw, blocks) -> (DNA block, its id, _digest) of a snapshot written with its DNA; _DINFO keeps each
      DNA's _dna_info by id.
"""
from __future__ import annotations

from ...core.native import ENGINE as _N

_DINFO: dict = {}          # DNA id -> _dna_info of that DNA block
_heads = _N.snapdigest_heads
_dna_info = _N.snapdigest_dna_info
_ptr_words = _N.snapdigest_ptr_words


def _digest(raw: bytes, blocks: list, info: tuple = (-1, {})) -> bytes:
    return _N.snapdigest_digest(raw, blocks, info)


def _dna_digest(raw: bytes, blocks: list) -> tuple:
    return _N.snapdigest_dna_digest(raw, blocks, _DINFO)
