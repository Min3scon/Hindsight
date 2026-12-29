"""ms_short.py SEED [CASE ...]: in the lab. Short acts, ONE save in the middle, a new process, the file opened: what differs from the note
of the save, is a step made, what is missing at the place saved at, and after a trip to the end and back?"""
import json, os, random, subprocess, sys, tempfile, traceback
ME = os.path.abspath(__file__)
CASES = {       # acts, how many of them to be at when saving
    "slot_moves": (["matimg", "move", "move"], 1),
    "slot_objdel": (["matimg", "objdel", "move"], 1),
    "slot_remove": (["matimg", "slotdel", "move"], 1),
    "tex_purge": (["tex", "texpurge", "move"], 1),
    "tex_data": (["tex", "texdata", "move"], 1),
    "tex_moves": (["tex", "move", "move"], 1),
    "tex_ahead": (["move", "tex", "move"], 1),
    "img_purge": (["img", "imgpurge", "move"], 1),
    "lamp_objdel": (["lamp", "lampdel", "move"], 1),
    "light_purge": (["light", "lightpurge", "move"], 1),
    "light_ahead": (["move", "light", "move"], 1),
    "mat_fake": (["matfake", "matpurge", "move"], 1),
    "group": (["group", "grouppurge", "move"], 1),
}


def child():
    what, folder, read_s, pics, case = sys.argv[2:7]
    import bpy
    import hindsight
    import tests.harness as H
    from tests import t1_gate_lib as L, t1_ops as T
    from tests.test_bl_evening_rest import bar, look
    from tests.t1_real_undo import RealUndo
    from hindsight.bl import datarec, persistence as ps, prefs, runtime
    from hindsight.bl.idmap import HELD
    C, D = bpy.context, bpy.data
    ps.READ_S = float(read_s)
    COLLS = "materials worlds lights textures images node_groups actions objects".split()

    def pictures():
        if pics == "1":
            for c in ("materials", "worlds", "lights", "textures", "images"):
                for x in getattr(D, c):
                    if not x.name.startswith(HELD): x.preview_ensure()

    def steps(): return [[e.seq, k.members[0][:6], str(e.meta.get("label")), str(e.kind)] for k in runtime.reg().histories.values() for e in k.entries]

    def content():
        out = {}
        for c in COLLS:
            for x in getattr(D, c):
                if x.name.startswith(HELD): continue
                r = [x.users, x.use_fake_user]
                if c == "images": r += [x.packed_file is not None, round(sum(x.pixels), 2)]
                if c == "textures": r += [getattr(getattr(x, "image", None), "name", "")]
                if c == "materials": r += [sorted(n.image.name if n.image else "" for n in x.node_tree.nodes if n.bl_idname == "ShaderNodeTexImage")]
                if c == "objects": r += [x.data.name if x.data else "", [s.material.name if s.material else "" for s in x.material_slots], round(x.location.z, 3)]
                out[f"{c} {x.name}"] = r
        return out

    def purge(): bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)

    def pick(n):
        for x in C.view_layer.objects: x.select_set(x.name == n)
        C.view_layer.objects.active = D.objects[n]

    def packed(n):
        bpy.ops.image.new(name=n, width=8, height=8, generated_type="COLOR_GRID", alpha=False)
        D.images[n].pack(); return D.images[n]

    def matimg():
        m = D.materials.new("Mat"); m.use_nodes = True
        m.node_tree.nodes.new("ShaderNodeTexImage").image = packed("Pack")
        pick("P"); D.objects["P"].active_material = m

    def tex():
        t = D.textures.new("Tex", "IMAGE"); t.image, t.use_fake_user = packed("Pack"), True

    def fakeoff(c, n):
        def f(): getattr(D, c)[n].use_fake_user = False; purge()
        return f

    def light(): x = D.lights.new("Li", "SPOT"); x.energy, x.use_fake_user = 77, True
    def img(): packed("Pack").use_fake_user = True
    def matfake(): m = D.materials.new("Mat"); m.use_nodes = True; m.use_fake_user = True
    def group(): D.node_groups.new("Grp", "ShaderNodeTree").use_fake_user = True
    acts = {"matimg": matimg, "tex": tex, "light": light, "img": img, "matfake": matfake, "group": group,
            "move": lambda: T.translate("O", (0, 0, 1)).run(), "objdel": lambda: (pick("P"), bpy.ops.object.delete()),
            "slotdel": lambda: (pick("P"), bpy.ops.object.material_slot_remove()),
            "texpurge": fakeoff("textures", "Tex"), "imgpurge": fakeoff("images", "Pack"), "lightpurge": fakeoff("lights", "Li"),
            "matpurge": fakeoff("materials", "Mat"), "grouppurge": fakeoff("node_groups", "Grp"),
            "texdata": lambda: (D.textures.remove(D.textures["Tex"]), D.images.remove(D.images["Pack"])),
            "lamp": lambda: bpy.ops.object.light_add(type="SPOT", location=(3, 0, 3)),
            "lampdel": lambda: (pick("Spot"), bpy.ops.object.delete())}
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    print("TREE", hindsight.__file__, bpy.app.version_string, "hash seed", os.environ["PYTHONHASHSEED"])
    place = lambda: runtime.scrub_info(C)["pos"]
    end = lambda: runtime.scrub_info(C)["len"]
    if what == "build":
        H.make_mesh(4, name="O"); H.make_mesh(3, name="P")
        C.view_layer.update(); L.track_all(); datarec.finish_operation("set up"); look()
        C.scene.hindsight.use_global = True
        names, at = CASES[case]
        u, ends, now = RealUndo(), [], {}
        for a in names:
            u.op(a, acts[a]); pictures(); look(); ends.append(end())
        u.close()
        was, s = steps(), ends[at - 1]
        for p in [*range(end(), -1, -1), *range(end() + 1)]:
            bar([p]); pictures(); now[p] = content()
        bar([end()]); bar([s])
        bpy.ops.wm.save_as_mainfile(filepath=f"{folder}/a.blend")
        res = {"n": end(), "s": s, "steps": was, "same": steps() == was, "content": now, "saved": content(), "ends": ends}
    else:
        b = json.load(open(f"{folder}/build.json"))
        with D.libraries.load(f"{folder}/a.blend") as (there, _):
            infile = [n for c in COLLS[:-1] for n in getattr(there, c)]
        seen, real = [], runtime._values_changed

        def spy(old, now):
            r = real(old, now)
            if r: seen.append([[k[1][:30], str(a)[:110], str(z)[:110]] for k, (a, z) in sorted(datarec._diff(old, now).items(), key=str)][:5])
            return r
        runtime._values_changed = spy
        bpy.ops.wm.open_mainfile(filepath=f"{folder}/a.blend")
        opened = content(); look()
        res = {"infile": infile, "opened": opened, "looked": content(), "diff": seen, "pos": place(), "n": end(), "after": {}}
        s = b["s"]
        for p in [s, end(), s, *range(end() + 1), s]:
            bar([p]); pictures(); look(); res["after"].setdefault(str(p), []).append(content())
        res["steps"] = steps()
        res["held"] = sum(x.name.startswith(HELD) for c in COLLS for x in getattr(D, c))
    json.dump(res, open(f"{folder}/{what}.json", "w"))
    H.finish()


