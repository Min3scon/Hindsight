"""#500: moving the slider, any number of times, never adds and never removes a recorded step. Random histories (one or
two objects, global history on and off, Blender's undo and redo in between), then nothing but jumps, each followed by
what the timer does when an operator has ended. HS_SEEDS=from,to plays others."""
import contextlib
import ctypes
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import random
import re
import shutil
import tempfile
from unittest import mock

import bpy
import bmesh

import tests.harness as H
from hindsight.bl import datarec, meshio, persistence, runtime
from tests.test_bl_position_true import Desk

C = bpy.context
JUMPS = 12
SHAPES = [0]
KINDS = ("move", "scale", "dup", "delete", "join", "stroke", "parent", "scene", "undo", "undo", "redo")
SEVERAL = ("undo", "undo 2", "undo 2", "undo 3", "redo", "redo 2")
MESHES = ("move", "stroke", "mesh", "subdivide", "delete")
KNOWN = 20          # of test_undo_of_several_at_once_ends_at_the_place_it_shows


def steps():
    return {u: [e.seq for e in h.entries] for u, h in runtime._REG.histories.items() if h.entries}


def pick(rnd, more=False):
    obs = [o for o in C.scene.objects if o.type == "MESH"]
    if not obs or more and len(obs) < 2:
        return None
    if C.mode != "OBJECT":              # Ctrl+Z can end in Edit Mode: left with Tab
        bpy.ops.object.mode_set(mode="OBJECT")
        datarec.finish_operation("Toggle Edit Mode")
    bpy.ops.object.select_all(action="DESELECT")
    ob = rnd.choice(obs)
    for o in obs if more else (ob,):
        o.select_set(True)
    C.view_layer.objects.active = ob
    return ob


def move(ob, rnd):
    for v in list(ob.data.vertices)[:20]:
        v.co.z += 0.1 + rnd.random()
    ob.data.update()


def undo_entries():
    """(number of the active entry, numbers of all that Ctrl+Z doesn't skip). Python can't read Blender's undo list, only
    print it"""
    flush, keep = ctypes.CDLL("ucrtbase" if os.name == "nt" else None).fflush, os.dup(1)
    sys.stdout.flush()
    flush(None)
    with tempfile.TemporaryFile() as f:
        os.dup2(f.fileno(), 1)
        try:
            C.window_manager.print_undo_steps()
            flush(None)
        finally:
            os.dup2(keep, 1)
            os.close(keep)
        f.seek(0)
        found = re.findall(r"^\[(.)..(.)\] +(\d+) ", f.read().decode(errors="replace"), re.M)
    return next(int(n) for a, _s, n in found if a == "*"), [int(n) for _a, s, n in found if s != "S"]


def several(way, count):
    """Edit > Undo History: several entries at once, by Blender's own operator. It tells an add-on once, at the end, and
    updates the depsgraph only after that; False: no entry there"""
    active, all_of_them = undo_entries()
    there = [n for n in reversed(all_of_them) if n < active] if way == "undo" else [n for n in all_of_them if n > active]
    if not there:
        return False
    bpy.ops.ed.undo_history(item=there[:count][-1])
    runtime._tick_once()
    return True


def act(kind, rnd):
    """One thing a person does, and what the timer does after it; False: not possible now"""
    if kind in ("undo", "redo"):
        try:
            getattr(bpy.ops.ed, kind)()
        except RuntimeError:
            return False
        runtime._tick_once()
        return True
    if kind[:5] in ("undo ", "redo "):
        return several(kind[:4], int(kind[5:]))
    ob = pick(rnd, kind in ("join", "parent"))
    if ob is None:
        return False
    if kind == "subdivide":
        if len(ob.data.vertices) > 700:
            return False
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
        bm.to_mesh(ob.data)
        bm.free()
        ob.data.update()
    if kind == "look":
        for mode in ("EDIT", "OBJECT"):
            H.enter(ob, mode)
            datarec.finish_operation("Toggle Edit Mode")
        return True
    if kind == "undone edit":           # moved in Edit Mode, taken back there with Ctrl+Z, left again
        H.enter(ob, "EDIT")
        bpy.ops.ed.undo_push(message="Toggle Edit Mode")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.transform.translate(value=(0, 0, 0.5))
        bpy.ops.ed.undo_push(message="Move")
        bpy.ops.ed.undo()
        runtime._tick_once()
        H.enter(ob, "OBJECT")
        bpy.ops.ed.undo_push(message="Toggle Edit Mode")        # as Blender does: redo can't bring the move back
        datarec.finish_operation("Toggle Edit Mode")
        return True
    if kind == "move":
        bpy.ops.transform.translate(value=(rnd.random() + 0.1, 0, 0))
    elif kind == "scale":
        ob.scale[0] += 0.25
    elif kind == "dup":
        bpy.ops.object.duplicate()
    elif kind == "delete":
        bpy.ops.object.delete()
    elif kind == "join":
        bpy.ops.object.join()
    elif kind == "parent":
        try:
            bpy.ops.object.parent_set(type="OBJECT")
        except RuntimeError:            # a loop: Blender refuses
            return False
    elif kind == "mesh":
        ob.data = ob.data.copy()
        move(ob, rnd)
    elif kind == "scene":
        if len(bpy.data.scenes) > 1:
            return False
        bpy.data.scenes.new("Second")
    else:
        move(ob, rnd)
    C.view_layer.update()
    bpy.ops.ed.undo_push(message=kind)
    if kind == "stroke":
        H.commit(ob)
    else:
        datarec.finish_operation(kind)
    return True


