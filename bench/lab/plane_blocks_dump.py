"""Plane-block lab (R098, #17), step 1: replay #16 strokes through core.step.record_step and print B per moved vertex and write ms;
    <bpy python> bench/lab/plane_blocks_dump.py NV [codec] [strong 0/1]   (DUMP=<file>: pickle the blobs; use codec none for plane_blocks.py)"""
import sys, time, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import numpy as np
from hindsight.core import step as S, types as T
nv = int(sys.argv[1]); codec = sys.argv[2] if len(sys.argv) > 2 else "auto"; strong = len(sys.argv) > 3 and sys.argv[3] == "1"
a = np.load(os.path.join(os.environ.get("HS_STROKE_DATA") or os.path.join(__import__("tempfile").gettempdir(), "hs_stroke_data"), f"stroke_data_{nv}", "strokes.npz"))
rows = int(np.sqrt(nv / 2)); cols = nv // rows
th = np.repeat(np.linspace(0.05, np.pi - 0.05, rows), cols); ph = np.tile(np.linspace(0, 2 * np.pi, cols, endpoint=False), rows)
co = np.stack([np.sin(th) * np.cos(ph), np.sin(th) * np.sin(ph), np.cos(th)], 1).astype(np.float32)
mask = np.zeros(len(co), np.float32)
B = ["draw", "clay_strips", "smooth", "grab", "inflate", "crease", "mask"]
import importlib.util
spec = importlib.util.spec_from_file_location("sd", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stroke_synth.py")); SD = importlib.util.module_from_spec(spec); spec.loader.exec_module(SD)
tot = {}; ts = []; blobs = []
for i in range(len(a["brush"])):
    k, idx, val = SD.stroke(a, i)
    if k == "mask":
        old = mask.copy(); mask[idx] = val; ch = [(T.make_key(".sculpt_mask", "POINT", "FLOAT"), old, mask, True, True)]
    else:
        old = co.copy(); co[idx] = val; ch = [(T.make_key("position", "POINT", "FLOAT_VECTOR"), old.reshape(-1), co.reshape(-1), True, True)]
    t = time.perf_counter()
    b = S.record_step("DELTA", i, 0.0, k, "SCULPT", "Obj", ch, codec=codec, strong=strong)
    ts.append((time.perf_counter() - t) * 1000)
    moved = int(np.count_nonzero((old != (mask if k == "mask" else co)).reshape(len(old), -1).any(1)))
    blobs.append(b)
    s = tot.setdefault(k, [0, 0]); s[0] += len(b); s[1] += moved
allb = sum(v[0] for v in tot.values()); allm = sum(v[1] for v in tot.values())
print(f"{nv} {codec} strong={strong}: {allb/allm:.4f} B/v  bytes {allb}  write median {np.median(ts):.3f} ms  " + " ".join(f"{k} {v[0]/v[1]:.2f}" for k, v in tot.items()))
if os.environ.get("DUMP"):
    import pickle; pickle.dump(blobs, open(os.environ["DUMP"], "wb"))
