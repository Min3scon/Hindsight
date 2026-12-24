"""Blender's own undo after a jump that removed the object being edited, with real key and mouse events.

Blender's Edit Mode undo steps hold their object by name. A jump that takes the object away without a full undo
step after it leaves a step on Blender's stack that names nothing: the next Ctrl+Z read through a null pointer
(ED_undo_object_editmode_restore_helper) and Blender was gone. Each case is its own run (--arg case=NAME), because a
crash ends Blender: then there is no result.json and the runner says FAIL. There is no case with the global history off:
the slider then has only one object's own steps, and no drag on it takes an object away.

  drag     a linked duplicate, Tab, the slider dragged to the start, Ctrl+Z and Ctrl+Shift+Z in bursts
  both     the same with the original and the duplicate in Edit Mode together
  sculpt   two strokes on the duplicate and a save, then the global history is turned on, then the Tabs: the drawing
           took a mesh of another size, and the two strokes were no longer in the list by their names
           (#513: no step is lost), and the slider gave the two objects each other's name (#500, #590)
  sculpt_cube  the same strokes, but the file's history starts with Blender's own Cube: its first step takes the Cube
           out and puts the sphere in, so at the slider's start there is the Cube and neither of the two objects
  object   Tab out again before the drag
  script   no jump: a script removes the object at the same place (what Blender does without Hindsight)
  random   200 random actions (--arg seed=N); --arg strokes=1: with real strokes, and after every action each mesh
           is compared with the shape it had when the step at the cursor was recorded

--arg plain=1 (random): the control, Hindsight switched off and the drags left out. plain=write: each drag replaced by a
script that takes an object away or adds one and pushes one full undo step, as a jump does.
--arg type=CURVE or ARMATURE: that instead of a mesh. --arg undo=off: Global Undo off in Blender's preferences.
--arg pace=0.35: seconds between two undos (a hand's pace lets the timers run in between).
"""
import importlib
import os
import random

import bmesh

import bpy

import common as C


