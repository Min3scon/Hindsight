"""Random sessions on shared meshes (#722). gen.py FROM TO: one line a session. gen.py play N: with every action.
gen.py shrink N...: the same session with as few actions as keep the same kind of fault. gen.py list 'ACTIONS': plays them.
The truth is what the script itself saw on screen after every action. Kinds: never (a shape that was never on screen),
place (Global shows a shape of another place), place-own (its own slider does: counted only when nothing worse is found), mixed (a mesh with a later step of its own on it and an earlier one off: no moment of the session),
stuck (a slider that doesn't move, without the sentence for it), far (an object's slider changed a mesh that object didn't have when the step was made),
made / cut (steps, by a slider move), lost (a stroke's shape is at no place of any slider and not in Global), error."""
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
SAID = []
_w = runtime.log.warn; runtime.log.warn = lambda t, *a, **k: (SAID.append(t), _w(t, *a, **k))[1]
_y = runtime.tell; runtime.tell = lambda t: (SAID.append(t), _y(t))[1]      # said again within some seconds it isn't logged, but still stands in the status bar


def applied(): return {(h.uid, e.seq) for h in runtime._REG.histories.values() for e in h.entries[:h.cursor] if e.meta.get("kind") != datarec.DATA}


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


def shapes():      # every mesh of the file, on screen or not
    out = {}
    for m in D.meshes:
        a = np.empty(len(m.vertices) * 3, np.float32); m.vertices.foreach_get("co", a)
        out[m.name] = hash((len(a), (np.round(a, 4) + 0.0).tobytes()))
    return out


def look(): return {n: shape(o) for n, o in obs().items()}


def seqs(): return {(h.uid, e.seq) for h in runtime._REG.histories.values() for e in h.entries}


def place(o):
    h = runtime._REG.history_for(idmap.uid_of(o))
    return None if h is None else (o.name, h.uid, h.entries[h.cursor - 1].seq if h.cursor else 0)


def state_of(o):    # the model: a mesh's shape is made by the steps of that mesh that are applied, through whatever object
    u = idmap.uid_of(o.data)
    return o.data.name, frozenset((h.uid, e.seq) for h in runtime._REG.histories.values() for e in h.entries[:h.cursor]
                                  if e.meta.get("kind") != datarec.DATA and e.meta.get("on") == u)


def mixed(o):       # the steps of a mesh are crossed in the order made, so the applied ones are always the oldest ones
    u = idmap.uid_of(o.data)
    on = sorted((e.seq, i < h.cursor) for h in runtime._REG.histories.values() for i, e in enumerate(h.entries)
                if e.meta.get("kind") != datarec.DATA and e.meta.get("on") == u)
    return any(b and not a for (_, a), (_, b) in zip(on, on[1:]))


def holds(): return {n: o.data.name for n, o in obs().items()}


