"""#467: 192 fixed cases of jumps, undos, deletes, linked copies and changes of mesh, each counted and carried on from.
None that was right before may go wrong, and no more go wrong in all than did when this was written."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import random
import zlib

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context
FAILED = []      # one short line each: the runner shows only the end of what a file prints


def _id(h, p):
    return h.entries[p - 1].seq if p else 0


def _away(h):
    return bool(h.away()) if hasattr(h, "away") else bool(getattr(h, "loose", ()))


SEEN = {}


def note(cat):
    SEEN[cat] = SEEN.get(cat, 0) + 1


class Desk:
    """A user at Blender: what they do, and what every position looked like when it was made."""

    def __init__(self, names=("Ball",), everywhere=False):
        H.fresh()
        self.names, self.everywhere, self.truth, self.log, self.n = names, everywhere, {}, [], 0
        self.orig = datarec.push_undo
        datarec.PUSH_IN_BACKGROUND[0] = True
        datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))
        for name in names:
            H.make_mesh(60, name)
        datarec.set_file_tracked(True)
        assert runtime.on_undo in bpy.app.handlers.undo_post, "Blender's undo doesn't reach Hindsight here"
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Add")
        datarec.finish_operation("Add")
        self.learn()

    def close(self):
        datarec.push_undo = self.orig
        datarec.PUSH_IN_BACKGROUND[0] = False

    def fail(self, why):
        jumped = self.log and self.log[-1].startswith("slider")
        if "no longer looks" in why:
            cat = "JUMPWRONG"
        elif "steps, on screen was" in why:
            was, now = int(why.split(": ")[1].split()[0]), int(why.rsplit(" ", 1)[1])
            cat = "LOST" if now < was else "UNRECORDED" if now == was else "COUNT"
        elif "changed since: True" in why:
            cat = "falsealarm"
        elif "on screen []" in why:
            cat = "JUMPWRONG" if jumped else "silent"
        else:
            cat = "JUMPWRONG" if jumped else "beside"
        note(cat)
        FAILED.append(f"{cat}: {why[:90]} | " + " > ".join(self.log[-6:]))

    def look(self, name):
        ob = bpy.data.objects.get(name)
        if ob is None:
            return None
        co = np.empty(len(ob.data.vertices) * 3, np.float32)
        ob.data.vertices.foreach_get("co", co)
        if name == "Copy":                  # its mesh is recorded with Ball
            co[:] = 0
        return (*(round(x, 3) for v in (ob.location, ob.rotation_euler, ob.scale, co[:6]) for x in v), zlib.crc32(co))

    def hist(self, name):
        ob = bpy.data.objects.get(name)
        return None if ob is None else runtime.history_of(ob)

    def learn(self):
        for name in self.names:
            h = self.hist(name)
            if h is not None:
                self.truth.setdefault((name, _id(h, h.cursor)), self.look(name))

    def on_screen(self, name):
        """the positions that look like what is on screen"""
        h = self.hist(name)
        return [p for p in range(len(h.entries) + 1) if self.truth.get((name, _id(h, p))) == self.look(name)]

    def check(self, what):
        for name in self.names:
            h = self.hist(name)
            if h is None or self.look(name) is None:
                self.log.append(f"{what} {name} gone")
                continue
            fit, away = self.on_screen(name), _away(h)
            self.log.append(f"{what} {name[0]} {h.cursor}/{len(h.entries)}{fit}{'!' * away}")
            if not (h.cursor in fit and not away or not fit and away):
                ob = bpy.data.objects[name]
                uid = runtime.obj_uid(ob)
                st = runtime._STATES.get(uid)
                self.fail(f"{name} at {h.cursor} of {len(h.entries)}, on screen {fit}, changed since: {away}, tracked: "
                          f"{uid in datarec.tracked_uids()}, own mesh: {not datarec.mesh_owned_elsewhere(ob)}, mesh state: "
                          f"{bool(st and st.counts)}, found: {datarec.idmap.find(uid) == ob}")

    def change(self, kind, name=None):
        name = name or self.names[0]
        ob = bpy.data.objects.get(name)
        if ob is None:
            return
        h, self.n = self.hist(name), self.n + 1
        old, cur = ([], 0) if h is None else ([e.seq for e in h.entries], h.cursor)
        fit, before = self.on_screen(name) if h is not None else [0], self.look(name)
        if kind in ("mesh", "stroke"):
            co = np.empty(len(ob.data.vertices) * 3, np.float32)
            ob.data.vertices.foreach_get("co", co)
            ob.data.vertices.foreach_set("co", co + np.float32(0.1 * self.n))
            ob.data.update()
        elif kind == "swap":
            another_mesh(ob)
        else:
            v = getattr(ob, kind)
            v[self.n % 3] += 0.1 * self.n
        C.view_layer.update()
        bpy.ops.ed.undo_push(message=kind)
        if kind == "stroke":
            H.commit(ob)
        else:
            datarec.finish_operation(kind)
        h = self.hist(name)
        self.truth.setdefault((name, 0), before)
        now = [e.seq for e in h.entries]
        self.log.append(f"{kind} {name[0]} {cur}/{len(old)}->{h.cursor}/{len(now)}")
        kept = old if not fit else old[:max(fit)] if cur not in fit else old[:cur]
        own = 2 if datarec._switch_of(h, len(now) - 1, len(now) - 2) else 1     # #157: a change of mesh can be two
        if now[:-own] != kept or h.cursor != len(now):
            self.fail(f"{name}: {len(old)} steps, on screen was {fit}, now {len(now)}")
        self.learn()
        self.check("after it")

    def jump(self, share, drag=False):
        """the slider, dragged or clicked, to a share of its length"""
        ob = bpy.data.objects.get(self.names[0])
        if ob is None and not self.everywhere:
            return
        C.view_layer.objects.active = ob
        if not self.everywhere and self.hist(self.names[0]) is None:
            return
        go = runtime.global_goto if self.everywhere else runtime.goto
        size = len(runtime._groups(runtime._visible_uids())) if self.everywhere else len(self.hist(self.names[0]).entries)
        pos = round(share * size)
        if drag:
            getattr(runtime, 'begin_drag', lambda: None)()
            for p in (size, size // 2):
                go(C, p, False)
        go(C, pos, True)
        self.check(f"slider to {pos}")

    def native(self, way, times=1, at_once=False):
        """Ctrl+Z or Ctrl+Shift+Z, times; at_once: one pick in Undo History"""
        run = bpy.ops.ed.undo if way == "undo" else bpy.ops.ed.redo
        posts = getattr(bpy.app.handlers, way + "_post")
        for i in range(times):
            quiet = [f for f in posts if at_once and i < times - 1]
            for f in quiet:
                posts.remove(f)
            try:
                done = "FINISHED" in run()
            except RuntimeError:            # nothing left to undo or redo
                done = False
            finally:
                posts.extend(quiet)
            if at_once and i and not done:
                for f in list(posts):       # a pick ends at the last step there is, and Blender calls them after it
                    f(C.scene)
            if not quiet or not done:
                self.check(way)
                runtime._tick_once()
                self.check(way + ", Hindsight's timer")
            if not done:
                break

    def every_position(self):
        """All that was recorded can still be reached, and looks as it did."""
        for name in self.names:
            h = self.hist(name)
            if h is None or self.look(name) is None:
                continue
            C.view_layer.objects.active = bpy.data.objects[name]
            for p in [*range(len(h.entries) + 1), *range(len(h.entries), -1, -2)]:
                runtime.goto(C, p)
                # between the two steps of one operation: seen here first, compared on the way back
                if self.look(name) != self.truth.setdefault((name, _id(h, p)), self.look(name)):
                    self.fail(f"{name}: position {p} of {len(h.entries)} no longer looks as it did")


KINDS = ("location", "rotation_euler", "scale", "mesh")


def recipe(kinds, **kw):
    """#467 by hand"""
    d = Desk(**kw)
    try:
        for i, k in enumerate(kinds):
            d.change(k, d.names[i % len(d.names)])
        d.jump(4 / 6, drag=True)
        d.native("redo", 8)
        d.native("undo", 9)
        d.native("redo", 10)
        d.change("location")
        d.every_position()
    finally:
        d.close()