def differ(a, b): return [f"{k}: {a.get(k, 'NOT THERE')} -> {b.get(k, 'MISSING')}" for k in sorted({*a, *b}) if a.get(k) != b.get(k)]


def main():
    seed, cases = sys.argv[1], sys.argv[2:] or list(CASES)
    w, eng = os.environ["HS_W"], os.environ["HS_ENG"]
    for case in cases:
        for pics in "01":
            for r in ("60",) if pics == "0" else ("60", "0"):
                folder, hs = tempfile.mkdtemp(), str(random.Random(f"{seed}{case}").randrange(1, 4000000000))
                tag = f"{case} pictures {pics} READ_S {r}"

                def run(what):
                    q = subprocess.run([sys.executable, ME, "child", what, folder, r, pics, case], cwd=folder, capture_output=True, text=True,
                                       errors="replace", timeout=300, env=dict(os.environ, PYTHONPATH=w + os.pathsep + eng, PYTHONHASHSEED=hs))
                    open(f"{os.environ['HS_OUT']}/{case}-{pics}-{r}-{what}.txt", "w").write(q.stdout + q.stderr)
                    if not os.path.exists(f"{folder}/{what}.json"):
                        print("RESULT", tag, what, "DIED", q.returncode, (q.stdout + q.stderr)[-500:]); return None
                    return json.load(open(f"{folder}/{what}.json"))
                if (b := run("build")) is None or (a := run("open")) is None: continue
                s = str(b["s"])
                made = [x for x in a["steps"] if x[0] not in {y[0] for y in b["steps"]}]
                lost = [differ(b["content"][s], x) for x in a["after"][s]]
                other = {p: d for p, xs in a["after"].items() if p != s and p in b["content"] for x in xs[-1:] if (d := differ(b["content"][p], x))}
                ok = not made and not any(lost) and not other and not differ(b["saved"], a["opened"])
                print("RESULT", "ok  " if ok else "BAD ", tag, "ends", b["ends"], "saved at", s, "opened at", a["pos"], "steps", b["n"], a["n"], "made", made)
                if not ok:
                    print("   in file", a["infile"], "\n   save itself", differ(b["content"][s], b["saved"]), "\n   opened", differ(b["saved"], a["opened"]), "\n   first look", differ(b["saved"], a["looked"]),
                          "\n   DIFF", a["diff"][:2], "\n   at the place: first, after the end, last", lost[0][:3], lost[1][:3], lost[-1][:3], "\n   other places", {p: d[:2] for p, d in other.items()})


if __name__ == "__main__":
    try:
        child() if sys.argv[1] == "child" else main()
    except Exception:
        traceback.print_exc(); sys.stdout.flush(); os._exit(1)
