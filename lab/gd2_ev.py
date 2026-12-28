"""ud6_ev.py TREE FIRST-LAST | TREE min SEED FAULT | TREE all FIRST-LAST (children beside each other)
Random evenings of 40 acts with Blender's real undo. TREE: w (HS_W), b (HS_BASE), s (HS_OLD) or a folder."""
import os, sys, random, tempfile, traceback, uuid, json, subprocess
KEY, HOW = sys.argv[1], sys.argv[2]
TREE = {"w": os.environ.get("HS_W"), "b": os.environ.get("HS_BASE"), "s": os.environ.get("HS_OLD")}.get(KEY) or KEY
HERE = os.path.dirname(os.path.abspath(__file__))
if HOW == "all":
    from concurrent.futures import ThreadPoolExecutor
    a, b = map(int, sys.argv[3].split("-"))
    def child(i):
        try:
            r = subprocess.run([sys.executable, __file__, KEY, "%d-%d" % (i, min(b, i + 4))], capture_output=True, text=True, errors="replace", timeout=900)
            return "\n".join(l for l in (r.stdout + r.stderr).splitlines() if l.startswith("RESULT")) + "\nRESULT child %d exit %s" % (i, r.returncode)
        except subprocess.TimeoutExpired as e:
            return "RESULT child %d TIMEOUT" % i
    with ThreadPoolExecutor(int(os.environ.get("UD6_N", "3"))) as ex:
        for out in ex.map(child, range(a, b + 1, 5)):
            print(out, flush=True)
    sys.exit(0)

sys.path[:0] = [TREE]
sys.path.append(HERE)
from unittest import mock
import bpy
import hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from hindsight.bl import datarec, persistence, prefs, runtime
from hindsight.core.types import SETTINGS
import fb2_chk
_look = look
def shown():
    for c in ("materials", "worlds", "lights", "textures", "images"):
        for i in getattr(bpy.data, c): i.preview_ensure()
def look():
    shown(); _look(); shown()
C, O = bpy.context, bpy.ops
IDS = random.Random(0)
uuid.uuid4 = lambda: uuid.UUID(int=IDS.getrandbits(128), version=4)
TMP = tempfile.mkdtemp(prefix="ud6_")
print("RESULT product", hindsight.__file__, bpy.app.version_string, flush=True)
AT = [0, 0]             # Blender's undo: where, and its end


def push(message=""):
    shown()
    AT[0] += 1; AT[1] = AT[0]
    return bool(O.ed.undo_push(message=message))


datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = push, True
runtime.DEBOUNCE = 0


