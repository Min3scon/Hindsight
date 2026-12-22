import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
"""Saved-history format: version 2 checksums, migration from version 1, damage and future formats.

Plain Python plus numpy (no bpy needed); also runs inside Blender with `blender -b --python`.
"""
import json
import struct
import zlib

import numpy as np

from hindsight.core import persist
from hindsight.core.history import History
from hindsight.core.registry import Registry
from hindsight.core.types import DELTA, Entry, Step
from hindsight.core import delta as D

ok = True
U32 = struct.Struct("<I")
U64 = struct.Struct("<Q")


def _step(seq, rng):
    old = rng.random(300, dtype=np.float32)
    new = old.copy()
    idx = rng.choice(300, 20, replace=False)
    new[idx] += 0.5
    d = D.diff("position|POINT|FLOAT_VECTOR", old, new, (True, True))
    return Step(seq=seq, label=f"s{seq}", mode="SCULPT", target="objA", time=float(seq), kind=DELTA, deltas=[d])


def _reg(n=5):
    rng = np.random.default_rng(1)
    reg = Registry()
    h = History("H1", ["objA"])
    h.entries = [Entry(_step(i + 1, rng)) for i in range(n)]
    h.cursor = n
    reg.histories = {"H1": h}
    reg.by_object = {"objA": "H1"}
    reg.next_seq = n + 1
    return reg


def _split(blob):
    (jlen,) = U32.unpack_from(blob, 4)
    doc = json.loads(blob[8:8 + jlen])
    return doc, blob[8 + jlen:]


def _join(doc, rest):
    js = json.dumps(doc).encode()
    return persist.REG_MAGIC + U32.pack(len(js)) + js + rest


def _blob_offsets(rest, n):
    out, pos = [], 0
    for _ in range(n):
        (size,) = U64.unpack_from(rest, pos)
        out.append((pos + 8, size))
        pos += 8 + size
    return out


def test_writes_current_format_with_checksums():
    blob = persist.registry_to_bytes(_reg())
    doc, rest = _split(blob)
    assert doc["format"] == persist.FORMAT_VERSION == 4 and doc["version"] == 4
    crcs = doc["histories"][0]["crcs"]
    offs = _blob_offsets(rest, 5)
    assert crcs == [zlib.crc32(rest[o:o + n]) & 0xFFFFFFFF for o, n in offs]
    reg = persist.registry_from_bytes(blob)
    assert reg.load_report == {"format": 4, "writer": persist.WRITER, "migrated": False, "damaged": []}


def test_reads_format_1():
    """Beta 1 files: no 'format', version 1, no checksums. They load as they are. (Real files written
    by beta 1's own code are checked step by step in test_core_migration.py.)"""
    blob = persist.registry_to_bytes(_reg())
    doc, rest = _split(blob)
    doc.pop("format"), doc.pop("writer")
    doc["version"] = 1
    for h in doc["histories"]:
        h.pop("crcs")
    reg = persist.registry_from_bytes(_join(doc, rest))
    h = reg.histories["H1"]
    assert len(h.entries) == 5 and h.cursor == 5
    assert reg.load_report["migrated"] and reg.load_report["format"] == 1
    assert not reg.load_report["damaged"]
    # saving again writes the current format with checksums
    doc2, _ = _split(persist.registry_to_bytes(reg))
    assert doc2["format"] == persist.FORMAT_VERSION and len(doc2["histories"][0]["crcs"]) == 5