def _open_saved(d, no_steps=False):
    """A saved file, opened: Blender's undo stack starts clean and full (operators run by a script don't push).
    The save records the change from the Cube to the sphere; no_steps: that step is made and cleared before it."""
    C.fresh_sphere(d, segments=24, rings=12)
    if no_steps:
        yield 1.5
        with d.override():
            bpy.ops.hindsight.reset_all("EXEC_DEFAULT")
    path = os.path.join(d.out, "scene.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)


def _key(d, key, n=1, wait=0.05, **mods):
    win, area, reg, ui, space = d.view3d()
    for _ in range(n):
        d.key(key, x=reg.x + reg.width // 2, y=reg.y + reg.height // 2, **mods)
        yield wait


def _duplicate(d):
    # not by Alt+D: its move went on after Return and took the Tabs, the first stroke or the slider's press
    with d.override():
        bpy.ops.object.duplicate_move_linked("EXEC_DEFAULT", True)
    yield 0.6


def _plain_write():
    with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        obs = list(bpy.context.scene.objects)
        if len(obs) > 1:
            bpy.data.objects.remove(obs[-1])
        else:
            bpy.context.scene.collection.objects.link(bpy.data.objects.new("Made", obs[0].data))
        bpy.context.view_layer.objects.active = bpy.context.scene.objects[0]
        bpy.ops.ed.undo_push(message="Script")


def _drag(d, pos):
    if d.args.get("plain"):
        if d.args["plain"] == "write":
            _plain_write()
        yield 0.3
        return
    i = C.info(d)
    if i and i.get("len"):
        yield from C.drag_slider_to(d, max(0, min(pos, i["len"])))


def _steps():
    return {e.seq: e.meta.get("label", "Step") for h in C.mod("runtime")._REG.histories.values() for e in h.entries}


def _kept(d, steps, what):
    now = _steps()
    d.check(f"{what} kept every step and its name", all(now.get(s) == n for s, n in steps.items()), [steps, now])


def _before_cursor():
    return {e.seq for h in C.mod("runtime")._REG.histories.values() for e in h.entries[:h.cursor]}


def _coords(name):
    me = bpy.data.objects[name].data
    vs = bmesh.from_edit_mesh(me).verts if me.is_editmode else me.vertices
    return [tuple(round(c, 5) for c in v.co) for v in vs]


def _names():
    """{id: name} of the mesh objects: a name alone doesn't tell whether the slider gave it to the other object."""
    uid_of = C.mod("datarec").idmap.uid_of
    return {uid_of(o): o.name for o in bpy.data.objects if o.type == "MESH"}


def _undos(d, n, pace, truth=None, **mods):
    for k in range(n):
        yield from _key(d, "Z", ctrl=True, wait=pace, **mods)
        if truth is not None:
            truth(f"{'redo' if mods else 'undo'} {k + 1}")
        print(f"SAID: undo {k} {mods} {bpy.context.mode} {C.info(d)} {_steps()}", flush=True)


def _whole(d, what):
    """Every object is a real one, every mesh is sound, and the history still answers."""
    bad = [o.name for o in bpy.context.scene.objects if o.data is None or
           (o.mode == "OBJECT" and o.type == "MESH" and o.data.validate(verbose=False))]
    d.check(f"the scene is whole {what}", not bad, bad)


def run(d):
    case = d.args.get("case", "drag")
    cube = case == "sculpt_cube"
    case = "sculpt" if cube else case
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    yield from _open_saved(d, no_steps=case == "sculpt" and not cube)
    yield 1.0
    if case == "sculpt":
        d.check("the history starts with " + ("the Cube" if cube else "Blob"), bool(_steps()) == cube, _steps())
    for h in C.mod("runtime")._REG.histories.values():
        for e in h.entries:
            names = list(vars(e)) if hasattr(e, "__dict__") else list(e.__slots__)
            print("SAID: opened", h.cursor, {k: str(getattr(e, k, None))[:150] for k in names}, flush=True)
    yield from C.warm_up(d)
    win, area, reg, ui, space = d.view3d()
    yield from d.click(reg, 8, 8)         # a fresh window can eat its first press: this one, not the slider's or a stroke's
    yield 0.3
    if d.args.get("plain"):
        bpy.ops.preferences.addon_disable(module=C.PKG)
    if d.args.get("undo") == "off":
        bpy.context.preferences.edit.use_global_undo = False
    if d.args.get("type"):
        with d.override():
            bpy.ops.object.select_all(action="DESELECT")
            bpy.data.objects.remove(next(o for o in bpy.context.scene.objects if o.type == "MESH"))
            if d.args["type"] == "CURVE":
                bpy.ops.curve.primitive_bezier_circle_add("EXEC_DEFAULT", True)
            else:
                bpy.ops.object.armature_add("EXEC_DEFAULT", True)
        yield 0.5
    kind = d.args.get("type", "MESH")
    with d.override():
        ob = next(o for o in bpy.context.scene.objects if o.type == kind)
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        if case != "sculpt" and not d.args.get("plain"):
            bpy.ops.hindsight.toggle_global("INVOKE_DEFAULT", True)
    name = ob.name
    yield 0.5
    if case == "random":
        yield from _random(d, int(d.args.get("seed", 1)))
        return
    with d.override():
        bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(1.0, 0.0, 0.0))
    yield 0.6
    yield from _duplicate(d)
    made = [o.name for o in bpy.context.scene.objects if o.type == kind and o.name != name]
    d.check("there is a linked duplicate", len(made) == 1, made)
    if case == "both":
        with d.override():
            bpy.data.objects[name].select_set(True)
            bpy.ops.ed.undo_push(message="Select")
        yield 0.2
    shapes, strokes, lies = {}, set(), []     # which strokes are before the cursors -> the mesh they make
    if case == "sculpt":
        shapes[frozenset()] = _coords(name)
        with d.override():
            bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="SCULPT")
        yield 0.5
        for k in range(2):
            was, old = _coords(name), _before_cursor()
            yield from C.real_stroke(d, k)
            strokes |= _before_cursor() - old
            shapes[frozenset(strokes)] = _coords(name)
            d.check(f"stroke {k} changed the mesh", was != _coords(name), [bpy.context.mode, sorted(strokes), str(
                bpy.context.workspace.tools.from_space_view3d_mode(bpy.context.mode)), str(C.info(d))[:200]])
            print("SAID: stroke", k, _steps(), flush=True)
        with d.override():
            bpy.ops.wm.save_mainfile()
            bpy.ops.hindsight.toggle_global("INVOKE_DEFAULT", True)
        yield 0.5
    steps, names, swapped = _steps(), _names(), []
    d.check("the steps so far are recorded", len(steps) >= (3 if case == "sculpt" else kind == "MESH"), steps)
    yield from _key(d, "TAB", n=6 if case == "object" else 5, wait=0.12)
    yield 0.6
    if kind == "MESH":
        d.check("the Tabs arrived", bpy.context.mode == ("OBJECT" if case == "object" else "EDIT_MESH"), bpy.context.mode)
    d.note("before", {"mode": bpy.context.mode, "info": str(C.info(d))[:300]})
    if case == "script":
        bpy.data.objects.remove(bpy.data.objects[made[0]])
        yield 0.3
    else:
        yield from _drag(d, 0)
        if kind == "MESH" and case != "sculpt":     # after strokes on it, it stays in some runs (#590)
            d.check("the drag took the duplicate away", made[0] not in bpy.context.scene.objects, C.info(d))
    print("SAID: dragged", bpy.context.mode, C.info(d), _steps(), _names(), flush=True)
    _kept(d, steps, "the drag")
    pace = float(d.args.get("pace", 0.05))

    places = []         # the slider's place after each undo and redo

    def named(what):
        # the first object is there all the time; the duplicate can be gone, but never under another name.
        # A history that starts with the Cube: at place 0 the Cube alone, at every other place no Cube
        now = _names()
        if cube and (C.info(d) or {}).get("pos") == 0:
            wrong = list(now.values()) != ["Cube"]
        else:
            wrong = (name not in now.values() or any(now.get(u, n) != n for u, n in names.items())
                     or cube and "Cube" in now.values())
        if wrong:
            swapped.append(f"{what}: {now}, not {names}")
            print("SAID: WRONG NAME", swapped[-1], flush=True)

    def truth(what):
        places.append((C.info(d) or {}).get("pos"))
        named(what)
        # a mesh an undo leaves in a shape no step recorded isn't asked about here, nor one that is gone (named)
        if name not in bpy.data.objects:
            return
        now, said = _coords(name), frozenset(_before_cursor() & strokes)
        if now != shapes.get(said) and now in shapes.values():
            really = next(k for k, v in shapes.items() if v == now)
            lies.append(f"{what}: the cursor has {sorted(said)} of the strokes, the mesh {sorted(really)}")
            print("SAID: CURSOR LIES", lies[-1], flush=True)

    truth = truth if case == "sculpt" else None
    if truth:
        named("the drag")
    yield from _undos(d, 7, pace, truth)
    yield 0.3
    _whole(d, "after Ctrl+Z")
    _kept(d, steps, "Ctrl+Z")
    yield from _undos(d, 12, pace, truth, shift=True)
    yield 0.5
    _whole(d, "after Ctrl+Shift+Z")
    if cube and bpy.app.version[:2] == (4, 2):
        now = _steps()
        lost = sorted(n for s, n in steps.items() if now.get(s) != n)
        d.check("EXPECTED FAILURE #602 on 4.2, exactly as known: the first Ctrl+Z leaves the slider at 0, and "
                "Ctrl+Shift+Z loses two steps (red here: it is cured or it changed, so take this out)",
                places[0] == 0 and lost == ["Changes Outside Hindsight", "Duplicate Linked"], [places, lost, now])
        return      # the slider's places need the steps that are lost; case sculpt goes to them on 4.2
    _kept(d, steps, "Ctrl+Shift+Z")
    if case == "sculpt":
        d.check("the first Ctrl+Z puts the slider back at the last step", places[0] == len(steps), places)
        d.check("each object keeps its name", len(names) == 2 and None not in names and not swapped, swapped[:6] or names)
        d.check("after every undo and redo the cursor names the step whose shape the mesh has", not lies, lies[:6])
        yield from _drag(d, len(steps))
        yield 0.3
        d.check("going to the last step gives its shape", _coords(name) == shapes[frozenset(strokes)], C.info(d))
        # the slider is never stuck: each place it is dragged to is reached, whole
        end = len(steps)
        for p in (0, end, end - 1, 0, end):
            yield from _drag(d, p)
            yield 0.4
            at, said = (C.info(d) or {}).get("pos"), frozenset(_before_cursor() & strokes)
            if cube and p == 0:
                there = [o.name for o in bpy.context.scene.objects if o.type == "MESH"]
                d.check(f"the slider goes to 0 of {end}: the Cube, and neither of the two objects",
                        at == 0 and there == ["Cube"], [at, there, C.info(d)])
                named("the slider at 0")
                continue
            d.check(f"the slider goes to {p} of {end}, with the shape and the copy of that place",
                    at == p and _coords(name) == shapes.get(said) and (made[0] in bpy.context.scene.objects) == (p > 0)
                    and (p < end or said == frozenset(strokes)), [at, sorted(said), C.info(d)])
            named(f"the slider at {p}")
        d.check("each object keeps its name on the slider", not swapped, swapped[:6])


