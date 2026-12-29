"""ju2_play.py all CASES WHERES TREES: a process each; `one TREE CASE WHERE` plays. After the slider the person works INSIDE T1."""
import json, os, subprocess, sys
R = os.environ.get("JU_TREES", "t")
OURS = os.environ.get("HS_W", "")
ENG = os.environ.get("HS_ENG", "")


def all_(cases, wheres, trees):
    seed = int(os.environ.get("JU_SEED", 900))
    print("RESULT seed", seed)
    for i, c in enumerate(cases.split(",")):
        for w in wheres.split(","):
            got = {}
            for t in trees.split(","):
                env = dict(os.environ, PYTHONPATH=os.pathsep.join([OURS if t == "cure" else f"{R}/{t}", ENG, OURS]), PYTHONHASHSEED=str(seed + i), JU_TREE=OURS if t == "cure" else f"{R}/{t}")
                r = subprocess.run([sys.executable, os.path.abspath(__file__), "one", t, c, w], env=env, capture_output=True, text=True, errors="replace")
                got[t] = [x[7:] for x in r.stdout.splitlines() if x.startswith("RESULT")] or ["NOTHING rc %s %s" % (r.returncode, (r.stdout + r.stderr)[-700:])]
            bad = {t: list(dict.fromkeys(x for x in rows if not x.startswith("ok"))) for t, rows in got.items()}
            print("RESULT", c, w, {t: len(b) for t, b in bad.items()}, "bar", *[x[7:] for x in got["cure"] if x.startswith("ok bar")], flush=True)
            for x in bad["cure"]:
                if x not in bad.get("bd63", ()):
                    print("RESULT   ONLY CURE", x[:260], flush=True)
            if os.environ.get("JU_ALL"):
                print(*("RESULT   " + t + " " + x[:200] for t in bad for x in bad[t]), sep="\n")


def one(tree, case, where):
    sys.path.pop(0)
    import tempfile
    import bpy, hindsight
    from tests import test_bl_script_scenes as S
    from tests.t1_real_undo import RealUndo
    import tests.harness as H
    from hindsight.bl import datarec, runtime
    f = hindsight.__file__.replace("\\", "/")
    assert f.startswith(os.environ["JU_TREE"].replace("\\", "/")), f
    D, C = bpy.data, bpy.context
    say = lambda *a: print("RESULT", *a, flush=True)
    S.start(case != "local")
    u = RealUndo()
    push = lambda m: bpy.ops.ed.undo_push(message=m)
    pos = lambda: runtime.scrub_info(C)["pos"]
    snaps = {}

    def state():
        return json.dumps({s.name: [s.frame_end, sorted((o.name, round(o.location.x, 2), round(o.data.vertices[0].co.z, 2) if o.type == "MESH" else 0, [m and m.name for m in o.data.materials] if o.type == "MESH" else 0) for o in s.collection.objects)] for s in D.scenes})

    def check(what, ok, more=""):
        say("ok" if ok else "BAD", what, "" if ok else more)

    def go(label, f, p=True, want=None):
        made, cut = S.act(lambda: (f(), C.view_layer.update(), datarec.finish_operation(label), p and push(label)))
        if case != "local":
            for k in [k for k in snaps if k >= pos()]:
                del snaps[k]
            snaps[pos()] = state()
        say("ok bar", f"{pos()}/{S.length()}")
        check(f"{label}: one step", len(made) == 1 and (want is None or cut == want), f"made {made} cut {cut} place {pos()}/{S.length()} {state()}")

    def quiet(what, f, same=None):
        was = S.contents()
        r = S.act(f)
        check(f"{what}: no step made or cut", r == ([], 0) and S.contents() == was, f"{r}")
        if same is not None:
            check(f"{what}: as it was", state() == same, f"{state()} NOT {same}")

    def walk(what):
        n = S.length()
        for turn in ([*range(n, -1, -1), *range(n + 1)], [0, n, n // 2, n]):
            quiet(f"{what}: walk", lambda: [(S.jump(g), wrong(what, g)) for g in turn])

    def wrong(what, g):
        if g in snaps and state() != snaps[g]:
            check(f"{what}: place {g} from the end {S.length() - g}", False, f"{state()} NOT {snaps[g]}")
    T = lambda n="T1": D.scenes.get(n)
    end = lambda v, n="T1": (lambda: setattr(T(n), "frame_end", v))
    for g in range(4):
        S.jump(g)
        snaps[g] = state()
    go("new T1", lambda: D.scenes.new("T1"))
    if case == "two":
        go("new T2", lambda: D.scenes.new("T2"))
        go("end2", end(66, "T2"), False)
    if case == "twice":
        go("end 77", end(77))
        go("end 250", end(250))
        go("end 99", end(99), False)
    else:
        go("end 77", end(77), False)
    if case == "two":
        go("del T2", lambda: D.scenes.remove(T("T2")), False)
    go("del T1", lambda: D.scenes.remove(T()))
    for z in dict(z2="zzr", z3="zzzrr", redo="zrz").get(case, "z"):
        quiet("Ctrl+Z" if z == "z" else "redo", bpy.ops.ed.undo if z == "z" else bpy.ops.ed.redo)
    say("ok" if T() else "BAD", "T1 is back")
    if where in ("o1", "last"):
        go("O +1", S.shift("O"))
    n, was = S.length(), state()
    say("ok (place", pos(), "of", n, was, snaps.get(pos()) == was, ")")
    quiet("slider one back", lambda: S.jump(n - 1))
    if where == "last":
        quiet("slider to the true end", lambda: S.jump(S.length()), was)
    if where == "end":
        quiet("slider to the end", lambda: S.jump(n))
    say("ok then T1", bool(T()), "at", pos(), "of", S.length())
    if not T():
        check("T1 is there to work in", False, state())
        T() or go("new T1 again", lambda: D.scenes.new("T1"))
    me = lambda: D.objects["InT1"]

    def new():
        T().collection.objects.link(D.objects.new("InT1", D.meshes.new_from_object(D.objects["O"])))
    works = lambda k: (("frame range", end(80 + k)), ("move", lambda: setattr(me().location, "x", 2.0 + k)), ("a material", lambda: me().data.materials.append(D.materials.new("M%d" % k))))
    first = ("new object", new)
    order = [works(1)[0], first, *works(1)[1:]] if case in ("value", "twice", "z2") else [first, *works(1)]
    for i, (label, f) in enumerate(order):
        go("in T1 " + label, f, True, None if i == 0 else 0)
    now = state()
    quiet("Ctrl+Z of the last", bpy.ops.ed.undo)
    quiet("redo of the last", bpy.ops.ed.redo, now)
    C.scene.hindsight.use_global = True
    walk("after work")
    S.jump(S.length())
    check("the end holds the work", state() == now, f"{state()} NOT {now}")
    p = os.path.join(tempfile.mkdtemp(), "a.blend")
    quiet("save", lambda: bpy.ops.wm.save_as_mainfile(filepath=p), now)
    quiet("reopen", lambda: bpy.ops.wm.open_mainfile(filepath=p), now)
    for label, f in works(2):
        go("reopened, " + label, f, False, 0) if T() and D.objects.get("InT1") else check("reopened: T1", False)
    walk("reopened")
    u.close()
    os._exit(0)


one(*sys.argv[2:5]) if sys.argv[1] == "one" else all_(*sys.argv[2:5])
