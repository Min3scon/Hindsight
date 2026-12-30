# mv_m.py ours|main MODE... : steps made in MODE, the slider back to each place, the mode left by hand, entered and left again; then a change there and the walk
import os, subprocess, sys, tempfile
if sys.argv[1] != "in":
    t, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if sys.argv[1] == "ours" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
    for m in sys.argv[2:]:
        e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "in", m], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=900)
        L = [l for l in r.stdout.splitlines() if l.startswith("ML")]
        print("\n".join(x[:420] for x in L) or "ML", sys.argv[1], m, "" if len(L) == 4 else "NOT ALL " + (r.stdout + r.stderr)[-500:].replace("\n", " / "), flush=True)
    sys.exit(0)
sys.path.insert(0, os.getcwd())
import tests.harness as H
H.run, H.finish = (lambda *a, **k: None), (lambda *a, **k: None)
import bpy, bmesh, hashlib
import numpy as np
from tests import test_bl_dyntopo as D, test_bl_texture_paint as X, t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime
C, K = bpy.context, sys.argv[2]
MODE = "SCULPT" if K == "DYNTOPO" else K


def tick():
    runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()


def info():
    i = runtime.scrub_info(C) or {"pos": 0, "len": 0}
    return i["pos"], i["len"]


def state(ob):
    assert ob.mode == "OBJECT"
    h = hashlib.sha1()
    for k, v in sorted(H.snapshot(ob).items()): h.update(k.encode() + v.tobytes())
    h.update(repr([[(g.group, round(g.weight, 4)) for g in v.groups] for v in ob.data.vertices]).encode())
    for i in bpy.data.images: h.update(X.pixels(i).tobytes())
    return h.hexdigest()[:8]


def visit(ob, seed, change=True):
    H.enter(ob, MODE); tick()
    if K == "DYNTOPO" and not ob.use_dynamic_topology_sculpting: bpy.ops.sculpt.dynamic_topology_toggle(); runtime.commit(ob); tick()
    if change:
        if K == "SCULPT": H.fake_stroke(ob, seed)
        if K == "DYNTOPO": D.in_object_mode(ob, D.subdivide)
        if K == "VERTEX_PAINT": H.fake_stroke(ob, seed, channel="bytecolor")
        if K == "WEIGHT_PAINT": ob.vertex_groups[0].add(list(range(seed * 9, seed * 9 + 30)), 0.1 * seed, "REPLACE")
        if K == "TEXTURE_PAINT": X.paint(bpy.data.images["Tex0"], seed)
        if K == "EDIT":
            bm = bmesh.from_edit_mesh(ob.data)
            for v in list(bm.verts)[seed * 5:seed * 5 + 20]: v.co *= 1.1
            bmesh.update_edit_mesh(ob.data)
        else: runtime.commit(ob)
    H.enter(ob, "OBJECT"); tick(); tick()


for glob in (True, False):
    for everything in (True, False):
        ob = X.setup()[0]; C.scene.hindsight.use_global = glob
        prefs.FORCE["record_texture_painting"] = prefs.FORCE["record_dyntopo"] = True
        ob.vertex_groups.new(name="G").add(range(20), 0.5, "REPLACE")
        H.enter(ob, "VERTEX_PAINT"); H.enter(ob, "OBJECT")
        if everything: L.track_all()
        visit(ob, 0, False)
        want = {info()[0]: state(ob)}; bad = []; modes = set()
        for s in (1, 2, 3): visit(ob, s); want[info()[0]] = state(ob)
        n = info()[1]; ps = sorted(want)

        def walk(what, order):
            for p in order:
                runtime.goto(C, p, final=True); tick(); modes.add(ob.mode)
                for k in ("left", "again"):
                    if k == "again": H.enter(ob, MODE); tick()
                    H.enter(ob, "OBJECT"); tick(); tick()
                    if (info(), state(ob)) != ((p, n), want[p]): bad.append((what, k, p, n, info(), "shape right" if state(ob) == want[p] else "SHAPE WRONG"))
        first = (ps, n, len(set(want.values())))
        if len(ps) < 3: print('ML', K, 'Global' if glob else 'own', 'Everything' if everything else 'sculpts', 'NOT RECORDED: places', *first, flush=True); continue
        walk("walk", [ps[i] for i in (-2, 1, 0, 1, -1, 0, 1)])
        if not bad:
            visit(ob, 5); want = {**{p: want[p] for p in ps[:2]}, info()[0]: state(ob)}; n = info()[1]; ps = sorted(want)
            walk("after a change", [ps[i] for i in (-1, 1, 0, 1, -1)])
        print("ML", K, "Global" if glob else "own", "Everything" if everything else "sculpts", "places", *first, "modes", sorted(modes), "then", (ps, n), "BAD" if bad else "ok", len(bad), bad[:2], flush=True)
