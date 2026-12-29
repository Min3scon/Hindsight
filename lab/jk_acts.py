# executed inside jk_play.py (all names of ws_play.py): what the ten new acts need, and the acts
import types as _ty
from hindsight.bl import persistence as PS
PATH = os.path.join(tempfile.gettempdir(), f"jk_{TREE}_{os.getpid()}.blend"); BR = []; RES["multi"] = []
def brush_(): return next((b for b in D.brushes if b.name.startswith("Mine")), None)
look5 = look
def look():
    out = look5()
    for s in D.scenes: out["end " + s.name] = s.frame_end
    for m in D.materials:
        ns = m.node_tree and [n for n in m.node_tree.nodes if n.type == "TEX_IMAGE"]
        if ns: out["tex " + m.name] = [[n.name, n.image and [n.image.name, bool(n.image.packed_file), list(n.image.size), round(sum(n.image.pixels[:64]), 2)]] for n in ns]
    return json.loads(json.dumps(out))
book5 = book
def book(was, n):
    book5(was, n)
    z = getattr(brush_(), "size", "gone")
    if BR and z != BR[-1]: RES["raised"].append(f"brush size at {n}: {z}, the person's {BR[-1]}"); BR[-1] = z
def show(n): mode_off(); C.window.scene = D.scenes[n]
def mode_off():
    if C.object and C.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
def vis(n):                       # a person goes to the scene that has the object
    if n in D.objects and n not in C.view_layer.objects:
        s = next((s for s in D.scenes if n in s.objects), None)
        if s: show(s.name)
def on(f): return lambda n, *a: (vis(n), f(n, *a))
def pick_(*ns):
    vis(ns[0])
    for o in C.view_layer.objects: o.select_set(o.name in ns)
    C.view_layer.objects.active = S(ns[0])
def scene(n): D.scenes.new(n)
def delsc(n): D.scenes.remove(D.scenes[n])
def add(n): H.make_mesh(120, name=n, location=(2, 2, 0))
def end_(n, v): D.scenes[n].frame_end = v
def joino(*ns): pick_(*ns); bpy.ops.object.join()
def many(k):
    for i in range(k): m = D.meshes.new(f"N{i}"); m.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)]); o = link(D.objects.new(f"N{i}", m)); o.location.x = i % 20; o.location.y = i // 20
def joinall(n): joino(n, *[o.name for o in C.scene.objects if o.type == "MESH" and o.name != n])
def sep(n):
    pick_(n); o = S(n); o.data.vertices.foreach_set("select", [False] * len(o.data.vertices))
    for p in o.data.polygons: p.select = p.index < 12
    for p in o.data.polygons:
        if p.select:
            for v in p.vertices: o.data.vertices[v].select = True
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.separate(type="SELECTED"); bpy.ops.object.mode_set(mode="OBJECT")
def brush(v): bpy.data.brushes["Mine"].size = v; BR.append(v)
def img(n): D.images.new(n, 32, 32).generated_color = (.2, .5, .7, 1)
def imgnode(m, n): D.materials[m].node_tree.nodes.new("ShaderNodeTexImage").image = D.images[n]
def pack(n): D.images[n].pack()
def delimg(n): D.images.remove(D.images[n])
def rec(n, v): datarec.set_tracked(S(n), bool(v))
def srec(n, v): datarec.set_tracked(D.scenes[n], bool(v))
def unmat(n): S(n).data.materials.clear()
F.update(stroke=on(stroke), move=on(move), keys=on(keys), scene=scene, show=show, delsc=delsc, add=add, end_=end_, joino=joino, many=many, joinall=joinall, sep=sep, brush=brush, img=img, imgnode=imgnode, pack=pack, delimg=delimg, rec=rec, srec=srec, unmat=unmat)
def save(): mode_off(); bpy.ops.wm.save_as_mainfile(filepath=PATH)
def fresh_stack(what): STACK.clear(); UP[0] = -1; push(what)
def crash():
    was = steps(); POS[0] = len(SEEN) - 1; bpy.ops.wm.open_mainfile(filepath=PATH); C.view_layer.update(); tick(); book(was, "crash"); fresh_stack("opened"); jump(len(SEEN) - 1); push("came back")