def _scene_now():
    """What Blender's undo steps rely on: which objects there are, by name, with their data and its shape."""
    out = {}
    for o in bpy.data.objects:
        me = o.data if o.type == "MESH" else None
        co = None
        if me is not None and me.is_editmode:
            co = [tuple(v.co) for v in bmesh.from_edit_mesh(me).verts]
        elif me is not None:
            co = [tuple(v.co) for v in me.vertices]
        out[o.name] = (o.type, o.data.name if o.data else None, len(co or ()), hash(tuple(co or ())))
    return out


def _watch_jumps(broken):
    """The rule, checked at every jump and not at the crash later: a jump that changed the scene ends in a full step
    on Blender's undo stack (Edit Mode and Texture Paint push a partial one), and nothing is written after it."""
    datarec, runtime = (importlib.import_module(C.PKG + ".bl." + m) for m in ("datarec", "runtime"))
    goto, push, was, pushed = runtime.goto, datarec.push_undo, [None], [None]

    def watched_push(*a, **k):
        ok = push(*a, **k)
        if ok:
            pushed[0] = (bpy.context.mode, _scene_now())
        return ok

    def watched_goto(context, pos, final=True, **k):
        if was[0] is None:
            was[0], pushed[0] = _scene_now(), None
        goto(context, pos, final=final, **k)
        if not final:
            return
        now, before, was[0] = _scene_now(), was[0], None
        why = None
        if now != before and pushed[0] is None:
            why = "no undo step"
        elif pushed[0] is not None and (pushed[0][0].startswith("EDIT") or pushed[0][0] == "PAINT_TEXTURE"):
            why = f"a partial undo step ({pushed[0][0]})"
        elif pushed[0] is not None and pushed[0][1] != now:
            why = "written after the undo step"
        if why:
            broken.append(f"jump to {pos} in {bpy.context.mode}: {why}")
            print("SAID: RULE BROKEN", broken[-1], flush=True)

    for k, v in vars(goto).items():
        setattr(watched_goto, k, v)
    runtime.goto, datarec.push_undo = watched_goto, watched_push


