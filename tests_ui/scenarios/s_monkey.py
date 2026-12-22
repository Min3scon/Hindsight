"""Monkey: random real use of Blender with Hindsight in a real window, checked every 20 actions.

tools/ci/monkey.py makes the list of actions from a seed, runs this scenario on it and shrinks a list that
fails. Each action is [name, number]; the number seeds the action's own choices, so a shorter list still means
the same thing. Run by hand:
  python tools/ci/monkey.py --blender 5.2 --seeds 1-3

Always true (check): no exception in the log; nothing changed without a step (a visit to step 0 and back adds no
step and changes nothing, on the object's and on the global timeline); steps are only dropped after the current
one, by a new change (or by Delete earlier steps); Blender's undo and redo still work.

args: actions (JSON file), out (folder for the .blend), minutes (long run: watch memory, files, threads, timers).
"""
import gc
import json
import os
import random
import sys
import time

import bpy

import common as C

EVERY = 20
OFF = bool(os.environ.get("MONKEY_OFF"))   # the control: Hindsight not registered, only Blender and this driver
OURS = {"jump", "steps", "settings", "scope", "pause", "delete_past", "movie", "bring_back"}
STATE = {"drop_ok": False, "movies": 0, "diag": bool(os.environ.get("MONKEY_DIAG"))}


# ------------------------------------------------------------------------------------ small helpers
def rt():
    return C.mod("runtime")


def objects(kind=None):
    return sorted(o.name for o in bpy.context.scene.objects if kind is None or o.type == kind)


def push(label):
    """A click in Blender's own interface ends with an undo step; an operator run from Python doesn't."""
    bpy.ops.ed.undo_push(message=label)


def object_mode(d):
    ob = bpy.context.view_layer.objects.active
    if ob is not None and ob.mode != "OBJECT":
        with d.override():
            bpy.ops.object.mode_set(mode="OBJECT")
            push("Object Mode")


def lengths():
    """{object name: (steps, current position)} of every object in the scene."""
    out = {}
    if OFF:
        return out
    for ob in bpy.context.scene.objects:
        h = rt().history_of(ob)
        if h is not None:
            out[ob.name] = (h.uid, len(h.entries), h.cursor)
    return out


def scene_state():
    from tests import oracle as O
    out = {"__scene__": O.scene_state()}
    for ob in bpy.context.scene.objects:
        out[ob.name] = O.object_state(ob)
    return out


def dump(d, title):
    """What Blender's undo stack and every history hold now."""
    bpy.context.window_manager.print_undo_steps()
    for h in list(rt().reg().histories.values()):
        d.log("DUMP", title, h.uid[:4], h.cursor, "of", len(h.entries),
              [(str(e.target)[:4], str(e.meta)[:110]) for e in h.entries[-4:]])