def wrong_shapes():
    """Objects whose mesh on screen isn't the one of their history's place"""
    n = 0
    for u, st in list(runtime._STATES.items()):
        ob = runtime.find_object(u)
        if ob is not None and ob.type == "MESH" and st.counts and runtime.history_of(ob) is not None:
            n += runtime._observe(ob, st, True, "Look", "OBJECT") is not None
    return n


def screen():
    """Every mesh object as a person sees it: its shape and where it is"""
    return {o.name: ([round(x, 3) for v in o.data.vertices for x in v.co], [round(x, 3) for row in o.matrix_world for x in row])
            for o in C.scene.objects if o.type == "MESH"}


def wrong_place(seen):
    """Each set of places shows one picture, and nothing is called 'at no place' that a place has. seen: ids -> picture"""
    hs, now = {u: h for u, h in runtime._REG.histories.items() if h.entries}, screen()
    if any(h.away() for h in hs.values()):
        return "at no place, but one has it" if now in seen.values() else None
    if seen.setdefault(frozenset((u, h._id(h.cursor)) for u, h in hs.items()), now) != now:
        return f"another picture at {[h.cursor for h in hs.values()]}"
    return None


def one_edit_more(rnd, everywhere, kinds=("stroke", "move")):
    """An edit where the jumps ended: one step more, none before that place lost, and the slider brings its picture
    back. What was wrong, or None"""
    # Blender's undo left something no place has: then no step at all may go (see runtime.keep_later)
    kept = {u: [e.seq for e in h.entries][:None if h.away() else h.cursor] for u, h in runtime._REG.histories.items()}
    old = {s for v in steps().values() for s in v}
    left = any(h.away() for h in runtime._REG.histories.values())       # what no place has goes with the next jump
    kind = rnd.choice(kinds)
    try:
        if not act(kind, rnd):
            return None
    except Exception as e:              # the other histories are still played
        return f"{kind}: {type(e).__name__}: {e}"
    now, picture = steps(), screen()
    lost = [u for u, v in kept.items() if now.get(u, [])[:len(v)] != v]
    more = sum(s not in old for v in now.values() for s in v)
    # #157: a change of mesh is the values and the switch, one step to the user
    more -= sum(len(h.entries) > 1 and h.entries[-2].seq not in old and datarec._switch_of(h, len(h.entries) - 1, len(h.entries) - 2)
                for h in runtime._REG.histories.values())
    if lost or more != 1:
        return f"{kind}: {more} steps more, lost steps in {len(lost)} histories"
    end = len(runtime._groups(runtime._visible_uids())) if everywhere else len(runtime.history_of(C.object).entries)
    for place in (0, end):
        runtime.goto(C, place, True)
        C.view_layer.update()
        runtime._tick_once()
        datarec.finish_operation("Select")
    after = screen()
    if steps() != now or after != picture and not left:
        return f"{kind}, then to 0 and {end}: " + ("other steps" if steps() != now else
                                                  f"another picture of {[n for n in picture | after if picture.get(n) != after.get(n)]}")
    return None