def _wrong_shapes(seen, wrong, count, what):
    """Is every recorded mesh the one its history's cursor names? seen: (history, step) -> the shape when first there."""
    rt, dr = C.mod("runtime"), C.mod("datarec")
    for h in list(rt._REG.histories.values()):
        u = next(iter(h.members), None)
        ob = rt.find_object(u) if len(h.members) == 1 else None
        if ob is None or ob.type != "MESH" or dr.mesh_owned_elsewhere(ob) or u in rt._DIRTY:
            continue
        if u in getattr(h, "loose", ()):        # Blender's undo left a shape no step has: the next jump writes it
            count["loose"] += 1
            continue
        now = _coords(ob.name)
        was = seen.setdefault((h.uid, h.entries[h.cursor - 1].seq if h.cursor else 0), now)
        count["compared"] += 1
        if was != now:
            n = sum(a != b for a, b in zip(was, now)) + abs(len(was) - len(now))
            wrong.append(f"{what}: {ob.name} at step {h.cursor} of {len(h.entries)}: {n} of {len(was)} points wrong")
            print("SAID: WRONG SHAPE", wrong[-1], flush=True)


def _where():
    """One line a failure can be read from: each history's place and labels, and its mesh as a short number."""
    rt, out = C.mod("runtime"), []
    for h in rt._REG.histories.values():
        ob = rt.find_object(next(iter(h.members), None))
        if ob is not None and ob.type == "MESH":
            out.append(f"{ob.name} {ob.mode} {h.cursor}/{len(h.entries)} {[e.meta.get('label', 'Step') for e in h.entries][-6:]} "
                       f"shape {hash(tuple(_coords(ob.name))) % 9973}{' loose' if getattr(h, 'loose', ()) else ''}")
    return "; ".join(out)


