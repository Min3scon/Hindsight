# mesh28.py I/N [ACT,ACT] : the 28 acts of mesh-design section 5 on three trees (bd63d2a9, acc7d7cc = stage 0, ours); one process per act.
# RESULT line: tree act glob|own plain|reopen right|WRONG|ERROR why
# ops: s:E stroke  S:E smooth  t:E:B take B's mesh  T:E:n take the mesh named n  d:C linked duplicate of E  u:C single user  x:E delete  c:E new datablock
#      m:C modifier applied  e:E points added in Edit Mode  g:N slider (-1 = one back)  a:E active  z Ctrl+Z  r redo  f save + reopen  F the same, but all before it by bd63d2a9
import hashlib, os, pickle, subprocess, sys, traceback
ACTS = {1: "s:E t:E:B s:E s:E", 2: "s:E t:E:B x:B s:E", 3: "s:E t:E:B x:B s:E", 4: "s:E T:E:n g:-1 S:E", 5: "s:B s:E t:E:B g:-1 S:E", 6: "s:E T:E:n g:-1 s:E",
        7: "s:E d:C s:C", 8: "d:C s:E s:C s:E s:C", 9: "s:E d:C u:C s:C", 10: "d:C s:E s:C g:-1 m:C", 11: "d:C x:E s:C s:C", 12: "s:E d:C x:E s:C g:0", 13: "d:C x:E z s:E",
        14: "d:C u:C z s:C", 15: "d:C u:C z r s:C", 16: "s:E t:E:B s:E z z s:E", 17: "s:E T:E:n f g:0", 18: "s:E t:E:B g:-1 f s:E", 19: "s:E t:E:B s:E T:E:e s:E",
        20: "s:B t:E:B s:E s:B s:E s:B a:E g:-2", 21: "s:B t:E:B s:E s:B s:E s:B a:E g:-2 s:B", 22: "s:E c:E s:E", 23: "d:C m:C g:-1", 24: "d:C e:E a:C",
        25: "s:E T:E:n s:E F s:E", 26: "s:B s:E t:E:B s:E s:B F", 27: "d:C s:E x:E g:-1 s:C", 28: "s:E t:E:B s:E s:E"}
