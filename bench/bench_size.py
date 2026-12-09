"""#175: how many bytes a format 5 history takes inside the .blend, and where they go.

    <python with bpy or numpy + zstandard> bench/bench_size.py [--engine DIR] [scenario ...] [--json OUT]

Each scenario is a history (or many) made with the core alone, no Blender: the steps older than the newest
RAW are packed and recompressed at the strong setting (as the packer leaves them while the user is idle), the
newest RAW stay raw (a save encodes them), then `persist.registry_to_format5` makes the parts a save puts in
the .blend. The parts are taken apart and every byte is counted once:

  index        the index part and its copy (#43)
  tables       each step part's step table and CRCs
  metas        each step part's metas (JSON, through zstd level 3 since #175)
  heads        each step's prefix (magic, CRC, header length) and binary header (label, mode, target, extra)
  deltas       the step bodies' delta records       } compressed: the body's compressed bytes shared out by
  snaps        before, after and extra snapshots    } the size each section compresses to on its own (zstd 19);
  records      data records (JSON)                  } raw: the exact section lengths

Scenarios: the history files in tests/fixtures (corpus_*), tests/corpus.py's big_format5, and generated
sessions (sculpt on the real strokes of .tmp/corpus when present, modelling, many objects, a long time-lapse,
hair, multires), and some of those as the 0.25.0 engine saved them, opened by this build (older_*: #175 phase 3,
the first save after opening). Every scenario is made from a fixed seed, so a build's numbers are the same on every run.
"""
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import numpy as np                                                          # noqa: E402
import zstandard                                                            # noqa: E402

from hindsight.core import codec, delta, persist, step as stepmod          # noqa: E402
from hindsight.core.history import History                                  # noqa: E402
from hindsight.core.registry import Registry                                # noqa: E402
from hindsight.core.types import (CORNER_EDGE_KEY, CORNER_VERT_KEY, DATA, DELTA, EDGE_VERTS_KEY,  # noqa: E402
                                  FACE_OFFSETS_KEY, POSITION_KEY, TOPO, DataChange, Entry, Snapshot, Step,
                                  make_key)

RAW = 64                    # the newest steps of a history kept raw (SETTINGS.raw_steps)
CORPUS = os.environ.get("HS_STROKE_CORPUS", os.path.join(ROOT, ".tmp", "corpus"))
T0 = 1.79e9


def _uid(i):
    return f"{i:016x}"


# ------------------------------------------------------------------------------------------- scenarios
def _strokes(rng, pos, n, k, label="Sculpt"):
    """n strokes on `pos` (float32, flat): each moves a run of about k vertices along a smooth falloff."""
    nv = pos.size // 3
    steps = []
    for i in range(n):
        kk = max(1, int(k * (0.5 + rng.random())))
        s = int(rng.integers(0, max(1, nv - kk)))
        fall = np.sin(np.linspace(0, np.pi, kk, dtype=np.float32)) ** 2
        new = pos.copy()
        new.reshape(-1, 3)[s:s + kk] += (2e-3 * fall)[:, None] * rng.standard_normal(3).astype(np.float32)
        steps.append(Step(seq=0, label=label, mode="SCULPT", target="", time=0.0, kind=DELTA,
                          deltas=[delta.diff(POSITION_KEY, pos, new)], extra={}))
        pos = new
    return steps


def _grid(w, h):
    """A w x h grid of quads: its counts and the five mesh arrays, row by row (a new row adds at the end)."""
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    pos = np.stack([xs.ravel() * 0.01, ys.ravel() * 0.01, np.zeros(w * h, np.float32)], 1).ravel()
    q = (np.arange(h - 1)[:, None] * w + np.arange(w - 1)[None, :]).ravel()
    corner = np.stack([q, q + 1, q + w + 1, q + w], 1).astype(np.int32)
    ev = {}
    cedge = np.empty_like(corner)
    for f, c in enumerate(corner):
        for j in range(4):
            e = (min(c[j], c[(j + 1) % 4]), max(c[j], c[(j + 1) % 4]))
            cedge[f, j] = ev.setdefault(e, len(ev))
    edges = np.array(list(ev), dtype=np.int32).ravel()
    nf = len(corner)
    return pos, {"POINT": w * h, "EDGE": len(ev), "FACE": nf, "CORNER": nf * 4}, {
        EDGE_VERTS_KEY: edges, CORNER_VERT_KEY: corner.ravel(), CORNER_EDGE_KEY: cedge.ravel(),
        FACE_OFFSETS_KEY: (np.arange(nf + 1) * 4).astype(np.int32)}


