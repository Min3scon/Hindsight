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
EX = {f.__name__: f for f in (late, lateE, undodel, undodelE, twice, altp, inst, table, char)}
pre.load(globals(), SC, WHO, EX)
M = list(TL); opened(b0)
for g in [*range(len(groups()) + 1), *range(len(groups()), -1, -1), *range(len(groups()) + 1)]: runtime.global_goto(bpy.context, g); tick(); M.append(("w%d" % g, parts()))
opened(b0); last(); END = parts(); M.append(("end", END))
def judge2(p):
    pl = [n for n in p if not any(n in m and m[n][:2] == p[n][:2] for _, m in M)]
    sh = [n for n in p if not any(n in m and m[n][2] == p[n][2] for _, m in M)]
    pr = [(a, b) for a, b in tied() if a in p and b in p and not any(a in m and b in m and m[a][:2] == p[a][:2] and m[b][:2] == p[b][:2] for _, m in M)]
    return pl, sh, pr
base = judge2(END); cnt = lost = 0; C = {k: [] for k in ("place", "shape", "pair", "unsaid", "exc")}; ks = sorted(V); random.Random(7).shuffle(ks); t0 = time.time(); untied = 0
for k in ks[:N]:
    if time.time() - t0 > 500: break
    try: r = opened(pre.bad(b0, V, k)); last(); p = parts(); q = judge2(p)
    except Exception as e: C["exc"].append((k, repr(e)[:90])); continue
    cnt += 1; less = {u: n - r["steps"].get(u, 0) for u, n in whole["steps"].items() if r["steps"].get(u, 0) < n}; lost += sum(less.values())
    for key, x in zip(("place", "shape", "pair"), q):
        if x: C[key].append((k, x[:3]))
    if less and not r["n"]: C["unsaid"].append(k)
print("RESULT", SC, WHO, "%d.%d" % bpy.app.version[:2], "copies", cnt, "same steps", whole["steps"] == made, "whole judged", [len(x) for x in base], "| lost", lost, "|", {k: len(v) for k, v in C.items() if v}, str((C["place"] + C["pair"] + C["exc"])[:2])[:230], "shape:", str(C["shape"][:1])[:90])
sys.stdout.flush(); os._exit(0)
