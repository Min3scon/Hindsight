"""att.py SC[,SC] : each scenario made and opened by both trees, each with its own record. att.py one SC WHO: one of them.
"""
import copy, hashlib, json, os, random, re, shutil, struct, subprocess, sys, tempfile, time
ME = os.path.abspath(__file__); OUT = os.environ.get("HS_OUT", tempfile.gettempdir())
if sys.argv[1] != "one":
    T = {"new": (os.environ["HS_W"], os.environ["HS_ENG"]), "old": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
    for sc in sys.argv[1].split(","):
        for who, (w, e) in T.items():
            r = subprocess.run([sys.executable, ME, "one", sc, who], cwd=w, env=dict(os.environ, HS_W=w, PYTHONPATH=os.pathsep.join((w, e)), TMPDIR=tempfile.mkdtemp()),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
            print(*([l for l in r.stdout.splitlines() if l.startswith("RESULT")] or ["RESULT %s %s none, exit %d %s" % (sc, who, r.returncode, r.stdout[-900:])]), sep="\n", flush=True)
    sys.exit()
sc, who = sys.argv[2:4]; W = os.environ["HS_W"]; sys.path.insert(0, W); HEAD = struct.Struct("<4sBIQ"); LIMIT = float(os.environ.get("ATT_LIMIT", 300))
import bpy, tests.harness as H
from hindsight.bl import persistence as P, runtime, datarec, prefs
from hindsight.core import globaltl
from tests import t1_gate_lib as L, test_bl_recovery as R
D = tempfile.mkdtemp(); path = os.path.normpath(D + "/work/e.blend"); os.makedirs(D + "/work")
class _O:
    def __getitem__(self, n): return bpy.data.objects[n]
    def __contains__(self, n): return n in bpy.data.objects
O = _O()
def recs(b):
    at, out = 0, []
    while at < len(b): _m, c, h, p = HEAD.unpack_from(b, at); out.append((at, c, h, p)); at += 21 + h + p
    return out
def look():
    bpy.context.view_layer.update(); dg = bpy.context.evaluated_depsgraph_get(); out = {}
    for o in bpy.context.scene.objects:
        m = o.evaluated_get(dg).matrix_world
        out[o.name] = hashlib.md5(repr(sorted([round(x, 2) + 0.0 for x in m @ v.co] for v in o.data.vertices) if o.type == "MESH" else [round(x, 2) + 0.0 for r in m for x in r]).encode()).hexdigest()[:6]
    return out
def tied():
    top = lambda o: top(o.parent) if o.parent else o
    s = list(bpy.context.scene.objects)
    return [(a.name, b.name) for i, a in enumerate(s) for b in s[i + 1:] if a.data and a.data == b.data or top(a) == top(b)]
def tick():
    for _ in range(3): bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
def steps(): return {u: len(h.entries) for u, h in runtime.reg().histories.items()}
def groups(): return globaltl.global_groups(runtime.reg(), runtime._visible_uids())
def names(): return {u: [o.name for m in h.members if (o := P.idmap.find(m)) and hasattr(o, "matrix_world")] for u, h in runtime.reg().histories.items()}
seen, both, log = {}, set(), []
def note(what):
    datarec.finish_operation(what); tick(); log.append(what); mark()
def mark():
    l = look(); [seen.setdefault(n, set()).add(d) for n, d in l.items()]; both.update((a, l[a], b, l[b]) for a in l for b in l if a < b)
def pick(*ns):
    if bpy.context.object and bpy.context.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT"); [O[n].select_set(True) for n in ns]; bpy.context.view_layer.objects.active = O[ns[0]]
K = [0]
def stroke(n): K[0] += 1; pick(n); ob = O[n]; H.enter(ob, "SCULPT"); H.fake_stroke(ob, K[0], n=60); H.commit(ob); H.enter(ob, "OBJECT"); note("stroke " + n)
def move(*ns): K[0] += 1; pick(*ns); bpy.ops.transform.translate(value=(.1 * K[0], .5, 0)); note("move " + "+".join(ns))
def par(c, p): pick(p, c); bpy.ops.object.parent_set(type="OBJECT", keep_transform=True); note("parent %s>%s" % (c, p))
def unpar(c): pick(c); bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM"); note("unparent " + c)
def dup(n, m): pick(n); bpy.ops.object.duplicate(linked=True); bpy.context.object.name = m; note("linked %s=%s" % (m, n))
def single(n): pick(n); bpy.ops.object.make_single_user(type="SELECTED_OBJECTS", object=False, obdata=True); note("single " + n)
def rem(n): pick(n); bpy.ops.object.delete(); note("delete " + n)
def join(a, b): pick(a, b); bpy.ops.object.join(); note("join %s+%s" % (a, b))
def sep(n):
    pick(n); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="DESELECT"); bpy.ops.object.mode_set(mode="OBJECT")
    for i, p in enumerate(O[n].data.polygons): p.select = i < 20
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.separate(type="SELECTED"); bpy.ops.object.mode_set(mode="OBJECT"); note("separate " + n)
def back(n): runtime.global_goto(bpy.context, max(0, len([g for g in groups()]) - n)); tick(); log.append("back %d" % n); mark()
def save(): bpy.ops.wm.save_as_mainfile(filepath=path); tick(); log.append("SAVE")
def world(*ns, size=200):
    for i, n in enumerate(ns): H.make_mesh(size, name=n, location=(3 * i, 0, 0))
    L.track_all(); L.tick_like("baseline"); tick(); note("start")
soft = []
def make():
    if sc == "ties": world(*"ABCD"); save(); stroke("B"); par("B", "A"); move("A"); move("B"); stroke("B"); stroke("D"); unpar("B"); move("B"); move("A"); stroke("B"); par("B", "C"); move("C"); stroke("C"); move("D")
    elif sc == "chain": world(*"ABCD"); par("B", "A"); par("C", "B"); save(); move("A"); stroke("C"); move("B"); move("C"); stroke("B"); stroke("D"); move("A"); rem("A"); move("B"); stroke("C"); move("D")
    elif sc == "shared": world(*"AB"); dup("A", "A2"); dup("A", "A3"); save(); stroke("A"); stroke("A2"); move("A3"); single("A3"); stroke("A3"); stroke("A"); stroke("B"); stroke("A2"); O["B"].data = O["A"].data; note("B takes A's mesh"); stroke("B"); stroke("A"); move("B")
    elif sc == "empty":
        world(*"BCD"); bpy.ops.object.empty_add(location=(0, 5, 0)); bpy.context.object.name = "E"; note("empty"); par("B", "E"); par("C", "E"); save(); move("E"); move("B"); stroke("C"); move("E"); stroke("D"); move("C"); move("E"); stroke("B")
    elif sc == "soft":
        world(*"ABCD"); c = O["B"].constraints.new("COPY_LOCATION"); c.target = O["A"]; c.use_offset = True; f = O["C"].driver_add("location", 2).driver; v = f.variables.new(); v.type = "TRANSFORMS"; v.targets[0].id = O["A"]; f.expression = "var"
        m = O["D"].modifiers.new("m", "MIRROR"); m.mirror_object = O["A"]; note("links"); soft.extend([("A", "B"), ("A", "C"), ("A", "D")]); save(); move("A"); stroke("B"); move("B"); move("A"); stroke("C"); stroke("D"); move("D"); move("A"); stroke("A")
    elif sc == "several": world(*"ABCD"); par("B", "A"); save(); move("A", "C"); move("B", "D"); move("C", "D"); back(2); move("B", "C"); stroke("A"); back(1); move("A", "D"); move("A", "C"); stroke("D"); stroke("B")
    elif sc.startswith("big"):
        n = int(sc[3:]); world(*["P"] + ["c%d" % i for i in range(n)], "D", size=20); pick("P", *["c%d" % i for i in range(n)]); bpy.ops.object.parent_set(type="OBJECT", keep_transform=True); note("parent all"); save()
        move("P"); stroke("c1"); move(*["c%d" % i for i in range(n)]); stroke("c2"); move("c3"); stroke("D"); move("D")
    else:
        r = random.Random(sc); world("Table", "Chair1", "Lamp")
        for i in (2, 3, 4): dup("Chair1", "Chair%d" % i); move("Chair%d" % i)
        for i in (1, 2): par("Chair%d" % i, "Table")
        save(); todo = ["stroke"] * 6 + ["move"] * 5 + ["two"] * 2 + ["back", "par", "unpar", "single", "join", "sep"]; r.shuffle(todo)
        for w in todo:
            live = [o.name for o in bpy.context.scene.objects]; n = r.choice(live)
            if w == "stroke": stroke(n)
            elif w == "move": move(n)
            elif w == "two": move(*r.sample(live, 2))
            elif w == "back": back(r.randint(1, 3))
            elif w == "par": par("Chair3" if "Chair3" in O else "Lamp", "Table") if "Table" in O else 0
            elif w == "unpar": unpar("Chair1") if "Chair1" in O else 0
            elif w == "single": single("Chair2") if "Chair2" in O else 0
            elif w == "join": single("Chair4"); join("Lamp", "Chair4")
            else: single("Table"); sep("Table")
def record(): P.drain_journal_writer(); j = P.current_journal(); j.flush(); return open(j.path, "rb").read(), os.path.basename(j.path)
H.fresh(); R.setup(); prefs.FORCE["record_scope"] = "EVERYTHING"; make(); jd = P.journal_dir(); b0, rn = record(); made = steps(); made_log = "; ".join(log); shutil.copytree(D + "/work", D + "/made"); rs = recs(b0)
def opened(b, src="/made"):
    bpy.ops.wm.read_homefile(use_empty=True); shutil.rmtree(D + "/work", True); shutil.copytree(D + src, D + "/work"); shutil.rmtree(jd, ignore_errors=True); os.makedirs(jd, exist_ok=True)
    open(os.path.join(jd, rn), "wb").write(b); bpy.ops.wm.open_mainfile(filepath=path); tick(); n = R.notes(); return {"n": n, "steps": steps(), "open": judge()}
def judge():
    l = look(); return [n for n, d in l.items() if d not in seen.get(n, ())], [p for p in tied() if p[0] in l and p[1] in l and (*(x for q in sorted(p) for x in (q, l[q])),) not in both], [p for p in soft if (*(x for q in sorted(p) for x in (q, l[q])),) not in both]
def last():
    try: runtime.global_goto(bpy.context, len(groups())); tick(); return judge()
    except Exception as e: return ["EXC " + repr(e)[:80]], [], []
whole = opened(b0); wl = last()
for g in [*range(len(groups()), -1, -1), *range(len(groups()) + 1)]: runtime.global_goto(bpy.context, g); tick(); mark()
whole = opened(b0); wl = last(); got = {n for v in names().values() for n in v}
C = {k: [] for k in "own pair soft silent walk again againsilent slider".split()}; lost = other = 0; texts = {}; t0 = time.time(); cnt = 0; most = 0; X = dict.fromkeys(("own", "pair", "soft"), 0)
def var():
    for k, (at, c, h, p) in enumerate(rs):
        yield "pay %d" % k, (at + 17 + h + p // 2) if p else at + 17 + h // 2
        yield "head %d" % k, at + 17 + h // 3
        i = b0.find(b'"tied"', at, at + 17 + h)
        if i > 0: yield from (("tied %d.%d" % (k, q), i + 11 + q) for q in (0, 6, 20))
    r = random.Random(658)
    for i in range(60): yield "byte %d" % i, r.randrange(len(b0))
V = list(var()); random.Random(1).shuffle(V)
for i, (k, at) in enumerate(V):
    if time.time() - t0 > LIMIT: break
    b = bytearray(b0); b[at] ^= 0x03 if k[0] != "p" else 0x41; r = opened(bytes(b)); cnt += 1
    less = {u for u, n in whole["steps"].items() if r["steps"].get(u, 0) < n}; lost += sum(whole["steps"][u] - r["steps"].get(u, 0) for u in less); most = max(most, len(less))
    t = " ".join(r["n"]); texts.setdefault(re.sub(r"'[^']*'", "'X'", re.sub(r"\d+", "N", t)), t)
    if less and not r["n"]: C["silent"].append(k)
    e = last()
    for key, x in zip(("own", "pair", "soft"), e):
        if x: C[key].append((k, x[:3], sorted(o.name for o in bpy.context.scene.objects), [names().get(json.loads(b0[rs[j][0] + 17:rs[j][0] + 17 + rs[j][2]]).get("hist")) for j in ([int(k.split()[1].split(".")[0])] if k[0] != "b" else [])]))
    if i % 4 == 0:                                      # slider everywhere, a stroke and a move, a second crash; then saved and opened again
        n0 = len(groups()); bad = set()
        for g in [*range(n0, -1, -1), *range(n0 + 1)]:
            runtime.global_goto(bpy.context, g, failed=bad); q = judge()
            if q[0] or q[1]: C["walk"].append((k, g, q[0][:2], q[1][:2])); break
        if bad: C["slider"].append((k, len(bad)))
        keep = copy.deepcopy(seen), set(both); ns = [o.name for o in bpy.context.scene.objects if o.type == "MESH"]
        stroke(ns[0]); move(ns[-1]); s1 = steps(); b1, _ = record(); z = opened(b1); mark if 0 else 0
        gone = [u for u, n in s1.items() if n > z["steps"].get(u, 0)]
        if gone: C["again" if z["n"] else "againsilent"].append((k, "second crash", len(gone)))
        q = last()
        if q[0] or q[1]: C["again"].append((k, "place", q[0][:2], q[1][:2]))
        s2 = steps(); bpy.ops.wm.save_mainfile(); tick(); bpy.ops.wm.read_homefile(use_empty=True); bpy.ops.wm.open_mainfile(filepath=path); tick(); s3 = steps()
        if any(n > s3.get(u, 0) for u, n in s2.items()): C["againsilent"].append((k, "save"))
        seen.clear(); seen.update(keep[0]); both.clear(); both.update(keep[1])
json.dump({"C": C, "texts": texts, "log": log}, open(os.path.join(OUT, "%s_%s_%d%d.json" % (sc, who, *bpy.app.version[:2])), "w"), default=str)
print("RESULT", sc, who, "%d.%d" % bpy.app.version[:2], "steps", sum(made.values()), "records", len(rs), "variants %d/%d" % (cnt, len(V)), "| whole: same steps", whole["steps"] == made, "places", [len(q) for q in wl], "| lost", lost, "most objects", most, "|", {k: len(v) for k, v in C.items() if v}, (C["own"] + C["pair"])[:3 if sc == "chain" else 1])
if who == "new": print("RESULT  log", sc, made_log[:330]); [print("RESULT  text", len(t), t[:230]) for t in sorted(texts.values(), key=len)[-1:]]
sys.stdout.flush(); os._exit(0)