def play_several(seed):
    """Changes of mesh, deletions, the slider, then Blender's undo and redo, also several entries at once, and an edit
    where one stands after it. What was wrong, or None"""
    rnd, done, seen = random.Random(seed), [], {}
    H.fresh()
    everywhere = bool(seed % 2)

    def did(kind):
        done.append(str(kind))
        C.view_layer.update()
        return wrong_place(seen)

    with mock.patch.object(datarec, "PUSH_IN_BACKGROUND", [True]), mock.patch.object(
            datarec, "push_undo", lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))):
        for name in ("A", "B")[:1 + seed // 2 % 2]:
            H.make_mesh(8, name)
        datarec.set_file_tracked(True)
        C.scene.hindsight.use_global = everywhere
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Add")
        datarec.finish_operation("Add")
        wrong = did("add")
        for _ in range(rnd.randint(4, 6)):
            kind = rnd.choice(MESHES)
            if act(kind, rnd):
                wrong = wrong or did(kind)
        for _ in range(3):
            was = steps()
            for _ in range(rnd.randint(1, 2)):
                runtime.global_goto(C, rnd.randint(0, len(runtime._groups(runtime._visible_uids()))), True)
                C.view_layer.update()
                runtime._tick_once()
                datarec.finish_operation("Select")
                wrong = wrong or did("slider")
                for kind in [rnd.choice(SEVERAL) for _ in range(rnd.randint(1, 3))]:
                    if act(kind, rnd):
                        wrong = wrong or did(kind)
                    if steps() != was:
                        wrong = wrong or "other steps"
            if wrong:
                break
            if not everywhere:          # global: #573, the steps ahead of other objects stay
                done.append("EDIT")
                wrong = one_edit_more(rnd, everywhere, MESHES[:4]) or did("ends")
            if wrong:
                break
    return wrong and f"{seed} {'global' if everywhere else 'own'} {', '.join(done)}: {wrong}"


def play(seed, between=()):
    """(what was done, the first jump that changed the steps or None, jumps made). between: what a person does after a
    jump, a few times: then every place of the slider also has to show what it showed the first time"""
    rnd = random.Random(seed)
    H.fresh()
    orig, everywhere = datarec.push_undo, bool(seed % 2)
    running = datarec._operation_running
    datarec.PUSH_IN_BACKGROUND[0] = True
    datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))
    try:
        for name in ("A", "B")[:1 + seed // 2 % 2]:
            H.make_mesh(12, name)
        datarec.set_file_tracked(True)
        C.scene.hindsight.use_global = everywhere
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Add")
        datarec.finish_operation("Add")
        done, want = [], rnd.randint(5, 8)
        for _ in range(60):
            if len(done) == want:
                break
            kind = rnd.choice([k for k in KINDS if k != "scene" or not between])    # undo beside a new scene: a place of its own
            if act(kind, rnd):
                done.append(kind)
        was, places, seen = steps(), [], {}
        for n in range(JUMPS):
            if everywhere:
                size = len(runtime._groups(runtime._visible_uids()))
            else:
                ob = pick(rnd)
                h = runtime.history_of(ob) if ob is not None else None
                if h is None:
                    break
                size = len(h.entries)
            places.append(rnd.randint(0, size))
            if seed % 3 == 2:                       # dragged there over two other places
                runtime.begin_drag()
                datarec._operation_running = lambda: True       # as in a window, where the drag is an operator
                for _ in range(2):
                    runtime.goto(C, rnd.randint(0, size), False)
                    C.view_layer.update()
                    runtime._tick_once()
                datarec._operation_running = running
            runtime.goto(C, places[-1], True)
            C.view_layer.update()
            runtime._tick_once()
            datarec.finish_operation("Select")      # an operator that changes nothing: every object is compared
            SHAPES[0] += wrong_shapes()
            if steps() != was:
                return done, f"jumps {places}: {sum(map(len, was.values()))} steps, now {sum(map(len, steps().values()))}", n + 1
            for kind in [None] + [rnd.choice(between) for _ in range(rnd.randint(0, 3) if between else 0)]:
                if kind and act(kind, rnd):
                    places.append(kind)
                C.view_layer.update()
                at, now = tuple(sorted((u, h.cursor) for u, h in runtime._REG.histories.items() if h.entries)), screen()
                if between and (steps() != was or seen.setdefault(at, now) != now):
                    return done, f"jumps {places}: " + ("other steps" if steps() != was else f"another picture at {[c for _u, c in at]}"), n + 1
        for n in range(3 if between and not everywhere else 0):     # global: #573, the steps ahead of other objects stay
            if wrong := one_edit_more(rnd, everywhere):
                return done, f"jumps {places}, edit {n}: {wrong}", len(places)
        return done, None, len(places)
    finally:
        datarec.push_undo, datarec._operation_running = orig, running
        datarec.PUSH_IN_BACKGROUND[0] = False


def test_the_slider_alone_never_changes_the_steps():
    lo, hi = map(int, os.environ.get("HS_SEEDS", "0,40").split(","))
    bad, jumps = [], 0
    for seed in range(lo, hi):
        done, wrong, n = play(seed)
        jumps += n
        if wrong:
            bad.append(f"{seed} {'global' if seed % 2 else 'own'} {' '.join(done)}: {wrong}")
    print(f"GENERATOR {hi - lo} histories, {jumps} jumps, {len(bad)} changed, {SHAPES[0]} wrong shapes")
    assert not bad and not SHAPES[0], f"{SHAPES[0]} wrong shapes\n" + "\n".join(bad)


def test_a_stroke_after_undo_onto_a_place_replaces_the_undone_step():
    """Ctrl+Z over a jump takes A back while B is active: the next stroke on A is its only step, and the slider adds none"""
    H.fresh()
    a = H.make_mesh(12, "A")
    H.make_mesh(12, "B")
    datarec.set_file_tracked(True)
    C.scene.hindsight.use_global = True
    with mock.patch.object(datarec, "PUSH_IN_BACKGROUND", [True]), mock.patch.object(
            datarec, "push_undo", lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))):
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Add")
        datarec.finish_operation("Add")
        C.view_layer.objects.active = a
        a.scale[0] += 0.25
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="scale")
        datarec.finish_operation("scale")
        act("undo", None)
        runtime.goto(C, 1, True)
        C.view_layer.update()
        datarec.finish_operation("Select")
        act("undo", None)
        a = bpy.data.objects["A"]
        assert C.object.name == "B" and a.scale[0] == 1, (C.object.name, a.scale[0])
        C.view_layer.objects.active = a
        move(a, random.Random(0))
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="stroke")
        H.commit(a)
        was, picture = steps(), screen()
        for place in (0, len(runtime.history_of(a).entries)):
            runtime.goto(C, place, True)
            C.view_layer.update()
            datarec.finish_operation("Select")
        assert steps() == was and [len(v) for v in was.values()] == [1], (was, steps())
        assert screen() == picture


def test_undo_between_jumps_changes_no_step_and_no_picture():
    """Ctrl+Z and redo over jumps, and Edit Mode looked into: no step comes or goes, and a place shows what it showed"""
    lo, hi = map(int, os.environ.get("HS_SEEDS", "0,40").split(","))
    bad = [(seed, *play(seed, ("undo", "undo", "redo", "look", "undone edit"))) for seed in range(lo, hi)]
    bad = [f"{seed} {'global' if seed % 2 else 'own'} {' '.join(done)}: {wrong}" for seed, done, wrong, _n in bad if wrong]
    print(f"GENERATOR 2: {len(bad)} of {hi - lo} wrong")
    assert not bad, "\n" + "\n".join(bad)


