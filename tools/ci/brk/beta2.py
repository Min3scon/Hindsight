"""What a visit to an older Hindsight does to a V2 file. blender -b --factory-startup --python beta2.py -- session <json>
in each tree; plain Python runs main: beta2.py <blender exe> <work dir> <now tree> <beta1 tree> <beta2 tree>."""
import glob, hashlib, json, os, shutil, subprocess, sys


def session(a):
    sys.path.insert(0, a["tree"])
    if a["build"] != "now":
        sys.modules["hindsight_native"] = None       # the public zip has no engine
    import numpy as np
    import bpy
    H = None
    if a["build"] != "off":
        import tests.harness as H
        from hindsight.bl import runtime
        from hindsight.core.types import SETTINGS

    def sig(ob):
        v = np.empty(len(ob.data.vertices) * 3, np.float32)
        ob.data.vertices.foreach_get("co", v)
        return hashlib.sha1(v.tobytes()).hexdigest()[:8]
    if H:
        H.fresh()
        if a.get("mode"):
            SETTINGS.save_mode = a["mode"]
    out, blend = {"new": [], "after": []}, a["blend"]
    bpy.context.preferences.filepaths.save_version = a.get("versions", 1)
    if os.path.exists(blend):
        bpy.ops.wm.open_mainfile(filepath=blend)
        ob = bpy.data.objects["S"]
        bpy.context.view_layer.objects.active = ob
        out["opened"] = sig(ob)
        if H:
            out["notes"] = [list(n) for n in getattr(runtime, "load_notes", [])]
    else:
        ob = H.make_mesh(100, name="S")
        out["new"].append(sig(ob))

    def played():
        h = runtime.history_of(ob) if H else None
        if h is None:
            return None
        at, r = h.cursor, []
        for p in range(len(h.entries) + 1):
            runtime._goto_history(h, p, True)
            r.append(sig(ob))
        runtime._goto_history(h, at, True)
        return r
    out["plays"] = played()
    for step in a["do"]:
        if step == "save":
            bpy.ops.wm.save_as_mainfile(filepath=blend)
        elif step == "save_as":
            bpy.ops.wm.save_as_mainfile(filepath=a["other"])
        elif H:
            H.enter(ob, "SCULPT")
            H.fake_stroke(ob, step, n=30)
            H.commit(ob)
            out["new"].append(sig(ob))
            H.enter(ob, "OBJECT")
        else:
            ob.data.vertices[step].co.x += .3
            ob.data.update()
            out["new"].append(sig(ob))
    out["plays_end"] = played()
    print("RESULT " + json.dumps(out), flush=True)
    os._exit(0)


VISITS = {  # name: (what the old build does, versions kept)
    "only saves": (["save"], 1),
    "only saves, twice": (["save", "save"], 1),
    "3 strokes, save": ([20, 21, 22, "save"], 1),
    "stroke, save, stroke, save": ([20, "save", 21, "save"], 1),
    "stroke, save, no backup copies kept": ([20, "save"], 0),
    "stroke, Save As a new name": ([20, "save_as"], 1),
}


def main():
    exe, work, now, b1, b2 = sys.argv[1:6]
    trees = {"now": now, "beta1": b1, "beta2": b2, "off": now}

    def go(build, user, **a):
        a.update(build=build, tree=trees[build])
        r = subprocess.run([exe, "-b", "--factory-startup", "--python", os.path.abspath(__file__), "--", "session", json.dumps(a)],
                           cwd=trees[build], env=dict(os.environ, BLENDER_USER_RESOURCES=user), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        got = [x[7:] for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        return json.loads(got[0]) if got else {"FAILED": (r.stdout + r.stderr)[-900:]}
    k = 0
    for old in ("beta2", "beta1", "off"):
        for name, (do, versions) in VISITS.items():
            for pc in (("same PC",) if old != "beta2" else ("same PC", "another PC")):
                k += 1
                f = os.path.join(work, str(k))
                os.makedirs(f)
                blend, other, truth = os.path.join(f, "scene.blend"), os.path.join(f, "other.blend"), []
                users = [os.path.join(f, "user1"), os.path.join(f, "user2" if pc == "another PC" else "user1")]
                for u in users:
                    os.makedirs(u, exist_ok=True)
                print(f"\n=== V2 file (4 steps, shapes 0 to 4), then {old}: {name}; {pc}")
                last = other if "save_as" in do else blend
                for build, a, user in (("now", dict(blend=blend, do=[10, 11, "save", 12, 13, "save"]), 0),
                                       (old, dict(blend=blend, do=do, versions=versions, other=other, mode="EMBED"), 0),
                                       ("now", dict(blend=last, do=["save", "save"]), 1), ("now", dict(blend=last, do=[]), 1)):
                    r = go(build, users[user], **a)
                    if "FAILED" in r:
                        print(f"  {build}: FAILED {r['FAILED']}", flush=True)
                        break
                    was = len(truth)
                    truth += r["new"]
                    n = lambda x: None if x is None else [truth.index(s) if s in truth else "WRONG" for s in x]
                    print(f"  {build:5} opens {n([r['opened']])[0] if 'opened' in r else '-'}, plays {n(r['plays'])}; made "
                          f"{list(range(was, len(truth)))}; at its end plays {n(r['plays_end'])}; notes {r.get('notes')}", flush=True)
    print("\n=== the fixtures of beta 1 and 2 (tests/fixtures), opened, saved, opened again in V2")
    for src in sorted(glob.glob(os.path.join(now, "tests/fixtures/beta2/*/scene.blend"))):
        f = os.path.join(work, "fx_" + os.path.basename(os.path.dirname(src)))
        shutil.copytree(os.path.dirname(src), f)
        u = os.path.join(f, "user")
        os.makedirs(u)
        r = subprocess.run([exe, "-b", "--factory-startup", "--python", os.path.abspath(__file__), "--", "fixture", json.dumps(
            {"tree": now, "blend": os.path.join(f, "scene.blend")})], cwd=now, env=dict(os.environ, BLENDER_USER_RESOURCES=u),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        print(f"  {f.rsplit('fx_')[-1]}:", *([x for x in r.stdout.splitlines() if x.startswith("FX ")] or [(r.stdout + r.stderr)[-900:]]),
              sep="\n    ", flush=True)


def fixture(a):
    sys.path.insert(0, a["tree"])
    import bpy
    import tests.harness as H
    from hindsight.bl import runtime
    H.fresh()
    for turn in ("first", "after a V2 save"):
        bpy.ops.wm.open_mainfile(filepath=a["blend"])
        print("FX", turn, [(h.name if hasattr(h, "name") else "?", len(h.entries)) for h in runtime.reg().all()],
              "notes", list(runtime.load_notes), flush=True)
        if turn == "first":
            bpy.ops.wm.save_mainfile()
    with open(os.path.join(os.path.dirname(a["blend"]), "expect.json"), encoding="utf-8") as fh:
        print("FX expected", fh.read().replace("\n", " ")[:500], flush=True)
    os._exit(0)


args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if args[:1] == ["session"]:
    session(json.loads(args[1]))
elif args[:1] == ["fixture"]:
    fixture(json.loads(args[1]))
else:
    main()
