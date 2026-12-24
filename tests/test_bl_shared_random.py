"""#597, #499: sessions on one mesh that several objects use: fixed ones (found by hand, by reading, and the ten scenes of
#499), then random ones. After every action
- never:   every object shows, vertex for vertex, a shape its mesh really had;
- last:    with every slider at its end it is the person's last shape, and what changes no mesh leaves the shapes alone;
- none, two: every change has exactly one step, and what is no change has none;
- lost:    moving a slider, saving, opening or a crash takes no step away;
- refused: no slider stops before the position asked for, no step is "not known".
Between all clicks runs what Blender's timer runs (rt.tick), and one visit to Sculpt Mode has one to four strokes: a test that
left the mode after every stroke and called finish_operation itself was blind to the recipe w109.
HS_SEEDS=0-99 runs those seeds (0-7 without it), HS_FIXED=0 leaves the fixed ones out. HS_ALONE=1 is the control: the same
sessions with full copies (Shift+D), nothing shared: all must be right but those in CONTROL.
HS_PLAY=1 shows the recovered steps after a crash, as a window does (with HS_ALONE=1: PLAYED may be wrong too). HS_PLANT=vertex, step or old plants a fault there."""
import contextlib, os, random, re, sys, tempfile
from unittest import mock; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
import hindsight
from hindsight.bl import datarec, dupsep, idmap, log, prefs, runtime as rt
from hindsight.core import globaltl, registry
from hindsight.core.types import SETTINGS
from tests import shared_scenes as S

C = bpy.context
ALONE, PLANT = os.environ.get("HS_ALONE") == "1", os.environ.get("HS_PLANT", "")
PLAY = os.environ.get("HS_PLAY") == "1"
MESH = ("stroke", "edit")                                    # a change of the mesh
OTHER = ("move", "delete", "copy", "single", "link", "join")  # a change of something else
SLIDER = ("slider", "ends", "start", "sweep")
ACTIONS = (["stroke"] * 5 + ["edit"] * 2 + ["slider"] * 4 + ["ends"] * 2 + ["global", "undo", "undo", "redo", "select", "move",
           "reopen", "crash", "copy", "delete", "join"] + ([] if ALONE else ["single", "link"]))
KINDS = ("never", "last", "none", "two", "lost", "refused", "stopped")
REFUSAL = re.compile("can't go|wasn't changed|doesn't hold|can't be read|weren't")

# name: (the file recorded from the start, Global history on, clicks). B is A's linked copy, Z has a mesh of its own.
# "stroke B 2" is two strokes in one visit to Sculpt Mode.
# What a person does -> what goes wrong on c7edfaa7 (4.2 and 5.3) -> what cures it, by the design of one history per mesh (M'),
# read, not run. Sessions that aren't here are right today.
# - recipe w109: two strokes on the copy in one visit, slider back and forth, a stroke on the original, Global history on, slider
#   -> three steps for two strokes, then points far away -> M', recording and moving.
# - clicks of #597: move and sculpt the copy, slider to 0 and through -> two steps for one stroke, points far away -> the same.
# - G1 file recorded: sculpt both, delete the original, slider of the copy -> two steps for one stroke, points far away, the slider
#   stops one early, steps are lost -> M', and delete.
# - G2 file recorded: sculpt both, link the copy to another mesh (Ctrl+L), slider -> two steps for one stroke, points far away
#   -> M', and Ctrl+L.
# - G3 file recorded, Edit Mode, crash: edit both, crash, sculpt, slider -> two steps for one stroke, a wrong shape -> M', and crash.
# - changed_through_the_copy_too: weights through both objects -> positions 1 and 3 of 6 wrong -> M', moving.
# - made_single_user, given_another_mesh, taken_out_of_its_collection: weights or a shape key, then the object gets a mesh of its
#   own, another one, or leaves its collection -> positions 1 and 3 wrong, or the end -> M', and those three actions.
# - its_making_undone, its_history_cut_by_a_change: the copy's making undone, or a change made further back -> a wrong shape, or a
#   wrong end -> M', moving.
FIXED = {
    "recipe w109": (True, False, "move B, stroke B 2, start B, ends B, select A, stroke A, start A, ends A, global, sweep"),
    "clicks of #597": (True, True, "move B, stroke B, select B, start B, sweep"),
    "clicks of #597, Global off": (False, False, "move B, stroke B, select B, start B, sweep, select A, sweep"),
    "G1 original deleted": (False, False, "stroke B, stroke A, delete A, select B, start B, ends B, sweep"),
    "G2 kept one linked to another mesh": (False, False, "stroke B, stroke A, link B Z, start B, ends B, sweep"),
    "G1 file recorded": (True, True, "stroke B, stroke A, delete A, select B, start B, ends B, sweep"),
    "G2 file recorded": (True, True, "stroke B, stroke A, link B Z, start B, ends B, sweep"),
    "G3 file recorded, Edit Mode, crash": (True, True, "move B, edit B, edit A, crash B, ends B, stroke B, start B, sweep"),
    "G3 saved and opened": (False, False, "stroke B, stroke A, reopen B, stroke B, start B, sweep"),
    "G3 crash": (False, False, "stroke B, stroke A, crash B, ends B, stroke B, start B, sweep"),
}

