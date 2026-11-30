"""#136 (24.8) A/B, core only: persist.replay of a journal read by the engine's Journal, no Blender.
replay_core_ab.py CODE_ROOT [N]. 'steps': SAVE, META, N STEP records of one history and a CURSOR onto an empty
registry; 'join': RESET (a join) then the history's N steps written again onto a registry holding them (settle).
One JSON line: best and median ms of REPS runs."""
import json, os, shutil, statistics, sys, tempfile, time
ROOT = sys.argv[1]; N = int(sys.argv[2]) if len(sys.argv) > 2 else 3000; REPS = 15
sys.path.insert(0, ROOT)
import numpy as np
from hindsight.core import journal, persist, registry, step, history
from hindsight.core.types import Step, ChannelDelta, DELTA, POSITION_KEY, Entry
rng = np.random.default_rng(1)
blobs = []
for seq in range(1, N + 1):
    idx = np.unique(rng.integers(0, 100000, size=2000).astype(np.uint32))
    vals = rng.integers(0, 2 ** 32, size=(len(idx), 3), dtype=np.uint64).astype(np.uint32)
    blobs.append(step.step_to_bytes(Step(seq=seq, label="Stroke", mode="SCULPT", target="obA", time=float(seq),
                                         kind=DELTA, deltas=[ChannelDelta(POSITION_KEY, idx, vals, (True, True))])))


def read(recs):
    d = tempfile.mkdtemp()
    try:
        j = journal.Journal(os.path.join(d, "j.hsj"))
        for r in recs:
            j.append(*r)
        j.close()
        j = journal.Journal(os.path.join(d, "j.hsj"), keep=True)
        try:
            return j.read()
        finally:
            j.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


plain = read([("SAVE", {"save_id": "x", "s": "s1"}, b""), ("META", {"hist": "H", "members": ["obA"]}, b"")]
             + [("STEP", {"hist": "H", "at": i, "s": "s1"}, b) for i, b in enumerate(blobs)]
             + [("CURSOR", {"hist": "H", "cursor": N - 5, "s": "s1"}, b"")])
join = read([("SAVE", {"save_id": "x", "s": "s1"}, b""), ("RESET", {"hist": "H", "s": "s1"}, b"")]
            + [("STEP", {"hist": "H", "at": i, "s": "s1"}, b) for i, b in enumerate(blobs)])


def empty():
    r = registry.Registry()
    r.save_id = "x"
    return r


def full():
    r = empty()
    h = history.History("H", ["obA"])
    h.entries = [Entry(blob=b, meta=step.read_header(b)["meta"]) for b in blobs]
    h.cursor = N
    r.histories["H"] = h
    r.by_object["obA"] = "H"
    return r


out = {}
for name, recs, mk in (("steps", plain, empty), ("join", join, full)):
    ts = []
    for _ in range(REPS):
        reg = mk()
        t = time.perf_counter()
        persist.replay(reg, recs)
        ts.append((time.perf_counter() - t) * 1000)
        assert len(reg.histories["H"].entries) == N, name
    out[name + "_min_ms"] = round(min(ts), 3)
    out[name + "_med_ms"] = round(statistics.median(ts), 3)
print("AB " + json.dumps(out), flush=True)
