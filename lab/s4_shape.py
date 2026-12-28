"""j5_shape.py TREE ACT [previews]: one linked copy and its original: after every act the step the product says we are at,
the shape shown (named by the act that made it) and the shape the person had when that step was made."""
import hashlib, os, sys, tempfile
W, plan, *a = sys.argv[1:]
sys.path[:0] = [W]
import bpy, hindsight, tests
import numpy as np
tests.__path__.append(os.path.dirname(os.path.abspath(__file__)))
import tests.harness as H
import tests.test_bl_group_copied as G
from hindsight.bl import datarec, prefs, runtime
assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(W)), hindsight.__file__
print("RESULT tree", hindsight.__file__, bpy.app.version_string, plan, a, flush=True)
D, C, O = bpy.data, bpy.context, bpy.ops
names, shot, MID = {}, {}, []


def shape(n):
    o = C.scene.objects.get(n)
    if o is None: return "-"
    x = np.empty(len(o.data.vertices) * 3, np.float32); o.data.vertices.foreach_get("co", x)
    k = hashlib.md5(np.round(x, 4).tobytes()).hexdigest()
    return names.setdefault(k, "new%d" % len(names))


def groups(): return runtime._groups(runtime._visible_uids())


def place():
    g = groups(); s = runtime.scrub_info(C); p = s["pos"] if s else 0
    if not p: return p, "start", "start"
    lab = []
    for seq, uid, i in g[p - 1]:
        lab.append(str(runtime.reg().histories[uid].entries[i].meta.get("label")))
    return p, tuple((q[1][:6], q[0]) for q in g[p - 1]), "/".join(lab)[:40]


def inner():
    """per object: cursor/len of its history, the shape its STATE holds, * = not what the mesh shows; = : the two states hold one array"""
    out, ar = [], {}
    for n in "OB":
        o = C.scene.objects.get(n)
        if o is None: out.append(n + ":-"); continue
        u = runtime.obj_uid(o); st = runtime._STATES.get(u); h = runtime.reg().history_for(u)
        a_ = st.light.get(runtime.meshio.POSITION_KEY) if st else None; ar[n] = a_
        k = "none" if a_ is None else names.get(hashlib.md5(np.round(np.asarray(a_, np.float32).ravel(), 4).tobytes()).hexdigest(), "odd")
        sh = shape(n)
        out.append("%s:%s h=%s %s st=%s%s own=%s" % (n, u[:4], h.uid[:4] if h else None, "%d/%d" % (h.cursor, len(h.entries)) if h else "", k, "" if k == sh else "*", (datarec._MESH_OWNER.get(o.data.as_pointer()) or "None")[:4]))
    x, y = ar.get("O"), ar.get("B")
    return " | ".join(out) + (" SAMEARRAY" if x is not None and x is y else "") + (" SAMESTATE" if len(ar) == 2 and runtime._STATES.get(runtime.obj_uid(D.objects["O"])) is runtime._STATES.get(runtime.obj_uid(D.objects["B"])) else "")


