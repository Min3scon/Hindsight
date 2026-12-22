"""Quitting Blender while the engine's threads pack a topology, write the journal and delete old files: every step is in
the journal, the old files are gone, Blender ends by itself. Needs a real Blender: the suite's own when it runs in one,
or HS_BLENDER=path (a bpy module quits in another way)."""
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT] + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]   # Blender ignores it

STEPS, OLD = 5, 20
WAYS = {"end": lambda: None,                                 # the script ends, and Blender with it
        "quit_blender": lambda: __import__("bpy").ops.wm.quit_blender(),
        "sys_exit": lambda: sys.exit(0)}


def child(way, d):
    import bpy
    import numpy as np
    import tests.harness as H
    import hindsight
    from hindsight.bl import persistence as P, runtime
    from hindsight.core import journal as J, native, topopack

    H.fresh()
    hindsight.__addon_enabled__, hindsight.__addon_order__ = True, 0     # as addon_utils.enable leaves it
    off = hindsight.unregister

    def unregister():
        off()
        open(os.path.join(d, "off"), "w").close()
    hindsight.unregister = unregister
    ob = H.make_mesh(2000)
    H.enter(ob, "SCULPT")
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "t.blend"))
    P.BIG_RECORD[0] = 0
    native.ENGINE.journal_writer_delay(0.2)
    for s in range(STEPS):
        H.fake_stroke(ob, s, n=40)
        assert H.commit(ob) is not None
    a = np.random.default_rng(1).integers(0, 1 << 30, 30_000_000, dtype=np.int32)
    runtime._PACKING["big"] = (None, None, topopack.pack_start({"edge": a}))
    for i in range(OLD):
        path = os.path.join(d, f"old{i}")
        with open(path, "wb") as fh:
            fh.write(bytes(1 << 20))
        P._remove_later(path)
    with open(os.path.join(d, "state.json"), "w") as fh:
        json.dump({"pending": J.writer_pending(), "packing": not runtime._PACKING["big"][2].done(),
                   "journal": P.current_journal().path, "t": time.time()}, fh)
    WAYS[way]()


def quits(way):
    import bpy
    from hindsight.core.journal import Journal
    from tests import runner
    exe = os.environ.get("HS_BLENDER") or bpy.app.binary_path
    if not exe:
        raise runner.Skip("a bpy module, not Blender (HS_BLENDER=path runs it)")
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([exe, "-b", "--factory-startup", "--python-exit-code", "3", "--python", os.path.abspath(__file__),
                            "--", "child", way, d], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           errors="replace", timeout=180, env={**os.environ, "HS_TEST_TMP_OWNER": "parent"})
        end = time.time()
        assert os.path.exists(os.path.join(d, "state.json")), r.stdout[-3000:]
        with open(os.path.join(d, "state.json")) as fh:
            st = json.load(fh)
        off, left = os.path.exists(os.path.join(d, "off")), [n for n in os.listdir(d) if n.startswith("old")]
        j = Journal(st["journal"])
        held = sum(rec[0] == "STEP" for rec in j.read())
        j.close()
        print(f"  {way}: exit {r.returncode}, add-on switched off {off}, {st['pending']} records and a pack under way "
              f"{st['packing']}, steps in the journal {held}/{STEPS}, old files left {len(left)}, "
              f"{end - st['t']:.1f} s to quit", flush=True)
        assert st["pending"] and st["packing"], f"(test sanity) nothing under way: {st}"
        assert r.returncode == 0, r.stdout[-3000:]
        assert held == STEPS, f"{held} of {STEPS} steps in the journal"
        assert not left, left
        assert off or way == "sys_exit"


def test_the_script_ends():
    quits("end")


def test_quit_blender():
    quits("quit_blender")


def test_sys_exit():
    quits("sys_exit")


if __name__ == "__main__":
    if sys.argv[-3:-2] == ["child"]:
        child(*sys.argv[-2:])
    else:
        import tests.harness as H
        for fn in (test_the_script_ends, test_quit_blender, test_sys_exit):
            H.run(fn)
        H.finish()
