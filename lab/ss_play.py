"""sign-sus: linked copies played on two trees, compared by step id. ss_play.py -> both trees, every play; prints RESULT lines."""
import hashlib, json, os, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("HS_OUT") or HERE
PLAYS = ["three", "slotmod", "edit", "topo", "deleted", "deleted3", "single", "single3", "undo", "pause", "mask", "crash"]


def parent(only):
    trees = {"ours": (os.environ["HS_W"], os.environ["HS_ENG"]), "base": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
    tot = {}
    for mode in ("sculpt", "all"):
        for p in only or PLAYS:
            r = {}
            for t, (w, eng) in trees.items():
                env = dict(os.environ, PYTHONPATH=w + os.pathsep + eng, HS_PREVIEWS="1", BROWSER="cmd /c rem %s", SS_TREE=w)
                d = tempfile.mkdtemp()
                f = os.path.join(d, "r.json")
                for ph in (("1", "2") if p == "crash" else ("1",)):
                    q = subprocess.run([sys.executable, os.path.abspath(__file__), "child", p, mode, d, ph], env=env, cwd=w,
                                       capture_output=True, text=True, timeout=280, errors="replace")
                open(os.path.join(OUT, f"{p}-{mode}-{t}.log"), "w", encoding="utf-8").write(q.stdout[-30000:] + q.stderr[-6000:])
                r[t] = json.load(open(f)) if os.path.exists(f) else {"none": q.stderr[-200:]}
            o, b = r["ours"], r["base"]
            if "none" in o or "none" in b:
                print("RESULT", p, mode, "NO RESULT", {k: v.get("none") for k, v in r.items()}, flush=True)
                continue
            assert o["file"] != b["file"], (o["file"], b["file"])
            worse = [x for x in o["wrong"] if x not in b["wrong"] and x.split("@")[0] not in b["cut"]]
            better = [x for x in b["wrong"] if x not in o["wrong"]]
            cutw = [x for x in o["cut"] if x not in b["cut"]]
            unrec = [x for x in o["unrec"] if x not in b["unrec"]]
            made = len(o["made"]) > len(b["made"])
            bad = bool(worse or cutw or unrec or made or len(o["err"]) > len(b["err"]))
            tot[bad] = tot.get(bad, 0) + 1
            print("RESULT", p, mode, "WORSE" if bad else "ok", "| wrong ours", len(o["wrong"]), "base", len(b["wrong"]), "of", o["places"],
                  b["places"], "| cut", o["cut"], b["cut"], "| no step", o["unrec"], b["unrec"], "| made", o["made"][:3], b["made"][:3],
                  "| err", o["err"][:2], b["err"][:2], "| worse at", worse[:6], "better at", better[:4], o.get("rec", ""), b.get("rec", ""), flush=True)
    print("RESULT TOTAL worse", tot.get(True, 0), "ok", tot.get(False, 0), flush=True)


def child(play, mode, d, phase):
    import bpy, bmesh, numpy as np
    import hindsight
    import tests.harness as H
    from hindsight.bl import datarec, runtime
    assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(os.environ["SS_TREE"])), hindsight.__file__
    print("PRODUCT", hindsight.__file__)
    C, D = bpy.context, bpy.data
    truth, label, order, R = {}, {}, [], {"file": hindsight.__file__, "wrong": [], "cut": [], "made": [], "unrec": [], "err": [], "places": 0}
    path = os.path.join(d, "s.blend")

    def shape(o):
        a = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", a)
        return f"{len(a)}:" + hashlib.md5(np.round(a, 4).tobytes()).hexdigest()

    def shapes():
        for o in D.objects:
            if o.mode == "EDIT":
                o.update_from_editmode()
        return {o.name: shape(o) for o in D.objects if o.type == "MESH"}

    def T():
        for _ in range(2):
            C.view_layer.update()
            runtime._tick_once()
            datarec.tick()

    def hists():
        out = []
        for o in D.objects:
            h = runtime.history_of(o) if o.type == "MESH" else None
            if h is not None and h not in out:
                out.append(h)
        return out

    def seqs():
        return {e.seq for h in hists() for e in h.entries}

    def act(name, fn, step=True):
        was = seqs()
        try:
            fn()
            T()
        except Exception as e:
            R["err"].append(f"{name}: {type(e).__name__}: {str(e)[:120]}")
        new = seqs() - was
        for s in new:
            label[s] = name
        gone = {label.get(s, "?") for s in was - seqs()}
        if gone:
            R["cut"] += [f"{g} at {name}" for g in sorted(gone)]
        if step and not new:
            R["unrec"].append(name)
        if step and len(new) > 1:
            R["made"].append(f"{name}: {len(new)} steps")
        truth[name] = shapes()
        order.append(name)
        print("ACT", name, len(new), {h.uid[:4]: [label.get(e.seq) for e in h.entries] for h in hists()})

    def ob(n):
        return D.objects[n]

    def stroke(n, seed, channel="position"):
        def f():
            H.enter(ob(n), "SCULPT")
            T()
            H.fake_stroke(ob(n), seed, n=60, channel=channel)
            runtime.commit(ob(n))
        return f

    def copy(n, new):
        def f():
            H.enter(ob(n), "OBJECT")
            for o in C.view_layer.objects:
                o.select_set(o.name == n)
            C.view_layer.objects.active = ob(n)
            bpy.ops.object.duplicate(linked=True)
            C.active_object.name = new
            if mode == "all":
                datarec.set_tracked(C.active_object, True)
        return f

    def slider(tag):
        """there and back twice; each place is judged by the step before it"""
        for o in list(D.objects):
            if o.mode != "OBJECT":
                H.enter(o, "OBJECT")
        T()
        before = seqs()
        for h in hists():
            names = [o.name for o in D.objects if runtime.obj_uid(o) in h.members and o.type == "MESH"]
            ids = [e.seq for e in h.entries]
            n = len(ids)
            for rnd, i in enumerate((list(range(n, -1, -1)) + list(range(n + 1))) * 2):
                try:
                    runtime._goto_history(h, i, True)
                    T()
                except Exception as e:
                    R["err"].append(f"slider {tag} {i}: {type(e).__name__}: {str(e)[:100]}")
                    continue
                if [e.seq for e in h.entries] != ids:
                    break
                lab = label.get(ids[i - 1], "?") if i else "START"
                if lab == "START":
                    k = order.index(label[ids[0]]) if n and label.get(ids[0]) in order else 0
                    want = truth[order[k - 1]] if k else truth["START"]
                elif i < n and label.get(ids[i]) == lab:
                    continue                    # inside an act of several steps: no truth for it
                else:
                    want = truth.get(lab, {})
                now = shapes()
                for o in names:
                    if o in want:
                        R["places"] += 1
                        if now.get(o) != want[o]:
                            x = f"{lab}@{tag} {o}"
                            if x not in R["wrong"]:
                                R["wrong"].append(x)
        now = seqs()
        R["cut"] += [f"{label.get(s, '?')} by slider {tag}" for s in before - now]
        R["made"] += [f"by slider {tag}"] * len(now - before)

    def reopen():
        ids = seqs()
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        T()
        R["cut"] += [f"{label.get(s, '?')} by reopening" for s in ids - seqs()]

    def edit(n, seed):
        def f():
            H.enter(ob(n), "EDIT")
            T()
            bm = bmesh.from_edit_mesh(ob(n).data)
            bm.verts.ensure_lookup_table()
            for v in bm.verts[seed * 5:seed * 5 + 20]:
                v.co.z += 0.3
            bmesh.update_edit_mesh(ob(n).data)
            T()
            H.enter(ob(n), "OBJECT")
            if mode != "all":
                runtime.commit(ob(n), mode="EDIT", full=True)
        return f

    def remesh(n, size):
        def f():
            H.enter(ob(n), "OBJECT")
            ob(n).data.remesh_voxel_size = size
            bpy.ops.object.voxel_remesh()
            runtime.commit(ob(n), mode="SCULPT", full=True)
        return f

    def delete(n):
        def f():
            H.enter(ob(n), "OBJECT")
            D.objects.remove(ob(n))
            C.view_layer.objects.active = ob("B")
        return f

    def move(n):
        def f():
            H.enter(ob(n), "OBJECT")
            ob(n).location.x += 1
        return f

    def single(n):
        def f():
            H.enter(ob(n), "OBJECT")
            for o in C.view_layer.objects:
                o.select_set(o.name == n)
            bpy.ops.object.make_single_user(object=False, obdata=True)
        return f

    def finish():
        json.dump(R, open(os.path.join(d, "r.json"), "w"))
        print("END", json.dumps(R)[:3000])
        sys.stdout.flush()
        os._exit(0)

    if phase == "2":
        import pickle
        t, lb, od = pickle.load(open(os.path.join(d, "p.pkl"), "rb"))
        truth.update(t); label.update(lb); order.extend(od)
        H.fresh()
        bpy.ops.wm.open_mainfile(filepath=path)
        T()
        time.sleep(1)
        T()
        R["cut"] += [f"{label[s]} by the crash" for s in label if s not in seqs()]
        act("B3", stroke("B", 13))
        # the record itself: the owner's steps alone, played in memory from the shape now
        from hindsight.core.history import MeshState, DELTA
        h = runtime.history_of(ob("A"))
        own = runtime.obj_uid(ob("A"))
        snap = runtime.read_mesh_snapshot(ob("A"))
        st, good, seen, extra = MeshState(snap.counts, {k: v.copy() for k, v in snap.arrays.items()}), 0, 0, 0
        real = [i for i, e in enumerate(h.entries) if e.target == own and e.meta.get("kind") != "DATA" and h.step(i) is not None and h.step(i).kind != "DATA"]
        extra = [label.get(e.seq) for e in h.entries if e.target != own]
        labs = [label.get(h.entries[i].seq) for i in real]
        for j in range(len(real) - 1, -1, -1):
            s = h.step(real[j])
            if s.kind == DELTA:
                for x in s.deltas:
                    st.apply_delta(x, False)
            elif getattr(s, "before", None) is not None:
                st.set_snapshot(s.before)
            want = truth[labs[j - 1]] if j else truth["START"]
            a = np.round(np.asarray(st.arrays["position|POINT"] if "position|POINT" in st.arrays else next(v for k, v in st.arrays.items() if k.startswith("position"))), 4)
            seen += 1
            good += f"{a.size}:" + hashlib.md5(a.astype(np.float32).tobytes()).hexdigest() == want["A"]
        R["rec"] = f"[owner's steps {labs}, alone right at {good} of {seen}; other steps {extra}]"
        slider("after")
        reopen()
        slider("reopened")
        finish()

    H.fresh()
    a = H.make_mesh(1500, name="A")
    if mode == "all":
        datarec.set_tracked(a, True)
    T()
    truth["START"] = shapes()
    order.append("START")
    act("A1", stroke("A", 1))
    if play == "crash":
        act("A2", stroke("A", 2))
    act("copyB", copy("A", "B"), False)
    if play in ("three", "deleted3", "single3"):
        act("copyC", copy("A", "C"), False)
    if play == "slotmod":
        def f():
            b = ob("B")
            b.data.materials.append(D.materials.new("M"))
            b.material_slots[0].link = "OBJECT"
            b.material_slots[0].material = D.materials.new("own")
            b.vertex_groups.new(name="g").add(list(range(40)), 0.5, "REPLACE")
            b.modifiers.new("sub", "SUBSURF")
        act("dress", f, False)
    act("B1", stroke("B", 2))
    if play in ("three", "deleted3", "single3"):
        act("C1", stroke("C", 3))
    act("A3", stroke("A", 4))
    if play == "edit":
        act("editB", edit("B", 1)); act("A4", stroke("A", 5)); act("editA", edit("A", 9)); act("B4", stroke("B", 6))
    if play == "topo":
        act("remeshB", remesh("B", 0.25)); act("A4", stroke("A", 5)); act("remeshA", remesh("A", 0.3)); act("B4", stroke("B", 6))
        act("remeshA2", remesh("A", 0.22)); act("moveB", move("B"), False)
        act("remeshB2", remesh("B", 0.28))
    if play in ("deleted", "deleted3"):
        act("maskA", stroke("A", 5, ".sculpt_mask")) if False else None
        act("moveB", move("B"), False); act("remeshA", remesh("A", 0.25)); act("A4", stroke("A", 5))
        act("deleteA", delete("A"), False); act("B4", stroke("B", 6)); act("B5", stroke("B", 7))
    if play in ("single", "single3"):
        act("moveB", move("B"), False); act("remeshA", remesh("A", 0.25))
        act("singleB", single("B"), False); act("B4", stroke("B", 6)); act("A4", stroke("A", 7)); act("B5", stroke("B", 8))
    if play == "undo":
        bpy.ops.ed.undo_push(message="before")
        act("B4", stroke("B", 6))
        bpy.ops.ed.undo_push(message="B4")
        act("ctrlZ", lambda: bpy.ops.ed.undo(), False)
    if play == "pause":
        h = runtime.history_of(ob("A"))
        h.enabled = False
        act("paused A", stroke("A", 5), False)

        def on():
            h.enabled = True
            runtime.commit_paused(h)
        act("resume", on)
        act("B4", stroke("B", 6))
    if play == "mask":
        # a channel the copy's state hasn't: the owner's state gets a new array for it
        act("weightsA", lambda: (H.enter(ob("A"), "OBJECT"), ob("A").vertex_groups.new(name="g").add(list(range(30)), 0.7, "REPLACE"),
                                 runtime.commit(ob("A"), full=True)), False)
        act("B4", stroke("B", 6)); act("moveB", move("B"), False); act("A4", stroke("A", 8))
    if play == "crash":
        bpy.ops.wm.save_as_mainfile(filepath=path)
        T()
        act("B2", stroke("B", 12))
        for _ in range(3):
            time.sleep(0.7)
            T()
        import pickle
        pickle.dump((truth, label, order), open(os.path.join(d, "p.pkl"), "wb"))
        sys.stdout.flush()
        os._exit(0)
    slider("first")
    reopen()
    slider("reopened")
    if play in ("three", "topo", "undo", "mask"):
        act("B9", stroke("B", 21))
        act("A9", stroke("A", 22))
        slider("last")
    finish()


if sys.argv[1:2] == ["child"]:
    child(*sys.argv[2:6])
else:
    parent(sys.argv[1:])