def holds_shape(now): return {(m, now[n]) for n, m in holds().items()}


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
        s.refused, s.soft, s.own, s.over, s.made, s.held, s.old, s.noglob, s.users = 0, None, {}, None, {}, {}, None, [], {}

    def note(s, before, had, held=None):
        now = look(); s.ever |= set(now.values())
        me = holds(); on = {}
        for d in (me, held or {}):
            for n, m in d.items(): on.setdefault(m, set()).add(n)
        for h in runtime._REG.histories.values():
            for e in h.entries:
                if (m := idmap.find(e.meta.get("on") or "")) is not None: s.users.setdefault((h.uid, e.seq), on.get(m.name, set()))
        for m, v in shapes().items(): s.own.setdefault(m, set()).add(v)
        for n, o in obs().items():
            h, p = runtime._REG.history_for(idmap.uid_of(o)), place(o)
            if h is None: continue
            new = [e.seq for e in h.entries if (h.uid, e.seq) not in had]
            both = {now[n], before.get(n, now[n])}
            for q in new: s.here.setdefault((n, h.uid, q), set()).update(both if q != p[2] else {now[n]})
            if new and new[0] == h.entries[0].seq: s.here.setdefault((n, h.uid, 0), set()).update(both)
            s.here.setdefault(p, set()).add(now[n])
            me = o.data.name; both = {me, (held or {}).get(n, me)}
            for q in new: s.held.setdefault((n, h.uid, q), set()).update(both if q != p[2] else {me})
            if new and new[0] == h.entries[0].seq: s.held.setdefault((n, h.uid, 0), set()).update(both)
            s.held.setdefault(p, set()).add(me)
        for n, o in obs().items():
            if s.made.setdefault(k := state_of(o), now[n]) != now[n]: raise Fault("unrecorded")

    def move(s, x, pos, everywhere):
        C.scene.hindsight.use_global = everywhere
        if not everywhere: use(obs()[x])
        elif C.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
        i = runtime.scrub_info(C)
        if not i or not i["len"]: return None
        to = pos if isinstance(pos, int) else round(pos * i["len"])
        s.at = f"{s.name} {'Global' if everywhere else x} {i['pos']}>{to} of {i['len']}"
        was = applied(); SAID.clear(); had = seqs(); runtime.goto(C, to, everywhere); tick(); now = seqs()
        if s.talk: print("RESULT   ", s.at, "now", (runtime.scrub_info(C) or {}).get("pos"), look(), flush=True)
        if now - had: raise Fault("made")
        if had - now: raise Fault("cut")
        if (runtime.scrub_info(C) or {"pos": to})["pos"] != to and (everywhere or not any("uses this mesh too" in t for t in SAID)):
            s.at += f" says {SAID[-1:]}"; raise Fault("stuck")
        if not everywhere and any(x not in s.users.get(q, {x}) for q in was ^ applied()): raise Fault("far")
        s.refused += (runtime.scrub_info(C) or {"pos": to})["pos"] != to
        see = look()
        for m, v in shapes().items():
            if v not in s.own.get(m, {v}): s.over = s.over or f"{m} {'hidden' if not D.meshes[m].users else 'shown'} at {s.at}"
        for n, v in see.items():
            if v not in s.ever: raise Fault("never")
        for n, v in see.items():
            if (everywhere or n == x) and v not in s.here.get(place(obs()[n]), {v}):
                s.old = s.old or s.at
            o = obs()[n]
            if mixed(o): raise Fault("mixed")
            if s.made.get(state_of(o), v) != v or o.data.name not in s.held.get(place(o), {o.data.name}):
                if everywhere: raise Fault("place")
                s.soft = s.soft or ("place-own", s.at)      # a shape it had, of a later place: the session goes on
        return see

    def edit(s, k, what, x, arg):
        before, had, me, held = look(), seqs(), obs()[x].data.name, holds()
        i = runtime.scrub_info(C) if C.scene.hindsight.use_global else None
        done = set().union(*(s.lin.get(v, set()) for v in before.values()))
        mine = s.lin.get(before[x], set())
        for q, (thro, m, _v) in list(s.strokes.items()):    # a change made while a stroke is undone ends it, as Ctrl+Z does
            if q not in mine and (m == me or thro == x) or i and i["pos"] < i["len"] and q not in done: del s.strokes[q]
        do(what, x, arg)
        now = look()
        if what in ("stroke", "edit"):
            s.lin[now[x]] = mine | {k}; s.strokes[k] = (x, me, now[x])
        s.note(before, had, held)
        if s.talk: print("RESULT ", k, what, x, arg, now, "steps", {n: (p := runtime._REG.history_for(idmap.uid_of(o))) and (p.cursor, len(p.entries)) for n, o in obs().items()}, flush=True)

    def run(s):
        """The first fault: (kind, where), or None"""
        k = 0; s.name = "start"
        try:
            H.fresh(); C.preferences.edit.undo_steps = 256
            for i in range(s.acts[0][1]):
                H.make_mesh((50, 74, 100)[i], "ABC"[i])
            tick("Add")
            datarec.set_file_tracked(True)     # as in a file a person opens: the scene too, so a delete is a step
            C.scene.hindsight.use_global = True; tick(); s.note(look(), set())
            for k, (what, x, arg) in enumerate(s.acts[1:], 1):
                s.at = s.name = f"{k} {what} {x} {arg}"
                if x not in obs() or what == "pick" and arg not in obs(): continue
                if what in ("own", "global"): s.move(x, (arg % 1000) / 999, what == "global")
                else: s.edit(k, what, x, arg)
            s.name = "end"; seen = set()
            for x in [*sorted(obs()), None]:
                if x and x not in obs(): continue
                if not x: C.scene.hindsight.use_global = True
                else: C.scene.hindsight.use_global = False; use(obs()[x])
                n = (runtime.scrub_info(C) or {"len": 0})["len"]
                for p in [*range(n, -1, -1), *range(1, n + 1)]:
                    now = s.move(x, p, x is None) or look()
                    seen |= {(e, m, v) for m, v in holds_shape(now) for e in ({x is None} | {False})}
            # the last place of a slider is "now", with all its mesh has on it: a stroke that others went on after is shown by theirs or Global
            for q, (thro, m, v) in s.strokes.items():
                if (True, m, v) not in seen: s.noglob.append(q)
                if (False, m, v) not in seen: s.at = f"stroke {q} through {thro}"; raise Fault("lost")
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
        f = (x := Session(less)).run()
        if f and f[0] == kind or kind == "old" and not f and x.old: acts = less
        i -= 1
    return acts