def sc_sculpt(tag):
    """Real strokes recorded in Blender on the generated test models (bench_codec's corpus)."""
    sys.path.insert(0, HERE)
    import bench_codec
    bench_codec.CORPUS = CORPUS
    from hindsight.core.types import split_key
    meta = json.load(open(os.path.join(CORPUS, tag + ".json")))
    z = np.load(os.path.join(CORPUS, tag + ".npz"))
    state = {}
    for name in z.files:
        if name.startswith("base|"):
            state[name[5:]] = z[name].view(np.uint32 if z[name].dtype.itemsize == 4 else z[name].dtype).ravel().copy()
    steps = []
    for st in bench_codec.load_corpus(tag):
        ds = []
        for r in st["recs"]:
            if r.key not in state:
                state[r.key] = np.zeros(meta["counts"][split_key(r.key)[1]] * r.new.shape[1], r.new.dtype)
            old = state[r.key]
            new = old.copy()
            new.reshape(r.new.shape[0] and -1 or 1, r.new.shape[1])[r.idx] = r.new
            d = delta.diff(r.key, old, new, r.exists)
            if d is not None:
                ds.append(d)
            state[r.key] = new
        if ds:
            steps.append(Step(seq=0, label="Sculpt", mode="SCULPT", target="", time=0.0, kind=DELTA, deltas=ds,
                              extra={}))
    return {"obj": steps}


def sc_timelapse():
    """A long session: 10,000 strokes on a 50k-vertex mesh, each about 1% of it."""
    rng = np.random.default_rng(3)
    pos, _c, _a = _grid(224, 224)
    return {"obj": _strokes(rng, pos, 10000, 500)}