# What is wrong on this branch until the mesh has its own history (pieces 2 to 5 of it). The test stays red until the
# list is empty; it says so when what it finds isn't this list.
EXPECTED = {
    "recipe w109": "never two",
    "clicks of #597": "never two",
    "G1 file recorded": "never two lost refused",
    "G2 file recorded": "never two",
    "G3 file recorded, Edit Mode, crash": "never two",
    "changed_through_the_copy_too, weights": "never",
    "made_single_user, weights": "never",
    "given_another_mesh, weights": "never",
    "given_another_mesh, key": "last",
    "taken_out_of_its_collection, weights": "never",
    "taken_out_of_its_collection, key": "never",
    "its_making_undone, weights": "never",
    "its_making_undone, key": "never",
    "its_history_cut_by_a_change, weights": "never",
    "its_history_cut_by_a_change, key": "last",
    "seed 1": "none two stopped",
    "seed 3": "never two",
    "seed 4": "last",
    "seed 5": "two lost",
    "seed 7": "two",
}
# The control (HS_ALONE=1): faults that need no shared mesh, each cut down to its fewest actions. 10: join, save and open,
# slider to the end (#603's join?); 38: Blender's undo after a slider, then strokes (#604's undo?); 48: strokes, slider to 0,
# crash, a stroke has no step (#613); 75, 91: undo a new copy's name, then the slider makes a step (#614); 64: not cut down.
CONTROL = {
    "seed 10": "never",
    "seed 38": "two",
    "seed 48": "none",
    "seed 64": "none stopped",
    "seed 75": "two",
    "seed 91": "two",
}
# HS_PLAY=1: after a crash the recovered steps are shown, as the timer does in a window (#607: not those of an object whose
# first step came after the save).
PLAYED = {
    "seed 14": "last",
    "seed 20": "last",
    "seed 24": "last",
    "seed 30": "last",
    "seed 46": "last",
    "seed 48": "last none",
    "seed 78": "last",
}