def which(): return {(h.uid[:6], e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def look():
    if a:
        for c in (D.materials, D.images):
            for i in c: i.preview_ensure()
    G.look()


def ids(): return [tuple((q[1][:6], q[0]) for q in g) for g in groups()]


LAST, K = ["start"], [0]
def steps(new, made):
    """mesh steps this act made against the strokes in it; and states of two different meshes that hold one array"""
    k, K[0] = K[0], 0
    n = sum((h.uid[:6], e.seq) in new and e.meta.get("kind") != "DATA" for h in runtime.reg().histories.values() for e in h.entries)
    out = "" if not made or n == k else " DOUBLE +%d" % (n - k) if n > k else " LOST %d" % (k - n)
    obs = [o for o in D.objects if o.type == "MESH" and runtime._STATES.get(runtime.obj_uid(o))]
    ar = [(o, [x for x in runtime._STATES[runtime.obj_uid(o)]._arrays.values() if x.size and x.flags.writeable]) for o in obs]
    if any(p.data != q.data and np.shares_memory(x, y) for i, (p, xs) in enumerate(ar) for q, ys in ar[:i] for x in xs for y in ys): out += " SHAREDACROSS"
    return out


def show(what, was, made=False):
    now = which(); p, sid, lab = place(); v = tuple(map(shape, "OBT"))
    if made and now - was:
        new, h = [q for q in ids() if not set(q) & was], {runtime.history_of(D.objects[n]).uid[:6] for n in "OBT" if n in D.objects and runtime.history_of(D.objects[n])}
        old, seen = shot.get(LAST[0], v), what[0] not in "boc" or not h
        for q in new:       # one stroke can make two places: the shape came with the mesh's own step
            seen = seen or any(u in h for u, _ in q)
            shot[q] = v if seen else old
        ms = {(h_.uid[:6], e.seq) for h_ in runtime.reg().histories.values() for e in h_.entries if e.meta.get("kind") != "DATA"}
        two = [q for q in new if set(q) & ms]
        if MID and len(two) > 1: shot[two[0]] = MID[0]      # two strokes in one act: the first one's step has the first one's shape
    if made: MID.clear()
    LAST[0] = sid
    exp = shot.get(sid)
    word = "?" if exp is None else "ok" if exp == v else "WRONG was %s/%s/%s" % exp + (" NEVER MADE" if any(z.startswith("new") for z in v) else "")
    print("RESULT %-12s place %d of %d %-26s %-26s O=%s B=%s T=%s %s%s%s%s" % (what, p, len(groups()), sid, lab, *v, word,
          " MADE %s" % sorted(now - was) if now - was and not made else "", " CUT %s" % sorted(was - now) if was - now else "", steps(now - was, made)), flush=True)
    if os.environ.get("INNER"): print("RESULT      ", inner(), flush=True)


def act(name, f):
    was = which(); f(); C.view_layer.update()
    x = np.empty(len(D.objects["O"].data.vertices) * 3, np.float32); D.objects["O"].data.vertices.foreach_get("co", x)
    names.setdefault(hashlib.md5(np.round(x, 4).tobytes()).hexdigest(), name)
    O.ed.undo_push(message=name)
    if not (os.environ.get("REAL") and name[0] in "boc"): datarec.finish_operation(name)
    look(); show(name, was, True)


def pick(o):
    for x in C.view_layer.objects: x.select_set(x == o)
    C.view_layer.objects.active = o


def linked(): pick(D.objects["O"]); O.object.duplicate(linked=True); C.object.name = "B"


N = [0]
def stroke(n):
    def f():
        N[0] += 1; K[0] += 1; o = D.objects[n]; pick(o); H.enter(o, "SCULPT"); H.fake_stroke(o, N[0], n=5); o.data.update(); None if os.environ.get("REAL") == "2" else runtime.commit(o); O.object.mode_set(mode="OBJECT")
    return f


if os.environ.get("TRACE"):
    import traceback
    _ob = runtime._observe
    def spy(obj, *k, **q):
        r = _ob(obj, *k, **q)
        if r is not None: print("RESULT   observe", obj.name, "own", (datarec._MESH_OWNER.get(obj.data.as_pointer()) or "None")[:4], " < ".join("%s:%d" % (f.name, f.lineno) for f in traceback.extract_stack()[-7:-1][::-1]), flush=True)
        return r
    runtime._observe = spy
SCOPES = [i[0] for i in prefs.RECORD_SCOPE_ITEMS if i[0] != "EVERYTHING"]
T = os.environ.get("S2_DIR") or tempfile.mkdtemp()
for d in ("pics", "one", "two"): os.makedirs(T + "/" + d, exist_ok=True)


def picture(): D.materials["Paint"].node_tree.nodes["Tex"].image = D.images.load(T + "/pics/a.png")


def third(): pick(D.objects["O"]); O.object.duplicate(linked=True); C.object.name = "T"
def edit():
    import bmesh
    o = D.objects["O"]; pick(o); O.object.mode_set(mode="EDIT"); K[0] += 1
    b = bmesh.from_edit_mesh(o.data); b.verts.ensure_lookup_table(); b.verts[2].co.z += .37; bmesh.update_edit_mesh(o.data); O.object.mode_set(mode="OBJECT")
def scene2():
    s2 = D.scenes.new("Two"); s2.collection.objects.link(D.objects["B"]); s2.collection.objects.link(D.objects["O"])
def mid():
    C.view_layer.update(); k = shape("O"); x = names
    for q in x:
        if x[q] == k and k.startswith("new"): x[q] = "first%d" % N[0]
    MID[:] = [tuple(map(shape, "OBT"))]
def both(): stroke("O")(); mid(); stroke("B")()
def edit_then(): edit(); mid(); stroke("B")()
def single(): D.objects["B"].data = D.objects["B"].data.copy()
def again(): D.objects["B"].data = D.objects["O"].data
MORE = {"T": ("third", third), "v": ("B moves", lambda: setattr(D.objects["B"].location, "z", D.objects["B"].location.z + 1)),
        "M": ("mod", lambda: D.objects["O"].modifiers.new("Sub", "SUBSURF")), "!": ("single", single), "@": ("again", again), "#": ("scene", scene2),
        "X": ("b and o", both), "E": ("Edit", edit), "Z": ("b edit", edit_then)}


def do(c):
    if c in MORE: return act(*MORE[c])
    if c == "c": return act("c%d" % (N[0] + 1), stroke("T"))
    if c in "+-": prefs.FORCE["record_scope"] = "EVERYTHING" if c == "+" else SCOPES[0]; return
    if c == "w":
        for i in [*range(len(groups()), -1, -1), *range(1, len(groups()) + 1)]:
            was = which(); runtime.global_goto(C, i); look(); show("walk %d" % i, was)
        return
    if c == "F":
        was = which(); O.wm.open_mainfile(filepath=os.environ["S2_FILE"]); prefs.FORCE["record_scope"] = "EVERYTHING"; O.ed.undo_push(message="Original"); look(); show("open", was); return
    if c == "L": act("link", linked)
    elif c in "bo": act("%s%d" % (c, N[0] + 1), stroke({"b": "B", "o": "O"}[c]))
    elif c == "m": act("move", lambda: setattr(D.objects["P"].location, "z", D.objects["P"].location.z + 1))
    elif c == "p": act("picture", picture)
    elif c == "x": act("O gone", lambda: D.objects.remove(D.objects["O"]))
    else:
        was = which()
        if c == "u": O.ed.undo(); C.view_layer.update(); w = "undo"
        elif c == "r": O.ed.redo(); C.view_layer.update(); w = "redo"
        elif c == "t": w = "timer"
        elif c in "sS": w = "save " + c; O.wm.save_as_mainfile(filepath=T + ("/one" if c == "s" else "/two") + "/x.blend")
        elif c == "R": w = "reopen"; O.wm.open_mainfile(filepath=D.filepath); prefs.FORCE["record_scope"] = "EVERYTHING"; O.ed.undo_push(message="Original")
        elif c == "e": runtime.global_goto(C, len(groups())); w = "jump end"
        else: runtime.global_goto(C, max(0, len(groups()) - int(c))); w = "jump -" + c
        look(); show(w, was)


im = D.images.new("tmp", 4, 4); im.filepath_raw, im.file_format = T + "/pics/a.png", "PNG"; im.save()
G.start(int(os.environ.get("SEED", 1)))
names.clear(); shape("O"); names[next(iter(names))] = "cube"
O.ed.undo_push(message="Original")
shot[place()[1]] = tuple(map(shape, "OBT"))
for c in plan:
    try: do(c)
    except Exception as e: print("RESULT", c, "RAISED", repr(e)[:200], flush=True); break
if os.environ.get("TABLE"):
    for h in runtime.reg().histories.values():
        print("RESULT hist", h.uid[:4], [m[:4] for m in h.members], h.cursor, [(e.seq, e.target[:4], e.meta.get("label"), e.meta.get("kind")) for e in h.entries], flush=True)
sys.stdout.flush(); os._exit(0)