def update_():                    # as tests/test_bl_update_open.py does it
    was = steps(); mode_off(); PS.unregister()
    if hasattr(PS, "_OFF_IN"): PS._OFF_IN[0] = set()
    runtime.set_registry(PS.Registry()); real = PS.bpy; PS.bpy = _ty.SimpleNamespace(data=object(), app=real.app, context=real.context)
    try: PS.register()
    finally: PS.bpy = real
    tick(); tick(); book(was, "update")
    for k in bad(SEEN[POS[0]]["look"], look(), "update"): RES["wrong"].setdefault("open", set()).add(k)
NAV = {"undo": lambda n: undo("undo", n), "redo": lambda n: undo("redo", n), "back": lambda n: jump(max(0, POS[0] - n)), "end": lambda: jump(len(SEEN) - 1), "save": save, "reopen": reopen, "crash": crash, "update": update_}
ACTS4 = {
 "n1": "stroke A 1|scene T1|show T1|add B|stroke B 2|move B|undo 2|redo 2|show Scene|stroke A 3|move Z|undo 3|redo 3|back 5|end|show T1|stroke B 4|end_ T1 77",
 "n2": "scene T1|show T1|add B|add E|stroke B 1|joino B E|stroke B 2|sep B|show Scene|delsc T1|undo 1|stroke B 3|end_ T1 90|delsc T1|move Z|undo 2|move B|stroke A 4",
 "n3": "brush 40|stroke A 1|brush 70|stroke A 2|undo 1|brush 20|stroke A 3|back 2|brush 90|end|stroke A 4|brush 33|undo 2|redo 2|stroke Z 5|move Z",
 "n4": "paint A M|img P|imgnode M P|pack P|stroke A 1|delimg P|undo 1|move Z|undo 3|redo 3|delimg P|move A|back 4|end|undo 2|stroke A 2|move Z",
 "n5": "scene T1|show T1|add B|rec B 0|move B|stroke B 1|rec B 1|move B|srec T1 0|end_ T1 88|move B|srec T1 1|end_ T1 99|show Scene|rec A 0|stroke A 2|rec A 1|stroke A 3|undo 3|redo 3|move A",
 "n6": "stroke A 1|move Z|stroke A 2|save|update|move Z|undo 3|stroke A 3|stroke Z 4|save|reopen|scene T1|move A|save|update|undo 1|stroke A 5|move Z",
 "n7": "stroke A 1|scene T1|show T1|dup A B|stroke B 2|move B|show Scene|stroke A 3|undo 3|redo 3|move A|dele B|undo 1|stroke A 4|rename A Q|stroke B 5|move Z",
 "n8": K + "scene T1|show T1|add B|paint B M|key G .5 10|unmat A|stroke B 1|show Scene|dele A|key G .66 5|undo 3|redo 3|show T1|move B|stroke B 2",
 "n9": "scene T1|show T1|many 300|move N0|joinall N0|move N0|stroke N0 1|show Scene|move Z|undo 3|redo 3|back 4|end|show T1|move N0|stroke N0 2|save|reopen|move N0",
 "n10": "save|stroke A 1|scene T1|move Z|keys A|add B|crash|stroke A 2|delsc T1|move Z|undo 1|move Z|crash|rename Z W|stroke A 3|paint A M|scene T2|end_ T2 55|crash|move A|stroke A 4",
}
if os.path.exists(os.path.join(os.path.dirname(__file__), "jk_forms.json")): ACTS4.update(json.load(open(os.path.join(os.path.dirname(__file__), "jk_forms.json"))))
begin5 = begin
def begin(): begin5(); D.brushes.new("Mine", mode="SCULPT").use_fake_user = True; tick()
do5 = do
def do(n, op, f, *a):
    w = str(op).split()
    if w and w[0] in NAV: (mode_off(), NAV[w[0]](*map(int, w[1:]))) ; return
    if w and w[0] in ("brush", "show"):      # what a person does without a step: no place of its own, a step from it is one nobody made
        was = steps()
        try: f(*a)
        except (AttributeError, KeyError) as e: RES["say"].append(f"CAN'T {op} {e!r:.60}"); return
        push(str(op)); L.tick_like(str(op)); tick(); book(was, str(op)); return
    b = set(steps()); do5(n, op, f, *a)
    new = [(getattr(idmap.find(e.target), "name", None), e.meta.get("label"), e.meta.get("kind")) for h in runtime.reg().histories.values() for e in h.entries if e.seq not in b]
    if len(new) != 1: RES["multi"].append([str(op), new])
