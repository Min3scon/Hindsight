"""#16: bench/stroke_synth.py makes the brush-stroke history the benchmarks run on (deterministic, every brush, broad and
small strokes), and bench/scenarios/strokes.py replays it. Run: <bpy python> tests/test_stroke_synth.py"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.argv = [sys.argv[0]]
import bpy  # noqa: E402
import tests.harness as H  # noqa: E402


def load():
    spec = importlib.util.spec_from_file_location("stroke_synth", os.path.join(ROOT, "bench", "stroke_synth.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_generation_is_deterministic_and_covers_the_brushes():
    sd = load()
    a = sd.generate(20_000, n_broad=4, n_small=30)
    b = sd.generate(20_000, n_broad=4, n_small=30)
    assert a["hash"] == b["hash"] and a["nv"] == b["nv"]
    assert set(a["brush_names"][i] for i in set(a["brush"].tolist())) == set(sd.BRUSHES)
    assert len(a["brush"]) == 34 and all(len(i) > 0 for i in sd.split(a, "idx"))
    sizes = sorted(len(i) for i in sd.split(a, "idx"))
    assert sizes[-1] > 20 * sizes[0], sizes      # a few broad strokes, many small ones
    import numpy as np
    assert np.isfinite(a["val"]).all() and int(a["idx"].max()) < a["nv"]


def test_save_load_roundtrip_and_cli_regenerates_the_same_data():
    sd = load()
    d = tempfile.mkdtemp()
    p = subprocess.run([sys.executable, os.path.join(ROOT, "bench", "stroke_synth.py"), "--verts", "5000",
                        "--out", d, "--broad", "2", "--small", "12"], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-400:]
    got = sd.load(d, 5000)
    assert got["hash"] == sd.generate(5000, n_broad=2, n_small=12)["hash"]
    assert json.load(open(os.path.join(d, "stroke_data_5000", "meta.json")))["hash"] == got["hash"]


def test_ensure_remakes_data_made_with_other_settings():
    sd = load()
    d = tempfile.mkdtemp()
    a = sd.ensure(5000, d, n_broad=2, n_small=12)
    b = sd.ensure(5000, d, n_broad=3, n_small=20)       # not the stale 2 + 12
    assert len(b["brush"]) != len(a["brush"]) and b["hash"] == sd.generate(5000, n_broad=3, n_small=20)["hash"]
    assert sd.ensure(5000, d, n_broad=3, n_small=20)["hash"] == b["hash"]
    c = sd.ensure(5000, d, n_broad=3, n_small=20, seed=7)
    assert c["hash"] != b["hash"] and c["seed"] == 7


def test_data_dirs_are_ignored_by_git():
    out = subprocess.run(["git", "check-ignore", "stroke_data_1000000/strokes.npz", "hs_stroke_data/x"], cwd=ROOT,
                         capture_output=True, text=True)
    assert out.returncode == 0 and len(out.stdout.split()) == 2, out.stdout


def test_strokes_scenario_replays_every_stroke():
    d = tempfile.mkdtemp()
    scenario = os.path.join(ROOT, "bench", "scenarios", "strokes.py")
    args = [scenario, ROOT, "--quick", "--only", "strokes_commit_100k"]
    exe = bpy.app.binary_path
    if exe:                                # the Blender binary's own python has no bpy: run it inside Blender
        script = os.path.join(d, "run.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(f"import runpy, sys\nsys.argv = {args!r}\nrunpy.run_path({scenario!r}, run_name='__main__')\n")
        cmd = [exe, "-b", "--factory-startup", "--python", script]
    else:
        cmd = [sys.executable, *args]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=dict(os.environ, HS_STROKE_DATA=d))
    # Blender prints its own lines around the result (on Windows "Not freed memory blocks" at the exit)
    found = [x for x in p.stdout.splitlines() if x.startswith("{")]
    assert found, (p.returncode, p.stdout[-600:], p.stderr[-1500:])
    r = json.loads(found[-1])["results"]["strokes_commit_100k"]
    assert "error" not in r and r["steps"] == r["strokes"] > 0, (r, p.stderr[-400:])
    assert "draw" in r["per_brush"] and "mask" in r["per_brush"]


H.run(test_generation_is_deterministic_and_covers_the_brushes)
H.run(test_save_load_roundtrip_and_cli_regenerates_the_same_data)
H.run(test_ensure_remakes_data_made_with_other_settings)
H.run(test_data_dirs_are_ignored_by_git)
H.run(test_strokes_scenario_replays_every_stroke)