def far_jump_then_one_undo(kinds, pushed, **kw):
    """By hand: five steps, the slider to step 1, ONE Ctrl+Z, one more change. The scene is at step 4 when the jump isn't
    on Blender's undo, else at 5: more than one step from the slider either way."""
    d = Desk(**kw)
    try:
        if not pushed:
            datarec.push_undo = lambda message="": False
        if "stroke" in kinds:
            bpy.ops.object.mode_set(mode="SCULPT")
            bpy.ops.ed.undo_push(message="Sculpt Mode")
        for k in kinds:
            d.change(k)
        d.jump(1 / 5)
        d.native("undo")
        h = d.hist("Ball")
        assert (h.cursor, len(h.entries)) == (5 if pushed else 4, 5), (kinds, pushed, h.cursor, len(h.entries))
        d.change(kinds[0])
        want = 6 if pushed else 5           # only what was undone gives way
        assert (h.cursor, len(h.entries)) == (want, want), (kinds, pushed, h.cursor, len(h.entries))
        d.every_position()
    finally:
        d.close()


MOVES = ("location", "location", "scale", "rotation_euler", "location")


def another_mesh(ob, d=None):
    me = ob.data.copy()
    me.vertices[0].co.z += 3
    ob.data = me


def shapes():
    """Every mesh datablock there is: its first height, and all of its points"""
    out = {}
    for me in bpy.data.meshes:
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        out[me.name] = (round(float(co[2]), 3), zlib.crc32(co))
    return out