def trace():        # TRACE=1: every write into a mesh and every state taken over, with who asked
    def wrap(mod, name, say):
        f = getattr(mod, name)
        def g(*x, **k):
            fr = sys._getframe(1); by = []
            while fr and len(by) < 4: by.append(f"{fr.f_code.co_name}:{fr.f_lineno}"); fr = fr.f_back
            print("RESULT      ~", name, say(*x), "by", " < ".join(by), flush=True)
            return f(*x, **k)
        setattr(mod, name, g)
    wrap(runtime, "_write_state", lambda o, st, keys, *_: (o.name, o.data.name, len(o.data.vertices), "gets", st.counts.get("POINT"), sorted(keys)[:2]))
    wrap(runtime, "_take_mesh", lambda u, w: (idmap.find(u).name, "takes", idmap.find(w).name))


if __name__ == "__main__":
    if os.environ.get("TRACE"): trace()
    sys.stdout.reconfigure(line_buffering=True)
    a = sys.argv[1:]
    if a[0] == "play": print("RESULT", Session(plan(int(a[1])), True).run())
    elif a[0] == "list":
        acts = [tuple(int(w) if w.isdigit() else w for w in x.split()) for x in " ".join(a[1:]).split(";")]
        x = Session(acts, True); f = x.run(); print("RESULT", f, "OVER", x.over)
    elif a[0] == "shrink":
        for n in a[1:]:
            f = (x := Session(plan(int(n)))).run() or x.old and ("old", x.old)      # old: ok, but its own history never showed it here
            while f and len(b := shrink(acts := plan(int(n)) if "b" not in dir() or b is None else b, f[0])) < len(acts): pass
            print("RESULT shortest", n, f and f[0], "|", f and text(b)); b = None
    else:
        for n in range(int(a[0]), int(a[1])):
            acts = plan(n)
            if a[2:] == ["alone"]:      # the control: the same sessions, no mesh is ever shared
                acts = [(w if w != "alt" else "shift", x, y) for w, x, y in acts if w != "pick"]
            t, x = _t(), Session(acts); f = x.run()
            print("RESULT S", n, *(f or ("ok", "")), "| refused", x.refused, "| OLD" if x.old else "", "| OVER " + x.over if x.over else "", f"| NOGLOB {x.noglob}" if x.noglob else "", f"| {_t() - t:.1f} s")
    sys.stdout.flush(); os._exit(0)
