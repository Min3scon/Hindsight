import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
"""#175 phase 2: history files as small as possible, and still exact. A save writes raw steps at normal effort,
stores each step part's metas through zstd (the index part's JSON stays plain and says format 6), and writes every
step with snapshots that is not written quickly in encoding 5 (its snapshot arrays delta coded,
native/core/src/step.rs). Older files (formats 1 to 5) read back exactly as before; each corpus file and bench input
stays within its pinned size.

Plain Python plus numpy (no bpy needed); also runs inside Blender with `blender -b --python`.
HS_SIZE_ALL=1 also checks the bench inputs that take minutes to make (time-lapse, hair, multires, big sculpts).
"""
import hashlib
import json
import struct
import zlib

import numpy as np

from bench import bench_size as B
from hindsight.core import delta as D
from hindsight.core import native
from hindsight.core import persist as P
from hindsight.core import step as S
from hindsight.core.delta import QUICK
from hindsight.core.history import History
from hindsight.core.registry import Registry
from hindsight.core.types import DELTA, POSITION_KEY, TOPO, Entry, Snapshot, Step
from tests import equiv
from tests.reference import step as RS

N = native.ENGINE
CORPUS = {"corpus_beta1_format1": "beta1_format1.hsr", "corpus_beta2wip_format2": "beta2wip_format2.hsr",
          "corpus_beta2wip_format3": "beta2wip_format3.hsr", "corpus_both": "beta2/both/scene_hindsight/history.hsr",
          "corpus_beta3_both": "older_builds/beta3_both/scene_hindsight/history.hsr"}
# Bytes of a save (the index part and its copy, every step part), as this build writes them (2026-12-02: R113, the
# index part's JSON plain again); a save may grow by MARGIN at most. The pre-#175 sizes are in OPTIMISATION_LOG.md
# (R110).
BUDGET = {"corpus_beta1_format1": 34181, "corpus_beta2wip_format2": 35398, "corpus_beta2wip_format3": 32068,
          "corpus_both": 60728, "corpus_beta3_both": 3431, "big_format5": 6750424, "objects": 582925,
          "modelling": 3162709, "sculpt_100k": 1789661}
SLOW = {"timelapse": 11947656, "sculpt_remesh": 3550650, "sculpt_500k": 6539441, "hair": 50719147,
        "multires": 81133527}
MARGIN = 0.005
# sha-256 of every step each corpus file holds, as the build before #175 decoded them (step_digest); big_format5 is
# tests/corpus.py's format 5 history
DIGEST = {"corpus_beta1_format1": "f63f80a5df1366f3ee5c3fb38257da09cc0ade4df5abf2820920c3badeb7ae60",
          "corpus_beta2wip_format2": "f63f80a5df1366f3ee5c3fb38257da09cc0ade4df5abf2820920c3badeb7ae60",
          "corpus_beta2wip_format3": "f26048920395dd8533d547972be17cd360557953bab72724072f07f65c16abbd",
          "corpus_both": "cbc4a0cb3be2fae15a5958c9a53e465410706ee2cdaefdff71ab7a6e6d1cfcce",
          "corpus_beta3_both": "f50d9d2c8c53b4b1d5ccb12c8e9e73d46d6026352d9eff4326fe12958f6fbc4e",
          "big_format5": "6f6d3dd4cac802df09049d52e7f0b7848824c8673017b3f5be9b4ba79fda22c3"}


def _registry_of(name):
    if name == "big_format5":
        from tests import corpus as C
        g = C.make("big_format5")
        return P.registry_from_format5(g["index"], g["index"], lambda uid, i: g[uid][str(i)])
    return B.sc_registry(CORPUS[name]) if name in CORPUS else B.registry_of(B.SCENARIOS[name]())


def _total(reg) -> int:
    index, parts = P.registry_to_format5(reg)
    return 2 * len(index) + sum(len(p) for ps in parts.values() for p in ps)


def _steps(reg):
    for h in reg.histories.values():
        for e in h.entries:
            yield e.step if e.step is not None else S.step_from_bytes(e.blob)


def step_digest(reg) -> str:
    """What every step of the registry holds, as uncompressed encoding 3 bytes (no encoding 5, no codec)."""
    return hashlib.sha256(b"".join(S.step_to_bytes(s, "none", QUICK) for s in _steps(reg))).hexdigest()


