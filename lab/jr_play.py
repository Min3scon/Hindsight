"""jr_play.py MODE: runs every case in each tree (ours, noline = ours without reach()'s new half, base); one process each."""
import os, shutil, statistics, subprocess, sys, tempfile, time
NEW = " and not any(map(_rt()._scene_history, moved))"
CASES = ["two", "renamed", "globaloff", "both", "gone", "recordoff", "untick_hide", "untick_coll", "drag", "end", "end_control", "end_only_ctrlz"]


def trees():
    w, b, d = os.environ["HS_W"], os.environ["HS_BASE"], tempfile.mkdtemp()
    shutil.copytree(os.path.join(w, "tests"), os.path.join(d, "t", "tests"))
    n = os.path.join(d, "noline")
    shutil.copytree(os.path.join(w, "hindsight"), os.path.join(n, "hindsight"))
    p = os.path.join(n, "hindsight", "bl", "datarec.py")
    s = open(p, encoding="utf-8").read()
    assert s.count(NEW) == 1
    open(p, "w", encoding="utf-8").write(s.replace(NEW, ""))
    return os.path.join(d, "t"), {"ours": (w, os.environ["HS_ENG"]), "noline": (n, os.environ["HS_ENG"]), "base": (b, os.environ["HS_BASE_ENG"])}


def main(mode):
    t, tr = trees()
    todo = [(k, c, i) for i, c in enumerate(CASES) for k in tr] if mode == "cases" else \
        [(k, "price" + mode[5:], i) for i in range(4) for k in (list(tr) if i % 2 == 0 else list(tr)[::-1])]
    for k, c, i in todo:
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([tr[k][0], tr[k][1], t]), JR_T=t, PYTHONHASHSEED=str(1000 + i))
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "one", k, c], env=env, capture_output=True, text=True, errors="replace")
        out = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
        print("\n".join(out) or f"RESULT {k} {c} NOTHING rc {r.returncode} {(r.stdout + r.stderr)[-900:]}", flush=True)