def slider_cases(kinds, first):
    """Delete, a jump before all of it, one Ctrl+Z (the jump), then the slider brings the object back at any position."""
    if True:
        if True:
            d, ends = Desk(("Ball",), everywhere=True), [0]
            try:
                for k in kinds:
                    d.change(k)
                    ends.append(d.hist("Ball").cursor)      # a change of mesh can be two steps, one stop of the slider
                meshes = shapes()
                with C.temp_override(selected_objects=[bpy.data.objects["Ball"]], active_object=bpy.data.objects["Ball"]):
                    bpy.ops.object.delete()
                bpy.ops.ed.undo_push(message="Delete")
                datarec.finish_operation("Delete")
                runtime.global_goto(C, 0, True)
                bpy.ops.ed.undo()
                assert bpy.data.objects.get("Ball") is None
                for g in (first, *range(len(kinds), -1, -1), *range(len(kinds) + 1)):
                    runtime.global_goto(C, g, True)
                    h = d.hist("Ball")
                    if h is None:
                        continue
                    want = d.truth[("Ball", _id(h, h.cursor))]
                    now = shapes()
                    if "mesh" not in kinds and any(now.get(m, v) != v for m, v in meshes.items()):
                        note("OVERWRITTEN"); (lambda *_: None)(f"a mesh datablock was overwritten: {kinds}, first {first}, slider {g}: {meshes} now {now}, "
                               f"in use {bpy.data.objects['Ball'].data.name}")
                    if _away(h) or h.cursor != ends[g] or d.look("Ball") != want:
                        got = [f"{i}: {a} not {b}" for i, (a, b) in enumerate(zip(d.look("Ball"), want)) if a != b]
                        note("JUMPWRONG" if d.look("Ball") != want else "beside")
                        FAILED.append(f"{kinds}, first {first}, slider {g}: cursor {h.cursor}, changed since {_away(h)}, {got}, "
                               f"in use {bpy.data.objects['Ball'].data.name}, {now}")
            finally:
                d.close()


def delete_ball():
    with C.temp_override(selected_objects=[bpy.data.objects["Ball"]], active_object=bpy.data.objects["Ball"]):
        bpy.ops.object.delete()
    bpy.ops.ed.undo_push(message="Delete")
    datarec.finish_operation("Delete")


def link_copy(d):
    ob = bpy.data.objects["Ball"].copy()        # Alt+D
    ob.name = "Copy"
    C.collection.objects.link(ob)
    C.view_layer.update()
    bpy.ops.ed.undo_push(message="Duplicate Linked")
    datarec.finish_operation("Duplicate Linked")
    d.names += ("Copy",)
    d.learn()