def trace(d):
    """Says who records a step, what is in it, and which later steps it throws away."""
    import importlib, traceback
    cls = importlib.import_module(C.PKG + ".core.history").History
    old = cls.push

    def push(self, step):
        at, n = self.cursor, len(self.entries)
        what = [(r.adapter, str(r.target)[:4], str(r.changes)[:260]) for r in step.records][:4]
        d.log("PUSH", self.uid[:4], f"at {at} of {n}", "LOSES" if at < n else "", step.label, step.mode, step.kind,
              [(x.key, len(x.idx)) for x in step.deltas][:6], str(what)[:700])
        if at < n:
            d.log("STACK", " < ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_stack(limit=14)[:-1])))
        return old(self, step)
    cls.push = push


def a_novisit(d, R):
    STATE["novisit"] = True


def diff(a, b):
    from tests import oracle as O
    return [str(x)[:200] for x in O.diff(a, b)[:4]]


# ------------------------------------------------------------------------------------ the actions
def a_object(d, R):
    from tests import t1_ops as T
    object_mode(d)
    n = R.choice(objects())
    others = [m for m in objects() if m != n]
    ops = [T.translate(n, (R.uniform(-1, 1), R.uniform(-1, 1), 0)), T.rotate(n, R.uniform(-1, 1), R.choice("XYZ")),
           T.resize(n, R.uniform(0.5, 1.5)), T.unparent(n, R.choice(["CLEAR", "CLEAR_KEEP_TRANSFORM"])),
           T.add_constraint(n, R.choice(["COPY_ROTATION", "LIMIT_LOCATION", "DAMPED_TRACK"])),
           T.move_to_collection(n, "Props", new="Props" not in bpy.data.collections)]
    if others:
        ops.append(T.parent(n, R.choice(others), R.random() < 0.5))
    if bpy.data.objects[n].constraints:
        ops.append(T.delete_constraint(n, 0))
    if bpy.data.objects[n].type == "MESH":
        ops += [T.shade(n, R.random() < 0.5), T.origin_to_geometry(n)]
        if bpy.data.objects[n].data.users == 1:
            ops.append(T.apply_transform(n, R.choice(["location", "rotation", "scale"])))
    op = R.choice(ops)
    d.log("   ", op.label)
    with d.override():
        op.run()
        push(op.label)


def a_modifier(d, R):
    from tests import t1_ops as T
    object_mode(d)
    n = R.choice(objects("MESH"))
    ob = bpy.data.objects[n]
    with d.override():
        T.select(n)
        if ob.modifiers and R.random() < 0.5:
            how = R.choice([bpy.ops.object.modifier_remove, bpy.ops.object.modifier_apply])
            d.log("   ", n, how.idname_py(), ob.modifiers[0].type)
            how(modifier=ob.modifiers[0].name)
        else:
            kind = R.choice(["BEVEL", "ARRAY", "SOLIDIFY", "MIRROR"])
            d.log("   ", n, "add", kind)
            bpy.ops.object.modifier_add(type=kind)
        push("Modifier")


def a_add(d, R):
    from tests import t1_ops as T
    object_mode(d)
    with d.override():
        if len(objects()) > 14 or R.random() < 0.35:
            n = R.choice(objects())
            linked = R.random() < 0.3
            d.log("    duplicate", n, "linked" if linked else "")
            if len(objects()) <= 14:
                T.duplicate(n, linked).run()
        else:
            T.add_primitive(R.choice(T.PRIMITIVES), (R.uniform(-6, 6), -6, 0)).run()
        push("Add")


def a_delete(d, R):
    from tests import t1_ops as T
    object_mode(d)
    names = objects()
    if len(names) < 4:
        return
    n = R.choice(names)
    d.log("    delete", n)
    with d.override():
        T.delete([n]).run()
        push("Delete")


def a_bring_back(d, R):
    object_mode(d)
    here = {v[0] for v in lengths().values()}
    gone = sorted(h.uid for h in rt().reg().histories.values() if h.uid not in here)
    if gone:
        with d.override():
            bpy.ops.hindsight.bring_back(uid=R.choice(gone))
            push("Bring Back")


def a_edit(d, R):
    from tests import t1_ops as T
    object_mode(d)
    n = R.choice([m for m in objects("MESH") if len(bpy.data.objects[m].data.vertices)])
    # those two assert the test scene's untouched grid
    ops = [o for o in T.edit_ops(n, R.randrange(1000)) if "outer rows" not in o.label and "outline" not in o.label]
    for op in R.sample(ops, R.randint(1, 3)):
        d.log("   ", op.label)
        with d.override():
            op.run()
            push(op.label)
        yield 0.3


def a_mode(d, R):
    from tests import t1_ops as T
    object_mode(d)
    n = R.choice(objects("MESH"))
    mode = R.choice(["OBJECT", "EDIT", "SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT"])
    d.log("   ", n, mode)
    with d.override():
        T.select(n)
        bpy.ops.object.mode_set(mode=mode)
        push(mode)


def a_stroke(d, R):
    from tests import t1_ops as T
    ob = bpy.context.view_layer.objects.active
    if ob is None or ob.mode not in ("SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT") or R.random() < 0.3:
        object_mode(d)
        n = R.choice([m for m in objects("MESH") if len(bpy.data.objects[m].data.polygons)])
        mode = R.choice(["SCULPT", "SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT"])
        with d.override():
            T.select(n)
            bpy.ops.object.mode_set(mode=mode)
            push(mode)
        C.frame_view(d)
        yield 0.3
    ob = bpy.context.view_layer.objects.active
    for _ in range(R.randint(1, 3)):
        d.log("    stroke on", ob.name, ob.mode)
        yield from C.real_stroke(d, R.randrange(5))


def a_select(d, R):
    from tests import t1_ops as T
    object_mode(d)
    names = R.sample(objects(), min(len(objects()), R.randint(1, 3)))
    with d.override():
        T.select(*names)
        push("Select")


def a_jump(d, R):
    sp = bpy.context.scene.hindsight
    sp.use_global = R.random() < 0.4
    i = C.info(d)
    if not i or not i["len"]:
        return
    pos = R.choice([0, i["len"], R.randint(0, i["len"])])
    how = R.choice(["slider", "goto"])
    d.log("   ", how, "global" if sp.use_global else "object", i["pos"], "->", pos, "of", i["len"])
    if how == "slider" and C.slider_layout(d):
        yield from C.drag_slider_to(d, pos)
    else:
        with d.override():
            bpy.ops.hindsight.goto(position=pos)
    yield 0.2
    if R.random() < 0.7:                    # most people go back to the end before they carry on
        i = C.info(d)
        with d.override():
            bpy.ops.hindsight.goto(position=i["len"])
    sp.use_global = False


def a_steps(d, R):
    for _ in range(R.randint(1, 5)):
        op = R.choice([bpy.ops.hindsight.step_back, bpy.ops.hindsight.step_forward])
        with d.override():
            if op.poll():
                op()
        yield 0.05


def a_undo(d, R):
    win, area, reg, ui, space = d.view3d()
    at = {"x": reg.x + reg.width // 2, "y": reg.y + reg.height // 2}
    back, forth = R.randint(1, 6), R.randint(0, 6)
    d.log("    Ctrl+Z x", back, "Ctrl+Shift+Z x", forth)
    for _ in range(back):
        d.key("Z", ctrl=True, **at)
        yield R.choice([0.03, 0.2])
    for _ in range(forth):
        d.key("Z", ctrl=True, shift=True, **at)
        yield R.choice([0.03, 0.2])


def a_settings(d, R):
    p = C.mod("prefs").get_prefs()
    name = R.choice(["record_texture_painting", "record_multires", "record_dyntopo", "scrub_show_counter",
                     "raw_steps", "memory_limit_mb", "compression", "edit_steps_max"])
    prop = p.bl_rna.properties[name]
    if prop.type == "BOOLEAN":
        value = not getattr(p, name)
    elif prop.type == "ENUM":
        value = R.choice([e.identifier for e in prop.enum_items] or [getattr(p, name)])
    else:
        value = R.choice([prop.hard_min, prop.default])
    d.log("   ", name, "=", value)
    setattr(p, name, value)


def a_scope(d, R):
    p = C.mod("prefs").get_prefs()
    p.record_scope = R.choice([e.identifier for e in p.bl_rna.properties["record_scope"].enum_items])
    d.log("    record_scope =", p.record_scope)


def a_pause(d, R):
    with d.override():
        for op in (bpy.ops.hindsight.turn_off, bpy.ops.hindsight.turn_on):
            if op.poll():
                d.log("   ", op.idname_py())
                op()
                break


def a_delete_past(d, R):
    with d.override():
        if bpy.ops.hindsight.delete_past.poll():
            STATE["drop_ok"] = True
            bpy.ops.hindsight.delete_past()


def a_movie(d, R):
    if STATE["movies"] >= 1:                # more than one is known: #324, #325
        return
    STATE["movies"] += 1
    object_mode(d)
    sh = bpy.context.scene.hindsight
    sh.use_global = True
    i = C.info(d)
    if not i or not i["len"]:
        sh.use_global = False
        return
    sh.movie_mode = True
    yield 1.0
    sh.movie_step = R.randint(0, i["len"])
    yield 0.6
    sh.movie_mode = False
    yield 0.6
    sh.use_global = False


def blend(d):
    return os.path.join(d.args["out"], "monkey.blend")


def a_save(d, R):
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=blend(d))


def a_reopen(d, R):
    object_mode(d)
    yield 0.6
    a_save(d, R)
    was, steps = scene_state(), lengths()
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=blend(d))
    yield 1.5
    now, after = scene_state(), lengths()
    if was != now:
        raise Broken("reopening changed the scene", diff(was, now))
    lost = {n: (v, after.get(n)) for n, v in steps.items() if after.get(n, (0, 0, 0))[1] < v[1]}
    if lost:
        raise Broken("reopening lost steps", lost)


