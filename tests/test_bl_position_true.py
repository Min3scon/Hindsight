"""#467, #380: after any mix of Ctrl+Z, Ctrl+Shift+Z, Undo History and slider jumps, the position is the step whose state
is on screen, or the panel says the scene changed since; and a change made where no step fits cuts none.

Blender's own undo does the work (ed.undo and ed.redo run with -b too), in a window's order: the operator, Blender's
push, Hindsight's timer. Undo History over n steps is n undos with the handler called once, as Blender does it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import random

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context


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
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Add")
        datarec.finish_operation("Add")
        self.learn()

    def close(self):
        datarec.push_undo = self.orig
        datarec.PUSH_IN_BACKGROUND[0] = False

    def look(self, name):
        ob = bpy.data.objects.get(name)
        if ob is None:
            return None
        co = np.empty(len(ob.data.vertices) * 3, np.float32)
        ob.data.vertices.foreach_get("co", co)
        return tuple(round(x, 3) for v in (ob.location, ob.rotation_euler, ob.scale, co[:6]) for x in v)

    def hist(self, name):
        ob = bpy.data.objects.get(name)
        return None if ob is None else runtime.history_of(ob)

    def learn(self):
        for name in self.names:
            h = self.hist(name)
            if h is not None:
                self.truth.setdefault((name, h._id(h.cursor)), self.look(name))

    def on_screen(self, name):
        """the positions that look like what is on screen"""
        h = self.hist(name)
        return [p for p in range(len(h.entries) + 1) if self.truth.get((name, h._id(p))) == self.look(name)]

    def check(self, what):
        for name in self.names:
            h = self.hist(name)
            if h is None or self.look(name) is None:
                self.log.append((what, name, "gone"))
                continue
            fit, away = self.on_screen(name), bool(h.loose)
            self.log.append((what, name, f"{h.cursor}/{len(h.entries)}", "screen", fit, "changed since" if away else ""))
            assert h.cursor in fit and not away or not fit and away, \
                f"{name} is at {h.cursor} of {len(h.entries)}, on screen is {fit}, changed since: {away}\n" + \
                "\n".join(map(str, self.log[-30:]))

    def change(self, kind, name=None):
        name = name or self.names[0]
        ob = bpy.data.objects.get(name)
        if ob is None:
            return
        h, self.n = self.hist(name), self.n + 1
        old, cur = ([], 0) if h is None else ([e.seq for e in h.entries], h.cursor)
        fit = self.on_screen(name) if h is not None else [0]
        if kind == "mesh":
            co = np.empty(len(ob.data.vertices) * 3, np.float32)
            ob.data.vertices.foreach_get("co", co)
            ob.data.vertices.foreach_set("co", co + np.float32(0.1 * self.n))
            ob.data.update()
        else:
            v = getattr(ob, kind)
            v[self.n % 3] += 0.1 * self.n
        C.view_layer.update()
        bpy.ops.ed.undo_push(message=kind)
        datarec.finish_operation(kind)
        h = self.hist(name)
        now = [e.seq for e in h.entries]
        self.log.append(("change " + kind, name, f"{cur}/{len(old)} -> {h.cursor}/{len(now)}"))
        kept = old if not fit else old[:max(fit)] if cur not in fit else old[:cur]
        assert now[:-1] == kept and h.cursor == len(now), \
            f"{name}: {len(old)} steps, on screen was {fit}, now {len(now)}\n" + "\n".join(map(str, self.log[-30:]))
        self.learn()
        self.check("after it")

    def jump(self, share, drag=False):
        """the slider, dragged or clicked, to a share of its length"""
        ob = bpy.data.objects.get(self.names[0])
        if ob is None:
            return
        C.view_layer.objects.active = ob
        go = runtime.global_goto if self.everywhere else runtime.goto
        size = len(runtime._groups(runtime._visible_uids())) if self.everywhere else len(self.hist(self.names[0]).entries)
        pos = round(share * size)
        if drag:
            runtime.begin_drag()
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
                run()
            except RuntimeError:            # nothing left to undo or redo
                pass
            finally:
                posts.extend(quiet)
            if not quiet:
                self.check(way)
                runtime._tick_once()
                self.check(way + ", Hindsight's timer")

    def every_position(self):
        """All that was recorded can still be reached, and looks as it did."""
        for name in self.names:
            h = self.hist(name)
            if h is None or self.look(name) is None:
                continue
            C.view_layer.objects.active = bpy.data.objects[name]
            for p in [*range(len(h.entries) + 1), *range(len(h.entries), -1, -2)]:
                runtime.goto(C, p)
                assert self.look(name) == self.truth[(name, h._id(p))], \
                    (name, p, len(h.entries), self.look(name), self.truth[(name, h._id(p))], self.log[-12:])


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


def test_the_recipe_with_values():
    recipe(("location", "rotation_euler", "scale", "location", "location", "rotation_euler"))


def test_the_recipe_with_meshes():
    recipe(("mesh", "location", "mesh", "mesh", "mesh", "mesh"))


def test_the_recipe_in_the_global_history():
    recipe(KINDS + ("location", "mesh"), names=("Ball", "Cube"), everywhere=True)


def test_undos_past_a_jump_whose_steps_were_cut():
    for kinds in (("location", "scale", "rotation_euler", "location"), ("mesh",) * 4):
        d = Desk()
        try:
            for k in kinds:
                d.change(k)
            d.jump(0)
            d.change("scale")
            d.change("mesh")
            d.native("undo", 4)
            d.change("location")
            d.every_position()
        finally:
            d.close()


def test_undo_history_over_several_steps():
    for kinds in (KINDS[:3], ("mesh",) * 3):
        d = Desk()
        try:
            for k in kinds:
                d.change(k)
            d.native("undo", 2, at_once=True)
            d.jump(1.0)
            d.every_position()
        finally:
            d.close()


def walk(seed, **kw):
    r, d = random.Random(seed), Desk(**kw)
    try:
        for _ in range(45):
            x = r.random()
            if x < 0.4:
                d.change(r.choice(KINDS), r.choice(d.names))
            elif x < 0.55:
                d.jump(r.random(), drag=r.random() < 0.5)
            else:
                d.native(r.choice(("undo", "undo", "redo")), r.randint(1, 6), at_once=r.random() < 0.4)
        d.every_position()
    except AssertionError as e:
        raise AssertionError(f"seed {seed} {kw}: {e}") from None
    finally:
        d.close()


def test_any_mix_on_one_object():
    for seed in range(8):
        walk(seed)


def test_any_mix_in_the_global_history():
    for seed in range(8):
        walk(seed, names=("Ball", "Cube"), everywhere=True)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    H.finish()
