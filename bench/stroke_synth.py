#!/usr/bin/env python3
"""#16: the brush-stroke history the optimisation benchmarks run on, and the script that remakes it.

    python3 bench/stroke_synth.py [--verts 100000,1000000] [--out DIR] [--broad N] [--small N] [--seed S]

Writes <DIR>/stroke_data_<verts>/{strokes.npz, meta.json} (default DIR: $HS_STROKE_DATA, else <tmp>/hs_stroke_data).
Large files stay out of the repo: they are made on demand (bench/scenarios/strokes.py calls `ensure`) or with this CLI.

HONEST LIMIT: these strokes are NOT recorded from Blender's own brush operators in a real window. `sculpt.brush_stroke`
cannot move vertices where there is no GPU window (it returns FINISHED and changes nothing, tried under Xvfb on 5.3), so
the strokes are brush models run on a lat/long sphere grid (the mesh `bench_bl.make_mesh` builds): dabs along a path on
the surface, each with a falloff, applied one after the other to the running mesh, so later strokes sit on the shape the
earlier ones made. Seven brushes (draw, clay_strips, smooth, grab, inflate, crease, mask), a few broad strokes and many
small ones. Only the vertices a stroke changed are kept (index, new position or mask value), like a recorded step.
Needs only numpy; fully deterministic for a given (verts, broad, small, seed).
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile

import numpy as np

BRUSHES = ("draw", "clay_strips", "smooth", "grab", "inflate", "crease", "mask")
_WEIGHTS = (0.22, 0.14, 0.16, 0.10, 0.12, 0.12, 0.14)
DEFAULT_BROAD, DEFAULT_SMALL = 24, 280


def grid(n):
    """Rows and columns of bench_bl.make_mesh(n) (same formula): the mesh the strokes were made on."""
    rows = int(np.sqrt(n / 2))
    return rows, n // rows


def base_positions(rows, cols):
    th = np.repeat(np.linspace(0.05, np.pi - 0.05, rows), cols)
    ph = np.tile(np.linspace(0, 2 * np.pi, cols, endpoint=False), rows)
    co = np.stack([np.sin(th) * np.cos(ph), np.sin(th) * np.sin(ph), np.cos(th)], 1).astype(np.float32)
    return co.reshape(rows, cols, 3)


def _normals(p):
    gu = np.gradient(p, axis=0)
    gv = np.gradient(p, axis=1)
    n = np.cross(gv, gu)                       # outward on this grid
    return n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-12)


def _unit(p):
    return p / np.maximum(np.linalg.norm(p, axis=-1, keepdims=True), 1e-12)


def _dab(kind, box, u, c, R, s, mask, d):
    """One dab on the box (h, w, 3). `u` unit directions of the box, `c` dab centre, R world radius, s strength."""
    f = np.clip(1.0 - (d / R) ** 2, 0.0, 1.0) ** 2
    if kind == "mask":
        mask[...] = np.clip(mask + f * s, 0.0, 1.0)
        return
    if kind == "draw":
        box += _unit(box) * (s * R * 0.12 * f)[..., None]
    elif kind == "inflate":
        box += _normals(box) * (s * R * 0.10 * f)[..., None]
    elif kind == "crease":
        box += -_normals(box) * (s * R * 0.16 * f)[..., None] + (c - box) * (0.10 * s * f)[..., None]
    elif kind == "clay_strips":
        rad = np.linalg.norm(box, axis=-1)
        w = f.sum()
        target = (rad * f).sum() / w + 0.04 * s * R if w > 0 else rad
        box[...] = _unit(box) * (rad + (target - rad) * np.minimum(1.0, f * 0.7 * s + 0.2 * f))[..., None]
    elif kind == "smooth":
        pad = np.pad(box, ((1, 1), (1, 1), (0, 0)), mode="edge")
        avg = (pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:]) * 0.25
        box += (avg - box) * (min(0.9, s) * f)[..., None]


def _stroke(rng, kind, R, rows, cols, base, cur, mask):
    """Apply one stroke to cur (rows, cols, 3) or mask; return (idx, values) of what changed."""
    h = np.pi / rows                           # cell size, the same in both directions (cols = 2 * rows)
    s = float(rng.uniform(0.3, 1.0))
    th0 = float(rng.uniform(0.3 * np.pi, 0.7 * np.pi))
    ph0 = float(rng.uniform(0, 2 * np.pi))
    if kind == "grab":
        n_dabs, step = 1, 0.0
    else:
        n_dabs, step = int(rng.integers(3, 14)), R * 0.3
    a = float(rng.uniform(0, 2 * np.pi))
    path = [(th0, ph0)]
    for _ in range(n_dabs - 1):
        a += float(rng.normal(0, 0.25))
        th, ph = path[-1]
        path.append((float(np.clip(th + step * np.cos(a), 0.2, np.pi - 0.2)),
                     ph + step * np.sin(a) / max(np.sin(th), 0.3)))
    ths = [p[0] for p in path]
    phs = [p[1] for p in path]
    gdth = R * (1.4 if kind == "grab" else 1.0)          # grab: reach for the drag target as well
    r_lo = int(np.floor((min(ths) - gdth - 0.05) / h))
    r_hi = int(np.ceil((max(ths) + gdth - 0.05) / h))
    r_lo, r_hi = max(r_lo, 0), min(r_hi, rows - 1)
    rows_i = np.arange(r_lo, r_hi + 1)
    sin_min = max(min(np.sin(min(ths)), np.sin(max(ths))), 0.3)
    half = int(np.ceil((gdth / sin_min) / h)) + 2
    c_lo = int(np.floor(min(phs) / h)) - half
    c_hi = int(np.ceil(max(phs) / h)) + half
    c_hi = min(c_hi, c_lo + cols - 1)
    cols_i = np.arange(c_lo, c_hi + 1) % cols
    ix = np.ix_(rows_i, cols_i)
    u = _unit(base[ix])
    box = cur[ix].copy() if kind != "mask" else None
    mbox = mask[ix].copy() if kind == "mask" else None
    before = box.copy() if kind != "mask" else mbox.copy()
    cs = [np.array([np.sin(t) * np.cos(p), np.sin(t) * np.sin(p), np.cos(t)], np.float32) for t, p in path]
    if kind == "grab":
        f = cs[0]
        d = np.linalg.norm(u - f, axis=-1)
        drag = rng.normal(0, 1, 3).astype(np.float32)
        drag = drag / np.linalg.norm(drag) * R * float(rng.uniform(0.3, 0.9)) * s
        w = np.clip(1.0 - (d / R) ** 2, 0.0, 1.0) ** 2
        box += drag * w[..., None]
    else:
        for c in cs:
            d = np.linalg.norm(u - c, axis=-1)
            _dab(kind, box if kind != "mask" else None, u, c, R, s, mbox, d)
    cur_box = box if kind != "mask" else mbox
    changed = np.any(cur_box != before, axis=-1) if kind != "mask" else (cur_box != before)
    rr, cc = np.nonzero(changed)
    idx = (rows_i[rr].astype(np.int64) * cols + cols_i[cc]).astype(np.uint32)
    if kind == "mask":
        mask[ix] = mbox
        return idx, mbox[rr, cc].astype(np.float32)
    cur[ix] = box
    return idx, box[rr, cc].astype(np.float32).reshape(-1)


def content_hash(a):
    h = hashlib.sha256()
    for k in ("brush", "off", "voff", "idx", "val"):
        h.update(np.ascontiguousarray(a[k]).tobytes())
    return h.hexdigest()


def generate(nv, n_broad=DEFAULT_BROAD, n_small=DEFAULT_SMALL, seed=16):
    """The recorded history for a lat/long grid of about nv vertices: a dict of flat arrays (see `stroke`)."""
    rows, cols = grid(nv)
    rng = np.random.default_rng(seed)
    base = base_positions(rows, cols)
    cur = base.copy()
    mask = np.zeros((rows, cols), np.float32)
    plan = [("broad", i) for i in range(n_broad)] + [("small", i) for i in range(n_small)]
    order = rng.permutation(len(plan))
    brushes, idxs, vals = [], [], []
    for j in order:
        size = plan[j][0]
        b = int(rng.choice(len(BRUSHES), p=np.asarray(_WEIGHTS) / sum(_WEIGHTS)))
        R = float(rng.uniform(0.20, 0.34)) if size == "broad" else float(rng.uniform(0.015, 0.05))
        # a stroke must touch a few vertices at least: keep the radius above two cells
        R = max(R, 2.5 * np.pi / rows)
        idx, val = _stroke(rng, BRUSHES[b], R, rows, cols, base, cur, mask)
        if len(idx) == 0:
            continue
        brushes.append(b)
        idxs.append(idx)
        vals.append(val)
    a = {"nv": rows * cols, "rows": rows, "cols": cols, "seed": seed, "brush_names": list(BRUSHES),
         "brush": np.asarray(brushes, np.uint8),
         "off": np.concatenate([[0], np.cumsum([len(i) for i in idxs])]).astype(np.int64),
         "voff": np.concatenate([[0], np.cumsum([len(v) for v in vals])]).astype(np.int64),
         "idx": np.concatenate(idxs), "val": np.concatenate(vals)}
    a["hash"] = content_hash(a)
    return a


def stroke(a, i):
    """(brush name, flat vertex indices, values) of stroke i; values are (n, 3) positions, or (n,) for mask."""
    k = BRUSHES[int(a["brush"][i])]
    idx = a["idx"][a["off"][i]:a["off"][i + 1]]
    val = a["val"][a["voff"][i]:a["voff"][i + 1]]
    return k, idx, (val if k == "mask" else val.reshape(-1, 3))


def split(a, key):
    """The per-stroke pieces of the flat array `idx` or `val`."""
    offs = a["off"] if key == "idx" else a["voff"]
    return [a[key][offs[i]:offs[i + 1]] for i in range(len(a["brush"]))]


def default_dir():
    return os.environ.get("HS_STROKE_DATA") or os.path.join(tempfile.gettempdir(), "hs_stroke_data")


def path_of(out, verts):
    return os.path.join(out, f"stroke_data_{verts}")


def save(a, out, verts, n_broad=DEFAULT_BROAD, n_small=DEFAULT_SMALL):
    d = path_of(out, verts)
    os.makedirs(d, exist_ok=True)
    np.savez(os.path.join(d, "strokes.npz"), **{k: a[k] for k in ("brush", "off", "voff", "idx", "val")})
    meta = {k: a[k] for k in ("nv", "rows", "cols", "seed", "brush_names", "hash")}
    meta.update(strokes=int(len(a["brush"])), changed_vertices=int(len(a["idx"])), requested_verts=verts, broad=n_broad, small=n_small)
    with open(os.path.join(d, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    return d


def load(out, verts):
    d = path_of(out, verts)
    with open(os.path.join(d, "meta.json")) as f:
        a = json.load(f)
    z = np.load(os.path.join(d, "strokes.npz"))
    a.update({k: z[k] for k in z.files})
    return a


def ensure(verts, out=None, n_broad=DEFAULT_BROAD, n_small=DEFAULT_SMALL, seed=16):
    """Load the data for `verts` from `out`, making it first when it is missing, its recorded hash is wrong, or it was
    made with other settings (stroke counts, seed) than asked for."""
    out = out or default_dir()
    try:
        a = load(out, verts)
        if content_hash(a) == a["hash"] and (a["broad"], a["small"], a["seed"]) == (n_broad, n_small, seed):
            return a
    except (OSError, KeyError, ValueError):
        pass
    a = generate(verts, n_broad, n_small, seed)
    save(a, out, verts, n_broad, n_small)
    return a


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--verts", default="100000,1000000")
    ap.add_argument("--out", default=default_dir())
    ap.add_argument("--broad", type=int, default=DEFAULT_BROAD)
    ap.add_argument("--small", type=int, default=DEFAULT_SMALL)
    ap.add_argument("--seed", type=int, default=16)
    o = ap.parse_args(argv)
    for v in [int(x) for x in o.verts.split(",")]:
        a = generate(v, o.broad, o.small, o.seed)
        d = save(a, o.out, v, o.broad, o.small)
        print(f"{d}: {len(a['brush'])} strokes on {a['nv']} vertices, {len(a['idx'])} changed, hash {a['hash'][:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