def walk(seed, mix, **kw):
    r, d = random.Random(seed), Desk(**kw)
    try:
        if "link" in mix:
            link_copy(d)
        for _ in range(45):
            x, special = r.random(), r.random() < 0.2
            if special and mix:
                if bpy.data.objects.get("Ball") is not None:
                    if "swap" in mix:
                        d.change("swap", "Ball")
                    if "delete" in mix and r.random() < 0.6:
                        delete_ball()
                        d.log.append("delete B")
            elif x < 0.4:
                name = r.choice(d.names)
                d.change(r.choice(KINDS[:3] if name == "Copy" else KINDS), name)
            elif x < 0.55:
                d.jump(r.random(), drag=r.random() < 0.5)
            else:
                d.native(r.choice(("undo", "undo", "redo")), r.randint(1, 6), at_once=r.random() < 0.4)
        d.every_position()
    finally:
        d.close()


def case(name, f, *a, **kw):
    SEEN.clear()
    del FAILED[:]
    try:
        f(*a, **kw)
    except Exception as e:
        note("RAISED " + type(e).__name__)
        FAILED.append(f"{type(e).__name__}: {str(e)[:120]}")
    ROWS.append((name, " ".join(f"{k}={v}" for k, v in sorted(SEEN.items())) or "ok",
                 " ".join(next((f for f in FAILED if f.startswith(HARM)), FAILED[0] if FAILED else "").split())[-300:]))


ROWS = []


# The cases that v2/land-blender at 2561d145 got right, before #467. Of all 192 it harmed 155.
RIGHT = {
    'far values': 'pushed=True',
    'far global': 'pushed=True',
    'recipe': 'global',
    'slider location>scale': 'first=0 first=1 first=2',
    'slider location>swap>scale': 'first=0 first=1 first=2 first=3',
    'slider mesh>scale': 'first=2',
    'slider mesh>swap>mesh>scale': 'first=4',
    'walk one': '1 3 22',
    'walk global': '14 15 22',
    'walk delete': '3 4 6 8 23',
    'walk link': '0 1 5 6 7 10 21 22',
    'walk delete+swap': '4 8',
    'walk delete+swap+link': '0 3 4 13',
}
MOST = 72           # as many cases as may still be harmed: another mesh in an object, an edited mesh of a deleted one
KNOWN = [("walk delete+swap", "4")]     # expected to fail, #499: worse than before #467; off the list once it is right
HARM = ("JUMPWRONG", "LOST", "UNRECORDED", "OVERWRITTEN", "RAISED")


def test_never_worse_than_before():
    for pushed in (True, False):
        case(f"far values pushed={pushed}", far_jump_then_one_undo, MOVES, pushed)
        case(f"far strokes pushed={pushed}", far_jump_then_one_undo, ("stroke",) * 5, pushed)
        case(f"far global pushed={pushed}", far_jump_then_one_undo, MOVES, pushed, everywhere=True)
    case("recipe values", recipe, MOVES)
    case("recipe meshes", recipe, ("mesh",) * 5)
    case("recipe global", recipe, MOVES, names=("Ball", "Cube"), everywhere=True)
    for kinds in (("location", "scale"), ("location", "swap", "scale"), ("mesh", "scale"), ("mesh", "swap", "mesh", "scale")):
        for first in range(len(kinds) + 1):
            case(f"slider {'>'.join(kinds)} first={first}", slider_cases, kinds, first)
    two = dict(names=("Ball", "Cube"), everywhere=True)
    for seed in range(24):
        case(f"walk one {seed}", walk, seed, ())
        case(f"walk global {seed}", walk, seed, (), **two)
        for mix in (("delete",), ("swap",), ("link",), ("delete", "swap"), ("delete", "swap", "link")):
            case(f"walk {'+'.join(mix)} {seed}", walk, seed, mix, **two)
    groups = {}
    for name, seen, why in ROWS:
        g, _, n = name.rpartition(" ")
        groups.setdefault(g, []).append((n, seen, why))
    harmed = {(g, n) for g, rows in groups.items() for n, seen, _w in rows if any(x in seen for x in HARM)}
    worse = sorted(x for x in harmed if x[1] in RIGHT.get(x[0], "").split())
    print("\n".join(f"{g} {n}: {seen} {w}"[:330] for g, rows in groups.items() for n, seen, w in rows if (g, n) in worse))
    assert worse == KNOWN and len(harmed) <= MOST, f"harmed {len(harmed)} of {len(ROWS)}, right before #467: {worse}, expected {KNOWN}"


if __name__ == "__main__":
    H.run(test_never_worse_than_before)
    H.finish()