def _random(d, seed):
    broken, seen, wrong, count = [], {}, [], {"compared": 0, "loose": 0, "strokes": 0}
    acts = ("dup", "tab", "tab", "tab", "drag", "drag", "undo", "undo", "redo", "sculpt", "move", "delete")
    if d.args.get("strokes"):
        acts += ("stroke",) * 4
    if not d.args.get("plain"):
        _watch_jumps(broken)
    rnd = random.Random(seed)
    fixed = [a.partition("*") for a in d.args.get("seq", "").split(",") if a]       # seq=sculpt,stroke*1,drag*1,undo*3 (drag*1: to step 0)
    for n in range(len(fixed) or 200):
        act = fixed[n][0] if fixed else rnd.choice(acts)
        times = int(fixed[n][2] or 1) if fixed else 0
        print(f"SAID: {seed}/{n} {act} {bpy.context.mode}", flush=True)
        if act == "tab":
            yield from _key(d, "TAB", n=times or rnd.randint(1, 5))
        elif act == "drag":
            yield from _drag(d, times - 1 if fixed else rnd.randint(0, d.args.get("plain") is None and (C.info(d) or {}).get("len") or 0))
        elif act in ("undo", "redo"):
            yield from _key(d, "Z", n=times or rnd.randint(1, 9), ctrl=True, shift=act == "redo")
        elif act == "stroke":
            if bpy.context.mode == "SCULPT":
                yield from C.real_stroke(d, times - 1 if fixed else rnd.randint(0, 1))
                count["strokes"] += 1
                yield 0.4
        elif act == "sculpt":
            yield from _key(d, "TAB", ctrl=True, wait=0.1)          # the mode pie, closed by the next key
            yield from _key(d, "ESC", wait=0.1)
            if bpy.context.mode in ("OBJECT", "SCULPT") and bpy.context.object:
                with d.override():
                    bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="SCULPT" if bpy.context.mode == "OBJECT"
                                            else "OBJECT")
        elif bpy.context.mode == "OBJECT":
            if act == "dup" and len(bpy.context.scene.objects) < 8:
                yield from _duplicate(d)
            elif act == "move":
                yield from _key(d, "G", wait=0.1)
                yield from _key(d, "ONE", wait=0.1)
                yield from _key(d, "RET", wait=0.3)
            elif act == "delete" and len(bpy.context.scene.objects) > 1:
                yield from _key(d, "DEL", wait=0.3)
        yield 0.05
        if d.args.get("strokes"):
            yield 0.2
            _wrong_shapes(seen, wrong, count, f"{seed}/{n} {act}")
            print("SAID: AT", _where(), flush=True)
    yield 0.6
    if d.args.get("strokes"):
        print("SAID: COUNT", count, flush=True)
        d.check("every mesh has the shape of the step its cursor names", not wrong, wrong[:6])
        if not fixed:
            d.check("strokes were made and shapes compared", count["strokes"] > 5 and count["compared"] > 100, count)
    d.check("every jump that changed the scene ended in a full undo step", not broken, broken[:5])
    _whole(d, f"after 200 actions of seed {seed}")