def sc_modelling():
    """Edit Mode modelling: 300 steps on a 60 x 60 grid, a third of them topology steps (a row extruded, before
    and after snapshots), the rest moves of a few vertices."""
    rng = np.random.default_rng(4)
    w, h = 60, 60
    pos, counts, arrs = _grid(w, h)
    steps = []
    for i in range(300):
        if i % 3 == 0:
            before = Snapshot(dict(counts), {POSITION_KEY: pos.view(np.uint32).copy(), **arrs})
            h += 1
            p2, counts, arrs = _grid(w, h)
            p2[:pos.size] = pos
            p2[pos.size:].reshape(-1, 3)[:, 2] = 0.01 * i
            pos = p2
            after = Snapshot(dict(counts), {POSITION_KEY: pos.view(np.uint32).copy(), **arrs})
            steps.append(Step(seq=0, label="Extrude", mode="EDIT", target="", time=0.0, kind=TOPO,
                              before=before, after=after, extra={}))
        else:
            new = pos.copy()
            sel = rng.choice(pos.size // 3, size=int(rng.integers(1, 40)), replace=False)
            new.reshape(-1, 3)[sel] += rng.standard_normal(3).astype(np.float32) * 0.05
            steps.append(Step(seq=0, label="Move", mode="EDIT", target="", time=0.0, kind=DELTA,
                              deltas=[delta.diff(POSITION_KEY, pos, new)], extra={}))
            pos = new
    return {"obj": steps}


def sc_objects():
    """Record everything on a busy scene: 300 objects, each moved, rotated or scaled 1 to 12 times."""
    rng = np.random.default_rng(6)
    out = {}
    for o in range(300):
        loc = rng.standard_normal(3).tolist()
        steps = []
        for _ in range(int(rng.integers(1, 13))):
            new = (np.asarray(loc) + rng.standard_normal(3) * 0.3).tolist()
            prop = ["location", "rotation_euler", "scale"][int(rng.integers(0, 3))]
            steps.append(Step(seq=0, label="Move", mode="OBJECT", target="", time=0.0, kind=DATA, extra={},
                              records=[DataChange("xform", _uid(10_000 + o), {prop: (loc, new)})]))
            loc = new
        out[f"o{o}"] = steps
    return out


def sc_hair():
    """Hair curves (D134): 120 combs of a 2,000-curve, 16-point hair; each step holds the shape before and after
    as data records (geometry_of: sizes and generic attributes as lists)."""
    rng = np.random.default_rng(7)
    nc, npc = 2000, 16
    pos = (rng.standard_normal((nc, 1, 3)) + np.linspace(0, 1, npc)[None, :, None] * [0, 0, 0.2]).astype(np.float32)
    uv = rng.random((nc, 2)).astype(np.float32)

    def geo(p):
        return {"sizes": [npc] * nc, "attrs": {
            "position": ["POINT", "FLOAT_VECTOR", [float(x) for x in p.ravel()]],
            "surface_uv_coordinate": ["CURVE", "FLOAT2", [float(x) for x in uv.ravel()]]}}
    steps = []
    old = geo(pos)
    for _ in range(120):
        c = int(rng.integers(0, nc - 200))
        pos = pos.copy()
        pos[c:c + 200, 1:] += (rng.standard_normal(3) * 0.01).astype(np.float32)
        new = geo(pos)
        steps.append(Step(seq=0, label="Comb", mode="SCULPT_CURVES", target="", time=0.0, kind=DATA, extra={},
                          records=[DataChange("object", _uid(20_000), {"data:geometry": (old, new)})]))
        old = new
    return {"hair": steps}


def sc_multires():
    """Multires (multires.py): 24 Sculpt Mode visits of a level 3 mesh (2,000 base faces); each step is a TOPO
    step whose before and after hold the mesh's .blend bytes compressed with zstd, as an int8 channel."""
    rng = np.random.default_rng(8)
    key = make_key("multires:blob", "POINT", "INT8")
    disp = np.zeros((8000, 64, 3), np.float32)
    head = rng.integers(0, 256, 60_000, dtype=np.uint8).tobytes()       # the .blend's other blocks

    def blob():
        raw = head + disp.tobytes()
        return np.frombuffer(codec.compress(raw, "zstd"), dtype=np.int8).copy()
    prev = blob()
    steps = []
    for _ in range(24):
        g = int(rng.integers(0, 7000))
        disp[g:g + 800] += (rng.standard_normal((800, 64, 3)) * 1e-3).astype(np.float32)
        cur = blob()
        steps.append(Step(seq=0, label="Sculpt", mode="SCULPT", target="", time=0.0, kind=TOPO,
                          before=Snapshot({"POINT": prev.size}, {key: prev}),
                          after=Snapshot({"POINT": cur.size}, {key: cur}), extra={"multires": 1}))
        prev = cur
    return {"mr": steps}


def sc_registry(path):
    with open(os.path.join(ROOT, "tests", "fixtures", path), "rb") as fh:
        return persist.registry_from_bytes(fh.read())


SCENARIOS = {
    "sculpt_100k": lambda: sc_sculpt("100k"),
    "sculpt_remesh": lambda: sc_sculpt("100k_remesh"),
    "sculpt_500k": lambda: sc_sculpt("500k"),
    "timelapse": sc_timelapse,
    "modelling": sc_modelling,
    "objects": sc_objects,
    "hair": sc_hair,
    "multires": sc_multires,
}
CORPUS_FILES = ("beta1_format1.hsr", "beta2wip_format2.hsr", "beta2wip_format3.hsr",
                "beta2/both/scene_hindsight/history.hsr", "older_builds/beta3_both/scene_hindsight/history.hsr")


def registry_of(histories):
    """A registry holding `histories` ({name: [Step]}): seq and time numbered in order, the newest RAW of each
    raw and the rest packed at the strong setting."""
    reg = Registry()
    seq = 1
    for i, (name, steps) in enumerate(histories.items()):
        uid, target = _uid(i + 1), _uid(1000 + i)
        h = History(uid, [target])
        ents = []
        for j, st in enumerate(steps):
            st.seq, st.target, st.time = seq, target, T0 + seq * 2.5
            seq += 1
            if j < len(steps) - RAW:
                b = stepmod.step_to_bytes(st, "auto")
                b = stepmod.recompress(b) or b
                ents.append(Entry(blob=b, meta=stepmod.read_header(b)["meta"]))
            else:
                ents.append(Entry(step=st))
        h.entries, h.cursor = ents, len(ents)
        reg.histories[uid] = h
        reg.by_object[target] = uid
    reg.next_seq = seq
    return reg


# ------------------------------------------------------------------------------------------- taking apart
_PART = struct.Struct("<4sQII")
_Z = zstandard.ZstdCompressor(level=19)


def _steps_of(part):
    magic, _first, n, mlen = _PART.unpack_from(part)
    assert magic == b"HSP5", magic
    rows = [struct.unpack_from("<QI", part, 20 + 12 * i) for i in range(n)]
    off = 20 + 12 * n + 4 + mlen + 4
    out = []
    for ln, _crc in rows:
        out.append(bytes(part[off:off + ln]))
        off += ln
    return 20 + 12 * n + 4, mlen + 4, out


def step_parts(b):
    """{part: (compressed, raw)} of one step blob."""
    out = {k: [0, 0] for k in ("heads", "deltas", "snaps", "records")}
    if b[:4] != b"HSS3":                     # a format 1 or 2 step: all of it is counted as its body
        out["deltas"] = [len(b), len(b)]
        return out
    hlen = struct.unpack_from("<H", b, 8)[0]
    out["heads"] = [10 + hlen, 10 + hlen]
    h = stepmod.read_header(b)
    raw = codec.decompress(b[10 + hlen:], h["raw"])
    sec = {"snaps": sum(h[k] or 0 for k in ("before", "after", "snaps")), "records": h["records"] or 0}
    sec["deltas"] = len(raw) - sec["snaps"] - sec["records"]
    pieces, o = {}, 0
    for k in ("deltas", "snaps", "records"):         # body order: deltas, before, after, snaps, records
        pieces[k] = raw[o:o + sec[k]]
        o += sec[k]
    alone = {k: len(_Z.compress(v)) if v else 0 for k, v in pieces.items()}
    body = len(b) - 10 - hlen
    tot = sum(alone.values()) or 1
    for k in pieces:
        out[k] = [body * alone[k] / tot, sec[k]]
    return out


OLDER = ("modelling", "multires", "timelapse", "objects")      # older_<name>: saved by the 0.25.0 engine


def _older_engine():
    """The 0.25.0 engine (the build before #175, hindsight/wheels) unpacked under .tmp, or None."""
    import glob
    import platform
    import zipfile
    out = os.path.join(ROOT, ".tmp", "older_engine")
    if os.path.isdir(os.path.join(out, "hindsight_native")):
        return out
    tag = {"x86_64": "x86_64", "AMD64": "x86_64", "aarch64": "aarch64", "arm64": "arm64"}.get(platform.machine(), "?")
    plat = {"Linux": "manylinux", "Darwin": "macosx", "Windows": "win"}.get(platform.system(), "?")
    for w in glob.glob(os.path.join(ROOT, "hindsight", "wheels", "hindsight_native-0.25.0-*.whl")):
        if plat in w and tag in w.replace("amd64", "x86_64"):
            zipfile.ZipFile(w).extractall(out)
            return out
    return None


def older_registry(name):
    """#175 phase 3: scenario `name` as the 0.25.0 engine saved it (its packed topology steps strong in encoding 3,
    its raw steps quick), opened by this build: its steps in the step parts read."""
    import pickle
    import subprocess
    import tempfile
    eng = _older_engine()
    if eng is None:
        return None
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "older.pickle")
        env = dict(os.environ, PYTHONPATH=eng)
        subprocess.run([sys.executable, os.path.abspath(__file__), "--dump-older", name, out], env=env, check=True)
        with open(out, "rb") as fh:
            index, parts = pickle.load(fh)
    return persist.registry_from_format5(index, index, lambda uid, i: parts[uid][i])