FLAGS = sys.argv[3] if len(sys.argv) == 4 else os.environ.get('M28', '')     # op: a change ends as an operator does (finish_operation), dbg, ours: our tree alone
if len(sys.argv) < 5:
    os.environ['M28'] = FLAGS
    if 'dbg' in FLAGS: os.environ['DBG'] = '1'
    k, n = map(int, sys.argv[1].split("/")); W, B = os.environ["HS_W"], os.environ["HS_BASE"]; trees = {"ours": (W, os.environ["HS_ENG"])}
    for s in () if "ours" in FLAGS else ("bd63d2a9", "acc7d7cc"):      # shas.txt in keep-short has the full ones: git fetch needs FULL shas
        full = next((l.strip() for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mb1_shas.txt")) if l.startswith(s)), s); t = os.path.join(os.path.dirname(W), "t_" + s)
        for a in (("fetch", "-q", "--depth", "1", "origin", full), ("worktree", "add", "-q", "--detach", t, full)): subprocess.run(["git", "-C", W, *a], check=True)
        trees[s] = (t, os.environ["HS_BASE_ENG" if s == "bd63d2a9" else "HS_ENG"])
    todo = [(a, g, f) for a in ACTS for g in ("glob", "own") for f in ("plain", "reopen") if not (a == 2 and g == "own" or a in (3,) and g == "glob" or a == 27 and g == "own")]
    for a, g, f in [x for x in todo if len(sys.argv) < 3 or str(x[0]) in sys.argv[2].split(",")][k::n]:
        for name, (t, eng) in trees.items():
            file = os.path.abspath(f"m28_{a}_{g}_{f}_{name}.blend"); runs = [(name, t, eng, "2")]
            if "F" in ACTS[a].split(): runs.insert(0, ("bd63d2a9", *trees["bd63d2a9"], "1"))
            for nm, tt, en, half in runs:
                e = dict(os.environ, PYTHONPATH=tt + os.pathsep + en, PYTHONHASHSEED=str(a * 7 + k), BROWSER="true")
                try: r = subprocess.run([sys.executable, __file__, tt, nm, str(a), g, f, half, file], env=e, capture_output=True, text=True, errors="replace", timeout=240); out = r.stdout
                except subprocess.TimeoutExpired: out = f"RESULT {nm} {a} {g} {f} ERROR timeout"
                print("\n".join(l[:700] for l in out.splitlines() if l.startswith(("RESULT", "OF-MESH") + (("DBG", "ROW", "OP ") if "dbg" in FLAGS else ()))) or f"RESULT {nm} {a} {g} {f} ERROR died {r.returncode} {r.stderr[-200:]!r}", flush=True)
    print("END", sys.argv[1], flush=True); sys.exit(0)
tree, name, act, g, f, half, file = sys.argv[1:8]; act = int(act); sys.path.insert(0, tree)
import bpy, hindsight, tests.harness as H
from hindsight.bl import datarec, runtime, prefs
assert os.path.normcase(os.path.realpath(hindsight.__file__)).startswith(os.path.normcase(os.path.realpath(tree))), hindsight.__file__
class Objects:      # bpy.data.objects read anew each time: a file load frees the old one, and using it crashes Blender
    def __getattr__(s, k): return getattr(bpy.data.objects, k)
    def __getitem__(s, k): return bpy.data.objects[k]
    def __iter__(s): return iter(bpy.data.objects)
C, O, glob, pic, went = bpy.context, Objects(), g == "glob", {}, [None]
def timer(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def key(): return "" if glob else runtime.obj_uid(C.object)
def pos(): i = runtime.scrub_info(C); return (i["pos"], i["len"]) if i else (0, 0)      # Global off: no history before the first step
def rows(): return {(h.uid, e.seq): (e.target, repr(e.meta.get("label"))) for h in runtime.reg().all() for e in h.entries}
def look():
    obs = [o for o in O if o.type == "MESH"] if glob else [C.object]
    return {o.name: (len(o.data.vertices), {k: hashlib.md5(v.tobytes()).hexdigest()[:4] for k, v in sorted(H.snapshot(o).items())},
                     sorted(x.name for x in O if x.data == o.data) if glob else 0) for o in obs}
def differ(now, then):
    if set(now) != set(then): return f"objects {sorted(now)} not {sorted(then)}"
    return "; ".join(f"{o}: " + (f"{a[0]} points not {b[0]}" if a[0] != b[0] else ",".join(f"{k} {a[1].get(k)} not {b[1].get(k)}" for k in sorted(set(a[1]) | set(b[1])) if a[1].get(k) != b[1].get(k)) or f"users {a[2]} not {b[2]}")
                     for o in sorted(now) for a, b in [(now[o], then[o])] if a != b)
def active(o):
    C.view_layer.objects.active = o
    for x in C.view_layer.objects: x.select_set(x == o)
def note(label, o=None):
    if o: active(o)
    old = went[0]
    C.view_layer.update(); datarec.finish_operation(label) if 'op' in FLAGS else datarec.commit(label); timer(); bpy.ops.ed.undo_push(message=label)
    p, n = pos()
    if old and old[2] == key() and old[0] < old[1] and p > old[1]: pic[key(), old[1] + 1] = pic.get((key(), old[0]))      # the Back shows the place it goes back to
    pic[key(), p] = look(); went[0] = (p, n, key())
def save(): bpy.ops.wm.save_as_mainfile(filepath=file); bpy.ops.wm.open_mainfile(filepath=file); timer(); bpy.ops.ed.undo_push(message="open")
def do(op):
    k, *a = op.split(":"); o = O.get(a[0]) if a else None
    if k == "s": active(o); H.enter(o, "SCULPT"); H.fake_stroke(o, len(rows()) + 3, n=9); H.commit(o); H.enter(o, "OBJECT"); note("Stroke", o)
    elif k == "S": o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons)); o.data.update(); note("Shade Smooth", o)
    elif k == "t": o.data = O[a[1]].data; note("Link", o)
    elif k == "T": o.data = bpy.data.meshes[a[1]]; note("Link", o)
    elif k == "d": c = O["E"].copy(); c.name = a[0]; C.collection.objects.link(c); note("Duplicate Linked", c)
    elif k in "uc": o.data = o.data.copy(); note("Make Single User" if k == "u" else "Convert", o)
    elif k == "x": O.remove(o); active(next(x for x in O if x.type == "MESH" and x.name != "B") if a[0] != "B" else O["E"]); note("Delete")
    elif k == "m": active(o); o.data = o.data.copy(); o.modifiers.new("D", "DISPLACE").strength = .3; C.view_layer.update(); bpy.ops.object.modifier_apply(modifier="D"); note("Apply Modifier", o)
    elif k == "e": active(o); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.mesh.subdivide(); bpy.ops.object.mode_set(mode="OBJECT"); note("Subdivide", o)
    elif k == "a": active(o); timer(); went[0] = (*pos(), key()); pic[key(), pos()[0]] = look()
    elif k == "g": p, n = pos(); runtime.goto(C, p + int(a[0]) if a[0][0] == "-" else int(a[0])); timer(); went[0] = (*pos(), key())
    elif k in "zr": (bpy.ops.ed.undo if k == "z" else bpy.ops.ed.redo)(); timer(); went[0] = (*pos(), key())
    elif k == "f": save(); went[0] = (*pos(), key())
def dbg(q):
    if os.environ.get("DBG"): print("DBG", q, len(rows()), "active", getattr(C.object, "name", None), {o.name: (o.data.name, runtime.idmap.uid_of(o.data)[:4], hashlib.md5(H.snapshot(o).get("position|POINT|FLOAT_VECTOR").tobytes()).hexdigest()[:4], (hashlib.md5(b.arrays["position|POINT|FLOAT_VECTOR"].tobytes()).hexdigest()[:4], b.counts["POINT"]) if (b := getattr(runtime, "BODIES", {}).get(runtime.idmap.uid_of(o.data))) and "position|POINT|FLOAT_VECTOR" in b.arrays else None, [k[:10] for k in H.snapshot(o) if "sharp" in k], [k[:10] for k in (b.arrays if b else ()) if "sharp" in k], o.data.users) for o in O if o.type == "MESH" and o.name != "B"})
def dbgrows():
    if os.environ.get("DBG"):
        for h in runtime.reg().all():
            for i, e in enumerate(h.entries): s = h.step(i); print("ROW", h.uid[:4], i + 1, "of", (e.of or "-")[:4], s.kind, s.label, [d.key[:14] for d in s.deltas or ()], [str(p) + str([str(v)[:8] for v in ch]) for r in s.records for p, ch in r.changes.items() if p in ("data", "exists")], {k: (v if not isinstance(v, dict) else [x[:6] for x in v]) for k, v in (s.extra or {}).items() if k != "of"})
def walk(tag):
    dbgrows()
    before, (p0, n), bad = rows(), pos(), []
    for q in [*range(n, -1, -1), *range(n + 1)]:
        try: runtime.goto(C, q); timer()
        except Exception as e: bad.append(f"{tag} ERR at {q} {e!r:.80} {[z.name for z in traceback.extract_tb(e.__traceback__)][-3:]}"); continue
        if pos()[0] != q: bad.append(f"{tag} stops {pos()} not {q}")
        elif pic.get((key(), q)) and look() != pic[key(), q]: bad.append(f"{tag} at {q} {differ(look(), pic[key(), q])}")
        dbg(q)
    if rows() != before: bad.append(f"{tag} steps gone {sorted(set(before) - set(rows()))} new {sorted(set(rows()) - set(before))}")
    return bad
try:
    ops = ACTS[act].split(); cut = ops.index("F") if "F" in ops else None
    if cut is None or half == "1":
        H.fresh(); C.scene.hindsight.use_global = glob; prefs.FORCE["record_scope"] = "EVERYTHING"; datarec.set_file_tracked(True)
        H.make_mesh(30 if act == 28 else 80, name="B", location=(3, 0, 0)); E = H.make_mesh(30, name="E"); E.data.name = "e"; l = H.make_mesh(80, name="L"); l.data.name = "n"; m = l.data; m.use_fake_user = act not in (17,); O.remove(l); E.data.use_fake_user = act == 19
        active(E); note("Add"); ops = ops[:cut]
    else: H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.ops.wm.open_mainfile(filepath=file); pic.update(pickle.load(open(file + ".pic", "rb"))); active(O["E"]); timer(); went[0] = (*pos(), key()); ops = ops[cut + 1:]
    for op in ops:
        had = rows(); do(op)
        if 'dbg' in FLAGS: print('OP ', op, pos(), 'new', [r[1] for k, r in rows().items() if k not in had], getattr(C.object, 'name', None), flush=True)
        if op[0] not in "zr" and set(had) - set(rows()): print("RESULT", name, act, g, f, "WRONG", op, "cut", sorted(set(had) - set(rows())), flush=True); os._exit(0)
    if half == "1": bpy.ops.wm.save_as_mainfile(filepath=file); pickle.dump(pic, open(file + ".pic", "wb")); os._exit(0)
    if f == "reopen": save()
    bad = walk("walk"); o = C.object; had = rows()
    do("s:" + o.name)       # and it goes on working
    if set(had) - set(rows()) or len(rows()) != len(had) + 1: bad.append(f"after: {len(had)} rows, now {len(rows())}")
    bad += walk("after")
    bad.sort(key=lambda b: " ERR " not in b)
    print("RESULT", name, act, g, f, ("ERROR " if any(" ERR " in b for b in bad) else "WRONG ") + str(len(bad)) + " | " + " | ".join(bad[:3]) if bad else "right", flush=True)
except BaseException as e: print("RESULT", name, act, g, f, "ERROR act", repr(e)[:120], [f"{z.name}:{z.lineno}" for z in traceback.extract_tb(e.__traceback__)][-4:], flush=True)
sys.stdout.flush(); os._exit(0)
