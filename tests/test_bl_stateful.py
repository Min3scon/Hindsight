"""Long random sessions against a simple model (test plan, tp-state).

An action is [name, number]. The number picks the object, the brush, the position and so on, modulo what
there is at that moment, so any part of a list is a valid list too: that is what makes shrinking simple.
After every action the whole scene, and the length and position of every history, equal the model's.

The model (class Hist) is a list of states with a cursor, and uses no Hindsight code. Its rules come from
README.md, CHANGELOG.md and DECISIONS.md:
- one stroke, one Edit Mode operation or one moved object is one step of that object's history;
- recording after going back removes the steps ahead; nothing else drops steps except Delete earlier steps
  (decision 3, #283: there is no step limit any more, so "trim" here is Delete earlier steps);
- a join merges both histories in the order the steps were made, and the join is a step after them;
- opening a file after an interrupted session gives the saved scene, the saved state at the cursor and what
  was recorded since ahead of it (DECISIONS.md, "Crash recovery keeps the saved state").
Where they say nothing, the model takes what a user would expect:
- a join while one of the objects stands back in its history: its steps ahead go, as with any other step;
- which vertices are selected is not part of a step, so selection is not compared;
- an interrupted session with a join after Delete earlier steps, or after a branch below the saved step: what
  comes back isn't documented. The scene has to be the saved one, and the session ends there ("open end").

    python tests/test_bl_stateful.py                        HINDSIGHT_STATEFUL_SECONDS (120) of random sessions
    HINDSIGHT_STATEFUL_COUNT=500                            this many sessions instead
    HINDSIGHT_STATEFUL_SEED=7                               the first seed (default 1)
    HINDSIGHT_STATEFUL_REPLAY='[["stroke", 3], ["undo", 0]]'    only this list
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import collections
import copy
import hashlib
import json
import random
import shutil
import tempfile
import time

import bpy
import numpy as np

import tests.harness as H
from tests import runner as R
from tests import t1_gate_lib as L
from hindsight.bl import joinsep, runtime
from hindsight.core.types import SETTINGS

C = bpy.context
SECONDS = float(os.environ.get("HINDSIGHT_STATEFUL_SECONDS", 120))
COUNT = int(os.environ.get("HINDSIGHT_STATEFUL_COUNT", 0))
SEED = int(os.environ.get("HINDSIGHT_STATEFUL_SEED", 1))
REPLAY = os.environ.get("HINDSIGHT_STATEFUL_REPLAY")
LENGTH = 40
SHRINK_SECONDS = 180
WEIGHTS = {"stroke": 10, "move": 4, "subdivide": 1, "undo": 6, "redo": 4, "jump": 5, "join": 2, "trim": 1,
           "save": 3, "save_as": 1, "reopen": 3}
CHANNELS = ("position", "position", "mask", "fset", "color", "hide")
PROPS = {"FLOAT_VECTOR": ("vector", 3, np.float32), "FLOAT2": ("vector", 2, np.float32),
         "FLOAT": ("value", 1, np.float32), "INT": ("value", 1, np.int32), "BOOLEAN": ("value", 1, bool),
         "INT32_2D": ("value", 2, np.int32), "FLOAT_COLOR": ("color", 4, np.float32),
         "BYTE_COLOR": ("color_srgb", 4, np.float32)}
OPEN_ENDS = [0]


# ---------------------------------------------------------------- the model: no Hindsight code

class Unsure(Exception):
    """The documentation doesn't say what comes next."""


class Hist:
    """states[k]: {object name: what it looks like, or None when it is gone}; ids[k]: when it was made."""

    def __init__(self, states, ids, cur=0):
        self.states, self.ids, self.cur = states, ids, cur
        self.file = None                # what an interrupted session gives back
        self.stopped = self.unsure = self.left_out = False

    def now(self):
        return self.states[self.cur]

    def saved(self):
        self.file = Hist(list(self.states), list(self.ids), self.cur)
        self.stopped = self.unsure = self.left_out = False

    def push(self, change, tick):
        at = self.ids[self.cur]
        new = {**self.now(), **change}
        f = self.file
        if f is not None and not (self.stopped or self.unsure or self.left_out):
            p = f.ids.index(at)
            if p < f.cur:
                self.stopped = True     # it removes steps that lead to the saved state
            else:
                f.states[p + 1:], f.ids[p + 1:] = [new], [tick]
        self.states[self.cur + 1:], self.ids[self.cur + 1:] = [new], [tick]
        self.cur += 1

    def trim(self):
        f = self.file
        if f is not None and not (self.stopped or self.unsure or self.left_out):
            n = min(f.ids.index(self.ids[self.cur]), f.cur)     # steps from the saved state on are kept
            del f.states[:n], f.ids[:n]
            f.cur -= n
        del self.states[:self.cur], self.ids[:self.cur]
        self.cur = 0