def _dump_older(name, out):
    import pickle
    index, parts = persist.registry_to_format5(registry_of(SCENARIOS[name]()), "auto")
    with open(out, "wb") as fh:
        pickle.dump((bytes(index), {uid: [bytes(p) for p in ps] for uid, ps in parts.items()}), fh)


def measure(reg):
    t = time.perf_counter()
    index, parts = persist.registry_to_format5(reg, "auto")
    save_s = time.perf_counter() - t
    res = {k: [0, 0] for k in ("index", "tables", "metas", "heads", "deltas", "snaps", "records")}
    res["index"] = [2 * len(index), 2 * len(index)]
    nsteps = nparts = 0
    for plist in parts.values():
        for p in plist:
            nparts += 1
            tb, mb, blobs = _steps_of(p)
            res["tables"][0] += tb
            res["tables"][1] += tb
            res["metas"][0] += mb
            res["metas"][1] += mb
            for b in blobs:
                nsteps += 1
                for k, (c, r) in step_parts(b).items():
                    res[k][0] += c
                    res[k][1] += r
    total = 2 * len(index) + sum(len(p) for pl in parts.values() for p in pl)
    t = time.perf_counter()
    group = {"index": index, "index_copy": index,
             **{uid: {str(i): p for i, p in enumerate(ps)} for uid, ps in parts.items()}}
    persist.registry_from_format5(index, index, lambda uid, i: group[uid][str(i)])
    load_s = time.perf_counter() - t
    return {"steps": nsteps, "parts": nparts, "total": total, "save_s": save_s, "load_s": load_s,
            **{k: [round(c), r] for k, (c, r) in res.items()}}