def test_an_edit_after_several_undos_of_a_deleted_object_cuts_only_what_was_undone():
    """#630: the slider brought a deleted object back that had changed mesh, and several undos went over the jump, the
    deletion and the last edits: the slider said the last step, and the next edit took old steps and itself away"""
    def look():
        ob = bpy.data.objects["A"]
        return [round(v.co.z, 1) for v in ob.data.vertices[:8]] + [round(ob.location.x, 1)]

    def edit(kind, n):
        ob = bpy.data.objects["A"]
        if kind == "loc":
            ob.location.x += n
        else:
            if kind == "mesh":
                ob.data = ob.data.copy()
            ob.data.vertices[n % 8].co.z += n
            ob.data.update()
        done(kind)

    def done(name):
        C.view_layer.update()
        bpy.ops.ed.undo_push(message=name)
        datarec.finish_operation(name)

    bad = []
    with mock.patch.object(datarec, "PUSH_IN_BACKGROUND", [True]), mock.patch.object(
            datarec, "push_undo", lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))):
        for kinds in (("move", "move", "mesh", "move", "move"), ("move", "move", "mesh", "move", "loc"),
                      ("move", "mesh", "loc", "loc"), ("loc", "move", "mesh", "loc", "move")):
            for undone, new in ((1, "move"), (1, "loc"), (2, "move"), (2, "loc")):
                H.fresh()
                H.make_mesh(12, "A")
                datarec.set_file_tracked(True)
                done("Add")
                pictures = [look()]
                for n, kind in enumerate(kinds, 1):
                    edit(kind, n)
                    pictures.append(look())
                ob = bpy.data.objects["A"]
                old = [e.seq for e in runtime.history_of(ob).entries]
                ob.select_set(True)
                C.view_layer.objects.active = ob
                bpy.ops.object.delete()
                done("Delete")
                runtime.global_goto(C, 1, True)
                bpy.ops.ed.undo()                   # the jump
                several("undo", 1 + undone)         # the deletion and the last edits
                here, want = look(), pictures[:len(pictures) - undone]
                edit(new, 60)
                h = runtime.history_of(bpy.data.objects["A"])
                made, now = look(), [e.seq for e in h.entries]
                for place in (2, 3, 4, *range(len(now), -1, -1)):
                    runtime.goto(C, place)
                    want = [w for w in want if w != look()]
                    made = None if made == look() else made
                if here != pictures[-1 - undone] or want or made or now[:-1] != old[:len(old) - undone] \
                        or [e.seq for e in h.entries] != now:
                    bad.append(f"{kinds} {undone} undone, then {new}: {len(old)} steps, then {now}, pictures gone {len(want)},"
                               f" the new one {'gone' if made else 'there'}")
    assert not bad, "\n" + "\n".join(bad)


def test_several_entries_at_once_are_told_once_as_in_blender():
    """What several() is for: undo_post or redo_post once, at the last entry, and the depsgraph's handlers only after it"""
    H.fresh()
    ob = H.make_mesh(8, "A")
    bpy.ops.ed.undo_push(message="Add")
    for n in range(1, 5):
        ob.location.x = n
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Move")
    told, names = [], ("undo_post", "redo_post", "depsgraph_update_post")
    mine = [(getattr(bpy.app.handlers, n), lambda *_a, n=n: told.append((n, bpy.data.objects["A"].location.x))) for n in names]
    for handlers, f in mine:
        handlers.append(f)
    try:
        assert several("undo", 3) and told[0] == ("undo_post", 1) and [n for n, _x in told].count("undo_post") == 1, told
        told.clear()
        assert several("redo", 2) and told[0] == ("redo_post", 3) and [n for n, _x in told].count("redo_post") == 1, told
        assert several("redo", 9) and not several("redo", 1)        # as far as it goes, then no entry
    finally:
        for handlers, f in mine:
            handlers.remove(f)


def test_undo_of_several_at_once_ends_at_the_place_it_shows():
    """#630: after any undo or redo of Blender's each history stands at the place that is on screen, and an edit there is a
    step that stays. #632: not yet in KNOWN of these 80 sessions; a damaged mesh or an error never passes"""
    lo, hi = map(int, os.environ.get("HS_SEEDS", "0,80").split(","))
    bad, worse, write = [], [], runtime._write_state

    def checked(ob, *a, **k):
        write(ob, *a, **k)
        if ob.data.validate():
            worse.append(f"{seed} damaged mesh")
    with mock.patch.object(runtime, "_write_state", checked):
        for seed in range(lo, hi):
            try:
                wrong = play_several(seed)
            except Exception as e:          # the other sessions are still played
                wrong = f"{seed} {'global' if seed % 2 else 'own'} raised: {type(e).__name__}: {str(e).splitlines()[0]}"
            bad += [wrong] if wrong else []
    worse += [w for w in bad if "raised: " in w]
    print(f"GENERATOR 3: {len(bad)} of {hi - lo} wrong (#632: {KNOWN} known), {len(worse)} never allowed")
    assert not worse and len(bad) <= KNOWN, "\n" + "\n".join(worse + bad)