def test_damaged_step_is_never_applied():
    """D27: the object was saved as it is at the end (cursor 5). A damaged step 3 is needed to go back
    from there to steps 1-2, so they can't be reached exactly and go (keeping them would rebuild states
    that never existed). D98: steps 4-5 undo themselves back to the state after step 3, so they stay,
    as if the oldest steps had been dropped. The report says so."""
    blob = bytearray(persist.registry_to_bytes(_reg()))
    doc, rest = _split(bytes(blob))
    o, n = _blob_offsets(rest, 5)[2]
    start = len(blob) - len(rest) + o
    blob[start + n // 2] ^= 0xFF           # flip one byte inside step 3
    reg = persist.registry_from_bytes(bytes(blob))
    h = reg.histories["H1"]
    assert len(h.entries) == 2 and h.cursor == 2, (len(h.entries), h.cursor)
    assert [e.meta["seq"] for e in h.entries] == [e.meta["seq"] for e in _reg().histories["H1"].entries][3:]
    d = reg.load_report["damaged"]
    assert d == [{"uid": "H1", "members": ["objA"], "kept": 2, "lost": 3, "before_saved": True,
                  "lost_before": 3}], d


def test_damage_after_the_saved_step_keeps_what_comes_before():
    """Saved at step 1 (the later steps are redo steps). Damage in step 3 only loses steps 3-5:
    steps 1-2 are reachable from the saved state and decode fine; the cursor stays at 1."""
    reg0 = _reg()
    reg0.histories["H1"].cursor = 1
    blob = bytearray(persist.registry_to_bytes(reg0))
    doc, rest = _split(bytes(blob))
    o, n = _blob_offsets(rest, 5)[2]
    blob[len(blob) - len(rest) + o + n // 2] ^= 0xFF
    reg = persist.registry_from_bytes(bytes(blob))
    h = reg.histories["H1"]
    assert len(h.entries) == 2 and h.cursor == 1, (len(h.entries), h.cursor)
    assert reg.load_report["damaged"][0]["before_saved"] is False
    for e in h.entries:
        e.load()                                      # what is kept decodes fine


def test_cut_off_file_keeps_complete_steps():
    """A file cut off at the end: steps before the cut are kept only when the history was saved at a
    step before the cut (otherwise nothing before it is reachable, D27)."""
    trailer = len(persist.TRAILER) + 4
    reg0 = _reg()
    reg0.histories["H1"].cursor = 1
    blob = persist.registry_to_bytes(reg0)
    for cut in (1, 30, 200):
        reg = persist.registry_from_bytes(blob[:-(cut + trailer)])
        h = reg.histories["H1"]
        assert 0 < len(h.entries) < 5 and reg.load_report["damaged"][0]["lost"] == 5 - len(h.entries)
        assert h.cursor == 1
    blob = persist.registry_to_bytes(_reg())                    # saved at the end
    reg = persist.registry_from_bytes(blob[:-(30 + trailer)])
    assert len(reg.histories["H1"].entries) == 0 and reg.load_report["damaged"][0]["before_saved"]


def test_header_checksum_trailer():
    blob = persist.registry_to_bytes(_reg())
    assert blob[-8:-4] == persist.TRAILER
    # losing only the trailer keeps every step
    reg = persist.registry_from_bytes(blob[:-8])
    assert len(reg.histories["H1"].entries) == 5 and not reg.load_report["damaged"]
    # a header change that still parses as JSON (cursor 5 -> 4) is caught by the checksum
    doc, _rest = _split(blob)
    assert b'"cursor":5' in blob
    bad = blob.replace(b'"cursor":5', b'"cursor":4', 1)
    try:
        persist.registry_from_bytes(bad)
    except persist.NewerFormatError:
        raise AssertionError("wrong error")
    except ValueError as e:
        assert "checksum" in str(e), e
    else:
        raise AssertionError("damaged header was accepted")


def test_any_flipped_bit_in_the_header_is_noticed():
    """With and without steps after the header (an empty registry is a header and a trailer only)."""
    missed = []
    for reg in (Registry(), _reg(2)):
        blob = persist.registry_to_bytes(reg)
        end = 8 + int.from_bytes(blob[4:8], "little")
        for at in range(8, end):
            for bit in range(8):
                bad = bytearray(blob)
                bad[at] ^= 1 << bit
                try:
                    persist.registry_from_bytes(bytes(bad))
                except (ValueError, persist.NewerFormatError):
                    continue
                missed.append((len(reg.histories), at, bit, bytes(blob[max(8, at - 12):at + 4]), chr(bad[at])))
    assert not missed, (len(missed), missed[:6])


def test_two_histories_stay_aligned_after_damage():
    rng = np.random.default_rng(7)
    reg = _reg(3)
    h2 = History("H2", ["objB"])
    h2.entries = [Entry(_step(10 + i, rng)) for i in range(3)]
    h2.cursor = 3
    reg.histories["H2"] = h2
    reg.by_object["objB"] = "H2"
    blob = bytearray(persist.registry_to_bytes(reg))
    doc, rest = _split(bytes(blob))
    o, n = _blob_offsets(rest, 6)[0]                  # damage H1 step 1
    blob[len(blob) - len(rest) + o + 5] ^= 0x55
    out = persist.registry_from_bytes(bytes(blob))
    assert len(out.histories["H1"].entries) == 2 and out.histories["H1"].cursor == 2   # steps 2-3 (D98)
    assert len(out.histories["H2"].entries) == 3      # untouched history fully loaded


def test_newer_format_is_refused():
    blob = persist.registry_to_bytes(_reg())
    doc, rest = _split(blob)
    doc["format"] = doc["version"] = 99
    try:
        persist.registry_from_bytes(_join(doc, rest))
    except persist.NewerFormatError as e:
        assert e.found == 99
    else:
        raise AssertionError("expected NewerFormatError")


def test_not_a_history():
    for bad in (b"", b"HSR1", b"HSR1" + U32.pack(5) + b"{oops", b"PK\x03\x04" + b"\x00" * 20):
        try:
            persist.registry_from_bytes(bad)
        except persist.NewerFormatError:
            raise AssertionError("garbage is not a newer format")
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError for %r" % bad[:8])


for fn in (test_writes_current_format_with_checksums, test_reads_format_1, test_damaged_step_is_never_applied,
           test_damage_after_the_saved_step_keeps_what_comes_before,
           test_cut_off_file_keeps_complete_steps, test_header_checksum_trailer,
           test_any_flipped_bit_in_the_header_is_noticed,
           test_two_histories_stay_aligned_after_damage, test_newer_format_is_refused, test_not_a_history):
    R.run(fn)
R.finish()
