"""24.14 (#168) A/B: _dna_digest over the .blend snapshots tests/test_bl_adapters*.py take and one of each kind
tests/test_bl_snapdigest_engine.py snapshots, in alternating processes,
each root with its own engine (bench/suite.native_env: each root's wheel needs a file name of its own).

    <bpy python> bench/scenarios/oneoff/snapdigest_ab.py capture SNAP_DIR      # run the adapter tests, keep snapshots
    <bpy python> bench/scenarios/oneoff/snapdigest_ab.py ab A_ROOT B_ROOT SNAP_DIR [ROUNDS]

A round runs A, then B, each in a fresh process timing 15 passes of _dna_digest over every snapshot with the cache of
DNA layouts filled (as after a file's first read), and _dna_info cold (one DNA block read, best of 5). Prints per side
the best pass and the median of the round medians (ms), the ratio B/A of both and the spread of the round medians."""
import glob, hashlib, json, os, runpy, statistics, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))


def capture(out):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
    from hindsight.bl import multires
    os.makedirs(out, exist_ok=True)
    real = multires.snapshot_bytes

    def keep(idb):
        raw = real(idb)
        with open(os.path.join(out, hashlib.blake2b(raw, digest_size=8).hexdigest() + ".blend"), "wb") as fh:
            fh.write(raw)
        return raw
    multires.snapshot_bytes = keep
    import tests.harness as H
    import tests.runner as R

    def finish(code=None):      # the tests' own finish ends the process (os._exit)
        raise SystemExit(code)
    H.finish = R.finish = finish
    root = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
    for f in sorted(glob.glob(os.path.join(root, "tests", "test_bl_adapters*.py"))):
        try:
            runpy.run_path(f, run_name="__main__")
        except SystemExit:
            pass
    from tests import test_bl_snapdigest_engine as T     # and one of each kind the loose recorder snapshots
    T._snaps()
    print(len(os.listdir(out)), "snapshots")


def timed(root, snaps):
    sys.path.insert(0, root)
    from hindsight.bl import multires
    from hindsight.bl.adapters import snapdigest as sd
    assert os.path.normcase(os.path.abspath(sd.__file__)).startswith(os.path.normcase(os.path.abspath(root))), sd.__file__
    raws = []
    for f in sorted(glob.glob(os.path.join(snaps, "*.blend"))):
        raw = open(f, "rb").read()
        raws.append((raw, multires.blend_blocks(raw)))
    cold = []
    for _ in range(5):
        t = time.perf_counter()
        sd._dna_info(*raws[0])
        cold.append((time.perf_counter() - t) * 1e3)
    sd._DINFO.clear()
    for raw, blocks in raws:
        sd._dna_digest(raw, blocks)
    passes = []
    for _ in range(15):
        t = time.perf_counter()
        for raw, blocks in raws:
            sd._dna_digest(raw, blocks)
        passes.append((time.perf_counter() - t) * 1e3)
    print(json.dumps({"n": len(raws), "bytes": sum(len(r) for r, _ in raws), "pass": passes, "cold": min(cold)}))


def ab(a, b, snaps, rounds):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE))))
    import suite
    out = {"A": [], "B": []}
    for r in range(rounds):
        for side, root in (("A", a), ("B", b)):
            p = subprocess.run([sys.executable, __file__, "time", root, snaps], capture_output=True, text=True,
                               env=suite.native_env(root))
            out[side].append(suite.last_json(p.stdout) or {"error": p.stderr[-400:]})
            print(f"round {r + 1} {side} done", out[side][-1].get("error", ""), file=sys.stderr, flush=True)
    first = out["A"][0]
    print(f"{first['n']} snapshots, {first['bytes'] / 1e6:.2f} MB, {rounds} alternating rounds")
    for key in ("pass", "cold"):
        row = {}
        for side in "AB":
            per = [x[key] if key == "cold" else statistics.median(x[key]) for x in out[side]]
            best = min(x[key] if key == "cold" else min(x[key]) for x in out[side])
            row[side] = (best, statistics.median(per), (max(per) - min(per)) / min(per))
        (ba, ma, sa), (bb, mb, sb) = row["A"], row["B"]
        print(f"{key:5} A best {ba:.3f} ms median {ma:.3f} | B best {bb:.3f} median {mb:.3f} | B/A {bb / ba:.2f}, "
              f"{mb / ma:.2f} | spread {sa:.0%} / {sb:.0%}")
    print("RAW " + json.dumps(out))


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "capture":
        capture(sys.argv[2])
    elif mode == "time":
        timed(sys.argv[2], sys.argv[3])
    else:
        ab(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]) if len(sys.argv) > 5 else 5)