def test_an_edit_after_undo_over_a_change_of_mesh_starts_from_the_mesh_on_screen():
    """#632: the slider to the end, then undo back over the change of mesh: Hindsight read the mesh on screen for a place
    it isn't of, and the next stroke was recorded from the wrong mesh"""
    wrong = []
    for kinds, to_end, back, edit in ((("stroke", "subdivide", "mesh"), True, 3, "stroke"), (("stroke",), False, 1, "mesh"),
                                      (("stroke", "mesh"), True, 2, "stroke"), ((), True, 0, "mesh")):
        H.fresh()
        H.make_mesh(8, "A")
        datarec.set_file_tracked(True)
        C.scene.hindsight.use_global = False
        rnd = random.Random(1)
        with mock.patch.object(datarec, "PUSH_IN_BACKGROUND", [True]), mock.patch.object(
                datarec, "push_undo", lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))):
            C.view_layer.update()
            bpy.ops.ed.undo_push(message="Add")
            datarec.finish_operation("Add")
            for kind in kinds:
                assert act(kind, rnd), kind
                C.view_layer.update()
            if kinds:
                runtime.global_goto(C, len(runtime._groups(runtime._visible_uids())) if to_end else 0, True)
                C.view_layer.update()
                runtime._tick_once()
                datarec.finish_operation("Select")
                several("undo", back)
                C.view_layer.update()
            if bad := one_edit_more(rnd, False, (edit,)):
                wrong.append(f"{kinds}, {back} back, {bad}")
    assert not wrong, wrong


def test_a_state_is_never_written_in_part_into_a_mesh_of_other_counts():
    """Blender's undo of several entries can leave another mesh on screen than the state's: the write raised, the slider
    stopped and the old mesh stayed. Now the state's whole mesh is written"""
    H.fresh()
    ob = H.make_mesh(8, "A")
    datarec.set_file_tracked(True)
    datarec.finish_operation("Add")
    st = runtime.ensure_state(ob)
    want = ([tuple(v.co) for v in ob.data.vertices], [tuple(p.vertices) for p in ob.data.polygons])
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
    bm.to_mesh(ob.data)
    bm.free()
    assert len(ob.data.vertices) != len(want[0])
    runtime._write_state(ob, st, {meshio.POSITION_KEY})
    assert ([tuple(v.co) for v in ob.data.vertices], [tuple(p.vertices) for p in ob.data.polygons]) == want
    assert not ob.data.validate()


def test_undo_over_a_jump_takes_the_history_of_an_object_that_goes_with_it():
    """The jump brought a deleted or joined object back and wrote its mesh, Ctrl+Z takes both away: its history stayed
    where the jump had put it, and later a place showed another shape than before (cut from seeds 45, 87 and 139)"""
    wrong = []
    for names, did in (("A", "stroke A, stroke A, delete A, 1, undo, 3, undo, undo"),
                       ("AB", "delete A, stroke B, undo, delete B, 2, undo, 2"),
                       ("AB", "stroke B, undo, join A, 1, undo, 1")):
        H.fresh()
        for name in names:
            H.make_mesh(12, name)
        datarec.set_file_tracked(True)
        C.scene.hindsight.use_global = True
        with mock.patch.object(datarec, "PUSH_IN_BACKGROUND", [True]), mock.patch.object(
                datarec, "push_undo", lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))):
            C.view_layer.update()
            bpy.ops.ed.undo_push(message="Add")
            datarec.finish_operation("Add")
            was, seen = None, {}
            for n, what in enumerate(did.split(", ")):
                kind, _, name = what.partition(" ")
                if kind.isdigit():
                    was = was or steps()
                    runtime.goto(C, int(kind), True)
                    C.view_layer.update()
                    runtime._tick_once()
                    datarec.finish_operation("Select")
                else:
                    assert act(kind, mock.Mock(choice=lambda _obs: bpy.data.objects[name], random=lambda: 0.1 * n))
                C.view_layer.update()
                at = tuple(sorted((u, h.cursor) for u, h in runtime._REG.histories.items() if h.entries))
                if was and (steps() != was or seen.setdefault(at, screen()) != screen()):
                    wrong.append(f"{did}: " + ("other steps" if steps() != was else "another picture") + f" after action {n + 1}")
                    break
    assert not wrong, "\n" + "\n".join(wrong)