def ids():
    return {(h.uid, e.seq): str(e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}


def places():
    return len(runtime._groups(frozenset(runtime._visible_uids())))


def ob(n):
    return bpy.data.objects.get(n)


def names():
    return sorted(o.name for o in bpy.data.objects if o.name[0] in "XYN" and o.type == "MESH")


def shows(o):
    """(values, shape) of an object as a person sees it"""
    m = o.modifiers.get("D")
    v = ([round(x, 3) for x in (*o.location, *o.scale)], o.hide_render, m and round(m.strength, 3), [s.material and s.material.name for s in o.material_slots])
    if o.mode == "EDIT": o.update_from_editmode()
    return repr(v), None if datarec.mesh_owned_elsewhere(o) else [round(x, 3) for p in o.data.vertices for x in p.co]


def step_of(o):
    h = runtime.history_of(o)
    return (h.uid, h.entries[h.cursor - 1].seq) if h is not None and h.cursor else None


def pick(o):
    for x in bpy.data.objects: x.select_set(x is o or x == o)
    C.view_layer.objects.active = o


def mode(m):
    if C.object is not None and C.object.mode != m: O.object.mode_set(mode=m)


class Evening:
    def __init__(self, seed, acts=None):
        self.seed, self.n = seed, 0
        IDS.seed(seed)
        r = random.Random(seed)
        self.glob = bool(seed % 2)
        kinds = ["link"] * 4 + ["delete"] * 2 + ["move"] * 4 + ["stroke"] * 5 + ["quick"] * 4 + ["value"] * 3 + ["new", "new", "delete", "mat", "mat"] + ["undo"] * 7 + ["redo"] * 3 + ["go"] * 6 + ["save"] * 2 + ["open"] + ["sculpt"] * 2 + ["edit"] * 2
        self.acts = acts or [(r.choice(kinds), r.randrange(1000), r.randrange(1000)) for _ in range(40)]
        self.bad, self.first = {}, {}; self.links = 0
        self.made, self.alive = {}, {}          # step -> what its object showed; the place of all histories -> the objects there
        self.wrong, self.seen, self.kept = set(), 0, 0

    def fault(self, kind, *what):
        self.bad[kind] = self.bad.get(kind, 0) + 1
        self.first.setdefault(kind, (self.now, *[str(w)[:160] for w in what]))

    def vector(self):
        return tuple(sorted((h.uid, h.entries[h.cursor - 1].seq if h.cursor else 0) for h in runtime.reg().histories.values() if h.entries))

    def note(self, before):
        """After an act of a person: what each new step's object shows now"""
        clean = True
        for n in names():
            k = step_of(ob(n))
            if k and k not in before: self.made[k] = shows(ob(n))
            elif k in self.made and self.made[k] != shows(ob(n)): clean = False
        if clean: self.alive[self.vector()] = names()

    def check(self, where):
        """After a move of the slider: what every object shows is what it showed when the step at the slider was made"""
        for n in names():
            k = step_of(ob(n))
            if k not in self.made: continue
            self.seen += 1
            a, b = self.made[k], shows(ob(n))
            for i, what in enumerate(("value", "shape")):
                if None not in (a[i], b[i]) and a[i] != b[i] and (k, what) not in self.wrong:
                    self.wrong.add((k, what))
                    self.fault(what, where, n, ids().get(k), a[0] if not i else [x for x in zip(a[1], b[1]) if x[0] != x[1]][:3], b[0] if not i else (len(a[1]), len(b[1])))
        v = self.vector()
        if self.glob and v in self.alive and self.alive[v] != names() and (v, "exist") not in self.wrong:
            self.wrong.add((v, "exist")); self.fault("exist", where, self.alive[v], names())

    def steps(self, before, what, own=()):
        """What an undo, a redo, the slider, a save or opening did to the steps"""
        now = ids()
        if lost := before.keys() - now.keys(): self.fault("lost", what, [before[k] for k in lost])
        new = [k for k in now if k not in before]
        mine = [k for k in new if now[k] in own]
        if len(mine) < len(new): self.fault("made", what, [now[k] for k in new if now[k] not in own])
        return mine

    def slide(self, pos, what):
        n, was = ids(), {x: shows(ob(x)) for x in names()}
        old = {x: step_of(ob(x)) for x in names()}
        hist = {x: runtime.history_of(ob(x)) for x in names()}
        if self.glob: runtime.global_goto(C, pos, True)
        else: runtime.goto(C, pos)
        look()
        mine = self.steps(n, what, ("Undo in Blender",))
        for x, h in hist.items():
            for k in mine:
                if h is not None and k[0] == h.uid:
                    self.kept += 1
                    if self.made.get(old[x]) == was[x]: self.fault("empty", what, x)
                    self.made[k] = was[x]
        self.check(what); self.far(what)

    def by_hand(self, what, *fns):
        """Acts of a person one after the other, each with its entry on Blender's undo, before the timer looks"""
        n, was = ids(), {x: shows(ob(x)) for x in names()}
        end = all(h.cursor == len(h.entries) for h in runtime.reg().histories.values())
        for f in fns:
            f(); C.view_layer.update(); push(what)
        o = C.object
        if o is not None and o.mode == "SCULPT" and what == "stroke": runtime._DIRTY[runtime.obj_uid(o)] = 0.0
        else: L.tick_like(what)
        look()
        now = ids()
        new = now.keys() - n.keys()
        if {x: shows(ob(x)) for x in names()} != was and not new: self.fault("silent", what, o and (o.name, o.mode))
        if end and n.keys() - now.keys(): self.fault("lost", "by hand " + what, [n[k] for k in n.keys() - now.keys()])
        self.note(n)

    def do(self, i, act):
        self.now = i
        kind, a, b = act
        here = names()
        if kind == "link" and here:
            if C.object is not None and C.object.mode != "OBJECT": self.by_hand("mode", lambda: mode("OBJECT"))
            src = here[a % len(here)]; pick(ob(src)); self.n += 1; name = "N%d" % self.n; self.links += 1
            def f():
                O.object.duplicate(linked=True); C.object.name = name
            self.by_hand("link", f); return
        if kind == "undo":
            for _ in range(1 + a % 5 if b % 3 == 0 else 1):
                if AT[0] <= 0: return
                n = ids(); O.ed.undo(); AT[0] -= 1; look(); self.steps(n, "undo")
        elif kind == "redo":
            if AT[0] < AT[1]:
                n = ids(); O.ed.redo(); AT[0] += 1; look(); self.steps(n, "redo")
        elif kind == "go":
            if self.glob: self.slide(1 + a % max(1, places()), "slider")
            elif here:
                if C.object is None or C.object.mode == "OBJECT": pick(ob(here[b % len(here)]))
                h = runtime.history_of(C.object)
                if h is not None and h.entries: self.slide(a % (len(h.entries) + 1), "slider")
        elif kind in ("save", "open"):
            n, was = ids(), {x: (shows(ob(x)), runtime.history_of(ob(x)), step_of(ob(x))) for x in here}
            path = os.path.join(TMP, "%d.blend" % self.seed)
            O.wm.save_as_mainfile(filepath=path); look()
            for k in self.steps(n, "save", ("Undo in Blender",)):
                for x, (s, h, old) in was.items():
                    if h is not None and h.uid == k[0]:
                        self.kept += 1
                        if self.made.get(old) == s: self.fault("empty", "save", x)
                        self.made[k] = s
            if kind == "open": self.open(path)
        elif kind == "new":
            mode("OBJECT"); self.n += 1; name = "N%d" % self.n
            def f():
                O.mesh.primitive_uv_sphere_add(segments=8, ring_count=5, location=(3 * self.n, 5, 0)); C.object.name = name
            self.by_hand("new", f)
        elif kind in ("sculpt", "edit") and here:
            m = kind.upper()
            if C.object is not None and C.object.mode != "OBJECT": self.by_hand("mode", lambda: mode("OBJECT"))
            else:
                pick(ob(here[a % len(here)])); self.by_hand("mode", lambda: mode(m))
                if m == "EDIT":
                    O.mesh.select_all(action="SELECT")
                    self.by_hand("edit", lambda: O.transform.translate(value=(0, 0, .01 * (i + 1) + .001 * (b % 9))))
        elif here:
            o = C.object
            if o is not None and o.mode != "OBJECT" and not (o.mode == "SCULPT" and kind == "stroke" and o.name in here): self.by_hand("mode", lambda: mode("OBJECT"))
            if C.object is None or C.object.mode == "OBJECT": pick(ob(here[a % len(here)]))
            name, k = C.object.name, i + 1 + (b % 90) / 100
            def move(): ob(name).location.z = k
            def slide(): ob(name).location.y = -k
            def scale(): ob(name).scale.x = 1 + k / 10
            def hide(): ob(name).hide_render = not ob(name).hide_render
            def stroke(q=0):
                for v in list(ob(name).data.vertices)[(q + b) % 20:][:9]: v.co.y = k + q
                ob(name).data.update(); ob(name).update_tag()
            def dent():
                (ob(name).modifiers.get("D") or ob(name).modifiers.new("D", "DISPLACE")).strength = k / 100
            def mat():
                m = bpy.data.materials.new("M%d" % i); ob(name).data.materials.clear(); ob(name).data.materials.append(m)
            if kind == "move": self.by_hand(kind, move)
            elif kind == "stroke": self.by_hand(kind, stroke)
            elif kind == "value": self.by_hand(kind, (scale, hide, dent)[b % 3])
            elif kind == "mat": self.by_hand(kind, mat)
            elif kind == "delete": self.by_hand(kind, lambda: O.object.delete()); self.pair()
            elif kind == "quick": self.by_hand(kind, *((move, slide), (stroke, lambda: stroke(5)), (move, stroke), (stroke, scale))[b % 4])
        self.far(kind)
        if p := fb2_chk.parted(): self.fault("parted", kind, p[0])

    def far(self, where):
        for o in list(bpy.data.objects):
            if o.type != "MESH" or o.mode == "EDIT": continue
            c = [x for v in o.data.vertices for x in v.co]
            if not all(abs(x) < 1e4 for x in c): self.fault("garbage", where, o.name, max(c, key=lambda x: abs(x) if x == x else 9e99), ids().get(step_of(o)))

    def pair(self):
        """slider to 0 as a drag, Ctrl+Z: the marker and what is there are what they were"""
        if not self.glob: return
        look(); n, top, was = ids(), runtime.global_state(C) if hasattr(runtime, "global_state") else runtime.scrub_info(C)["pos"], (names(), [shows(ob(x)) for x in names()])
        self.slide(0, "to 0")
        if AT[0] <= 0: return
        O.ed.undo(); AT[0] -= 1; look(); self.steps(n, "undo after to 0")
        now = runtime.global_state(C) if hasattr(runtime, "global_state") else runtime.scrub_info(C)["pos"]
        if now != top: self.fault("marker", "undo after to 0", top, now)
        if (names(), [shows(ob(x)) for x in names()]) != was: self.fault("back", "undo after to 0", was[0], names())
        self.slide(places(), "to the end")

    def open(self, path):
        n = ids(); late, register, show = [], bpy.app.timers.register, runtime.show_recovered
        fb2_chk.MADE.clear()
        with mock.patch.object(bpy.app.timers, "register", lambda f, **k: late.append(f) if f.__qualname__.startswith("show_recovered") else register(f, **k)), \
                mock.patch.object(runtime, "keep_recovered", show):
            O.wm.open_mainfile(filepath=path)
            for f in list(late): f()
        AT[:] = [-1, -1]; push("opened"); look()
        self.steps(n, "open"); self.check("open")

    def walk(self, what):
        if self.glob:
            for g in (*range(places(), 0, -1), *range(1, places() + 1)): self.slide(g, what)
            return
        for x in names():
            pick(ob(x)); h = runtime.history_of(ob(x)); e = len(h.entries) if h is not None else 0
            for g in (*range(e, -1, -1), *range(1, e + 1)): self.slide(g, what)

    def run(self):
        L.fresh_scene(); fb2_chk.MADE.clear(); self.now = -1
        SETTINGS.crash_recovery = "INTERRUPTED"
        C.scene.hindsight.use_global = self.glob
        L.track_all(); AT[:] = [-1, -1]; push("start"); look()
        for n, x in (("X", 5), ("Y", 8)):
            def f():
                O.mesh.primitive_uv_sphere_add(segments=8, ring_count=5, location=(x, 0, 0)); C.object.name = n
            self.by_hand("new", f)
        for i, a in enumerate(self.acts):
            if a: self.do(i, a)
        self.now = 90
        if C.object is not None and C.object.mode != "OBJECT": self.by_hand("mode", lambda: mode("OBJECT"))
        self.walk("walk"); self.now = 91; self.do(91, ("open", 0, 0)); self.now = 92; self.walk("walk, opened")
        return self


if HOW == "min":
    seed, kind = int(sys.argv[3]), sys.argv[4]
    def has(acts):
        try: there = kind in Evening(seed, acts).run().bad
        except Exception: there = kind == "error"
        if not there or not os.environ.get("UD6_OTHER"): return there
        other = os.environ["UD6_OTHER"]             # only a fault the other tree doesn't have with the same acts
        r = subprocess.run([sys.executable, __file__, other, "acts", str(seed), json.dumps(acts)], capture_output=True, text=True, errors="replace",
                           env=dict(os.environ, PYTHONPATH=os.environ["PYTHONPATH"].replace(TREE, other)), timeout=120)
        l = [x for x in r.stdout.splitlines() if x.startswith("RESULT acts")]
        return bool(l) and "'%s'" % kind not in l[0].split("} {")[0]
    acts = Evening(seed).acts
    print("RESULT there", has(acts), flush=True)
    size = 16
    while size:
        i = 0
        while i < len(acts):
            t = acts[:i] + acts[i + size:]
            if t and has(t): acts = t
            else: i += size
        size //= 2
    e = Evening(seed, acts).run()
    print("RESULT min", seed, kind, "global" if e.glob else "own", acts, "|", e.first.get(kind), "|", e.bad, flush=True)
    os._exit(0)
if HOW == "acts":
    e = Evening(int(sys.argv[3]), json.loads(sys.argv[4])).run()
    print("RESULT acts", e.bad, e.first, flush=True); os._exit(0)
a, b = map(int, HOW.split("-"))
for seed in range(a, b + 1):
    e = Evening(seed)
    try: e.run()
    except Exception: e.bad["error"] = 1; e.first["error"] = (e.now, traceback.format_exc()[-260:].replace("\n", " / "))
    print("RESULT evening", json.dumps({"seed": seed, "bad": e.bad, "first": e.first, "steps": len(ids()), "seen": e.seen, "kept": e.kept, "links": e.links}), flush=True)
os._exit(0)