COLS = ("index", "tables", "metas", "heads", "deltas", "snaps", "records")


def row(name, r):
    cells = "".join(f"{r[k][0]:>10,}" for k in COLS)
    return f"{name:<22}{r['steps']:>7,}{r['total']:>12,}{r['total'] / max(1, r['steps']):>10,.0f}{cells}"


def main(argv):
    names = [a for a in argv if not a.startswith("--")]
    out = None
    if "--json" in argv:
        out = argv[argv.index("--json") + 1]
        names = [n for n in names if n != out]
    todo = {}
    for f in CORPUS_FILES:
        todo["corpus_" + os.path.basename(os.path.dirname(os.path.dirname(f)) or f).split(".")[0]
             if "/" in f else "corpus_" + f.split(".")[0]] = (lambda f=f: sc_registry(f))
    todo["big_format5"] = None
    todo.update({k: (lambda v=v: registry_of(v())) for k, v in SCENARIOS.items()})
    todo.update({"older_" + k: (lambda k=k: older_registry(k)) for k in OLDER})
    if names:
        todo = {k: v for k, v in todo.items() if any(n in k for n in names)}
    print(f"{'scenario':<22}{'steps':>7}{'total B':>12}{'B/step':>10}" + "".join(f"{k:>10}" for k in COLS))
    results = {}
    for name, make in todo.items():
        if name.startswith("sculpt") and not os.path.isfile(os.path.join(CORPUS, name[7:].replace(
                "remesh", "100k_remesh") + ".json")):
            print(f"{name:<22}skipped: no stroke corpus at {CORPUS}")
            continue
        if make is None:
            sys.path.insert(0, ROOT)
            from tests import corpus as C
            g = C.make("big_format5")
            idx = g["index"]
            reg = persist.registry_from_format5(idx, idx, lambda uid, i: g[uid][str(i)])
        else:
            reg = make()
        if reg is None:
            print(f"{name:<22}skipped: no 0.25.0 wheel for this platform in hindsight/wheels")
            continue
        r = measure(reg)
        results[name] = r
        print(row(name, r), flush=True)
    print("compressed bytes per part (index and its copy; tables and heads are stored as they are).")
    print("raw: " + "; ".join(f"{n} " + ", ".join(f"{k} {r[k][1]:,}" for k in ("deltas", "snaps", "records")
                                                      if r[k][1]) for n, r in results.items()))
    if out:
        with open(out, "w") as fh:
            json.dump(results, fh, indent=1)
    return results


if __name__ == "__main__":
    if sys.argv[1:2] == ["--dump-older"]:
        _dump_older(*sys.argv[2:4])
    else:
        main(sys.argv[1:])