def one(tree, case):
    sys.path.append(os.environ["JR_T"])
    import bpy, hindsight
    from tests import test_bl_script_scenes as S
    from tests.t1_real_undo import RealUndo
    import tests.harness as H
    from hindsight.bl import datarec, runtime
    from tests import t1_gate_lib as L
    want = {"ours": os.environ["HS_W"], "base": os.environ["HS_BASE"]}.get(tree, "noline")
    assert want in hindsight.__file__, hindsight.__file__
    say = lambda *a: print("RESULT", tree, case, *a, flush=True)
    C, D = bpy.context, bpy.data
    if case.startswith("price"):
        n = int(case[5:])
        S.H.fresh()
        S.prefs.FORCE["record_scope"] = "EVERYTHING"
        o = S.H.make_mesh(8, name="O")
        me = D.meshes.new("m")
        for i in range(n):
            C.scene.collection.objects.link(D.objects.new(f"X{i}", me))
        C.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        S.look()
        C.scene.hindsight.use_global = True

        def mat(name):
            o.data.materials.append(D.materials.new(name))
            C.view_layer.update()
            datarec.finish_operation("mat")
            S.look()

        def jumps(what, a, b):
            ts = {a: [], b: []}
            for _ in range(20):
                for g in (a, b):
                    t0 = time.perf_counter()
                    runtime.global_goto(C, g, True)
                    ts[g].append((time.perf_counter() - t0) * 1000)
                    S.look()
            say(what, "back", round(statistics.median(ts[a]), 1), "forward", round(statistics.median(ts[b]), 1), "ms; tracked", len(datarec.tracked_uids()), "scenes", len(D.scenes))
        S.move()
        S.move()
        k = S.length()
        jumps("one scene, a move:", k - 1, k)
        mat("M1")
        k = S.length()
        jumps("one scene, a material:", k - 1, k)
        S.act(lambda: D.scenes.new("T1"))
        S.act(lambda: D.scenes.remove(D.scenes["T1"]))
        k = S.length()
        jumps("the scene's deletion (back = it comes back):", k - 1, k)
        mat("M2")
        k = S.length()
        jumps("a material after a deleted scene:", k - 1, k)
        H.finish() if hasattr(H, "finish") else os._exit(0)
    S.start()
    places, bad = {}, []
    hide = lambda ob, sc, v=True: D.objects[ob].hide_set(v, view_layer=D.scenes[sc].view_layers[0])
    W = lambda label, f: S.work(places, label, f)
    new = lambda s: W("scene " + s, lambda: D.scenes.new(s))
    rem = lambda s: W("delete " + s, lambda: D.scenes.remove(D.scenes[s]))
    u = RealUndo()
    W("add B", lambda: H.make_mesh(8, name="B"))
    walked = True
    if case == "two":
        new("T1"); W("hide B", lambda: hide("B", "Scene")); new("A1"); rem("T1"); rem("A1"); W("move O", S.shift("O"))
        S.walk(places, "walk", bad)
        n = S.length(); S.jump(1); S.jump(n - 3); S.jump(n)
    elif case == "renamed":
        new("T1"); rem("T1"); W("move O", S.shift("O"))
        C.view_layer.update()
        for _ in "12":
            S.act(bpy.ops.ed.undo)
        places.clear()
        W("rename", lambda: setattr(D.scenes["T1"], "name", "Z9")); W("hide B", lambda: hide("B", "Scene")); rem("Z9"); W("move B", S.shift("B"))
    elif case == "globaloff":
        new("T1"); rem("T1"); W("move O", S.shift("O")); S.act(bpy.ops.ed.undo); S.act(bpy.ops.ed.undo)
        W("mat", lambda: D.objects["O"].data.materials.append(D.materials.new("M")))
        C.scene.hindsight.use_global = False
        C.view_layer.objects.active = D.objects["O"]
        was, h = S.contents(), runtime.history_of(D.objects["O"])
        for p in (*range(len(h.entries), -1, -1), *range(len(h.entries) + 1)):
            runtime.goto(C, p); S.look()
            S.contents() == was or bad.append(("Global off", p, "steps changed"))
            was = S.contents()
        C.scene.hindsight.use_global = True
        places.clear()
    elif case == "both":
        new("T1"); W("link B", lambda: D.scenes["T1"].collection.objects.link(D.objects["B"]))
        W("hide B in T1", lambda: hide("B", "T1")); W("move B", S.shift("B")); rem("T1"); W("move O", S.shift("O"))
    elif case == "gone":
        new("T1"); rem("T1"); W("mat", lambda: D.objects["O"].data.materials.append(D.materials.new("M"))); W("hide O", lambda: hide("O", "Scene")); W("move B", S.shift("B"))
    elif case == "recordoff":
        new("T1"); W("hide B", lambda: hide("B", "Scene"))
        h = runtime.reg().history_for(S.idmap.uid_of(D.objects["B"]))
        h.enabled = False
        rem("T1"); W("move O", S.shift("O"))
        n = S.length(); was = S.contents()
        for g in (n - 1, n - 2, n - 1, n):
            S.jump(g)
        S.contents() == was or bad.append("steps changed with B's Record off")
        h.enabled = True; S.look(); walked = False
    elif case.startswith("untick"):
        new("T1"); rem("T1"); W("move O", S.shift("O"))
        n, was = S.length(), S.steps()
        c = D.collections.new("K") if "coll" in case else None
        if c:
            C.scene.collection.children.link(c); C.view_layer.update(); datarec.finish_operation("coll"); S.look(); n, was = S.length(), S.steps()
        (c.objects.link(D.objects["B"]) if c else hide("B", "Scene"))
        runtime.global_goto(C, n - (3 if c else 2), True); S.look()
        now = S.steps()
        say("the person's change right before the jump: made", sorted(now[x] for x in now if x not in was), "cut", len([x for x in was if x not in now]), "len", n, "->", S.length(), "T1 back:", "T1" in D.scenes)
        S.jump(S.length())
        say("at the end B is hidden:", D.objects["B"].hide_get(), "in K:", bool(c and "B" in c.objects))
        places.clear()
    elif case == "drag":
        new("T1"); rem("T1"); W("mat", lambda: D.objects["O"].data.materials.append(D.materials.new("M"))); W("move O", S.shift("O"))
        n, was = S.length(), S.contents()
        S.bar([n, n - 1, n - 2, n - 3])
        S.contents() == was or bad.append(("drag to where T1 is", "steps changed", len(was), len(S.contents())))
        S.jump(S.length())
        S.bar([S.length(), 2, S.length()])
    elif case.startswith("end"):
        if case == "end":
            new("T1"); D.scenes["T1"].collection.objects.link(D.objects.new("InT1", None)); C.view_layer.update(); datarec.finish_operation("in T1"); S.look()
            rem("T1")
        else:
            W("move O first", S.shift("O")) if case == "end_control" else (new("T1"), rem("T1"))
        S.act(bpy.ops.ed.undo)
        look = lambda: (sorted(D.scenes.keys()), "O.x", round(D.objects["O"].location.x, 2), "B.x", round(D.objects["B"].location.x, 2), {k: v for k, v in runtime.scrub_info(C).items() if k in ("pos", "len")})
        say("after Ctrl+Z:", *look())
        if case != "end_only_ctrlz":
            say("move B:", S.act(lambda: (S.shift("B")(), C.view_layer.update(), datarec.finish_operation("move B"), bpy.ops.ed.undo_push(message="m"))), *look())
        n = S.length()
        S.jump(n - 1); say("slider one back:", *look())
        S.jump(n); say("slider to the end:", *look())
        places.clear()
    if walked:
        S.walk(places, "walk", bad)
    S.jump(S.length())
    for _ in "12":
        m = W("move B", S.shift("B"))
        m == (["move B"], 0) or bad.append(("work after", m))
    say("bad", len(bad), *[str(x)[:330] for x in bad[:3]])
    os._exit(0)


one(*sys.argv[2:4]) if sys.argv[1] == "one" else main(sys.argv[1])
