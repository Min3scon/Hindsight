"""args TREE SECONDS [-v] [CASE...]: #532's cases, the same on every tree. After every jump the product's timer; step ids and contents compared.
One RESULT line per case x way back x Global on/off."""
import os, sys, tempfile, time, traceback
os.environ["BROWSER"] = "cmd /c rem %s"
TREE, SEC = sys.argv[1:3]
V = "-v" in sys.argv
WANT = [a for a in sys.argv[3:] if a != "-v"]
sys.path[:0] = [TREE, os.environ["HS_ENG"]]
import bpy
import hindsight
from hindsight.core.history import History
if not hasattr(History, "_id"): History._id = lambda h, pos: h.entries[pos - 1].seq if pos else h.below
import tests.harness as H
from hindsight.bl import datarec, runtime as rt
import tests.test_bl_position_true as P
C = bpy.context
print("RESULT @", bpy.app.version_string, hindsight.__file__, "seed", os.environ.get("PYTHONHASHSEED"), flush=True)
N = [0]


def tick():
    C.view_layer.update()
    rt._tick_once(); datarec.tick(); datarec.flush_pending()


def label(h, i):
    e = h.entries[i]
    return str((getattr(e, "meta", None) or {}).get("label") or getattr(h.step(i), "label", "?"))


def content(h, i):
    s = h.step(i)
    return label(h, i), str(s.kind), tuple(repr(sorted((str(k), repr(v)) for k, v in r.changes.items())) for r in getattr(s, "records", None) or ())


def steps():
    return {u: {h.entries[i].seq: content(h, i) for i in range(len(h.entries))} for u, h in rt._REG.histories.items()}


def look(n):
    o = C.scene.objects.get(n)
    if o is None: return None
    r = lambda v: tuple(round(x, 3) for x in v)          # noqa: E731
    k = o.data.shape_keys if o.type == "MESH" else None
    return (r(o.location), r(o.scale), tuple(r(v.co) for v in list(o.data.vertices)[:3]) if o.type == "MESH" else (),
            len(o.data.vertices) if o.type == "MESH" else 0, o.parent and o.parent.name, tuple(sorted(c.name for c in o.users_collection)),
            tuple((b.name, round(b.value, 3), r(b.data[0].co)) for b in k.key_blocks) if k else (), tuple(m.name for m in o.modifiers))


