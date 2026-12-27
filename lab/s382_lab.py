"""s382_lab.py acts | old | price | tests | faults I N | eve A-B ; both trees in turn; RESULT lines"""
import json, os, shutil, subprocess, sys
W, B, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
ENG = {W: os.environ["HS_ENG"], B: os.environ["HS_BASE_ENG"]}
HERE = os.path.dirname(os.path.abspath(__file__)); ACT = HERE + "/s382_act.py"
P = sys.argv[1]


def go(tree, *cmd, t=600, pv="1", eng=None):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((tree, eng or ENG[tree])), HS_PREVIEWS=pv, BROWSER="true", UD6_N="3")
    try: r = subprocess.run([sys.executable, *map(str, cmd)], env=env, cwd=tree, capture_output=True, text=True, errors="replace", timeout=t); return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e: return "timeout", (e.stdout or b"").decode(errors="replace")


def rows(o): return [json.loads(x[7:]) for x in o.splitlines() if x.startswith("RESULT {")]


def pair(act, hows, dirs):
    got = {}
    for k, tree in ("new", W), ("base", B):
        os.makedirs(dirs[k], exist_ok=True)
        for how in hows:
            rc, o = go(tree, ACT, tree, act, how, dirs[k]); open(f"{OUT}/{act}-{k}-{how}.txt", "w").write(o)
            r = rows(o)
            if not r or rc not in (0, 9): print("RESULT BROKEN", act, k, how, rc, o[-300:].replace("\n", " / "), flush=True)
            for x in r: got[k, x["tag"]] = x
    for tag in ("walk", "opening", "reopened"):
        n, b = got.get(("new", tag)), got.get(("base", tag))
        if not n or not b: continue
        worse = [x for x in n["wrong"] + n["blocks"] if x not in b["wrong"] + b["blocks"]]
        bad = len(n["wrong"]) > len(b["wrong"]) or n["changed"] > b["changed"] or worse
        print("RESULT act", act, tag, "LOOK" if bad else "ok", *(f"{k} {n[k] if isinstance(n[k], int) else len(n[k])}/{b[k] if isinstance(b[k], int) else len(b[k])}" for k in ("steps", "changed", "wrong", "blocks")),
              "| only new:", worse[:3], "| left:", n["wrong"][:2], n.get("which", [])[:1], flush=True)


if P == "acts":
    for a in "keys armature camera path three sharedone sharedflip purge undo onescene scenes scenesflip library samename".split():
        pair(a, ("do", "reopen"), {"new": OUT + "/n", "base": OUT + "/b"})
elif P == "old":                                    # files the base wrote, opened by both
    for a in "keys armature camera purge".split():
        for k in "xy": rc, o = go(B, ACT, B, a, "do", f"{OUT}/{k}") if os.makedirs(f"{OUT}/{k}", exist_ok=True) is None else 0
        pair(a, ("reopen",), {"new": OUT + "/x", "base": OUT + "/y"})
elif P == "price":
    for a in "ops", "data":
        r = {W: [], B: []}
        for _ in range(5):
            for tree in W, B: r[tree] += rows(go(tree, ACT, tree, a, "price", OUT)[1])
        for k in "record", "back", "forth", "objects back":
            m = [sorted(x[k] for x in r[t])[len(r[t]) // 2] if r[t] else None for t in (W, B)]
            print("RESULT price", a, k, "new/base", m, "%+.1f %%" % ((m[0] / m[1] - 1) * 100) if all(m) else "", flush=True)
elif P == "big":                                    # does recording 3,000 deleted meshes grow with the square?
    for n in "1000", "3000":
        os.environ["S382_N"] = n
        for tree in W, B, W, B:
            rc, o = go(tree, ACT, tree, "data", "price", OUT, t=400)
            print("RESULT big", n, "new" if tree == W else "base", rc, [(round(x["record"], 3), round(x["back"], 3)) for x in rows(o)], flush=True)
elif P == "tests":
    for f in "test_bl_comeback_data", "test_bl_kinds_saved":
        for pv in "", "1":
            rc, o = go(W, W + f"/tests/{f}.py", t=1200, pv=pv)
            print("RESULT test", f, "previews" if pv else "normal", "exit", rc, [x[:200] for x in o.splitlines() if x.startswith(("FAIL", "AssertionError", "WRONG"))][:4], flush=True)
elif P == "faults":
    F = [("scene.py", "        finish_remade([ob for ob, _body in made])", "        pass"),
         ("scene.py", "        if made and isinstance(rec, dict)", "        if False and isinstance(rec, dict)"),
         ("../meshio.py", "        if anim is not None:\n            adapters.write_anim_of(key", "        if False:\n            adapters.write_anim_of(key"),
         ("../datarec.py", "(u in _MESH_OF, newest(u), u)", "(0, 0, u)"),
         ("geometry.py", ' or not len(c.curves):', ":"),
         ("meshlists.py", "ob.session_uid", "ob.as_pointer()"),
         ("objects.py", "    if t in _SHAPE_RECORDED and not _shape_recorded(t, uid):", "    if False:"),
         ("objects.py", "            if key is not None:             # #360", "            if False:             # #360"),
         ("membership.py", "bpy.app.version >= (4, 4)", "bpy.app.version >= (9, 9)"),
         ("../meshio.py", "        if uid:\n            key[", "        if False:\n            key["),
         ("../meshio.py", "key.use_relative, key.eval_time = use_relative, eval_time", "key.use_relative = use_relative"),
         ("objects.py", "        if remade[du] is not None:", "        if False:"),
         ("membership.py", 'names = {(w["type"], w["name"]) for w in want}', "names = set()"),
         ("../datarec.py", "    adapters.finish_remade([ob])", "    pass")]
    i, n = map(int, sys.argv[2:4])
    for j in range(i, len(F), n):
        f, a, b = F[j]; tree = f"{OUT}/../fault{j}"; shutil.copytree(W, tree, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True)
        p = f"{tree}/hindsight/bl/adapters/{f}"; s = open(p, encoding="utf-8").read(); c = s.count(a); open(p, "w", encoding="utf-8").write(s.replace(a, b))
        reds = []
        for t in "test_bl_comeback_data", "test_bl_kinds_saved":
            rc, o = go(tree, f"{tree}/tests/{t}.py", t=900, pv="", eng=ENG[W])
            if rc: reds.append((t, rc, [x[:130] for x in o.splitlines() if x.startswith(("FAIL", "AssertionError"))][:2]))
        print("RESULT fault", j, f, "places", c, "RED" if reds else "GREEN", reds, flush=True); shutil.rmtree(tree, ignore_errors=True)
elif P == "eve":
    bad = {}
    for k in "wb":
        rc, o = go({"w": W, "b": B}[k], HERE + "/s382_ev.py", k, "all", sys.argv[2], t=840); open(f"{OUT}/eve-{k}.txt", "w").write(o)
        bad[k] = {e["seed"]: e for x in o.splitlines() if x.startswith("RESULT evening") for e in [json.loads(x[14:])]}
        print("RESULT eve", sys.argv[2], k, "exit", rc, "evenings", len(bad[k]), "wrong", sum(sum(e["bad"].values()) for e in bad[k].values()), {x[:120] for x in o.splitlines() if x.startswith("RESULT product")}, flush=True)
    for s in bad["w"]:
        w, b = bad["w"][s]["bad"], bad["b"].get(s, {}).get("bad", {})
        for f in w:
            if w[f] > b.get(f, 0): print("RESULT WORSE", s, f, w[f], b.get(f, 0), str(bad["w"][s]["first"].get(f))[:260], flush=True)