def shape(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return a.tobytes()


def here():
    return {o.name: o for o in C.view_layer.objects if o.type == "MESH"}


def seqs():
    return [e.seq for h in rt.reg().histories.values() for e in h.entries]


def at_end():
    """Also those whose objects aren't here now count, and no history at all is no end."""
    hs = [h for h in rt.reg().histories.values() if h.entries]
    return bool(hs) and all(h.cursor == len(h.entries) for h in hs)


rt.DEBOUNCE = 0                          # the person waits a moment after every click
datarec._settle_time = lambda: 0


def timer():
    """What Blender's timer does between two clicks. Twice: what the first round leaves waiting has settled by the second."""
    C.view_layer.update()
    rt.tick()
    rt.tick()


def click(op, **k):
    """An operator as a click runs it: with its undo step, and in the window's list, where the timer sees that it ended."""
    op("EXEC_DEFAULT", True, **k)
    timer()


def settle(label):
    """The same for what isn't an operator here."""
    bpy.ops.ed.undo_push(message=label)
    timer()


def pick(name, *also):
    """Click `name`, with `also` selected too."""
    ob = bpy.data.objects[name]
    H.enter(ob, "OBJECT")
    for o in C.view_layer.objects:
        o.select_set(o.name in also)
    click(bpy.ops.object.select_pattern, pattern=name, extend=True)
    return ob


class Session:
    def __init__(self, r, by_hand, global_on, users, other):
        self.r, self.done, self.found, self.said = r, [], {}, []
        self.shapes, self.mesh, self.last = {}, {}, {}        # mesh: shapes it had; object: its mesh, its last shape
        H.fresh()
        SETTINGS.crash_recovery = "INTERRUPTED"
        prefs.FORCE["record_scope"] = "EVERYTHING"
        if other:
            H.make_mesh(120, name="Z", location=(0, 5, 0))
        a = H.make_mesh(200, name="A")
        rt.set_global(C, global_on)
        H.enter(a, "SCULPT")
        H.enter(a, "OBJECT")
        datarec.set_file_tracked(not by_hand)
        settle("Start")
        self.n = 0
        for _ in range(users - 1):
            pick("A")
            self.copy()
            settle("Duplicate Linked")
        if by_hand:
            datarec.set_tracked(pick("B"), True)
        self.made("start")

    def copy(self):
        self.n += 1
        op = bpy.ops.object.duplicate_move if ALONE else bpy.ops.object.duplicate_move_linked
        op("EXEC_DEFAULT", True, TRANSFORM_OT_translate={"value": (3, 0, 0)})
        C.active_object.name = "BCDEFGHIJKLMNOPQRSTUVWXY"[self.n - 1]

    def wrong(self, kind, what):
        self.found.setdefault(kind, f"{what}, after {self.done}")

    def made(self, act, who=None, to=None):
        """The person changed something: what is shown now is what the meshes have."""
        now = {}
        for name, o in here().items():
            m, before = o.data.name, self.mesh.get(name)
            if m not in self.shapes or act == "single":       # a copy: with what its object's mesh was before
                self.shapes[m] = self.shapes.get(m, set()) | self.shapes.get(before, set())
            self.mesh[name] = m
            now[m] = shape(o)
            self.shapes[m].add(now[m])
        # a change made further back takes away the later steps of its own object only: the others still have theirs ahead
        hit = here().get(to or who)
        hit = hit.data.name if hit and (act in MESH + ("join",) or act == "move" and hit.data.users < 2) else None
        for name, m in self.mesh.items():
            if m in now and (m == hit or act in OTHER and at_end()):
                self.last[name] = now[m]
            elif m in now and (name not in self.last or act == "link" and name == who):   # what the mesh's other users end with
                self.last[name] = next((self.last[n] for n, k in self.mesh.items() if k == m and n != name and n in self.last), now[m])

    def judge(self):
        """The shapes against what the meshes really had."""
        obs = here()
        if any(o.data.is_editmode for o in obs.values()):
            return                                             # the mesh is written when Edit Mode ends
        end = at_end()
        for name, o in obs.items():
            now = shape(o)
            if now not in self.shapes.get(o.data.name, set().union(*self.shapes.values())):
                far = float(np.nanmax(np.abs(np.frombuffer(now, np.float32))))
                self.wrong("never", f"{name} shows a shape its mesh never had, farthest coordinate {far:g}")
            elif end and name in self.last and now != self.last[name]:
                self.wrong("last", f"{name} isn't the last shape at the end")

    def goto(self, act, pos):
        n = (rt.scrub_info(C) or {"len": 0})["len"]
        pos = {"ends": n, "start": 0}.get(act, self.r.randint(0, n) if pos is None else pos)
        self.done[-1] = f"{act} {getattr(C.active_object, 'name', '-')} to {pos} of {n}"
        (rt.global_goto if rt.use_global(C) else rt.goto)(C, pos)
        got = rt.scrub_info(C)                                 # None: the slider took the active object away
        if got is not None and got["pos"] != pos and got["len"] == n:
            self.wrong("refused", f"the slider stands at {got['pos']}, not at {pos}")
        timer()

    def open(self):
        if not PLAY:
            bpy.ops.wm.open_mainfile(filepath=self.path)
            return
        late, add = [], bpy.app.timers.register
        def register(f, **k):
            late.append(f) if f.__qualname__.startswith("show_recovered") else add(f, **k)
        with mock.patch.object(bpy.app.timers, "register", register), mock.patch.object(rt, "keep_recovered", lambda b: rt.show_recovered(b)):
            bpy.ops.wm.open_mainfile(filepath=self.path)
            for f in late:
                f()

    def do(self, act, who=None, to=None):
        self.done.append(" ".join(x for x in (act, who, to) if x))
        strokes, to = (int(to or 1), None) if act == "stroke" else (1, to)
        obs = here()
        if act not in SLIDER + ("global", "undo", "redo") and who not in obs:
            return                                             # at 0 with Global history on nothing may be here
        if act == "crash":                                     # a save, a stroke only the record on the disk has
            self.do("reopen", who)
            self.do("stroke", who)
            self.done.append("opened again")
        ob = C.active_object
        if act in MESH + OTHER + ("select",):
            ob = pick(to or who, who)
        # what picking recorded belongs to no change: it is counted with the action before it
        old, before = self.old, {n: shape(o) for n, o in here().items()}
        if seqs() and max(seqs()) > old[1]:
            self.wrong("two", f"a step nobody made ({len(seqs()) - old[0]} more)")
        count, top = len(seqs()), max(seqs(), default=0)
        exact = act == "stroke" or datarec.is_tracked(ob) if act in ("stroke", "move") else \
            any(o.data == ob.data and datarec.is_tracked(o) for o in here().values()) if act == "edit" else \
            act in OTHER and datarec.file_tracked()
        if act == "stroke":
            H.enter(ob, "SCULPT")
            settle("Mode")
            for _ in range(strokes):
                H.fake_stroke(ob, self.r.randrange(10 ** 6), n=40)
                settle("Stroke")
                self.made(act, who)
            H.enter(ob, "OBJECT")
            settle("Mode")
        elif act == "edit":
            H.enter(ob, "EDIT")
            settle("Mode")
            bpy.ops.mesh.select_all(action="SELECT")
            click(bpy.ops.transform.vertex_random, offset=0.1, seed=self.r.randrange(1000))
            H.enter(ob, "OBJECT")
            settle("Mode")
        elif act == "move":
            click(bpy.ops.transform.translate, value=(0, 0, 1))
        elif act == "copy":
            self.copy()
            settle("Duplicate Linked")
        elif act == "delete":
            click(bpy.ops.object.delete)
        elif act == "single":
            click(bpy.ops.object.make_single_user, type="SELECTED_OBJECTS", object=False, obdata=True)
        elif act == "link":                                    # who gets the mesh of `to`
            click(bpy.ops.object.make_links_data, type="OBDATA")
        elif act == "join":                                    # who goes into `to`
            click(bpy.ops.object.join)
        elif act == "sweep":
            for pos in range((rt.scrub_info(C) or {"len": 0})["len"] + 1):
                self.goto("slider", pos)
                self.judge()
        elif act in SLIDER:
            self.goto(act, None)
        elif act == "global":
            rt.set_global(C, not rt.use_global(C))
            settle("Global")
        elif act in ("undo", "redo"):
            op = getattr(bpy.ops.ed, act)
            if op.poll():
                op()
                if C.active_object is not None and C.active_object.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                timer()
        elif act in ("reopen", "crash"):
            if act == "reopen":
                self.path = os.path.join(tempfile.mkdtemp(), "shared.blend")
                bpy.ops.wm.save_as_mainfile(filepath=self.path)
            self.open()
            C.view_layer.objects.active = bpy.data.objects[who]
        if PLANT == "step" and act == "stroke":
            h = next(h for h in rt.reg().histories.values() if h.entries and h.entries[-1].seq == max(seqs()))
            h.goto(h.cursor - 1, {})
            h.entries.pop()
        if act in MESH + OTHER:
            if act in ("move", "delete", "copy", "single"):
                for name, o in here().items():
                    if before.get(name, shape(o)) != shape(o):
                        self.wrong("last", f"{act} changed the mesh of {name}")
            self.made(act, who, to)
        elif act in ("undo", "redo") and at_end():
            self.last.update({n: shape(o) for n, o in here().items()})
        if PLANT in ("vertex", "old") and act in SLIDER and here():
            o = next(iter(here().values()))
            if PLANT == "vertex":
                o.data.attributes["position"].data[3].vector.x += 0.001
            else:                                              # a shape it had, but not the last one
                old_one = next((x for x in sorted(self.shapes[o.data.name]) if x != self.last[o.name] and len(x) == len(shape(o))), None)
                if old_one:
                    o.data.vertices.foreach_set("co", np.frombuffer(old_one, np.float32))
        new = [e for h in rt.reg().histories.values() for e in h.entries if e.seq > top]
        # one join is a step of two objects, but one position on the slider; a stroke is one object's
        new = len(new) if act in MESH else len({globaltl._group_key(e) for e in new})
        if new > strokes * (act in MESH + OTHER):
            self.wrong("two", f"{new} new steps for {act}")
        elif exact and new < strokes:
            self.wrong("none", f"no step for {act}" + f" ({new} of {strokes})" * (strokes > 1))
        if act in SLIDER + ("reopen", "crash") and len(seqs()) < count:
            self.wrong("lost", f"{act}: {count} steps before, {len(seqs())} after")
        if self.said:
            self.wrong("refused", self.said[0])
        self.judge()
        self.old = len(seqs()), max(seqs(), default=0)

    def run(self, clicks):
        """[(act, who, to)], or a number: that many random ones."""
        tell = rt.tell
        rt.tell = lambda why: (self.said.append(why) if REFUSAL.search(why) else None, tell(why))
        self.old = len(seqs()), max(seqs(), default=0)
        said, log.error_once = log.error_once, lambda key, msg, *a: (self.wrong("stopped", str(msg)[:160]), said(key, msg, *a))[1]
        try:
            for c in clicks if isinstance(clicks, list) else range(clicks):
                self.do(*(c if isinstance(c, tuple) else self.choose()))
        except Exception as e:
            self.wrong("stopped", f"{type(e).__name__}: {str(e)[:160]}")
        finally:
            rt.tell, log.error_once = tell, said
        return self.found

    def choose(self):
        obs, act = here(), self.r.choice(ACTIONS)
        who = self.r.choice(sorted(obs)) if obs else None
        others = [n for n in sorted(obs) if n != who and (act != "link" or obs[n].data != obs[who].data)]
        if act in ("delete", "link", "join") and not others or act == "copy" and len(obs) > 4 \
                or act == "single" and obs and obs[who].data.users < 2:
            act = "stroke"
        return act, who, self.r.choice(others) if act in ("link", "join") else str(self.r.choice((1, 1, 2, 3, 4))) if act == "stroke" else None


@contextlib.contextmanager
def same_ids():
    """An outcome can depend on the ids: the same ones every time, whatever ran before."""
    ids, was = random.Random(1), [(m, m.new_uid) for m in (registry, idmap, dupsep, rt)]
    for m, _ in was:
        m.new_uid = lambda: "%016x" % ids.getrandbits(64)
    try:
        yield
    finally:
        for m, f in was:
            m.new_uid = f


@same_ids()
def random_session(seed):
    r = random.Random(seed)
    by_hand = seed % 2 == 0          # #597 by hand: own histories, the copy's Move is a step before its first stroke
    s = Session(r, by_hand, not by_hand and r.random() < 0.5, r.choice((2, 2, 3)), seed % 3 == 0)
    if by_hand:
        first = [("move", "B")] + [("move", "A")] * (r.random() < 0.3)
        if seed % 4 == 0:            # the clicks of #597
            first += [("stroke", "B", "2"), ("start",), ("ends",), ("select", "A"), ("stroke", "A"), ("global",),
                      ("start",), ("ends",)]
        s.run(first)
    return s.run(14)


@same_ids()
def fixed_session(name):
    recorded, on, clicks = FIXED[name]
    return Session(random.Random(1), not recorded, on, 2, "Z" in clicks).run([tuple(c.split()) for c in clicks.split(", ")])


class Only(dict):
    """All changes, but a scene goes over one."""
    def __iter__(self):
        return iter([self.one])


@same_ids()
def scene(name, change):
    every = S.CHANGES
    S.CHANGES = Only(every)
    S.CHANGES.one = change
    try:
        getattr(S, name)()
        return {}
    except AssertionError as e:
        return {"last" if "the end" in str(e) else "none" if "no step" in str(e) else "never": str(e)}
    except Exception as e:
        return {"stopped": f"{type(e).__name__}: {str(e)[:160]}"}
    finally:
        S.CHANGES = every


def test_sessions_on_a_shared_mesh():
    lo, _, hi = os.environ.get("HS_SEEDS", "0-7").partition("-")
    got = {}
    if os.environ.get("HS_FIXED") != "0" and not ALONE:
        got.update({name: fixed_session(name) for name in FIXED})
        got.update({f"{n[5:]}, {c}": scene(n, c) for n in vars(S) if n.startswith("test_") for c in list(S.CHANGES)})
    got.update({f"seed {n}": random_session(n) for n in range(int(lo), int(hi or lo) + 1)})
    bad = {k: v for k, v in got.items() if v}
    for name, v in bad.items():
        print(f"WRONG {name}: " + " | ".join(f"{k}: {t[:110]}" for k, t in v.items()))
    found = {k: " ".join(x for x in KINDS if x in v) for k, v in bad.items()}
    print(f"PRODUCT {os.path.dirname(hindsight.__file__)}")
    print(f"OUTCOME {len(bad)} of {len(got)} wrong: " + ", ".join(f"{k} {sum(k in v for v in bad.values())}" for k in KINDS)
          + f"; alone {int(ALONE)}, plant {PLANT or 0}, blender {bpy.app.version_string}")
    expected = {k: v for k, v in ((CONTROL | PLAYED if PLAY else CONTROL) if ALONE else EXPECTED).items() if k in got}
    off = {k: (expected.get(k, "right"), found.get(k, "right")) for k in got if expected.get(k) != found.get(k)}
    print(f"EXPECTED RED {len(expected)} of {len(got)}: {expected}; NOT AS EXPECTED {len(off)} (expected, found): {off}")
    assert not bad, f"{len(bad)} of {len(got)} wrong, {len(expected)} expected until the mesh has its own history, {len(off)} not as expected"


if __name__ == "__main__":
    H.run(test_sessions_on_a_shared_mesh)
    H.finish()