def _reload(reg):
    index, parts = P.registry_to_format5(reg)
    return P.registry_from_format5(index, index, lambda uid, i: parts[uid][i])


def _grid(n, lift=0.0):
    p = (np.arange(n * 3, dtype=np.float32) // 3) * np.float32(0.01)
    p[::97] += np.float32(lift)
    return Snapshot({"verts": n}, {POSITION_KEY: p, "edges": (np.arange(n * 2, dtype=np.int32) + 1) // 2,
                                   "sharp": np.ones(n, np.bool_)})


def _registry(steps):
    reg = Registry()
    h = History("0123456789abcdef", ["o"])
    h.entries = [Entry(step=s) for s in steps]
    h.cursor = len(steps)
    reg.histories[h.uid] = h
    reg.by_object["o"] = h.uid
    return reg


def _topo(seq, n=4000):
    return Step(seq, "Extrude", "EDIT", "o", time=1.79e9 + seq, kind=TOPO, before=_grid(n), after=_grid(n + 60, 0.5))


def _parts_of(reg):
    index, parts = P.registry_to_format5(reg)
    return index, [p for ps in parts.values() for p in ps]


def _blobs(part):
    _first, offs, lens, _crcs, _metas = N.part_read(part)
    return [bytes(part[o:o + n]) for o, n in zip(offs, lens)]


def test_corpus_round_trip_is_exact():
    """Every corpus file (formats 1 to 5) reads as the build before #175 read it, and a save and load of it gives
    back every step exactly; a second save writes the same bytes."""
    for name in DIGEST:
        reg = _registry_of(name)
        want = step_digest(reg)
        assert want == DIGEST[name], f"{name}: the steps read differently than before #175"
        back = _reload(reg)
        assert step_digest(back) == want, name
        assert _parts_of(back) == _parts_of(_reload(back)), name


def test_old_files_read_the_same():
    """The pinned digests cover every corpus file and the format 5 one (so the test above compares against the build
    before #175)."""
    assert set(DIGEST) == set(CORPUS) | {"big_format5"}, sorted(DIGEST)


def test_save_writes_raw_steps_at_normal_effort():
    """Raw steps go out at normal effort, not quick (the packer's later strong pass is unchanged)."""
    rng = np.random.default_rng(175)
    pos = rng.random(30000, dtype=np.float32)
    steps = []
    for i in range(6):
        new = pos.copy()
        new[i * 3000:i * 3000 + 2500] += np.float32(0.01)
        steps.append(Step(i + 1, "Draw", "SCULPT", "o", time=1.79e9 + i, kind=DELTA,
                          deltas=[D.diff(POSITION_KEY, pos, new)]))
        pos = new
    reg = _registry(steps)
    (part,) = _parts_of(reg)[1]
    infos = [N.step_info(b) for b in _blobs(part)]
    assert [i[13] for i in infos] == [False] * 6, "raw steps saved quickly"
    assert step_digest(_reload(reg)) == step_digest(reg)


def test_topology_steps_save_in_encoding_5():
    """A step with snapshots that is not written quickly is encoding 5, smaller than encoding 3 and read back exactly;
    written quickly (the crash journal) it stays encoding 3."""
    st = _topo(1)
    b5, b3 = S.step_to_bytes(st, "auto"), S.step_to_bytes(st, "auto", QUICK)
    assert (N.step_encoding(b5), N.step_encoding(b3)) == (5, 3)
    assert len(b5) < 0.8 * len(b3), (len(b5), len(b3))
    assert 5 in N.ENCODINGS
    for b in (b5, S.recompress(b3)):
        back = S.step_from_bytes(b)
        assert S.same_step(back, st) and S.same_step(RS.step_from_bytes(b), st)
        assert S.step_to_bytes(back, "none", QUICK) == S.step_to_bytes(st, "none", QUICK)
    reg = _registry([_topo(i + 1) for i in range(3)])
    (part,) = _parts_of(reg)[1]
    assert [b[10] for b in _blobs(part)] == [5, 5, 5]
    assert step_digest(_reload(reg)) == step_digest(reg)


def test_a_save_repacks_old_strong_topology_steps():
    """#175 phase 3: topology steps a build before encoding 5 left packed strong in encoding 3 (the packer never
    touches a strong step again) go out in encoding 5 at the first save after the file is opened, smaller and read
    back exactly; the save after that keeps the step parts that save built."""
    enc5, RS._enc5 = RS._enc5, lambda *a: None
    try:
        olds = [RS.step_to_bytes(_topo(i + 1), "zstd", strong=True) for i in range(3)]
    finally:
        RS._enc5 = enc5
    assert [b[10] for b in olds] == [3, 3, 3] and all(S.recompress(b) is None for b in olds)
    reg = Registry()
    h = History("0123456789abcdef", ["o"])
    h.entries = [Entry(blob=b, meta=S.read_header(b)["meta"]) for b in olds]
    h.cursor = 3
    reg.histories[h.uid], reg.by_object["o"] = h, h.uid
    want = step_digest(reg)
    reg = _reload(reg)                                  # opened from a file: its steps in step parts
    (part,) = _parts_of(reg)[1]
    assert [b[10] for b in _blobs(part)] == [5, 5, 5]
    assert len(part) < 0.8 * sum(len(b) for b in olds), (len(part), sum(len(b) for b in olds))
    assert step_digest(reg) == want and step_digest(_reload(reg)) == want
    (again,) = _parts_of(reg)[1]
    assert again is part


def test_a_save_refreshes_old_quick_raw_steps():
    """#175 phase 4: raw steps a build before #175 wrote in the quick form (topology steps in encoding 3, strokes
    with the quick flag: a save kept the newest raw steps quick) go out as this build writes raw steps (normal
    effort, topology steps in encoding 5) at the first save after the file is opened, smaller and read back exactly;
    the save after that keeps the step parts that save built."""
    from tests.reference import format5 as RF
    reg = Registry()
    h = History("0123456789abcdef", ["o"])
    pos = (np.arange(30000, dtype=np.float32) // 3) * np.float32(0.01)
    strokes = []
    for i in range(3):
        new = pos.copy()
        new[i * 3000:i * 3000 + 2500] += (0.01 * np.sin(np.arange(2500) / 40)).astype(np.float32)
        strokes.append(Step(i + 4, "Draw", "SCULPT", "o", time=1.79e9 + i, kind=DELTA,
                            deltas=[D.diff(POSITION_KEY, pos, new)]))
        pos = new
    h.entries = [Entry(step=_topo(i + 1)) for i in range(3)] + [Entry(step=s) for s in strokes]
    h.cursor = 6
    reg.histories[h.uid], reg.by_object["o"] = h, h.uid
    want = step_digest(reg)
    normal, RF.NORMAL = RF.NORMAL, QUICK                # what a save wrote before #175: raw steps quick
    try:
        index, parts = RF.registry_to_format5(reg)
    finally:
        RF.NORMAL = normal
    (old,) = [p for ps in parts.values() for p in ps]
    assert [(b[10], b[12] & 8) for b in _blobs(old)] == [(3, 0)] * 3 + [(3, 8)] * 3     # 8: written quickly
    reg = P.registry_from_format5(index, index, lambda uid, i: parts[uid][i])
    assert step_digest(reg) == want
    (part,) = _parts_of(reg)[1]
    new = _blobs(part)
    assert [(b[10], b[12] & 8) for b in new] == [(5, 0)] * 3 + [(3, 0)] * 3
    assert len(part) < 0.8 * len(old), (len(part), len(old))
    assert all(len(n) < len(o) for n, o in zip(new[3:], _blobs(old)[3:]))
    assert step_digest(reg) == want and step_digest(_reload(reg)) == want
    (again,) = _parts_of(reg)[1]
    assert again is part


def test_metas_compressed_index_plain_and_format_6():
    """The metas go out through zstd (a codec blob: first byte 3); the index part's JSON stays plain and says format 6,
    so a build before #175 says "saved by a newer Hindsight" and keeps the history untouched
    (test_bl_history_size_older) instead of setting it aside as unreadable. Parts written before #175 (format 5,
    plain metas) read the same."""
    reg = B.registry_of(B.sc_objects())
    index, parts = _parts_of(reg)
    doc = N.index_read(index)
    assert index[8:8 + len(doc)] == doc and json.loads(doc)["format"] == json.loads(doc)["version"] == 6
    for p in parts:
        n, ml = struct.unpack_from("<II", p, 12)
        assert p[20 + 12 * n + 4] == 3, "metas stored as they are"
        assert N.part_read(p)[4][:1] == b"["
    old_index = N.index_build(json.dumps(dict(json.loads(doc), format=5, version=5)).encode())
    assert P.registry_from_format5(old_index, None, lambda uid, i: None).load_report["format"] == 5
    p = parts[0]
    first, offs, lens, crcs, metas = N.part_read(p)
    blobs = [p[o:o + k] for o, k in zip(offs, lens)]
    table = struct.pack("<4sQII", b"HSP5", first, len(blobs), len(metas)) + b"".join(
        struct.pack("<QI", len(b), c) for b, c in zip(blobs, crcs))
    old = table + struct.pack("<I", zlib.crc32(table)) + metas + struct.pack("<I", zlib.crc32(metas)) + b"".join(blobs)
    assert N.part_read(old)[1:] == (N.part_read(old)[1], lens, crcs, metas)
    back = P.registry_from_format5(old_index, index, lambda uid, i: old if i == 0 else None)
    assert sum(len(h.entries) for h in back.histories.values()) >= len(blobs)


def test_damaged_compressed_json_is_damage():
    """A codec blob of metas that doesn't decode, behind a good CRC-32: the metas count as damaged (the steps still
    read). (The index part's JSON is never compressed: see test_metas_compressed_index_plain_and_format_6.)"""
    reg = B.registry_of(B.sc_objects())
    index, parts = _parts_of(reg)
    p = bytearray(parts[0])
    n, ml = struct.unpack_from("<II", p, 12)
    at = 20 + 12 * n + 4
    p[at + 5:at + ml] = bytes(ml - 5)
    struct.pack_into("<I", p, at + ml, zlib.crc32(p[at:at + ml]))
    r = N.part_read(bytes(p))
    assert r[4] is None and r[2] == N.part_read(parts[0])[2]


def test_encoding_5_hostile_bytes():
    """Flipped bits (behind a good step CRC) and cuts in an encoding 5 step: refused as damage or read, the same way
    by the engine and the reference decoder, never anything else."""
    b = S.step_to_bytes(_topo(1, 600), "auto")
    rng = np.random.default_rng(1750)
    for i in range(400):
        x = bytearray(b)
        if i % 4 == 3:
            x = x[:int(rng.integers(11, len(x)))]
        else:
            x[int(rng.integers(10, len(x)))] ^= 1 << int(rng.integers(8))
        if len(x) > 8:
            struct.pack_into("<I", x, 4, zlib.crc32(x[8:]))
        got, why = [], ""
        for dec in (S.step_from_bytes, RS.step_from_bytes):
            try:
                got.append(S.step_to_bytes(dec(bytes(x)), "none", QUICK))
            except (S.CorruptStep, RS.CorruptStep) as e:
                got.append("damaged")
                why = str(e)
        # as in test_damaged_blobs (test_core_native_steps.py): a zstd frame the engine's libzstd reads and an older
        # one in python-zstandard (Blender 4.2: 1.5.0) refuses; only that, and only with an older one
        if (equiv.PY_ZSTD < equiv.ENGINE_ZSTD and got[0] != "damaged" and got[1] == "damaged"
                and "decompression error" in why):
            continue
        assert got[0] == got[1], (i, [g if g == "damaged" else len(g) for g in got], x[:60])


def test_sizes_within_budget():
    """Each corpus file and bench input saves within its pinned size (MARGIN over this build's)."""
    todo = dict(BUDGET, **(SLOW if os.environ.get("HS_SIZE_ALL") else {}))
    have = os.path.isfile(os.path.join(B.CORPUS, "100k.json"))
    over = []
    for name, budget in todo.items():
        if name.startswith("sculpt") and not have:
            print(f"  {name}: skipped (no stroke corpus at {B.CORPUS})")
            continue
        n = _total(_registry_of(name))
        print(f"  {name}: {n:,} bytes (budget {budget:,})")
        if n > budget * (1 + MARGIN):
            over.append((name, n, budget))
    assert not over, over


for fn in R.chosen([test_corpus_round_trip_is_exact, test_old_files_read_the_same,
                    test_save_writes_raw_steps_at_normal_effort, test_topology_steps_save_in_encoding_5,
                    test_a_save_repacks_old_strong_topology_steps,
                    test_a_save_refreshes_old_quick_raw_steps, test_metas_compressed_index_plain_and_format_6,
                    test_damaged_compressed_json_is_damage, test_encoding_5_hostile_bytes, test_sizes_within_budget]):
    R.run(fn)
R.finish()
