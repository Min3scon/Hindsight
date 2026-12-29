"""ms3_out.py KIND AT TREE...: build + save at AT, a change outside, open 1 (slider to 2, save), open 2; every step and every place, each in its own process.
KIND obj | tex ; AT end | mid ; TREE = folder of a worktree (HS_W / HS_BASE in the lab)"""
import json, os, subprocess, sys, tempfile
ME = os.path.abspath(__file__)
ENG = os.environ["HS_ENG"]


def child():
    phase, kind, at, folder = sys.argv[2:6]
    import bpy
    FILE = folder + "/a.blend"
    D, C = bpy.data, bpy.context
    if phase == "outside":
        bpy.ops.wm.open_mainfile(filepath=FILE)
        if kind == "obj":
            D.objects["O"].location.x = 50
        else:
            D.textures["Tex"].contrast = 3
        bpy.ops.wm.save_mainfile()
        os._exit(0)
    import hindsight
    import tests.harness as H
    from tests import t1_gate_lib as L
    from tests.test_bl_evening_rest import act as act0, goto as goto0, look, move, seeded

    def pictures():
        if os.environ.get("MS3_PICS", "1"):
            for x in (*D.textures, *D.images):
                if not x.name.startswith("."): x.preview_ensure()

    def goto(tl, p):
        goto0(tl, p); pictures(); look()

    def act(f):
        act0(f); pictures()
    from hindsight.bl import datarec, persistence, prefs, runtime
    place = lambda: [int(runtime.scrub_info(C)[k]) for k in ("pos", "len")]
    persistence.READ_S = 10

    def short(k, v):
        import zlib
        c = lambda x: "-" if repr(x) == "MISSING" else str(zlib.crc32(repr(x).encode()) % 1000)
        v = v if isinstance(v, (tuple, list)) and len(v) == 2 else ("?", v)
        return f"{str(k)[:12]} {c(v[0])}>{c(v[1])}"

    def steps():
        return {f"{h.uid[:4]}/{e.seq}": [str(e.meta.get("label")), sorted(short(k, v) for r in h.step(i).records for k, v in r.changes.items()) if h.step(i) else None]
                for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}

    def shown():
        return [round(D.objects["O"].location.x, 2), *[(t.name, round(t.contrast, 2), t.use_fake_user) for t in D.textures if not t.name.startswith(".")]]

    def walk():
        out = {}
        for p in (*range(place()[1], -1, -1), *range(place()[1] + 1)):
            goto("global", p)
            out[p] = shown()
        return out

    def tex():
        t = D.textures.new("Tex", "IMAGE" if kind == "pic" else "CLOUDS")
        t.use_fake_user = True
        if kind == "pic":
            t.image = D.images.new("Pic", 4, 4)
            t.image.pack()

    def gone():
        D.textures.remove(D.textures["Tex"])
        if kind == "pic":
            D.images.remove(D.images["Pic"])
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for phase in ("build", "outside", "open1", "open2") if phase == "same" else (phase,):
        if phase == "outside":
            subprocess.run([sys.executable, ME, "child", "outside", kind, at, folder], check=True, capture_output=True)
            continue
        res = {"tree": hindsight.__file__, "v": bpy.app.version_string}
        if phase == "build":
            seeded(0)
            D.objects.new("O", D.meshes.new("M"))
            C.scene.collection.objects.link(D.objects["O"])
            L.track_all()
            datarec.finish_operation("start")
            C.scene.hindsight.use_global = True
            for f in (move, tex, move, gone, move) if kind in ("gone", "pic") else (move, tex if kind == "tex" else move, move, move):
                act(f)
            res["walk"] = walk()
            goto("global", place()[1] if at == "end" else 2)
            res["steps"], res["place"], res["shown"] = steps(), place(), shown()
            bpy.ops.wm.save_as_mainfile(filepath=FILE)
        else:
            bpy.ops.wm.open_mainfile(filepath=FILE)
            look()
            pictures()
            res["steps"], res["place"], res["shown"] = steps(), place(), shown()
            if phase == "open1":
                goto("global", 2)
                res["back at 2"] = [place(), shown()]
                res["steps after back"] = steps()
                bpy.ops.wm.save_mainfile()
                res["after the save"] = steps()
                look()
                res["a moment later"] = steps()
            else:
                res["walk"] = walk()
                res["steps after walk"] = steps()
        json.dump(res, open(f"{folder}/{phase}.json", "w"))
    H.finish()


def differ(a, b):
    return {k: (a.get(k, "-"), b.get(k, "-")) for k in sorted({*a, *b}) if a.get(k) != b.get(k)}


def main():
    kind, at = sys.argv[1:3]
    for tree in sys.argv[3:]:
        tree = os.environ.get(tree, tree)
        folder, got = tempfile.mkdtemp().replace("\\", "/"), {}
        for phase in ("same",) if os.environ.get("MS3_SAME") else ("build", "outside", "open1", "open2"):
            env = dict(os.environ, PYTHONPATH=os.pathsep.join([tree, ENG]), PYTHONHASHSEED=os.environ.get("MS3_HASH", "77"))
            q = subprocess.run([sys.executable, ME, "child", phase, kind, at, folder], env=env, cwd=folder, capture_output=True, text=True, errors="replace", timeout=100)
            if phase == "same":
                got = {k: json.load(open(f"{folder}/{k}.json")) for k in ("build", "open1", "open2") if os.path.exists(f"{folder}/{k}.json")}
                if len(got) < 3: print("RESULT DIED", q.returncode, (q.stdout + q.stderr)[-900:], flush=True)
            elif phase != "outside":
                if not os.path.exists(f"{folder}/{phase}.json"):
                    print("RESULT DIED", phase, q.returncode, (q.stdout + q.stderr)[-900:], flush=True)
                    break
                got[phase] = json.load(open(f"{folder}/{phase}.json"))
        if len(got) < 3:
            continue
        b, o, t = (got[k] for k in ("build", "open1", "open2"))
        print("RESULT ====", kind, at, "ONE PROCESS" if os.environ.get("MS3_SAME") else "", b["tree"], b["v"])
        print("RESULT open1", o["place"], o["shown"], "| steps against build:", sorted(differ(b["steps"], o["steps"])))
        print("RESULT  back at 2", o["back at 2"], "| steps changed by it:", str(differ(o["steps"], o["steps after back"]))[:500])
        for a, z in (("after the save", "steps after back"), ("a moment later", "after the save")):
            print("RESULT  ", a, "against", z, str(differ(o[z], o[a]))[:700])
        if os.environ.get("MS3_ALL"): print("RESULT all steps before the save", str(o["steps after back"])[:2500])
        print("RESULT open2", t["place"], t["shown"], "| steps against before the save:", str(differ(o["steps after back"], t["steps"]))[:900])
        print("RESULT  walk", t["walk"], "| changed by it:", str(differ(t["steps"], t["steps after walk"]))[:300], flush=True)


if __name__ == "__main__":
    child() if sys.argv[1] == "child" else main()
