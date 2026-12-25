"""Random sessions on shared meshes (#722). gen.py FROM TO: one line a session. gen.py play N: with every action.
gen.py shrink N...: the same session with as few actions as keep the same kind of fault. gen.py list 'ACTIONS': plays them.
The truth is what the script itself saw on screen after every action. Kinds: never (a shape that was never on screen),
place (Global shows a shape of another place), place-own (its own slider does: counted only when nothing worse is found), made / cut (steps, by a slider move), lost-own / lost-global (a stroke no place shows), error."""
import os, random, sys, time
OFF = [0.0]                                     # the timer's waits pass at once: the clock is moved, nothing else is changed
_t, _m = time.time, time.monotonic
time.time, time.monotonic = (lambda: _t() + OFF[0]), (lambda: _m() + OFF[0])
if sys.argv[-1] == "@base": sys.argv.pop(); os.environ["TREE"] = os.environ["HS_BASE"]
sys.path.insert(0, os.environ.get("TREE") or os.environ["HS_W"])
import bpy, bmesh
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, idmap, runtime
C, D = bpy.context, bpy.data


def plan(n):
    """The actions of session n, as (what, object, other object or number)."""
    r = random.Random(n)
    names = list("ABC"[:r.choice((2, 2, 3))])
    acts, new = [("start", len(names), 0)], iter("DEFGHIJKLMNOPQRST")
    for i in range(r.randint(6, 14)):
        what = r.choice(["alt", "pick"]) if i == 0 else r.choices(
            ["stroke", "own", "global", "pick", "alt", "single", "edit", "shift", "delete"], [10, 5, 4, 2, 2, 2, 2, 1, 1])[0]
        x, arg = r.choice(names), r.randint(1, 10**6)
        if what in ("alt", "shift"):
            arg = next(new); names.append(arg)
        elif what == "pick":
            arg = r.choice([o for o in names if o != x] or [x])
        elif what == "delete":
            if len(names) < 3: continue
            names.remove(x)
        acts.append((what, x, arg))
    return acts


class Fault(Exception): pass


def tick(name=None):
    if name: bpy.ops.ed.undo_push(message=name)
    C.view_layer.update()
    for _ in range(2):
        OFF[0] += .32
        runtime._tick_once(); datarec.tick()


def obs(): return {o.name: o for o in C.scene.objects if o.type == "MESH"}


def shape(o):
    a = np.empty(len(o.data.vertices) * 3, np.float32); o.data.vertices.foreach_get("co", a)
    return hash((len(a), (np.round(a, 4) + 0.0).tobytes()))


def look(): return {n: shape(o) for n, o in obs().items()}


def seqs(): return {(h.uid, e.seq) for h in runtime._REG.histories.values() for e in h.entries}


def place(o):
    h = runtime._REG.history_for(idmap.uid_of(o))
    return None if h is None else (o.name, h.uid, h.entries[h.cursor - 1].seq if h.cursor else 0)


def use(o):
    if C.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    for x in C.selected_objects: x.select_set(False)
    C.view_layer.objects.active = o; o.select_set(True)


def do(what, x, arg):
    o = obs()[x]; use(o)
    if what == "stroke":
        bpy.ops.object.mode_set(mode="SCULPT"); tick("Mode")
        H.fake_stroke(o, arg, n=20); tick("Stroke")
        bpy.ops.object.mode_set(mode="OBJECT"); tick("Mode")
    elif what == "edit":
        bpy.ops.object.mode_set(mode="EDIT"); tick("Mode")
        b = bmesh.from_edit_mesh(o.data); b.verts.ensure_lookup_table()
        b.verts.remove(b.verts[arg % len(b.verts)]); bmesh.update_edit_mesh(o.data); tick("Delete")
        bpy.ops.object.mode_set(mode="OBJECT"); tick("Mode")
    elif what in ("alt", "shift"):
        bpy.ops.object.duplicate(linked=what == "alt"); C.active_object.name = arg
        tick("Duplicate"); datarec.set_tracked(D.objects[arg], True); tick()
    elif what == "pick":
        o.data = obs()[arg].data; tick("Browse")
    elif what == "single":
        if o.data.users < 2: return
        bpy.ops.object.make_single_user(type="SELECTED_OBJECTS", object=False, obdata=True); tick("Make Single User")
    elif what == "delete":
        bpy.ops.object.delete(); tick("Delete")