@contextlib.contextmanager
def histories(count=40):
    """(seed, its random numbers, path of the file, build) for each; build(n) does n random things, no undo"""
    folder = tempfile.mkdtemp(prefix="hindsight_jump_")

    def build(rnd, n):
        done, kinds = [], [k for k in KINDS if k not in ("undo", "redo")]
        for _ in range(60):
            if len(done) < n and act(kind := rnd.choice(kinds), rnd):
                done.append(kind)
        return done

    def each():
        for seed in range(count):
            H.fresh()
            for name in ("A", "B"):
                C.view_layer.objects.active = H.make_mesh(12, name)
            for mode in ("SCULPT", "OBJECT"):       # 4.2 makes its brushes the first time: not a step of the test
                bpy.ops.object.mode_set(mode=mode)
            datarec.set_file_tracked(True)
            C.view_layer.update()
            datarec.finish_operation("Add")
            yield seed, random.Random(seed), os.path.join(folder, "file.blend"), build
    try:
        yield each()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_a_save_while_the_slider_is_held_makes_no_step():
    """What a jump leaves over (it can't put everything back) isn't a change when the file is saved in the middle of a
    drag, whose operator is made in Python: recorded there, it cut every step after that place"""
    bad = []
    with histories() as each:
        for seed, rnd, path, build in each:
            C.scene.hindsight.use_global = bool(seed % 2)
            done = build(rnd, 6)
            bpy.ops.wm.save_as_mainfile(filepath=path)
            was = steps()
            for name in [o.name for o in C.view_layer.objects if o.type == "MESH" and runtime.history_of(o)]:
                C.view_layer.objects.active = C.view_layer.objects[name]        # by name: a jump can make it new
                size = int(runtime.scrub_info(C)["len"])
                runtime.begin_drag()
                with mock.patch.object(datarec, "_operation_running", lambda own=False: not own):   # the slider's own
                    for pos in (size // 2, 0):
                        runtime.goto(C, pos, False)
                        bpy.ops.wm.save_mainfile()
                runtime.goto(C, size, True)
            bpy.ops.wm.save_mainfile()
            bpy.ops.wm.open_mainfile(filepath=path)
            if steps() != was:
                bad.append(f"{seed} {' '.join(done)}: {was}, now {steps()}")
    assert not bad, f"{len(bad)} files\n" + "\n".join(bad)


def test_showing_each_objects_steps_after_a_crash_keeps_them_all():
    """Own histories: every object's steps are played. What one leaves over isn't a change of another, whose steps are
    still ahead: recorded there, it cut them. Then a stroke at once: one step more"""
    bad = []
    with histories() as each:
        for seed, rnd, path, build in each:
            done = build(rnd, seed % 4) + ["SAVE"]
            bpy.ops.wm.save_as_mainfile(filepath=path)
            old = {s for v in steps().values() for s in v}
            done += build(rnd, 5)
            was, timers = steps(), []
            with mock.patch.object(persistence, "_left", lambda: None):
                bpy.ops.wm.open_mainfile(filepath=path)
            assert steps() == was, f"{seed} {done}: not brought back"
            with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)):
                runtime.show_recovered({s for v in was.values() for s in v} - old)
                timers[0]()
            behind = [h.uid for h in runtime._REG.all() if h.cursor < len(h.entries)]
            shown, more = steps(), 0
            if (ob := pick(rnd)) is not None:
                more = 1
                bpy.ops.object.mode_set(mode="SCULPT")  # as a person does: an object without a step is read there
                move(ob, rnd)
                H.commit(ob)
                bpy.ops.object.mode_set(mode="OBJECT")
                datarec.finish_operation("Select")      # an operator that changes nothing: every object is compared
            now = steps()
            if shown != was or behind or any(now.get(u, [])[:len(v)] != v for u, v in was.items()) \
                    or sum(map(len, now.values())) != sum(map(len, was.values())) + more:
                bad.append(f"{seed} {' '.join(done)}: {was}, shown {shown}, behind {behind}, now {now}")
    assert not bad, f"{len(bad)} files\n" + "\n".join(bad)


@contextlib.contextmanager
def two():
    """Ball with two steps and the slider on it, Second beside it; the steps of Second as a function"""
    d, o = Desk(("Ball", "Second")), bpy.data.objects
    try:
        for x in (1, 2):
            o["Ball"].location.x = x
            datarec.finish_operation("Move")
        C.view_layer.objects.active = o["Ball"]
        assert len(runtime.history_of(o["Ball"]).entries) == 2
        yield o["Second"], lambda: len(getattr(runtime.history_of(o["Second"]), "entries", ()))
    finally:
        d.close()


def test_what_told_nobody_before_a_jump_is_still_a_step():
    """Hiding with a click sends no update: found at the end of the jump, it would count as left by the jump"""
    with two() as (ob, n):
        ob.hide_set(True)
        runtime.goto(C, 0)
        datarec.flush_pending()
        assert (n(), ob.hide_get()) == (1, True), f"steps, hidden: {n()}, {ob.hide_get()}"


def test_a_change_after_a_jump_does_not_continue_the_step_before_it():
    """Hidden, a drag there and back, shown again at once, a drag: merged as one running change, both would be gone"""
    for glob in (True, False):
        with two() as (ob, n):
            C.scene.hindsight.use_global = glob
            end = lambda: int(runtime.scrub_info(C)["len"])
            for k, hidden in enumerate((True, False, True), 1):
                ob.hide_set(hidden)
                runtime.begin_drag()
                for final in (False, True):
                    runtime.goto(C, 0, final)
                runtime.goto(C, end())
                datarec.flush_pending()
                assert (n(), ob.hide_get()) == (k, hidden), f"global {glob}, {k} times: {n()} steps, hidden {ob.hide_get()}"


def test_a_change_right_after_a_jump_is_a_step():
    """An add-on answers the jump by moving Second: no step. Then a script on a timer moves it on: a step"""
    with two() as (ob, n):
        there = runtime._goto_there

        def answered(*a):
            there(*a)
            ob.location.x = 5
            C.view_layer.update()
        runtime._goto_there = answered
        try:
            runtime.goto(C, 0)
        finally:
            runtime._goto_there = there
        datarec.finish_operation("Look")
        datarec.mark(runtime.obj_uid(ob), False)
        datarec.flush_pending()
        assert n() == 0, f"what the jump left became {n()} steps"
        ob.location.x = 9
        C.view_layer.update()
        datarec.flush_pending()
        assert n() == 1, f"a script's change after a jump: {n()} steps"


