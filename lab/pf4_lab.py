"""pf4_lab.py PART: suite N M PREV | own | fault | price. RESULT lines only; whole output in HS_OUT."""
import os, sys, subprocess, glob, time
W, BASE, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
HERE = os.path.dirname(os.path.abspath(__file__)); part = sys.argv[1]
def run(args, tree=W, eng="HS_ENG", tests=W, t=1500, tag="x", **env):
    e = {**os.environ, "HS_W": tree, "HS_T": tests, "BROWSER": "true", "PYTHONPATH": tree + os.pathsep + os.environ[eng], **env}
    try: p = subprocess.run([sys.executable, *args], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=t); rc, o = p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired: rc, o = "TIMEOUT", ""
    open(os.path.join(OUT, tag + ".txt"), "w").write(o); return rc, o
def reds(o): return [l[:110] for l in o.splitlines() if l.startswith(("FAIL ", "FAILED"))][:12]
if part == "suite":
    n, m, prev = int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    fs = sorted(glob.glob(os.path.join(W, "tests", "test_bl_*.py")) + glob.glob(os.path.join(W, "tests", "t1_*.py")))
    fs = [f for f in fs if "__main__" in open(f, encoding="utf-8").read()][n::m]; ok = 0
    for f in fs:
        b = os.path.basename(f)[:-3]; rc, o = run([f], t=600, tag=b, **({"HS_PREVIEWS": "1"} if prev == "1" else {}))
        ok += rc == 0
        if rc: print("RESULT RED", b, "rc", rc, reds(o), flush=True)
    print("RESULT suite", n, "previews", prev, "green", ok, "of", len(fs))
elif part == "own":
    for b in ("test_bl_no_paths", "test_bl_open_path"):
        rc, o = run([os.path.join(W, "tests", b + ".py")], tag=b); print("RESULT own", b, "rc", rc, "PASS", o.count("PASS "), reds(o), flush=True)
elif part == "play":
    for who, tree, eng in (("ours", W, "HS_ENG"), ("base", BASE, "HS_BASE_ENG")):
        rc, o = run([os.path.join(HERE, "pf4_play.py")], tree=tree, eng=eng, tests=W, tag="play" + who, HS_TT=W)
        print("\n".join(l[:300].replace("RESULT", "RESULT " + who, 1) for l in o.splitlines() if l.startswith("RESULT")) or o[-300:], flush=True)
elif part == "fault":
    P = os.path.join(W, "hindsight/bl/paths.py"); s = open(P, encoding="utf-8").read()
    for name, x, y in (("no spelling kept", "    if p != _text(k + t):", "    if False:"),
                       ("// before the first save", "_text(b) in (None, a, _near(show(b)))", "_text(b) in ()"),
                       ("saved elsewhere and back", "            _line(t, basename(t))", "            pass"),
                       ("the slider gives Blender's text", "    if s in (None, d) or", "    if True or")):
        assert s.count(x) == 1, (name, s.count(x)); open(P, "w", encoding="utf-8").write(s.replace(x, y))
        rc, o = run([os.path.join(W, "tests", "test_bl_no_paths.py")], tag="fault"); print("RESULT fault", name, "RED" if rc else "GREEN", reds(o), flush=True)
    open(P, "w", encoding="utf-8").write(s)
elif part == "price":
    got = {}
    for i in range(7):
        for who, tree, eng in (("ours", W, "HS_ENG"), ("base", BASE, "HS_BASE_ENG"))[::1 if i % 2 else -1]:
            rc, o = run([os.path.abspath(__file__), "inner"], tree=tree, eng=eng, tests=tree, tag=f"price{i}{who}")
            for l in o.splitlines():
                if l.startswith("MS "): _, k, v = l.split(); got.setdefault((k, who), []).append(float(v))
            if rc: print("RESULT price rc", rc, who, o[-300:].replace("\n", " | "))
    for k in sorted({k for k, _ in got}):
        a, b = (sorted(got.get((k, w), [0])) for w in ("ours", "base")); ma, mb = a[len(a) // 2], b[len(b) // 2]
        print(f"RESULT price {k} median {ma:.1f} beside {mb:.1f} ms = {100 * (ma / mb - 1) if mb else 0:+.1f} %, least {a[0]:.1f} beside {b[0]:.1f}, runs {len(a)}")
elif part == "inner":
    import tempfile; sys.path.insert(0, W)
    import bpy, tests.harness as H
    from tests import t1_gate_lib as L
    from tests.test_bl_evening_rest import look
    from hindsight.bl import datarec, prefs
    D, C = bpy.data, bpy.context
    def ms(k, g):
        a = time.perf_counter(); g(); print("MS", k, 1000 * (time.perf_counter() - a), flush=True)
    def begin(n):
        H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; me = H.make_mesh(8, name="O").data
        for i in range(n): C.scene.collection.objects.link(D.objects.new(f"o{i}", me))
        C.view_layer.update(); L.track_all(); datarec.finish_operation("start")
    def act(g):
        g(); C.view_layer.update(); bpy.ops.ed.undo_push(message="act"); datarec.finish_operation("act")
    t = tempfile.mkdtemp(); f = t + "/a.blend"; begin(0)
    def many():
        for i in range(1000):
            x = D.textures.new(f"t{i}", "IMAGE"); x.use_fake_user = True
            if i < 100: x.image = D.images.new(f"i{i}", 4, 4); x.image.source = "FILE"; x.image.filepath = f"{t}/tex/{i}.png"
    act(many); look(); bpy.ops.wm.save_as_mainfile(filepath=f)
    ms("save", lambda: bpy.ops.wm.save_mainfile()); ms("open", lambda: bpy.ops.wm.open_mainfile(filepath=f)); ms("look", look)
    begin(2000); look()
    for i in range(6):
        ms("step", lambda: act(lambda: setattr(D.objects[f"o{i}"], "location", (i + 1, 0, 0))))
    sys.stdout.flush(); os._exit(0)