# ------------------------------------------------------------------------------------ the checks
class Broken(Exception):
    """An invariant does not hold: (which one, detail)."""


def check_log(d, mark):
    text = d.console_since(mark)
    failed = [] if OFF else C.mod("guard").failed()
    if failed:
        raise Broken("a feature failed", [str(x) for x in failed])
    if "Traceback (most recent call last)" in text:
        raise Broken("exception in the log", text[text.index("Traceback (most recent"):][:1500])


def check_all(d, mark):
    d.key("ESC")                            # a dialog left open
    if not OFF:
        C.mod("prefs").get_prefs().record_scope = "EVERYTHING"
    object_mode(d)
    with d.override():
        for ob in () if OFF else bpy.context.scene.objects:
            bpy.context.view_layer.objects.active = ob
            if bpy.ops.hindsight.turn_on.poll():
                bpy.ops.hindsight.turn_on()
    yield 1.5
    check_log(d, mark)
    sp = None if OFF else bpy.context.scene.hindsight
    if STATE.get("diag") and not OFF:
        dump(d, "start")
    for everything in () if OFF or STATE.get("novisit") else (False, True):
        sp.use_global = everything
        i = C.info(d)
        if not i or not i["len"]:
            continue
        what = "global timeline" if everything else "object's timeline"
        if everything:                      # an object stepped back on its own is at no global position
            with d.override():
                bpy.ops.hindsight.goto(position=i["len"])
            yield 0.3
            i = C.info(d)
        was, steps = scene_state(), lengths()
        for pos in (0, i["pos"]):
            with d.override():
                bpy.ops.hindsight.goto(position=pos)
            yield 0.3
            if STATE.get("diag"):
                dump(d, f"{what} at {pos}")
        now, j = scene_state(), C.info(d)
        if j["len"] != i["len"]:
            raise Broken(f"a visit to step 0 changed the number of steps ({what})",
                         {"before": i, "after": j, "steps": (steps, lengths()),
                          "last": C.steps_detail(d)[-2:] if not everything else None})
        if was != now:
            raise Broken(f"step 0 and back changed the scene ({what})", {"at": i, "diff": diff(was, now)})
    if not OFF:
        sp.use_global = False
    check_log(d, mark)
    object_mode(d)                          # a visit may end in Sculpt Mode; a click there adds an undo step
    # Blender's undo and redo of one more change
    from tests import t1_ops as T
    if not objects():                       # undone to before the test scene
        return
    name = objects()[0]
    s0 = scene_state()
    with d.override():
        T.translate(name, (0.25, 0, 0)).run()
        push("Move")
    yield 0.5
    s1 = scene_state()
    if s0 == s1:                            # a constraint or a keyframe holds it: nothing to undo
        return
    win, area, reg, ui, space = d.view3d()
    at = {"x": reg.x + reg.width // 2, "y": reg.y + reg.height // 2}
    for shift, want, what in ((False, s0, "undo"), (True, s1, "redo")):
        d.key("Z", ctrl=True, shift=shift, **at)
        if STATE.get("diag"):
            OFF or dump(d, "before " + what)
        yield 0.6
        got = scene_state()
        if STATE.get("diag"):
            OFF or dump(d, "after " + what)
        if got != want:
            raise Broken(f"Blender's {what} is broken", diff(want, got))
    check_log(d, mark)


def check_steps(before, after):
    """Steps may go only after the current one (a new change drops them, as in Blender's undo)."""
    lost = {n: (v[1:], after[n][1:]) for n, v in before.items()
            if n in after and after[n][0] == v[0] and after[n][1] < v[2]}
    if lost and not STATE["drop_ok"]:
        raise Broken("steps were dropped", {"(steps, position) before and after": lost})
    STATE["drop_ok"] = False


# ------------------------------------------------------------------------------------ long run
def sample():
    gc.collect()
    out = {"steps": sum(len(h.entries) for h in rt().reg().histories.values())}
    if sys.platform == "linux":
        with open("/proc/self/statm", encoding="ascii") as fh:
            out["mb"] = round(int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e6)
        out["files"] = len(os.listdir("/proc/self/fd"))
        out["threads"] = len(os.listdir("/proc/self/task"))
    out["handlers"] = sum(1 for n in dir(bpy.app.handlers) if isinstance(getattr(bpy.app.handlers, n), list)
                          for f in getattr(bpy.app.handlers, n) if C.PKG in getattr(f, "__module__", ""))
    out["timers"] = sum(1 for m, v in list(sys.modules.items()) if m.startswith(C.PKG) and v is not None
                        for f in list(vars(v).values()) if callable(f) and getattr(f, "__module__", "") == m
                        and not isinstance(f, type) and bpy.app.timers.is_registered(f))
    return out


def flat(d, act, R):
    r = globals()["a_" + act](d, R)
    if hasattr(r, "__next__"):
        yield from r


def run(d):
    sys.path.insert(0, d.spec["repo"])
    from tests import t1_ops as T
    with open(d.args["actions"], encoding="utf-8") as fh:
        actions = json.load(fh)
    minutes = float(d.args.get("minutes", 0))
    yield 1.0
    C.dismiss_splash(d)
    if not C.enabled():                      # the run before this one, in the same profile, was a control
        bpy.ops.preferences.addon_enable(module=C.PKG)
    p = C.mod("prefs").get_prefs()
    p.record_scope = "EVERYTHING"
    p.truncation_threshold = 100000         # no dialog: the monkey always answers yes
    with d.override():
        bpy.ops.wm.read_homefile(use_empty=True)
    yield 1.0
    with d.override():
        T.build_scene()
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1.2, location=(0, 5, 0))
        bpy.context.active_object.name = "Blob"
        bpy.ops.view3d.view_all()
        push("Scene")
    if OFF:
        bpy.ops.preferences.addon_disable(module=C.PKG)
        d.check("Hindsight is off", not hasattr(bpy.types.Scene, "hindsight"))
    for name in () if OFF else objects():
        with d.override():
            T.select(name)
            bpy.ops.hindsight.record_everything(on=True)
    with d.override():
        if not OFF:
            bpy.ops.hindsight.record_scene(on=True)
        push("Record")
    if not OFF:
        yield from C.warm_up(d)
    yield 0.5
    if os.environ.get("MONKEY_DIAG"):
        trace(d)
    mark, samples, t0 = d.console_mark(), [], time.time()
    d.note("samples", samples)
    try:
        for k, (act, r) in enumerate(actions, 1):
            if minutes and time.time() - t0 > minutes * 60:
                break
            d.log(f"action {k} {act} {r}")
            d.notes["last"] = k
            before = lengths()
            try:
                if not (OFF and act in OURS):
                    yield from flat(d, act, random.Random(r))
            except (RuntimeError, IndexError, KeyError, *((Broken,) if minutes else ())) as e:   # Blender refused it, or nothing to do it to
                if "Traceback" in str(e) and not minutes:
                    raise Broken("exception in an operator", str(e)[-1500:]) from e
                d.log("    refused:", str(e)[:120])
            yield 0.3
            try:
                check_steps(before, lengths())
                if k % EVERY == 0 or k == len(actions):
                    yield from check_all(d, mark)
            except (Broken, RuntimeError) as e:
                if not minutes:
                    raise
                d.log("BROKEN", str(e.args)[:600])      # a long run looks for growth: the short ones judge these
                mark = d.console_mark()
            if minutes and k % EVERY == 0:
                samples.append(sample())
                d.log("sample", samples[-1])
    except Broken as e:
        d.log("BROKEN", e.args)
        d.check(e.args[0], False, e.args[1])
        return
    d.check("everything holds", True)
