"""ms4_lab.py VARIANT...: the test file on a copy of the product without one of the branch's changes (full = nothing taken out)
ms4_lab.py old: a file saved by HS_BASE at the end / in the middle, with previews, opened by HS_BASE and by HS_W: steps made"""
import json, os, re, shutil, subprocess, sys, tempfile
ME = os.path.abspath(__file__)
W, B, ENG = (os.environ.get(k) for k in ("HS_W", "HS_BASE", "HS_ENG"))
OUT = {  # variant: (file, text, instead)
    "full": None,
    "no_held": ("hindsight/bl/adapters/loose.py", " or idb.name.startswith(HELD) or (name == \"texts\"", " or (name == \"texts\""),
    "no_oldnote": ("hindsight/bl/datarec.py", "if k[1].startswith(adapters.keys.LPROPS_PREFIX) and isinstance(a, dict) and idmap.HELD in", "if False and idmap.HELD in"),
    "no_removal": ("hindsight/bl/adapters/loose.py", "for u in want.intersection(_LOOSE_GONE):", "for u in ():"),
    "no_preview": ("hindsight/bl/adapters/snapdigest.py", 'types[t] == b"PreviewImage"', 'types[t] == b"-"'),
    "no_drawn": ("hindsight/bl/adapters/snapdigest.py", "&= 0xFD", "&= 0xFF"),
}


def child():
    phase, at, folder = sys.argv[2:5]
    import bpy, hindsight
    import tests.harness as H
    from tests import t1_gate_lib as L
    from hindsight.bl import datarec, persistence, prefs, runtime
    D, C = bpy.data, bpy.context

    def look():
        for _ in range(4):
            C.view_layer.update(); runtime._tick_once(); datarec.tick()

    def pictures():
        for x in (*D.textures, *D.images, *D.materials, *D.lights, *D.actions):
            if not x.name.startswith("."): x.preview_ensure()
        for x in D.textures:
            if not x.name.startswith("."): x.asset_generate_preview()

    def steps():
        return sorted(f"{h.uid}/{e.seq}/{e.meta.get('label')}" for h in runtime.reg().histories.values() for e in h.entries)
    H.fresh()
    persistence.READ_S = 10
    prefs.FORCE["record_scope"] = "EVERYTHING"
    if phase == "build":
        D.objects.new("O", D.meshes.new("M")); C.scene.collection.objects.link(D.objects["O"])
        L.track_all(); datarec.finish_operation("start")
        C.scene.hindsight.use_global = True

        def make():
            t = D.textures.new("Tex", "IMAGE"); t.image = D.images.new("Pic", 4, 4); t.image.pack()
            for x in (t, D.materials.new("Ma"), D.lights.new("Li", "POINT"), D.actions.new("Ac")): x.use_fake_user = True

        def move(): D.objects["O"].location.x += 1
        for f in (move, make, move, move):
            f(); C.view_layer.update(); datarec.finish_operation("act"); look(); pictures()
        if at == "mid":
            runtime.global_goto(C, 2); look(); pictures()
        bpy.ops.wm.save_as_mainfile(filepath=folder + "/a.blend"); look()
    else:
        bpy.ops.wm.open_mainfile(filepath=folder + "/a.blend"); look(); pictures(); look()
    json.dump([hindsight.__file__, steps()], open(f"{folder}/{phase}.json", "w"))
    H.finish()


def run(cmd, tree, seed, cwd):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([tree, ENG]), PYTHONHASHSEED=seed)
    q = subprocess.run([sys.executable, *cmd], env=env, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=900)
    return q.stdout + q.stderr


def main():
    if sys.argv[1] == "old":
        for at in ("end", "mid"):
            for opener in (B, W):
                f = tempfile.mkdtemp().replace("\\", "/")
                o = run([ME, "child", "build", at, f], B, "77", f) + run([ME, "child", "open", at, f], opener, "78", f)
                try: (_, a), (tree, b) = (json.load(open(f"{f}/{x}.json")) for x in ("build", "open"))
                except OSError: print("RESULT DIED", at, opener, o[-700:], flush=True); continue
                print("RESULT old file", at, "opened by", tree, "| steps", len(a), "| made", sorted({*b} - {*a}), "| gone", sorted({*a} - {*b}), flush=True)
        return
    for name in sys.argv[1:]:
        tree = tempfile.mkdtemp()
        for d in ("hindsight", "tests"): shutil.copytree(os.path.join(W, d), os.path.join(tree, d))
        if OUT[name]:
            f, a, b = OUT[name]
            s = open(os.path.join(tree, f), encoding="utf-8").read()
            assert s.count(a) == 1, (name, s.count(a))
            open(os.path.join(tree, f), "w", encoding="utf-8").write(s.replace(a, b))
        for seed in ("987", "4242") if name == "full" else ("987",):
            o = run([os.path.join(tree, "tests", "test_bl_mid_save_texture.py")], tree, seed, tree)
            open(os.path.join(os.environ.get("HS_OUT", tree), f"{name}-{seed}.txt"), "w", encoding="utf-8").write(o)
            print("RESULT ====", name, "seed", seed, tree, flush=True)
            for l in o.splitlines():
                if re.match(r"\s*(ok|FAIL|FAILED|PASS|RED|passed|\d+ (passed|failed))\b", l) or re.match(r"\s*\{'(packed|at|kind)|\s*\('(the save|the play|a step|opens|second|a move|first)", l) or "Error" in l and "Assertion" not in l:
                    print("RESULT ", l.strip()[:190], flush=True)


if __name__ == "__main__":
    child() if sys.argv[1] == "child" else main()