for _k in NAV: F.setdefault(_k, None)
# ---- join-reopen: what stands at each moment
LOUD = [True]
def facts():
    out = {"sc": {s.name: s.frame_end for s in D.scenes}}
    for n in ("A", "Z", "B", "B.001"):
        o = D.objects.get(n)
        out[n] = None if o is None else [round(o.location.x, 2), round(o.location.y, 2), len(o.data.vertices), crc(np.array([c for v in o.data.vertices for c in v.co], np.float32)) % 9999, sorted(s.name for s in D.scenes if n in s.objects)]
    return out
def snap(tag):
    if not LOUD[0]: return
    on_, off = [], []
    for h in runtime.reg().histories.values():
        for i, e in enumerate(h.entries): (on_ if i < h.cursor else off).append((e.seq, str(getattr(idmap.find(e.target), "name", "?")), str(e.meta.get("label"))[:16]))
    want = diff(SEEN[POS[0]]["look"], look()) if SEEN else None
    print("MOM", TREE, PLAY, tag, "|", json.dumps(facts()), "| pos", POS[0], "differs from the person's", want, "| on", " ".join(f"{a}:{b}:{c}" for a, b, c in sorted(on_)[-7:]), "| ahead", " ".join(f"{a}:{b}:{c}" for a, b, c in sorted(off)), flush=True)
do7, undo7, jump7 = do, undo, jump
def do(n, op, f, *a): do7(n, op, f, *a); snap(f"did {op}")
def undo(d, n=1): undo7(d, n); snap(f"{d} {n}")
def jump(i): jump7(i); snap(f"slider to {i}")
F_ = r'''
import bpy, sys
bpy.ops.wm.open_mainfile(filepath=sys.argv[1])
D = bpy.data
print("FILE", {s.name: s.frame_end for s in D.scenes}, {o.name: [round(o.location.x, 2), len(o.data.vertices), sorted(s.name for s in D.scenes if o.name in s.objects)] for o in D.objects}, flush=True)
import os; os._exit(0)
'''
def reopen():
    import subprocess
    p = os.path.join(tempfile.gettempdir(), f"jr_{TREE}_{os.getpid()}.blend"); was = steps(); LOUD[0] = True
    snap("before the save"); O.wm.save_as_mainfile(filepath=p); snap("after the save"); tick(); snap("after the save and a tick")
    r = subprocess.run([sys.executable, "-c", F_, p], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": ""}); print("MOM", TREE, PLAY, "the file, add-on off |", [l for l in r.stdout.splitlines() if l.startswith("FILE")] or r.stderr[-200:], flush=True)
    before = look(); O.wm.open_mainfile(filepath=p); snap("open, no tick"); C.view_layer.update(); tick(); snap("open, one tick"); tick(); tick(); snap("open, three ticks"); book(was, "open"); os.remove(p)
    print("MOM", TREE, PLAY, "OPEN AGAINST JUST BEFORE THE SAVE", short(before, look()), flush=True)
    STACK.clear(); UP[0] = -1; push("opened")
    for k in bad(SEEN[POS[0]]["look"], look(), "open"): RES["wrong"].setdefault("open", set()).add(k)
def walk(twice=True):
    n = len(SEEN); LOUD[0] = False
    for i in [*range(n)][::-1] + [*range(n)] + [0]: jump(i)
    LOUD[0] = True; jump(n - 1)
ACTS4.update({
 "s1": "scene T1|show T1|add B|show Scene|delsc T1|move Z|undo 2|move B|stroke A 4",
 "s2": "scene T1|show T1|add B|show Scene|delsc T1|undo 1|end_ T1 90|delsc T1|undo 1|stroke A 4",
 "s3": "scene T1|show Scene|delsc T1|undo 1|move A",
 "s4": "move A|move Z|undo 1|move A",
 "s5": "stroke A 1|move Z|undo 1|stroke A 2",
 "s6": "scene T1|show Scene|end_ T1 90|delsc T1|move Z|undo 2|move A",
})
