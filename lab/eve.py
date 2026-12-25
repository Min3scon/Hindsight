"""own.py SC[,SC] N: own scenes and att2.py's, both trees; judged by place+parent and by shape apart, against the evening AND every moment of the undamaged record."""
import os, subprocess, sys, tempfile
ME = os.path.abspath(__file__)
if sys.argv[1] != "one":
    T = {"new": (os.environ["HS_W"], os.environ["HS_ENG"]), "old": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
    for sc in sys.argv[1].split(","):
        for who, (w, e) in T.items():
            r = subprocess.run([sys.executable, ME, "one", sc, who, sys.argv[2]], cwd=w, env=dict(os.environ, HS_W=w, PYTHONPATH=os.pathsep.join((w, e)), TMPDIR=tempfile.mkdtemp()), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
            print(*([l for l in r.stdout.splitlines() if l.startswith("RESULT")] or ["RESULT %s %s none, exit %d %s" % (sc, who, r.returncode, r.stdout[-700:])]), sep="\n", flush=True)
    sys.exit()
SC, WHO, N = sys.argv[2], sys.argv[3], int(sys.argv[4]); sys.path.insert(0, os.path.dirname(ME))
import pre, time
def emp(g, name, loc=(0, 5, 0), **k):
    bpy.ops.object.empty_add(location=loc); o = bpy.context.object; o.name = name; [setattr(o, a, v) for a, v in k.items()]
def late(g): world(*"ABC"); save(); par("B", "A"); stroke("B"); move("A"); move("B"); stroke("C"); move("A"); stroke("B"); move("C"); move("A")
def lateE(g): emp(g, "E"); world(*"BC"); save(); par("B", "E"); stroke("B"); move("E"); move("B"); stroke("C"); move("E"); stroke("B"); move("C"); move("E")
def undodel(g): world(*"ABCD"); par("B", "A"); par("C", "A"); save(); move("A"); stroke("B"); rem("A"); back(1); move("A"); stroke("B"); move("C"); stroke("D"); move("A"); move("B")
def undodelE(g): world(*"BCD"); emp(g, "E"); note("empty"); par("B", "E"); par("C", "E"); save(); move("E"); stroke("B"); rem("E"); back(1); move("E"); stroke("B"); move("C"); stroke("D"); move("E"); move("B")
def twice(g): world(*"ABCD"); emp(g, "E"); note("empty"); save(); par("B", "A"); move("A"); stroke("B"); par("B", "E"); move("E"); move("A"); stroke("B"); par("B", "D"); move("D"); move("E"); stroke("C"); move("B"); move("D")
def altp(g): world(*"ABC"); emp(g, "E"); note("empty"); par("B", "A"); par("C", "E"); save(); move("A"); move("E"); unpar("B"); unpar("C"); move("A"); move("E"); stroke("B"); move("B"); stroke("C"); move("C"); move("A")
def inst(g):
    world(*"BCD"); c = bpy.data.collections.new("K"); bpy.context.scene.collection.children.link(c); c.objects.link(O["C"]); emp(g, "I", instance_type="COLLECTION", instance_collection=c); note("instance")
    par("B", "I"); save(); move("I"); stroke("C"); move("C"); move("B"); move("I"); stroke("D"); stroke("B"); move("I"); stroke("C"); move("D")
def table(g):
    world("Table", "Chair1", "Chair2", "Chair3", "Chair4", "Lamp"); emp(g, "Set"); note("empty"); [par(n, "Set") for n in ("Table", "Chair1", "Chair2", "Chair3", "Chair4")]; save()
    move("Set"); stroke("Table"); move("Chair1"); move("Chair2", "Chair3"); stroke("Chair1"); stroke("Lamp"); move("Set"); move("Lamp"); stroke("Chair4"); move("Chair4"); stroke("Lamp"); move("Table"); stroke("Table"); move("Set"); move("Lamp")
def char(g):
    world("Body", "Hat", "Rock"); bpy.ops.object.armature_add(location=(0, 0, 0)); bpy.context.object.name = "Rig"; note("rig")
    m = O["Body"].modifiers.new("Armature", "ARMATURE"); m.object = O["Rig"]; note("modifier"); par("Body", "Rig"); par("Hat", "Rig"); save()
    stroke("Body"); move("Rig"); stroke("Hat"); move("Hat"); stroke("Rock"); stroke("Body"); move("Rig"); move("Rock"); stroke("Body"); stroke("Rock"); move("Hat"); move("Rig"); stroke("Body")

def edit(n):
    import bmesh
    K[0] += 1; pick(n); bpy.ops.object.mode_set(mode="EDIT"); bm = bmesh.from_edit_mesh(O[n].data); bm.verts.ensure_lookup_table()
    for v in bm.verts[:5]: v.co.z += .1 * K[0]
    if K[0] % 2: bmesh.ops.subdivide_edges(bm, edges=bm.edges[:6], cuts=1)
    bmesh.update_edit_mesh(O[n].data); bpy.ops.object.mode_set(mode="OBJECT"); note("edit " + n)
def paint(): K[0] += 1; bpy.data.materials["Mat"].diffuse_color[0] = .01 * K[0]; note("material")
def other(): K[0] += 1; bpy.data.objects["Far"].location.x = .1 * K[0]; note("move in scene 2")
def eve(g):
    r = random.Random(SC); world("Table", "Chair", "Lamp", "Cup", "Box"); emp(g, "Set"); note("empty")
    m = bpy.data.materials.new("Mat"); [O[n].data.materials.append(m) for n in ("Table", "Chair", "Lamp")]; note("materials")
    s2 = bpy.data.scenes.new("Two"); f = bpy.data.objects.new("Far", bpy.data.meshes.new_from_object(O["Box"])); s2.collection.objects.link(f); note("scene 2")
    par("Chair", "Table"); par("Cup", "Set"); save()
    if SC[-1] in "36": dup("Box", "Box2")
    todo = ["stroke"] * 7 + ["move"] * 6 + ["edit"] * 3 + ["paint", "other"] * 2 + ["far", "par", "unpar", "sep", "join", "del", "two", "save"]; r.shuffle(todo)
    for w in todo:
        live = [o.name for o in bpy.context.scene.objects]; me = [n for n in live if O[n].type == "MESH"]; n = r.choice(live); q = r.choice(me)
        if w == "stroke": stroke(q)
        elif w == "move": move(n)
        elif w == "edit": edit(q)
        elif w == "paint": paint()
        elif w == "other": other()
        elif w == "far": back(5); stroke(q)
        elif w == "par": par("Lamp", "Set") if "Lamp" in O and "Set" in O else 0
        elif w == "unpar": unpar("Chair") if "Chair" in O else 0
        elif w == "sep": sep("Table") if "Table" in O else 0
        elif w == "join": join("Lamp", "Cup") if "Lamp" in O and "Cup" in O else 0
        elif w == "del": rem(n); move(r.choice([o.name for o in bpy.context.scene.objects])); back(2); stroke("Box" if "Box" in O else q)
        elif w == "two": move(*r.sample(live, 2))
        else: save()
pre.load(globals(), SC, WHO, {SC: eve})
_p = parts
def parts():
    out = _p(); x = bpy.data.objects.get("Far"); m = bpy.data.materials.get("Mat")
    if x: out["Far"] = (tuple(round(v, 2) for v in x.location), "-", "-")
    if m: out["Mat"] = (round(m.diffuse_color[0], 3), "-", "-")
    return out
g_far = [("start", {"Far": ((round(.1 * k, 2), 0.0, 0.0), "-", "-"), "Mat": (round(.01 * k, 3), "-", "-")}) for k in range(1, K[0] + 1)] + [("start", {"Far": ((0.0, 0.0, 0.0), "-", "-"), "Mat": (.8, "-", "-")})]
M = list(TL) + g_far; opened(b0)
for g in [*range(len(groups()) + 1), *range(len(groups()), -1, -1), *range(len(groups()) + 1)]: runtime.global_goto(bpy.context, g); tick(); M.append(("w%d" % g, parts()))
opened(b0); last(); END = parts(); M.append(("end", END))
def judge2(p):
    pl = [n for n in p if not any(n in m and m[n][:2] == p[n][:2] for _, m in M)]
    sh = [n for n in p if not any(n in m and m[n][2] == p[n][2] for _, m in M)]
    pr = [(a, b) for a, b in tied() if a in p and b in p and not any(a in m and b in m and m[a][:2] == p[a][:2] and m[b][:2] == p[b][:2] for _, m in M)]
    return pl, sh, pr
base = judge2(END); C = {k: [] for k in ("place", "shape", "pair", "half", "unsaid", "exc", "more_lost", "said_again", "save_lost")}; cnt = lost = 0; kinds = {}
J = [n for n in ("Lamp", "Cup")]
half = lambda p: [1] if all(any(j in m for _, m in M) for j in J) and not any(("Cup" in m) == ("Cup" in p) and (m.get("Lamp") or (0, 0, 0))[2] == (p.get("Lamp") or (0, 0, 0))[2] for _, m in M) else []
rr = random.Random(SC + "damage"); L0 = len(b0); lo = rs[1][0] if len(rs) > 1 else 0
for i in range(N):
    b = bytearray(b0); f = [rr.random() for _ in range(3)]; kind = ("byte", "byte", "byte", "two", "byte", "cut", "byte", "zeros", "byte", "byte")[i % 10]; at = lo + int(f[0] * (L0 - lo - 1))
    if kind in ("byte", "two"): b[at] ^= 1 + int(f[2] * 254)
    if kind == "two": b[lo + int(f[1] * (L0 - lo - 1))] ^= 0x55
    if kind == "cut": del b[at:]
    if kind == "zeros": b[at:] = bytes(L0 - at)
    try:
        r = opened(bytes(b)); s0 = r["steps"]; last(); p = parts(); q = [*judge2(p), half(p)]
        less = sum(n - s0.get(u, 0) for u, n in whole["steps"].items() if s0.get(u, 0) < n); lost += less; cnt += 1; kinds[kind] = kinds.get(kind, 0) + less
        for key, x in zip(("place", "shape", "pair", "half"), q):
            if x: C[key].append((i, kind, x[:3]))
        if less and not r["n"]: C["unsaid"].append((i, kind))
        me = [o.name for o in bpy.context.scene.objects if o.type == "MESH"]; stroke(me[0]); move(me[-1]); s1 = steps(); b1, _ = record(); z = opened(b1)     # second crash
        if any(n > z["steps"].get(u, 0) for u, n in s1.items()): C["more_lost"].append((i, kind))
        last()
        for n in (me * 3)[:3]: stroke(n)
        for g in [*range(len(groups()), -1, -max(1, len(groups()) // 4)), 0, len(groups())]: runtime.global_goto(bpy.context, g)
        tick(); s2 = steps(); end = parts(); bpy.ops.wm.save_mainfile(); tick(); bpy.ops.wm.read_homefile(use_empty=True); runtime.load_notes.clear() if hasattr(runtime.load_notes, "clear") else 0; bpy.ops.wm.open_mainfile(filepath=path); tick(); s3 = steps()
        if any(n > s3.get(u, 0) for u, n in s2.items()) or end != parts(): C["save_lost"].append((i, kind))
        if any("damaged" in t for t in R.notes()): C["said_again"].append((i, kind))
    except Exception as e: C["exc"].append((i, kind, repr(e)[:90]))
print("RESULT", SC, WHO, "%d.%d" % bpy.app.version[:2], "copies", cnt, "steps", sum(whole["steps"].values()), "whole ok", whole["steps"] == made, [len(x) for x in base], "record", L0, "| lost", lost, kinds, "|", {k: (len(v), str(v[:2])[:110]) for k, v in C.items() if v})
sys.stdout.flush(); os._exit(0)
