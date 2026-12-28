"""rs5_lab.py diag | price KIND | evp A B | fault I | crash N | anything rs2_lab.py knows. Only RESULT lines count."""
import json, os, statistics, subprocess, sys, time
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
T = {"cure": (E["HS_W"], E["HS_ENG"]), "base": (E["HS_BASE"], E["HS_BASE_ENG"])}
mode, *a = sys.argv[1:]


def run(w, *cmd, prev=False):
    env = dict(E, PYTHONPATH=os.pathsep.join((*T[w], HERE)), BROWSER="true", **({"HS_PREVIEWS": "1"} if prev else {}))
    r = subprocess.run([sys.executable, *cmd], env=env, cwd=T[w][0], capture_output=True, text=True, errors="replace", timeout=1600)
    return r.returncode, r.stdout + r.stderr


def failed(o):
    return sorted({n for l in o.splitlines() if l.startswith("FAILED:") for n in l[8:].replace(",", " ").split()})


if mode == "one":               # inside: one tree's price
    W, KIND = a
    sys.path[:0] = [W]
    import bpy, hindsight, tests
    tests.__path__.append(E["HS_W"] + "/tests")      # (the base has no such file)
    import tests.test_bl_group_copied as G
    from hindsight.bl import datarec, runtime
    assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(W)), hindsight.__file__
    G.start(5)
    D, link = bpy.data, bpy.context.scene.collection.objects.link
    me = D.meshes.new("m")
    if KIND == "points":
        me.vertices.add(1000000)
        me.vertices.foreach_set("co", [float(i % 997) for i in range(3000000)])
        link(D.objects.new("X", me))
    for i in range(0 if KIND == "points" else 1000):
        link(D.objects.new("X%d" % i, me if KIND == "objects" else me.copy()))
        if KIND == "materials":
            m = D.materials.new("M%d" % i); m.use_nodes = True
            D.objects["X%d" % i].data.materials.append(m)
    G.L.track_all(); datarec.finish_operation("many"); G.look()
    for z in (1.0, 2.0, 3.0):
        G.act(lambda: D.objects["O"].location.__setitem__(2, z))
    n, was, out = G.count(), G.which(), []
    for i in range(16):
        to = n - 1 - i % 2 * -1
        t = time.perf_counter(); runtime.goto(bpy.context, to); out.append((time.perf_counter() - t) * 1000)
        assert D.objects["O"].location[2] == (3.0 if to == n else 2.0), "the jump didn't happen"
        G.look()
    assert G.which() == was, "steps made or cut"
    print("ONE", round(statistics.median(out), 2), flush=True)
    os._exit(0)
elif mode == "price":
    got = {"cure": [], "base": []}
    for i in range(5):
        for w in ("base", "cure"):
            o = run(w, os.path.abspath(__file__), "one", T[w][0], a[0])[1]
            v = [float(l.split()[1]) for l in o.splitlines() if l.startswith("ONE")]
            if not v:
                print("RESULT price BROKEN", w, a[0], o[-500:], flush=True); sys.exit(1)
            got[w] += v
    m = {w: statistics.median(v) for w, v in got.items()}
    print("RESULT price", a[0], got, "more ms a jump:", round(m["cure"] - m["base"], 2), "OK" if m["cure"] - m["base"] <= 10 else "TOO MUCH", flush=True)
elif mode == "evp":
    bad = {}
    want = int(a[1]) - int(a[0]) + 1
    for w in T:
        o = run(w, HERE + "/hk4_ev.py", T[w][0], "all", a[0] + "-" + a[1], prev=True)[1]
        ev = [json.loads(l[15:]) for l in o.splitlines() if l.startswith("RESULT evening {")]
        bad[w] = {e["seed"]: e["bad"] for e in ev}
        print("RESULT ev", w, "played", len(ev), "of", want, sorted({l[15:] for l in o.splitlines() if l.startswith("RESULT product")}), "steps", sum(e["steps"] for e in ev), "bad", bad[w], flush=True)
        if len(ev) != want:
            print("RESULT ev BROKEN", w, [l for l in o.splitlines() if l.startswith("RESULT child")], flush=True)
            print(run(w, HERE + "/hk4_ev.py", T[w][0], a[0] + "-" + a[0], prev=True)[1][-1500:], flush=True)
            sys.exit(1)
    print("RESULT ev worse", {s: (b, bad["base"].get(s)) for s, b in bad["cure"].items() if any(v > (bad["base"].get(s) or {}).get(k, 0) for k, v in b.items())}, flush=True)
elif mode == "fault":
    F = [("runtime.py", 'if drag or context.mode == "OBJECT" and not (compared or IN_HANDLER[0]):', "if drag:"),
         ("datarec.py", "    _note_lost_groups(idb, st, data_keys)\n", ""),
         ("datarec.py", "k[1].startswith(adapters.keys.NGA_PREFIX) and v and", "False and v and"),
         ("adapters/animation.py", "if b.users > bool(b.use_fake_user) or isinstance(b, bpy.types.Material) else ()", "")]
    f, old, new = F[int(a[0])]
    p = T["cure"][0] + "/hindsight/bl/" + f
    s = open(p, encoding="utf-8").read(); assert s.count(old) == 1, (a, s.count(old))
    open(p, "w", encoding="utf-8").write(s.replace(old, new))
    red = {t: failed(run("cure", T["cure"][0] + "/tests/test_bl_%s.py" % t)[1]) for t in ("slider_rule", "group_copied")}
    print("RESULT fault", a[0], "RED" if any(red.values()) else "NOT SEEN", red, flush=True)
elif mode == "diag":
    p = T["cure"][0] + "/hindsight/bl/runtime.py"
    s = open(p, encoding="utf-8").read()
    for name, w, extra, text in (("as it is", "cure", "0", s), ("the update in every mode", "cure", "0", s.replace('context.mode == "OBJECT" and not (compared', "not (compared")),
                                 ("base", "base", "0", None), ("base, an update before each jump as a window does", "base", "1", None)):
        text and open(p, "w", encoding="utf-8").write(text)
        o = run(w, HERE + "/rs5_wp.py", T[w][0], extra)[1]
        print("RESULT diag", name, "\n".join(l[:400] for l in o.splitlines() if l.startswith("WP")) or o[-600:], flush=True)
elif mode == "crash":
    for i in range(int(a[0])):
        for w in T:
            rc, o = run(w, T[w][0] + "/tests/test_bl_crash_branch.py", prev=True)
            print("RESULT crash", i, w, "rc", rc, failed(o), flush=True)
else:
    os.execv(sys.executable, [sys.executable, HERE + "/rs2_lab.py", mode, *a])