def test_a_jump_that_gives_up_marks_nothing():
    """No memory for a step that waits: no jump. What is on screen then is still the user's"""
    with two() as (ob, n):
        ob.hide_set(True)
        flush, datarec.flush_pending = datarec.flush_pending, lambda: True
        try:
            runtime.goto(C, 0)
        finally:
            datarec.flush_pending = flush
        assert runtime.history_of(bpy.data.objects["Ball"]).cursor == 2
        datarec.mark(runtime.obj_uid(ob), False)
        datarec.flush_pending()
        assert n() == 1, f"{n()} steps"


def test_an_object_that_comes_back_has_the_shape_of_the_position():
    """Deleted, Ctrl+Z, a stroke: with all steps redone it is deleted, and a jump back undoes the stroke before the
    deletion, while there is no object to write it to"""
    H.fresh()
    H.make_mesh(12, "A")
    datarec.set_file_tracked(True)
    C.scene.hindsight.use_global = True
    bpy.ops.ed.undo_push(message="Add")
    datarec.finish_operation("Add")
    heights = [v.co.z for v in bpy.data.objects["A"].data.vertices]
    act("delete", random.Random(0))
    act("undo", None)
    act("stroke", random.Random(0))
    for dragged in (False, True):
        for place in (2, 0):
            if dragged:
                runtime.begin_drag()
                runtime.goto(C, place, False)
            runtime.goto(C, place)
        now = [v.co.z for v in bpy.data.objects["A"].data.vertices]
        assert now == heights, f"dragged {dragged}: the stroke is still there at the first position"


def test_a_jump_leaves_the_user_in_the_mode_they_are_in():
    """A click on the slider and a drag of it, in every mode a mesh has: Blender's undo step of a jump is made in
    Object Mode, and the mode is put back after it"""
    bad = []
    for mode in ("TEXTURE_PAINT", "EDIT", "SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT"):
        for dragged in (False, True):
            with two():
                bpy.ops.object.mode_set(mode=mode)
                runtime._tick_once()
                if dragged:
                    runtime.begin_drag()
                    runtime.goto(C, 1, False)
                runtime.goto(C, 0)
                ball = bpy.data.objects["Ball"]
                if (ball.mode, ball.location.x) != (mode, 0):
                    bad.append(f"{mode}, dragged {dragged}: {ball.mode}, at {ball.location.x}")
                bpy.ops.object.mode_set(mode="OBJECT")
    assert not bad, bad


def test_what_an_add_on_answers_while_steps_are_played_is_no_step():
    """An add-on's handler moves Second at an update while Hindsight writes: with a click, a drag and after a crash.
    After the crash: the next change, then Ctrl+Z, which takes back that change alone"""
    write, folder, timers = runtime._goto_history, tempfile.mkdtemp(prefix="hindsight_answer_"), []
    path = os.path.join(folder, "file.blend")

    def answered(*a):
        write(*a)
        with runtime.suspended():
            bpy.data.objects["Second"].location.x = 5
            C.view_layer.update()
    try:
        for way in ("click", "drag", "crash", "crash, Second active"):
            with two():
                C.scene.hindsight.use_global = False
                if way.startswith("crash"):
                    bpy.ops.wm.save_as_mainfile(filepath=path)
                    bpy.data.objects["Ball"].location.x = 3
                    datarec.finish_operation("Move")
                    with mock.patch.object(persistence, "_left", lambda: None):
                        bpy.ops.wm.open_mainfile(filepath=path)
                    bpy.ops.ed.undo_push(message="Original")
                    if way != "crash":
                        C.view_layer.objects.active = bpy.data.objects["Second"]
                was = steps()
                with mock.patch.object(runtime, "_goto_history", answered):
                    if way.startswith("crash"):
                        with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)):
                            runtime.show_recovered({v[-1] for v in was.values()})
                        timers.pop(0)()
                    else:
                        if way == "drag":
                            runtime.begin_drag()
                            runtime.goto(C, 1, False)
                        runtime.goto(C, 0)
                datarec.finish_operation("Select")      # an operator that changes nothing: every object is compared
                assert steps() == was, f"{way}: {was}, now {steps()}"
                if way.startswith("crash"):
                    assert bpy.data.objects["Ball"].location.x == 3
                    bpy.data.objects["Second"].location.y = 1
                    bpy.ops.ed.undo_push(message="Move")
                    datarec.finish_operation("Move")
                    bpy.ops.ed.undo()
                    runtime._tick_once()
                    ball = bpy.data.objects["Ball"]
                    assert ball.location.x == 3, f"Ctrl+Z after the crash: Ball at {ball.location.x}"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_the_timer_records_nothing_while_the_slider_is_held():
    """Held still between two moves, with something on screen no step has: recorded there, it cut the steps ahead"""
    for glob in (True, False):
        with two():
            C.scene.hindsight.use_global = glob
            bpy.ops.object.mode_set(mode="SCULPT")
            datarec.finish_operation("Toggle Sculpt Mode")      # 4.2 makes its brushes the first time: a step
            ball, was = bpy.data.objects["Ball"], steps()
            runtime.begin_drag()
            with mock.patch.object(datarec, "_operation_running", lambda own=False: not own), \
                    mock.patch.object(runtime, "DEBOUNCE", -1):
                runtime.goto(C, 1, False)
                z0 = ball.data.vertices[0].co.z
                for z in (z0 + 5, z0):                       # an add-on answers the move, and takes it back
                    ball.data.vertices[0].co.z = z
                    ball.data.update()
                    C.view_layer.update()
                    runtime._tick_once()
                assert steps() == was, f"global {glob}, held: {was}, now {steps()}"
            runtime.goto(C, int(runtime.scrub_info(C)["len"]))
            bpy.ops.object.mode_set(mode="OBJECT")
            datarec.finish_operation("Select")
            assert steps() == was and ball.location.x == 2, f"global {glob}: {was}, now {steps()}, at {ball.location.x}"


