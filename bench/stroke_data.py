"""#16: realistic test data, a session of real brush strokes on the generated 1M and 100k meshes, recorded by
Hindsight in a real Blender window (sculpt brushes crash headless) and saved with its history.

    python bench/stroke_data.py [--blender all|5.2] [--sizes 1m,100k] [--seed 16] [--runs 1] [--out DIR]
                                [--models DIR] [--skip-build] [--py PYTHON_WITH_BPY]
    python bench/stroke_data.py read FILE.blend        (with bpy: writes the parts folder, prints the facts)

Needs a desktop session and a Blender 4.3 or later with a window (tests_ui/hs_ui.py finds them; brush assets
came in 4.3). Generated data stays out of the repo, in --out (default .tmp/stroke_data, git-ignored), per Blender:

    <out>/<blender>/stroke_<size>.blend   the scene with Hindsight's history in it (open it and scrub)
    <out>/<blender>/stroke_<size>/        the same history's format 5 parts as files (no bpy needed to load):
                                          index, and <object id>/<n> for each step part
    <out>/<blender>/stroke_<size>.json    manifest: seed, Blender, vertices, the plan's strokes, steps, bytes,
                                          one content hash per step, generation seconds, repeat comparison

`load(path)` gives a parts group ({"index", "index_copy", uid: {"0": bytes, ...}}) from either form, the shape
tests/corpus.py's make("big_format5") gives, so `persist.registry_from_format5(g["index"], g["index_copy"],
lambda uid, i: g[uid][str(i)])` reads it. --runs 2 or more remakes each file and compares it with the first.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load(path):
    """The parts group of a stroke_<size>.blend (needs bpy) or of its parts folder (no bpy)."""
    if path.endswith(".blend"):
        sys.path.insert(0, ROOT)
        from tests import corpus
        return corpus.payload(path, "parts")
    g = {}
    for uid in os.listdir(path):
        if uid != "index":
            sub = os.path.join(path, uid)
            g[uid] = {n: open(os.path.join(sub, n), "rb").read() for n in os.listdir(sub)}
    g["index"] = g["index_copy"] = open(os.path.join(path, "index"), "rb").read()  # a save writes the same twice
    return g


def facts(g):
    """Steps, bytes and one hash per step of what the step holds (label, kind and every delta), which is what a
    remake with the same seed must give again; the bytes also hold each step's time and the object's id."""
    import numpy as np
    sys.path.insert(0, ROOT)
    from hindsight.core import persist
    reg = persist.registry_from_format5(g["index"], g["index_copy"], lambda uid, i: g[uid][str(i)])
    content, labels = [], []
    for h in reg.histories.values():
        for e in h.entries:
            st = e.load()
            hh = hashlib.blake2b(f"{st.label}|{st.kind}|{st.mode}".encode(), digest_size=8)
            for dl in st.deltas:
                hh.update(f"{dl.key}|{int(getattr(dl, 'op', 0))}|{bool(dl.exists[0])}{bool(dl.exists[1])}".encode())
                hh.update(np.asarray(dl.idx).tobytes())
                hh.update(np.asarray(dl.vals).tobytes())
            content.append(hh.hexdigest())
            labels.append(st.label)
    steps = [b for uid in g if uid not in ("index", "index_copy") for b in g[uid].values()]
    every = hashlib.sha256(g["index"] + b"".join(sorted(steps))).hexdigest()
    return {"histories": len(reg.histories), "steps": len(content), "index_bytes": len(g["index"]),
            "step_part_bytes": sum(map(len, steps)), "parts_sha256": every, "labels": labels, "content": content}


def read(blend):
    """Inside a Python with bpy: write the parts folder next to the .blend and print its facts (last line)."""
    g = load(blend)
    folder = blend[:-len(".blend")]
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    with open(os.path.join(folder, "index"), "wb") as fh:
        fh.write(g["index"])
    for uid, ps in g.items():
        if uid in ("index", "index_copy"):
            continue
        os.makedirs(os.path.join(folder, uid))
        for n, b in ps.items():
            with open(os.path.join(folder, uid, n), "wb") as fh:
                fh.write(b)
    f = facts(load(folder))
    assert f == facts(g), "the parts folder reads back differently from the .blend"
    print(json.dumps(f))


def first_difference(a, b):
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), None if len(a) == len(b) else min(len(a), len(b)))


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["read"]:
        return read(argv[1])
    sys.path.insert(0, os.path.join(ROOT, "tests_ui"))
    import hs_ui
    from suite import native_env
    ap = argparse.ArgumentParser()
    ap.add_argument("--blender", default="", help="all, or a version prefix (default: the newest found)")
    ap.add_argument("--sizes", default="1m,100k")
    ap.add_argument("--seed", type=int, default=16)
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--out", default=os.path.join(ROOT, ".tmp", "stroke_data"))
    ap.add_argument("--models", default=os.path.join(ROOT, "test_models"))
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--py", default=sys.executable, help="Python with bpy, to read the saved history back")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--threads", default="1", help="Blender's -t: with more than one, a brush's sums over the mesh "
                    "(area normal, plane) add up in a different order each run, so a remake differs in the last bits")
    a = ap.parse_args(argv)
    found = hs_ui.find_blenders()
    blenders = hs_ui.select(found, a.blender) if a.blender else hs_ui.select(found, "all")[-1:]
    if not blenders:
        sys.exit("no Blender with a window found (tests_ui/hs_ui.py list)")
    sizes = a.sizes.split(",")
    for s in sizes:
        if not os.path.isfile(os.path.join(a.models, f"size_{s}.blend")):
            sys.exit(f"no size_{s}.blend in {a.models}: make it with python tests_ui/hs_ui.py models sizes")
    zip_path = hs_ui.DEFAULT_ZIP if a.skip_build else hs_ui.build(found)
    env = native_env(ROOT)
    for tag, exe in blenders:
        hs_ui.cli_install(tag, exe, zip_path)
        for size in sizes:
            manifest = None
            for run in range(a.runs):
                blend = os.path.join(a.out, tag, f"stroke_{size}{'' if run == 0 else f'_run{run}'}.blend")
                args = {"model": os.path.join(a.models, f"size_{size}.blend"), "obj": f"Blob_{size}",
                        "seed": str(a.seed), "out": blend}
                t0 = time.time()
                res, folder = hs_ui.run_one(tag, exe, "stroke_data", args, zip_path, a.timeout, False,
                                            [40, 40, 1600, 900], out_tag=f"{tag}_{size}_{run}",
                                            blender_args=["-t", a.threads])
                seconds = round(time.time() - t0, 1)
                fails = [c for c in res.get("checks", []) if not c.get("ok")]
                if not res.get("ok"):
                    print(f"FAIL {size} on {tag} run {run}: {res.get('error') or fails} (log {folder})")
                    break
                r = subprocess.run([a.py, os.path.abspath(__file__), "read", blend], env=env, capture_output=True,
                                   text=True)
                if r.returncode != 0:
                    print(f"FAIL reading {blend}: {r.stderr.strip()[-600:]}")
                    break
                f = json.loads(r.stdout.strip().splitlines()[-1])
                notes = res.get("notes", {})
                if manifest is None:
                    manifest = {"seed": a.seed, "blender": tag, "threads": a.threads, "size": size,
                                "verts": notes.get("verts"),
                                "region": notes.get("region"), "strokes": notes.get("strokes"),
                                "generation_seconds": seconds, "stroke_seconds": notes.get("stroke_seconds"),
                                "blend_bytes": os.path.getsize(blend), **f, "repeats": []}
                else:
                    manifest["repeats"].append({
                        "generation_seconds": seconds, "same_content": f["content"] == manifest["content"],
                        "first_different_step": first_difference(manifest["content"], f["content"]),
                        "same_bytes": f["parts_sha256"] == manifest["parts_sha256"],
                        "step_part_bytes": f["step_part_bytes"]})
                    if manifest["repeats"][-1]["same_content"]:     # else kept, to see where it differs
                        os.remove(blend)
                        shutil.rmtree(blend[:-len(".blend")], ignore_errors=True)
                print(f"ok   {size} on {tag} run {run}: {f['steps']} steps, {f['step_part_bytes']:,} B of step parts, "
                      f"{seconds} s" + (f", same content as run 0: {manifest['repeats'][-1]['same_content']}"
                                        if run else ""), flush=True)
            if manifest is not None:
                with open(os.path.join(a.out, tag, f"stroke_{size}.json"), "w") as fh:
                    json.dump(manifest, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