class Play:
    def __init__(p, glob):
        p.d = P.Desk(("Ball", "Head"), everywhere=True)
        C.scene.hindsight.use_global = p.glob = glob
        bpy.ops.ed.undo_push(message="Global")
        p.truth, p.bad, p.mine = {}, [], {}

    def say(p, t):
        if t not in p.bad: p.bad.append(t)

    def names(p): return [o.name for o in C.scene.objects]

    def own(p, n):
        o = C.scene.objects.get(n)
        return rt.history_of(o) if o else None

    def act(p, name, lab, fn, owner=None, expect=True):
        """what a person does: exactly one new step for it, none of the old ones gone"""
        o = bpy.data.objects.get(name)
        if o is None: return p.say(f"{lab}: {name} not there")
        if not isinstance(expect, str):
            for x in C.view_layer.objects: x.select_set(x == o)
            C.view_layer.objects.active = o
        was = steps(); N[0] += 1
        fn(o)
        C.view_layer.update(); bpy.ops.ed.undo_push(message=lab)
        if lab == "Stroke": H.commit(o)
        else: datarec.finish_operation(lab)
        tick()
        now = steps()
        gone = [x[0] for u, s in was.items() for i, x in s.items() if i not in now.get(u, {})]
        new = [(u, i, x[0]) for u, s in now.items() for i, x in s.items() if i not in was.get(u, {})]
        real = [x for x in new if not x[2].startswith(("Back ", "Undo in"))]
        if gone: p.say(f"{lab}: LOST {gone}")
        if len(real) != 1 and expect is True: p.say(f"{lab} {name}: {len(real)} steps {[x[2] for x in new]}")
        for n in p.names():
            h = p.own(n)
            if h is not None: p.truth.setdefault((n, h._id(h.cursor)), look(n))
        for u, i, _ in real: p.mine[i] = name

    def move(p, n): p.act(n, "Move", lambda o: setattr(o.location, "xyz"[N[0] % 3], o.location["xyz".index("xyz"[N[0] % 3])] + .1 * N[0]))
    def scale(p, n): p.act(n, "Resize", lambda o: setattr(o.scale, "x", o.scale.x + .1 * N[0]))

    def stroke(p, n):
        def f(o):
            for v in o.data.vertices: v.co.x += .1 * N[0]
            o.data.update()
        p.act(n, "Stroke", f)

    def edit(p, n):
        def f(o):
            H.enter(o, "EDIT"); bpy.ops.ed.undo_push(message="Toggle Edit Mode")
            bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.transform.translate(value=(0, 0, .5))
            bpy.ops.ed.undo_push(message="Translate"); datarec.finish_operation("Move"); tick()
            H.enter(o, "OBJECT")
        p.act(n, "Toggle Edit Mode", f)

    def key(p, n):
        def f(o):
            o.shape_key_add(name="Basis"); o.shape_key_add(name="Up").value = .3; o.active_shape_key_index = 1
        p.act(n, "Add Shape Key", f)

    def value(p, n): p.act(n, "Value", lambda o: setattr(o.data.shape_keys.key_blocks["Up"], "value", min(1, o.data.shape_keys.key_blocks["Up"].value + .1)))
    def apply(p, n): p.act(n, "Apply Object Transform", lambda o: bpy.ops.object.transform_apply(), expect=any(bpy.data.objects[n].location))

    def delete(p, *names):
        p.before = C.scene.hindsight.use_global and p.at()
        def f(o):
            for x in C.view_layer.objects: x.select_set(x.name in names)
            bpy.ops.object.delete()
        p.act(names[0], "Delete", f, expect=False)

    def at(p):
        v = rt._visible_uids()
        return rt._gpos(v, rt._groups(v))

    def native(p, what, n=1):
        for _ in range(n): getattr(bpy.ops.ed, what)(); tick()

    def back(p, way, n=1):
        """what was deleted is there again: Ctrl+Z, or the slider"""
        if way == "undo": p.native("undo", n)
        else:
            g, C.scene.hindsight.use_global = C.scene.hindsight.use_global, True
            rt.goto(C, len(rt._groups(rt._visible_uids())) - n, True); tick()
            C.scene.hindsight.use_global = g

    def walk(p, when):
        """every place down and up, by the slider: at the end the screen as it was, at every own step what was recorded, no step cut or made"""
        now, was = {n: look(n) for n in p.names()}, steps()
        g, C.scene.hindsight.use_global = C.scene.hindsight.use_global, True
        size = len(rt._groups(rt._visible_uids()))
        if p.at() != size: p.say(f"{when}: marker {p.at()} of {size}")
        reach = False
        for q in (*range(size, -1, -1), *range(size + 1)):
            rt.goto(C, q, True); tick()
            s = steps()
            if s != was:
                cut = [x[0] for u, z in was.items() for i, x in z.items() if i not in s.get(u, {})]
                made = [x[0] for u, z in s.items() for i, x in z.items() if i not in was.get(u, {})]
                p.say(f"{when}: place {q} of {size} CUT {cut} MADE {made}" if cut or made else f"{when}: place {q} changed a step's contents")
                was = s
            is_ = {n: look(n) for n in p.names()}
            reach |= is_ == now
            if V: print("RESULT   ", when, q, {n: (p.own(n).cursor if p.own(n) else None) for n in is_}, [] if is_ == now else "not as last")
            for n in is_:
                h = p.own(n)
                t = p.truth.get((n, h._id(h.cursor))) if h else None
                if t is not None and t != is_[n]: p.say(f"{when}: {n} wrong at place {q}, its step {h.cursor}")
        for n, l in now.items():
            if is_.get(n) != l: p.say(f"{when}: at the end {n} {'GONE' if n not in is_ else 'WRONG'}, {'at another place' if reach else 'at NO place'}")
        for n in is_:
            if n not in now: p.say(f"{when}: at the end {n} is back")
        C.scene.hindsight.use_global = g

    def reopen(p):
        f = os.path.join(tempfile.mkdtemp(), "a.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); tick()

    def rest(p, a, b):
        """go on working"""
        for f, n in a: f(n)
        p.walk("1st")
        for f, n in b: f(n)
        p.walk("2nd"); p.reopen(); p.walk("reopened")
        b[0][0](b[0][1]); p.walk("worked on after it")


def recipe(p, w): p.move("Ball"); p.delete("Ball"); p.back(w); p.rest([(p.move, "Ball")], [(p.scale, "Ball"), (p.move, "Ball")])
def stroke(p, w): p.stroke("Ball"); p.stroke("Ball"); p.delete("Ball"); p.back(w); p.rest([(p.stroke, "Ball"), (p.stroke, "Ball")], [(p.stroke, "Ball"), (p.move, "Ball")])
def edit(p, w): p.stroke("Ball"); p.delete("Ball"); p.back(w); p.rest([(p.edit, "Ball")], [(p.edit, "Ball"), (p.move, "Ball")])
def two(p, w): p.move("Ball"); p.stroke("Head"); p.delete("Ball", "Head"); p.back(w); p.rest([(p.stroke, "Ball")], [(p.move, "Head"), (p.stroke, "Ball")])


def shared(p, w):
    def dup(o):
        c = o.copy(); c.name = "Twin"; C.collection.objects.link(c)
    p.stroke("Ball"); p.act("Ball", "Duplicate Linked", dup, expect=False); p.delete("Twin"); p.back(w)
    p.rest([(p.stroke, "Twin")], [(p.move, "Twin"), (p.stroke, "Ball")])


def redo(p, w):
    p.move("Ball"); p.scale("Ball"); p.delete("Ball")
    if w == "undo": p.native("undo", 3); p.native("redo", 2)
    else: p.back(w, 3); rt.goto(C, 2, True); tick()
    p.rest([(p.move, "Ball")], [(p.stroke, "Ball"), (p.move, "Ball")])


def parent(p, w):
    p.act("Head", "Parent", lambda o: setattr(o, "parent", bpy.data.objects["Ball"])); p.stroke("Ball")
    p.delete("Ball", "Head"); p.back(w); p.rest([(p.stroke, "Head")], [(p.move, "Ball"), (p.move, "Head")])


def coll(p, w):
    def f(o):
        c = bpy.data.collections.new("Group"); C.scene.collection.children.link(c); c.objects.link(o)
        for u in list(o.users_collection):
            if u != c: u.objects.unlink(o)
    p.act("Ball", "Move to Collection", f, expect=False); p.delete("Ball"); p.back(w); p.rest([(p.stroke, "Ball")], [(p.move, "Ball"), (p.stroke, "Ball")])


def key(p, w): p.move("Ball"); p.key("Ball"); p.delete("Ball"); p.back(w); p.rest([(p.value, "Ball")], [(p.apply, "Ball"), (p.value, "Ball")])
def scaled(p, w): p.move("Ball"); p.scale("Ball"); p.native("undo"); p.delete("Ball"); p.back(w); p.rest([(p.stroke, "Ball")], [(p.move, "Ball"), (p.stroke, "Ball")])


CASES = dict(recipe=recipe, stroke=stroke, edit=edit, shared=shared, two=two, redo=redo, parent=parent, coll=coll, key=key, scaled=scaled)
t0, good, all_ = time.time(), 0, 0
for c in WANT or CASES:
    for w in ("undo", "slider"):
        for g in (True, False):
            if time.time() - t0 > float(SEC): print("RESULT LEFT", c, w, g); continue
            p = Play(g)
            try: CASES[c](p, w)
            except BaseException as e:
                p.say(f"{type(e).__name__} {str(e)[:120]} @ " + " < ".join(str(f.lineno) for f in traceback.extract_tb(e.__traceback__)[::-1][:4]))
            finally: p.d.close()
            all_ += 1; good += not p.bad
            print("RESULT", c, w, "global" if g else "own", "OK" if not p.bad else f"RED {len(p.bad)}: " + " ; ".join(p.bad[:3]), flush=True)
print("RESULT GOOD", good, "of", all_)
sys.stdout.flush(); os._exit(0)