class Session:
    def __init__(s, acts, talk=False):
        s.acts, s.talk, s.at = acts, talk, "start"
        s.ever, s.here, s.lin, s.strokes, s.on = set(), {}, {}, {}, {}
        s.refused, s.soft = 0, None

    def note(s, before, had):
        now = look(); s.ever |= set(now.values())
        for n, o in obs().items():
            h, p = runtime._REG.history_for(idmap.uid_of(o)), place(o)
            if h is None: continue
            new = [e.seq for e in h.entries if (h.uid, e.seq) not in had]
            both = {now[n], before.get(n, now[n])}
            for q in new: s.here.setdefault((n, h.uid, q), set()).update(both if q != p[2] else {now[n]})
            if new and new[0] == h.entries[0].seq: s.here.setdefault((n, h.uid, 0), set()).update(both)
            s.here.setdefault(p, set()).add(now[n])

    def move(s, x, pos, everywhere):
        C.scene.hindsight.use_global = everywhere
        if not everywhere: use(obs()[x])
        elif C.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
        i = runtime.scrub_info(C)
        if not i or not i["len"]: return None
        to = pos if isinstance(pos, int) else round(pos * i["len"])
        s.at = f"{s.name} {'Global' if everywhere else x} {i['pos']}>{to} of {i['len']}"
        had = seqs(); runtime.goto(C, to, everywhere); tick(); now = seqs()
        if s.talk: print("RESULT   ", s.at, "now", (runtime.scrub_info(C) or {}).get("pos"), look(), flush=True)
        if now - had: raise Fault("made")
        if had - now: raise Fault("cut")
        s.refused += (runtime.scrub_info(C) or {"pos": to})["pos"] != to
        see = look()
        for n, v in see.items():
            if v not in s.ever: raise Fault("never")
        for n, v in see.items():
            if (everywhere or n == x) and v not in s.here.get(place(obs()[n]), {v}):
                if everywhere: raise Fault("place")
                s.soft = s.soft or ("place-own", s.at)      # a shape it had, of a later place: the session goes on
        return see

    def edit(s, k, what, x, arg):
        before, had, me = look(), seqs(), obs()[x].data.name
        i = runtime.scrub_info(C) if C.scene.hindsight.use_global else None
        done = set().union(*(s.lin.get(v, set()) for v in before.values()))
        mine = s.lin.get(before[x], set())
        for q, (thro, m, _v) in list(s.strokes.items()):    # a change made while a stroke is undone ends it, as Ctrl+Z does
            if q not in mine and (m == me or thro == x) or i and i["pos"] < i["len"] and q not in done: del s.strokes[q]
        do(what, x, arg)
        now = look()
        if what in ("stroke", "edit"):
            s.lin[now[x]] = mine | {k}; s.strokes[k] = (x, me, now[x])
        s.note(before, had)
        if s.talk: print("RESULT ", k, what, x, arg, now, "steps", {n: (p := runtime._REG.history_for(idmap.uid_of(o))) and (p.cursor, len(p.entries)) for n, o in obs().items()}, flush=True)

    def run(s):
        """The first fault: (kind, where), or None"""
        k = 0; s.name = "start"
        try:
            H.fresh(); C.preferences.edit.undo_steps = 256
            for i in range(s.acts[0][1]):
                H.make_mesh((50, 74, 100)[i], "ABC"[i])
            tick("Add")
            for o in obs().values(): datarec.set_tracked(o, True)
            C.scene.hindsight.use_global = True; tick(); s.note(look(), set())
            for k, (what, x, arg) in enumerate(s.acts[1:], 1):
                s.at = s.name = f"{k} {what} {x} {arg}"
                if x not in obs() or what == "pick" and arg not in obs(): continue
                if what in ("own", "global"): s.move(x, (arg % 1000) / 999, what == "global")
                else: s.edit(k, what, x, arg)
            s.name = "end"
            for x in [*sorted(obs()), None]:
                seen = set()
                if x and x not in obs(): continue
                if not x: C.scene.hindsight.use_global = True
                else: C.scene.hindsight.use_global = False; use(obs()[x])
                n = (runtime.scrub_info(C) or {"len": 0})["len"]
                for p in [*range(n, -1, -1), *range(1, n + 1)]:
                    seen |= {(m, v) for m, v in (s.move(x, p, x is None) or look()).items()}
                for q, (thro, _m, v) in s.strokes.items():
                    if (x is None or thro == x) and (thro, v) not in seen:
                        s.at = f"stroke {q} through {thro}"; raise Fault("lost-global" if x is None else "lost-own")
            return s.soft
        except Fault as e:
            return str(e), s.at
        except Exception as e:
            return "error", f"{s.at}: {type(e).__name__} {str(e)[:80]}".replace("\n", " ")


def text(acts): return "; ".join(" ".join(map(str, a)) for a in acts)


def shrink(acts, kind):
    i = len(acts) - 1
    while i > 0:
        less = acts[:i] + acts[i + 1:]
        if (f := Session(less).run()) and f[0] == kind: acts = less
        i -= 1
    return acts


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    a = sys.argv[1:]
    if a[0] == "play": print("RESULT", Session(plan(int(a[1])), True).run())
    elif a[0] == "list":
        acts = [tuple(int(w) if w.isdigit() else w for w in x.split()) for x in " ".join(a[1:]).split(";")]
        print("RESULT", Session(acts, True).run())
    elif a[0] == "shrink":
        for n in a[1:]:
            f = Session(plan(int(n))).run()
            while f and len(b := shrink(acts := plan(int(n)) if "b" not in dir() or b is None else b, f[0])) < len(acts): pass
            print("RESULT shortest", n, f and f[0], "|", f and text(b)); b = None
    else:
        for n in range(int(a[0]), int(a[1])):
            acts = plan(n)
            if a[2:] == ["alone"]:      # the control: the same sessions, no mesh is ever shared
                acts = [(w if w != "alt" else "shift", x, y) for w, x, y in acts if w != "pick"]
            t, x = _t(), Session(acts); f = x.run()
            print("RESULT S", n, *(f or ("ok", "")), "| refused", x.refused, f"| {_t() - t:.1f} s")
    sys.stdout.flush(); os._exit(0)