def merged(a, b, change, tick):
    """The history after joining an object of b into one of a."""
    steps = sorted((h.ids[i], n, i) for n, h in enumerate((a, b)) for i in range(1, h.cur + 1))
    states, ids = [{**a.states[0], **b.states[0]}], [min(a.ids[0], b.ids[0])]
    for t, n, i in steps:
        states.append({**states[-1], **(a, b)[n].states[i]})
        ids.append(t)
    out = Hist(states + [{**states[-1], **change}], ids + [tick], len(states))
    if a.file is None:
        return out
    out.file = Hist(list(out.states), list(out.ids))
    if any(h.stopped or h.unsure or h.left_out or h.ids[0] != h.file.ids[0] or h.cur < h.file.cur for h in (a, b)):
        out.unsure = True
        return out
    in_file = [i <= (a, b)[n].file.cur for _t, n, i in steps]
    out.file.cur = sum(in_file)
    out.left_out = not all(in_file[:out.file.cur])      # not one run at the start: no position for the file's state
    return out


# ---------------------------------------------------------------- reading the scene, without Hindsight's reader

def look(ob):
    me = ob.data
    out = {"place": tuple(v for row in ob.matrix_basis for v in row),
           "size": (len(me.vertices), len(me.edges), len(me.polygons), len(me.loops))}
    start = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_start", start)
    out["faces"] = start.tobytes()
    for a in me.attributes:
        if a.name.startswith((".select", ".uv_select")):
            continue
        prop, n, dtype = PROPS[a.data_type]
        v = np.empty(len(a.data) * n, dtype)
        a.data.foreach_get(prop, v)
        out[f"{a.name}|{a.domain}|{a.data_type}"] = v.tobytes()
    return {k: hashlib.blake2b(v, digest_size=8).hexdigest() if isinstance(v, bytes) else v for k, v in out.items()}


def scene():
    return {o.name: look(o) for o in C.scene.objects if o.type == "MESH"}


def difference(got, want):
    if set(got) != set(want):
        return f"objects are {sorted(got)}, should be {sorted(want)}"
    for name in sorted(want):
        keys = [k for k in sorted(set(got[name]) | set(want[name])) if got[name].get(k) != want[name].get(k)]
        if keys:
            return f"{name} differs in {keys[:6]}"
    return None


# ---------------------------------------------------------------- one session

