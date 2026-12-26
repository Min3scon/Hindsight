"""s9_sweep.py own|glob GROUP...: every setting of test_bl_every_setting.py on both trees (HS_W = N, HS_BASE = L), each group in a process.
Out: HS_OUT/TREE_MODE_GROUP.tsv: name, status, steps made, [what else is wrong]. Read with s9_read.py."""
import os, subprocess, sys
E = os.environ; HERE = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1] != "--one":
    mode, *groups = sys.argv[1:]
    for g in groups:
        for t, w, e in (("N", E["HS_W"], E["HS_ENG"]), ("L", E["HS_BASE"], E["HS_BASE_ENG"])):
            out = f"{E['HS_OUT']}/{t}_{mode}_{g}"
            with open(out + ".txt", "w") as f:
                r = subprocess.run([sys.executable, __file__, "--one", mode, g, out + ".tsv", w], env=dict(E, PYTHONPATH=os.pathsep.join((w, e)), PYTHONHASHSEED="0", RT_LOUD="1"), cwd=w, stdout=f, stderr=subprocess.STDOUT)
            L = open(out + ".txt", errors="replace").read().splitlines()
            print(t, mode, g, "exit", r.returncode, *[x for x in L if x.startswith("RESULT")], *([] if "RESULT END" in L else L[-6:]), sep="\n  ", flush=True)
    sys.exit()
_, _, mode, group, outf, tree = sys.argv
import random, uuid
R = random.Random(7); uuid.uuid4 = lambda: uuid.UUID(int=R.getrandbits(128), version=4)
import bpy, hindsight
print("RESULT FROM", hindsight.__file__, bpy.app.version_string, flush=True)
src = open(os.path.join(HERE, "test_bl_every_setting.py"), encoding="utf-8").read()
g = {"__name__": "sweep", "__file__": os.path.join(tree, "tests", "sweep.py")}
exec(compile(src[:src.index("\ngroups = os.environ")], "every", "exec"), g)
from hindsight.bl import datarec, idmap, runtime
val, put, others, settle, walk, way = (g[k] for k in "val put others settle walk way".split())
C = bpy.context; F = open(outf, "w", encoding="utf-8")
lens = lambda: {u: len(h.entries) for u, h in runtime.reg().histories.items()}
groups_ = lambda: len(runtime._groups(runtime._visible_uids()))


def snap(todo, lists):
    out = []
    for (_n, get, *_), l in zip(todo, lists):
        d = {}
        for p, i in l:
            try: d[f"{p}.{i}"] = val(get(p), i)
            except Exception: d[f"{p}.{i}"] = "gone"
        out.append(d)
    return out


def idle(why, wrong):
    a = lens(); settle(); datarec.finish_operation("Idle"); b = lens()
    if a != b: wrong.append((why, [(getattr(idmap.find(u), "name", u), n - a.get(u, 0)) for u, n in b.items() if n != a.get(u, 0)][:3]))


def turn(todo):
    C.scene.hindsight.use_global = mode == "glob"
    keep = dict(g["found"]); g["found"].clear()
    lists = [[(p, i) for _n, p, i in walk(get)] for _n, get, *_ in todo]
    g["found"].update(keep)
    olds = [v if not isinstance(v := getattr(get(p), i), bpy.types.ID) else way(v) for _n, get, p, i, _k in todo]
    whole = []; idle("BEFORE", whole)
    n0, g0, a = lens(), groups_(), snap(todo, lists)
    for _n, get, p, i, k in todo: put(get(p), i, others(get(p), i)[k])
    settle(); b = snap(todo, lists)
    datarec.finish_operation("Setting"); n1, g1 = lens(), groups_()
    idle("LATE", whole)
    hs = [(u, h) for u, h in runtime.reg().histories.items() if n1[u] > n0.get(u, 0)]
    for u, _h in hs:                       # a step after it
        x = idmap.find(u)
        if isinstance(x, bpy.types.Object): x.location.x += 1
        elif isinstance(x, bpy.types.Scene) and todo[0][3] != "frame_step": x.frame_step += 1
    settle(); datarec.finish_operation("After"); n2, g2 = lens(), groups_()
    seen = []
    for what, at, pos in ("BACK", n1, g0), ("FORWARD", n1, g1), ("END", n2, g2):
        if mode == "glob": runtime.global_goto(C, pos, True)
        else:
            for u, h in hs: runtime._goto_history(h, at[u] - (n1[u] - n0.get(u, 0)) if what == "BACK" else at[u], True)
        settle(); seen.append((what, snap(todo, lists), a if what == "BACK" else b))
        idle("SLIDER MADE " + what, whole)
    many = [n1[u] - n0.get(u, 0) for u, _h in hs if n1[u] - n0.get(u, 0) > 1]
    if many: whole.append(("STEPS", many))
    for j, (name, get, p, i, _k) in enumerate(todo):
        me, wrong = f"{p}.{i}", []
        if a[j][me] == b[j][me]: st = "none"
        else:
            got = [s[j][me] for _w, s, _x in seen]
            st = "ok" if got == [a[j][me], b[j][me], b[j][me]] else "lost" if got[0] == b[j][me] else "half"
            if st == "half": wrong.append(("SELF", a[j][me], b[j][me], got))
            wrong += [(w, x, want[j][x], s[j][x]) for w, s, want in seen for x in s[j] if x != me and s[j][x] != want[j][x]][:4]
        F.write(f"{name}\t{st}\t{len(hs)}/{len(todo)}\t{str(wrong)[:600]}\n")
        g["found"][name] = st
    if whole: F.write(f"#{[t[0] for t in todo][:80]}\twhole\t{len(hs)}/{len(todo)}\t{str(whole)[:600]}\n")
    F.flush()
    for (_n, get, p, i, _k), old, d in zip(todo, olds, a):
        put(get(p), i, old() if callable(old) else d[f"{p}.{i}"])
    settle(); datarec.finish_operation("Back by hand")


g["turn"] = turn
g["try_all"](group)
print("RESULT END", flush=True); F.close(); sys.stdout.flush(); os._exit(0)