def test_the_slider_keeps_every_step_after_undo_brought_back_an_object_that_changed_mesh():
    """Deleted, the slider back, Ctrl+Z over the slider's move and over the deletion: Blender's undo had queued the
    object's change of mesh once more, and the next slider move recorded it, which cut the steps after that place"""
    wrong = []
    for names in ("A", "AB"):
        for together in (False, True):
            for place in range(1, 5 * len(names)):
                for undos in ("uu", "uruu", "uurruu"):
                    H.fresh()
                    for name in names:
                        H.make_mesh(12, name)
                    datarec.set_file_tracked(True)
                    C.scene.hindsight.use_global = together
                    with mock.patch.object(datarec, "PUSH_IN_BACKGROUND", [True]), mock.patch.object(
                            datarec, "push_undo", lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))):
                        def done(label):
                            C.view_layer.update()
                            bpy.ops.ed.undo_push(message=label)
                            datarec.finish_operation(label)
                        done("Add")
                        for n, what in enumerate(("move", "move", "mesh", "move", "move")):
                            for ob in map(bpy.data.objects.get, names):
                                if what == "mesh":
                                    ob.data = ob.data.copy()
                                ob.data.vertices[n].co.z += n + 1
                                ob.data.update()
                                done(what)
                        end = {name: screen()[name] for name in names}
                        for name in names:
                            C.view_layer.objects.active = bpy.data.objects[name]
                            bpy.ops.object.select_all(action="DESELECT")
                            bpy.data.objects[name].select_set(True)
                            bpy.ops.object.delete()
                            done("Delete")
                        was = steps()
                        runtime.global_goto(C, place, True)
                        for c in undos + "u" * (len(names) - 1):
                            (bpy.ops.ed.undo if c == "u" else bpy.ops.ed.redo)()
                            runtime._tick_once()
                        case = f"{names}, one slider {together}, place {place}, {undos}: "
                        if [n for n in names if n not in bpy.data.objects or screen()[n] != end[n]]:
                            wrong.append(case + "not as before the deletion")
                            continue
                        for name in names:
                            C.view_layer.objects.active = bpy.data.objects[name]
                            info = runtime.scrub_info(C)
                            last, seen = int(info["len"]), {int(info["pos"]): screen()}
                            for p in (0, *range(1, last + 1), *range(last, -1, -1)):
                                runtime.goto(C, p)
                                C.view_layer.update()
                                runtime._tick_once()
                                if seen.setdefault(p, screen()) != screen():
                                    wrong.append(case + f"another picture at {p}")
                        lost = sum(len(set(ids) - set(steps().get(u, ()))) for u, ids in was.items())
                        if steps() != was:
                            wrong.append(case + f"{lost} of {sum(map(len, was.values()))} steps lost")
    assert not wrong, f"{len(wrong)}\n" + "\n".join(wrong[:12])


if __name__ == "__main__":
    H.run(test_what_an_add_on_answers_while_steps_are_played_is_no_step)
    H.run(test_the_timer_records_nothing_while_the_slider_is_held)
    H.run(test_a_jump_leaves_the_user_in_the_mode_they_are_in)
    H.run(test_an_object_that_comes_back_has_the_shape_of_the_position)
    H.run(test_what_told_nobody_before_a_jump_is_still_a_step)
    H.run(test_a_change_after_a_jump_does_not_continue_the_step_before_it)
    H.run(test_a_change_right_after_a_jump_is_a_step)
    H.run(test_a_jump_that_gives_up_marks_nothing)
    H.run(test_the_slider_alone_never_changes_the_steps)
    H.run(test_a_stroke_after_undo_onto_a_place_replaces_the_undone_step)
    H.run(test_undo_over_a_jump_takes_the_history_of_an_object_that_goes_with_it)
    H.run(test_the_slider_keeps_every_step_after_undo_brought_back_an_object_that_changed_mesh)
    H.run(test_undo_between_jumps_changes_no_step_and_no_picture)
    H.run(test_an_edit_after_several_undos_of_a_deleted_object_cuts_only_what_was_undone)
    H.run(test_several_entries_at_once_are_told_once_as_in_blender)
    H.run(test_undo_of_several_at_once_ends_at_the_place_it_shows)
    H.run(test_an_edit_after_undo_over_a_change_of_mesh_starts_from_the_mesh_on_screen)
    H.run(test_a_state_is_never_written_in_part_into_a_mesh_of_other_counts)
    H.run(test_a_save_while_the_slider_is_held_makes_no_step)
    H.run(test_showing_each_objects_steps_after_a_crash_keeps_them_all)
    H.finish()