class Session:
    def __init__(self):
        H.fresh()
        SETTINGS.crash_recovery = "INTERRUPTED"
        self.dir = tempfile.mkdtemp(prefix="hindsight_stateful_")
        self.path, self.files, self.tick, self.in_file = None, 0, 0, None
        for i, name in enumerate("ABC"):
            H.make_mesh(150, name=name, location=(3 * i, 0, 0))
        L.track_all()
        self.hists = [Hist([{name: s}], [0]) for name, s in scene().items()]

    def names(self):
        return sorted(n for h in self.hists for n, s in h.now().items() if s is not None)

    def hist(self, name):
        return next(h for h in self.hists if name in h.now())

    def pick(self, n, mode=None):
        """Make an object the active and only selected one."""
        name = self.names()[n % len(self.names())]
        ob = bpy.data.objects[name]
        active = C.view_layer.objects.active
        mode = mode or (active.mode if active is not None else "OBJECT")
        if active is not None and active != ob and active.mode != "OBJECT":
            H.enter(active, "OBJECT")
        for o in C.scene.objects:
            o.select_set(o == ob)
        H.enter(ob, mode)
        return name, ob

    def did(self, name):
        self.tick += 1
        self.hist(name).push({name: look(bpy.data.objects[name])}, self.tick)

    def stroke(self, n):
        name, ob = self.pick(n, "SCULPT")
        channel = CHANNELS[n // 7 % len(CHANNELS)]
        if channel == "fset" and ".sculpt_face_set" not in ob.data.attributes:
            sets = ob.data.attributes.new(".sculpt_face_set", "INT", "FACE")     # Blender starts them at 1, not 0
            sets.data.foreach_set("value", np.ones(len(sets.data), np.int32))
        H.fake_stroke(ob, n, n=20, channel=channel)
        H.commit(ob)
        self.did(name)

    def move(self, n):
        name, ob = self.pick(n, "OBJECT")
        ob.location.x += 0.25 + n % 5
        C.view_layer.update()
        L.tick_like("Move")
        self.did(name)

    def subdivide(self, n):
        name, ob = self.pick(n, "OBJECT")
        if len(ob.data.vertices) > 1500:
            return self.stroke(n)
        H.enter(ob, "EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.subdivide()
        H.enter(ob, "OBJECT")
        self.did(name)

    def undo(self, n, delta=-1):
        name, _ob = self.pick(n)
        h = self.hist(name)
        to = h.cur + delta
        moved = runtime.step(C, delta)
        assert bool(moved) == (0 <= to < len(h.states)), f"step({delta}) said {moved} at {h.cur} of {len(h.states) - 1}"
        h.cur = min(max(to, 0), len(h.states) - 1)

    def redo(self, n):
        self.undo(n, 1)

    def jump(self, n):
        name, _ob = self.pick(n)
        h = self.hist(name)
        h.cur = n // 3 % len(h.states)
        runtime.goto(C, h.cur)

    def join(self, n):
        names = self.names()
        if len(names) < 2:
            return
        name, ob = self.pick(n)
        other = [x for x in names if x != name][n // 3 % (len(names) - 1)]
        bpy.data.objects[other].select_set(True)
        a, b = self.hist(name), self.hist(other)
        if len(a.states) == len(b.states) == 1:
            return self.stroke(n)       # nothing recorded on either: a plain join, with no history to merge
        assert joinsep.join_with_history(C), "the join was not recorded"
        self.tick += 1
        change = {name: look(ob), other: None}
        if a is b:
            a.push(change, self.tick)
        else:
            self.hists = [h for h in self.hists if h not in (a, b)] + [merged(a, b, change, self.tick)]

    def trim(self, n):
        name, ob = self.pick(n)
        runtime.delete_past(C, ob)
        self.hist(name).trim()

    def save(self, n, new=False):
        if new or self.path is None:
            self.files += 1
            self.path = os.path.join(self.dir, f"{self.files}.blend")
        bpy.ops.wm.save_as_mainfile(filepath=self.path)
        for h in self.hists:
            h.saved()
        self.in_file = scene()

    def save_as(self, n):
        self.save(n, new=True)

    def reopen(self, n):
        """The session ends without another save and the file is opened again."""
        if self.path is None:
            return
        bpy.ops.wm.open_mainfile(filepath=self.path)
        bad = difference(scene(), self.in_file)
        assert not bad, f"the opened file isn't the saved scene: {bad}"
        if any(h.unsure for h in self.hists):
            raise Unsure
        lost = any(h.stopped or h.left_out for h in self.hists)
        notes = [t for _s, t in runtime.load_notes]
        assert bool(notes) == lost, f"notes after opening: {notes}, steps left out: {lost}"
        out = []
        for h in self.hists:
            f = h.file
            if h.left_out:
                out += [Hist([{k: s}], [f.ids[0]]) for k, s in f.states[f.cur].items() if s is not None]
            else:
                out.append(f)
        for h in out:
            h.saved()
        self.hists = out

    def check(self):
        want = {k: s for h in self.hists for k, s in h.now().items() if s is not None}
        bad = difference(scene(), want)
        assert not bad, bad
        for name in want:
            h, r = self.hist(name), runtime.history_of(bpy.data.objects[name])
            got = (r.cursor, len(r.entries)) if r is not None else (0, 0)
            assert got == (h.cur, len(h.states) - 1), \
                f"history of {name} is at (position, length) {got}, should be {(h.cur, len(h.states) - 1)}"

    def close(self):
        ob = C.view_layer.objects.active
        if ob is not None and ob.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        shutil.rmtree(self.dir, ignore_errors=True)


def play(actions):
    """None, or (what went wrong without the details, the whole message)."""
    s = Session()
    try:
        # at the end every history is walked back and forward
        for i, (name, n) in enumerate(actions + [["walk", 0]]):
            try:
                if name != "walk":
                    getattr(s, name)(n)
                    s.check()
                    continue
                for k, who in enumerate(s.names()):
                    h = s.hist(who)
                    for pos in [*range(h.cur, -1, -1), *range(len(h.states))]:
                        if who not in s.names():
                            break       # joined away at this position
                        s.pick(s.names().index(who))
                        runtime.goto(C, pos)
                        h.cur = pos
                        s.check()
            except Unsure:
                OPEN_ENDS[0] += 1
                return None
            except Exception as e:
                text = f"{type(e).__name__}: {e}"
                kind = "".join(c for c in text.split("[")[0].split("(")[0] if not c.isdigit())
                return (name, kind[:60]), f"after action {i + 1} ({name}): {text}"
        return None
    finally:
        s.close()


def session(seed):
    rng = random.Random(seed)
    names = rng.choices(list(WEIGHTS), list(WEIGHTS.values()), k=LENGTH)
    return [[a, rng.randrange(10000)] for a in names]


def shrink(actions, kind):
    """The shortest list found that still goes wrong in the same way."""
    end, size = time.time() + SHRINK_SECONDS, len(actions) // 2
    while size and time.time() < end:
        i = 0
        while i < len(actions) and time.time() < end:
            shorter = actions[:i] + actions[i + size:]
            bad = play(shorter)
            if bad and bad[0] == kind:
                actions = shorter
            else:
                i += size
        size //= 2
    return actions


# ---------------------------------------------------------------- tests

# Faults found by this file and not fixed yet: (issue, list). When one stops failing, take it out here and
# add its list to FIXED, which has to pass.
KNOWN = []
FIXED = [
    # D78: a branch below the saved step, then the session is interrupted
    [["stroke", 0], ["stroke", 3], ["save", 0], ["undo", 0], ["stroke", 6], ["reopen", 0]],
]


def test_kept_lists():
    for actions in FIXED:
        assert play(actions) is None, (actions, play(actions))


def test_known_faults_still_fail():
    for issue, actions in KNOWN:
        bad = play(actions)
        assert bad, f"{issue} no longer fails: move its list to FIXED"
        print(f"KNOWN {issue}: {bad[1]}")


def test_random_sessions():
    known = {play(actions)[0] for _issue, actions in KNOWN}
    found, seed, t0 = collections.OrderedDict(), SEED, time.time()
    seen = collections.Counter()
    while seed - SEED < COUNT if COUNT else time.time() - t0 < SECONDS:
        actions = session(seed)
        print(f"seed {seed}", flush=True)       # after a crash of Blender the last one is the seed
        bad = play(copy.deepcopy(actions))
        if bad and bad[0] in known:
            seen[bad[0]] += 1
        elif bad:
            seen[bad[0]] += 1
            if bad[0] not in found:
                short = shrink(actions, bad[0])
                found[bad[0]] = (seed, short, (play(short) or bad)[1])
        seed += 1
    print(f"{seed - SEED} sessions of {LENGTH} actions in {time.time() - t0:.0f} s, {sum(seen.values())} failed "
          f"({len(found)} new kinds), {OPEN_ENDS[0]} open ends")
    for kind, (s, short, text) in found.items():
        print(f"SHORT seed {s}, {seen[kind]} times: {text}\n  HINDSIGHT_STATEFUL_REPLAY='{json.dumps(short)}'")
    assert not found, f"{len(found)} kinds of failure, the shortest lists are above"


def test_replay():
    bad = play(json.loads(REPLAY))
    assert bad is None, bad[1]


if REPLAY:
    R.run(test_replay)
else:
    R.run(test_kept_lists)
    R.run(test_known_faults_still_fail)
    R.run(test_random_sessions)
R.finish()
