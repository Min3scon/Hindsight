"""A change made after going back replaces nothing: 1 2 3, back to 1, a stroke: 1 2 3 [Back to step 1] 4. With Blender's real
undo and redo: the screen is what Blender shows, the slider stands at a place that shows the same, every place stays what it was.

Run: blender -b --factory-startup --python tests/test_bl_back_place.py (or tests/run_tests.py).
"""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, meshio, runtime
from hindsight.core import globaltl
from tests import test_bl_multires as M

C = bpy.context
datarec.PUSH_IN_BACKGROUND[0] = True
datarec.push_undo = lambda message="": bool(bpy.ops.ed.undo_push(message=message))


def tick():
    runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()


def scene():
    C.view_layer.update()
    return tuple((o.name, tuple(round(v, 3) for v in (*o.location, *o.scale)), tuple(round(c, 3) for v in o.data.vertices for c in v.co)
                  , sum(q.use_smooth for q in o.data.polygons))
                 for o in sorted(bpy.data.objects, key=lambda o: o.name) if o.type == "MESH" and o.users_scene) + tuple(sorted(s.name for s in bpy.data.scenes))


def steps():
    return {e.seq: (e.meta.get("label"), e.kind, repr(e.meta.get("extra"))) for h in runtime.reg().all() for e in h.entries}


def info():
    i = runtime.scrub_info(C) or {"pos": 0, "len": 0}
    return i["pos"], i["len"]


class Play:
    def __init__(self, glob, names=("KB", "KA")):
        L.fresh_scene(); C.scene.hindsight.use_global = glob
        self.names = names
        for n in self.names:
            bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5, location=(3 * (n == "KA"), 0, 0)); C.object.name = n
        L.track_all(); bpy.ops.ed.undo_push(message="start"); tick()
        self.base, self.want, self.bad = info()[0], {info()[0]: scene()}, []
        self.stack, self.at = [scene()], 0          # Blender's undo stack, as it is seen

    def pushed(self):
        self.stack[self.at + 1:] = [scene()]; self.at += 1

    def act(self, kind, i, name="KA"):
        o = bpy.data.objects[name]
        if callable(kind): kind(o); kind = kind.__name__
        elif kind == "stroke":
            for v in list(o.data.vertices)[i * 3:i * 3 + 3]: v.co.y += 1 + i
            o.data.update(); o.update_tag()
        elif kind == "move": o.location.x += 1 + i
        else: o.scale.x = 2 + i
        C.view_layer.update(); bpy.ops.ed.undo_push(message=kind); L.tick_like(kind); tick()
        self.pushed()
        self.want[info()[0]] = scene()

    def on(self, kind, i=0, name="KA"):
        """The act, and what every act must do: no older step goes or changes, one new place, or two after going back: the first shows what was there."""
        pre, was, (p, n) = scene(), steps(), info()
        self.act(kind, i, name)
        two = p < n
        if info() != (n + 1 + two,) * 2: self.bad.append(f"{kind} {name}: {p} of {n} became {info()}")
        if two: self.want[n + 1] = pre
        if [e for e in was if steps().get(e) != was[e]]: self.bad.append(f"{kind} {name}: an older step went or changed")

    def done(self, tag):
        """At the end what the person had; every place; going on working; every place again."""
        person = scene()
        self.goto(info()[1]); self.look("the end", person); self.walk()
        self.on("move", 5); self.on("stroke", 6); self.walk()
        print("ROW", "FAIL" if self.bad else "PASS", tag, "; ".join(self.bad[:5]))
        return [(tag, b) for b in self.bad]

    def undo(self, d=-1):
        (bpy.ops.ed.undo if d < 0 else bpy.ops.ed.redo)()
        C.view_layer.objects.active = bpy.data.objects["KA"]; tick()
        self.at += d
        self.look(f"{'undo' if d < 0 else 'redo'} to {self.at}", self.stack[self.at])

    def look(self, tag, screen=None):
        s, (p, n) = scene(), info()
        if screen is not None and s != screen: self.bad.append(tag + ": the screen is not Blender's")
        if self.want.get(p) != s: self.bad.append(f"{tag}: the slider is at {p} of {n}, the screen at {[k for k in self.want if self.want[k] == s]}")

    def goto(self, p):
        runtime.goto(C, p, final=True); tick()

    def walk(self):
        n, was = info()[1], steps()
        for p in [*range(self.base, n + 1), *range(n, self.base - 1, -1), n]:
            self.goto(p); self.look(f"goto {p}")
        if steps() != was: self.bad.append("the walk changed the steps")


def play(kind, how, glob):
    p = Play(glob)
    p.act(kind, 0); p.act(kind, 1, "KB" if glob else "KA"); p.act(kind, 2)
    one, was = p.base + 1, steps()
    if how == "undo":
        p.undo(); p.undo()
    else:
        p.goto(one); p.pushed()       # (the jump is on Blender's undo)
    p.look("back")
    if steps() != was: p.bad.append("a look back wrote something")
    p.act(kind, 3)
    p.want[info()[0] - 1] = p.want[one]
    if info() != (p.base + 5, p.base + 5): p.bad.append(f"slider {info()} after the change, not at {p.base + 5}")
    if [e for e in was if steps().get(e) != was[e]]: p.bad.append("an older step went or changed")
    if [x[0] for e, x in steps().items() if e not in was].count(f"Back to step {one}") != (2 if glob else 1): p.bad.append(f"new steps {[x[0] for e, x in steps().items() if e not in was]}")
    p.undo(); back = info()[0]
    if back != p.base + 4: p.bad.append(f"the first undo is at {back}")
    p.undo(); p.undo() if p.at else None
    p.undo(1); p.undo(1) if p.at < len(p.stack) - 1 else None; p.undo(1) if p.at < len(p.stack) - 1 else None
    now = steps()
    p.act(kind, 4); p.act(kind, 5)
    if [e for e in now if steps().get(e) != now[e]]: p.bad.append("going on lost or changed a step")
    if info() != (p.base + 7, p.base + 7): p.bad.append(f"slider {info()} after two more")
    p.walk()
    print("ROW", "PASS" if not p.bad else "FAIL", kind, "back by", how, "Global" if glob else "own history", "; ".join(p.bad[:4]))
    return p.bad


def test_a_change_while_back_gets_a_back_place_before_it():
    bad = [(kind, how, glob) for kind in ("stroke", "move", "value") for how in ("undo", "slider") for glob in (False, True) if play(kind, how, glob)]
    assert not bad, bad


def own_mesh(o): o.data = o.data.copy()
def shade_smooth(o): pick(o.name); assert bpy.ops.object.shade_smooth() == {"FINISHED"}
def script(o): o.data.vertices[0].co.z += 3; o.data.update()


def apply_scale(o):
    pick(o.name); o.scale = (1.5, 1, 1)
    assert bpy.ops.object.transform_apply(location=False, rotation=False) == {"FINISHED"}


def test_a_change_in_object_mode_right_after_going_back_over_a_change_of_mesh():
    """#1124: it was taken for the mesh's starting state and got no step"""
    bad = []
    for glob in (False, True):
        for change in (shade_smooth, apply_scale, script):
            p = Play(glob)
            p.on("stroke", 0); p.on(own_mesh); p.on("stroke", 1)
            p.goto(p.base + 1); p.look("back"); p.on(change)
            bad += p.done(f"{change.__name__} global {glob}")
    assert not bad, bad[:4]


def test_a_move_that_ctrl_z_took_back_is_not_there_at_the_end():
    """#1122: move A, move B, Ctrl+Z, move C: the end showed B moved"""
    p = Play(True, ("KC", "KB", "KA"))
    p.on("move", 0); p.on("move", 1, "KB"); p.undo(); p.on("move", 2, "KC")
    bad = p.done("objects")
    assert not bad, bad[:4]


def new_scene(o): bpy.data.scenes.new("T1").hindsight.use_global = True
def add_in_it(o): bpy.data.scenes["T1"].collection.objects.link(bpy.data.objects.new("TB", o.data.copy()))
def delete_scene(o): bpy.data.scenes.remove(bpy.data.scenes["T1"])


def test_a_scene_made_as_the_first_act_is_recorded():
    """Recording begins and the very first act is a new scene: the scene and what is done in it are steps"""
    p = Play(True)
    for a in ((new_scene,), (add_in_it,), ("move", 1, "TB")): p.on(*a)
    bad = p.done("first scene")
    assert not bad, bad[:4]


def test_a_scene_that_ctrl_z_brought_back_is_there_at_the_end():
    """#1122: a scene with an object, deleted, a move, Ctrl+Z twice, work in it: it is there at the end with what is in it"""
    p = Play(True)
    for a in ((new_scene,), (add_in_it,), (delete_scene,), ("move", 1, "KB")): p.on(*a)
    p.undo(); p.undo(); p.on("move", 2, "TB"); p.on("stroke", 3)
    bad = p.done("scene")
    assert not bad, bad[:4]


def sculpted(glob, cancel=False):
    """1 2 3, back to 1, 4; at the Back once more, 5. cancel: 3 takes 2 away again. What each place shows."""
    H.fresh(); C.scene.hindsight.use_global = glob
    ob = H.make_mesh(400, name="A"); H.enter(ob, "SCULPT")
    shown = [H.snapshot(ob)]

    def stroke(seed):
        if cancel and seed == 3: meshio.write_changes(ob.data, shown[1], ["position|POINT|FLOAT_VECTOR"])
        else: H.fake_stroke(ob, seed, n=60)
        assert runtime.commit(ob) is not None
        shown.append(H.snapshot(ob))
    for s in (1, 2, 3): stroke(s)
    runtime.goto(C, 1, final=True); tick()
    shown.append(shown[1]); stroke(4)
    return ob, shown, stroke


def places(shown, tag):
    was, h = steps(), runtime.history_of(C.object)
    for p in [*range(len(shown)), *range(len(shown) - 1, -1, -1), len(shown) - 1]:
        runtime.goto(C, p, final=True); tick()
        H.assert_same(H.snapshot(C.object), shown[p], f"{tag}: place {p}")
    assert steps() == was and len(h.entries) == len(shown) - 1, (tag, "the slider made or changed a step")


def test_step_back_a_change_at_a_back_and_an_empty_back():
    for glob in (False, True):
        for cancel in (False, True):
            ob, shown, stroke = sculpted(glob, cancel)
            tag, came = (glob, cancel), [info()[0]]
            for op in ("back", "back", "forward", "forward", "back"):
                assert getattr(bpy.ops.hindsight, "step_" + op)() == {"FINISHED"}, (tag, op, came)
                tick(); came.append(info()[0])
                H.assert_same(H.snapshot(ob), shown[came[-1]], f"{tag} step_{op} {came}")
            assert came == [5, 4, 0, 1, 5, 4], (tag, came)
            shown.append(shown[1]); stroke(5)          # at the Back: the next one is a Back to the same step
            h = runtime.history_of(ob)
            assert [e.meta["label"] for e in h.entries if globaltl.back_number(e) is not None] == ["Back to step 1"] * 2, (tag, h.entries)
            assert globaltl.back_number(h.entries[3]) == globaltl.back_number(h.entries[5]) == h.entries[0].seq, tag
            places(shown, tag)


def test_a_back_is_the_same_after_a_reopen():
    for glob in (False, True):
        ob, shown, _ = sculpted(glob)
        was, f = steps(), os.path.join(tempfile.mkdtemp(), "back.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); tick()
        assert steps() == was, (glob, was, steps())
        places(shown, f"reopened, global {glob}")
        ob = C.object
        for op, at in (("back", 4), ("back", 0), ("forward", 1), ("forward", 5), ("back", 4)):
            getattr(bpy.ops.hindsight, "step_" + op)(); tick()
            assert info()[0] == at, (glob, op, at, info())
        if ob.mode != "SCULPT": H.enter(ob, "SCULPT")
        H.fake_stroke(ob, 6, n=60); assert runtime.commit(ob) is not None
        shown += [shown[1], H.snapshot(ob)]
        places(shown, f"reopened and gone on, global {glob}")


def shapes(glob, name="KA"):
    """What is on screen: every object with its place and its shape as it is drawn (Multires too), the scenes. Own history: name's."""
    was, sculpted = C.view_layer.objects.active, [o for o in bpy.data.objects if o.mode == "SCULPT"]
    if sculpted:        # (in Sculpt Mode Blender gives the mesh without its Multires levels: read with the mode left, as M.visit does)
        with runtime.suspended():
            for o in sculpted: C.view_layer.objects.active = o; bpy.ops.object.mode_set(mode="OBJECT")
            seen = shapes(glob, name)
            for o in sculpted: C.view_layer.objects.active = o; bpy.ops.object.mode_set(mode="SCULPT")
            C.view_layer.objects.active = was
        return seen
    C.view_layer.update(); dg, out = C.evaluated_depsgraph_get(), []
    for o in sorted(bpy.data.objects, key=lambda o: o.name):
        if o.type != "MESH" or not glob and o.name != name or not o.users_scene: continue
        me = o.evaluated_get(dg).to_mesh()
        out.append((o.name, len(o.data.vertices), tuple(round(v, 3) for v in o.location), hash(tuple(round(c, 3) for v in me.vertices for c in v.co))))
        o.evaluated_get(dg).to_mesh_clear()
    return tuple(out), tuple(sorted(s.name for s in bpy.data.scenes)) if glob else ()


def in_edit(o, act):
    C.view_layer.objects.active = o; bpy.ops.object.select_all(action="DESELECT"); o.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT"); act(); bpy.ops.object.mode_set(mode="OBJECT")


def pick(*names):
    bpy.ops.object.select_all(action="DESELECT")
    for n in names: bpy.data.objects[n].select_set(True)
    C.view_layer.objects.active = bpy.data.objects[names[0]]


def subdivide():
    bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.mesh.subdivide()


def split():
    import bmesh
    bm = bmesh.from_edit_mesh(C.object.data); bpy.ops.mesh.select_all(action="DESELECT")
    bm.faces.ensure_lookup_table()
    for f in bm.faces[:6]: f.select_set(True)
    bmesh.update_edit_mesh(C.object.data); bpy.ops.mesh.separate(type="SELECTED")


KINDS = {
    "multires": lambda: M.visit(bpy.data.objects["KA"], 5),
    "subdivide": lambda: in_edit(bpy.data.objects["KA"], subdivide),
    "delete other": lambda: (pick("KB"), bpy.ops.object.delete()),
    "delete same": lambda: (pick("KA"), bpy.ops.object.delete()),
    "new object": lambda: bpy.ops.mesh.primitive_cube_add(location=(0, 6, 0)),
    "join": lambda: (pick("KA", "KC"), bpy.ops.hindsight.join()),
    "separate": lambda: in_edit(bpy.data.objects["KA"], split),
    "scene": lambda: bpy.data.scenes.remove(bpy.data.scenes["S2"]),
}


class Kinds(Play):
    """The same play for a change of another kind: what every place showed is kept under the step's own number."""

    def __init__(self, glob, kind):
        self.glob, self.kind = glob, kind
        H.fresh(); C.scene.hindsight.use_global = glob
        if kind == "multires":
            M.setup().name = "KA"; C.scene.hindsight.use_global = glob      # (setup starts a new file: the switch is off again)
        for n in ("KA", "KB", "KC"):
            if n not in bpy.data.objects:
                bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5, location=(3 * ord(n[1]) - 200, 0, 0)); C.object.name = n
        s2 = bpy.data.scenes.new("S2") if kind == "scene" else None
        pick("KA"); L.track_all()
        if s2: datarec.set_tracked(s2, True)
        bpy.ops.ed.undo_push(message="start"); tick()
        self.base, self.bad, self.want, self.between = info()[0], [], {}, set()
        self.want[self.key()] = self.scene()
        self.stack, self.at = [self.scene()], 0

    def scene(self): return shapes(self.glob)

    def key(self):
        """The slider's place, by the number of its last operation (a join puts older steps between)."""
        p = info()[0]
        if not p: return 0
        if self.glob:
            g = runtime._groups(runtime._visible_uids())[p - 1][0]
            return globaltl._group_key(runtime.reg().histories[g[1]].entries[g[2]])
        return globaltl._group_key(runtime.history_of(C.object).entries[p - 1])

    def front(self):
        C.view_layer.objects.active = bpy.data.objects.get("KA") or bpy.data.objects["KB"]

    def do(self, act, label):
        keys = {globaltl._group_key(e) for h in runtime.reg().all() for e in h.entries}
        was = self.scene()
        act(); C.view_layer.update(); L.tick_like(label); bpy.ops.ed.undo_push(message=label); self.front(); tick()
        self.stack[self.at + 1:] = [self.scene()]; self.at += 1
        new = {}
        for h in runtime.reg().all():
            for e in h.entries:
                if globaltl._group_key(e) not in keys: new.setdefault(globaltl._group_key(e), []).append(e)
        for k, es in new.items():        # a Back shows what was on screen before the change
            if any(globaltl.back_number(e) is not None for e in es): self.want[k] = was
        self.want[self.key()] = self.scene()
        self.between |= {k for k in new if k not in self.want}      # one of several places of one act: nobody saw it, it is the same each time
        return new

    def look(self, tag, screen=None):
        s, k = self.scene(), self.key()
        if screen is not None and s != screen: self.bad.append(f"{tag}: the screen is not Blender's")
        if not self.glob and "KA" not in bpy.data.objects: return      # its own history can't be shown
        if k in self.between: self.want.setdefault(k, s)
        # the same without going back: Blender's own undo of these two leaves the slider where it is, and the place between a
        # join and its values shows the one or the other
        if self.kind == "join" and k in self.between or self.kind in ("join", "multires") and screen is not None: return
        if self.want.get(k) != s: self.bad.append(f"{tag}: the slider is at {info()}, that place showed {'something else' if k in self.want else 'nothing yet'}")

    def undo(self, d=-1):
        (bpy.ops.ed.undo if d < 0 else bpy.ops.ed.redo)(); self.front(); tick(); self.at += d
        self.look(f"{'undo' if d < 0 else 'redo'} to {self.at}", self.stack[self.at])

    def goto(self, p):
        runtime.goto(C, p, final=True); self.front(); tick()


def move(name, x):
    bpy.data.objects[name].location.x += x


def play_kind(kind, glob):
    other, p = "KB" if glob and kind != "delete other" else "KA", Kinds(glob, kind)
    p.do(lambda: move("KA", 1), "move")
    ends = len(p.do(KINDS[kind], kind))         # how many places it makes at the end
    p = Kinds(glob, kind)
    p.do(lambda: move("KA", 1), "move")
    p.do(lambda: move(other, 2), "move"); p.do(lambda: move("KA", 3), "move")
    was = steps()
    p.goto(p.base + 1); p.stack.append(p.scene()); p.at += 1; p.look("back")       # (the jump is on Blender's undo)
    if steps() != was: p.bad.append("a look back wrote something")
    mine = lambda: {e.seq for e in (runtime.history_of(bpy.data.objects.get("KA")) or runtime.reg().all()[0]).entries}
    old, new = mine(), p.do(KINDS[kind], kind)
    backs = [k for k, es in new.items() if any(globaltl.back_number(e) is not None for e in es)]
    made = f"new steps {[[e.meta.get('label') for e in es] for es in new.values()]}"
    if len(backs) != (glob or "KA" in bpy.data.objects and mine() != old): p.bad.append(f"{len(backs)} Back places, {made}")
    elif len(new) != len(backs) + ends: p.bad.append(f"{ends} places at the end, here {made}")
    p.undo(); p.undo(); p.undo(1); p.undo(1)
    if [e for e in was if steps().get(e) != was[e]]: p.bad.append("an older step went or changed")
    now = steps()
    left = "KB" if kind == "delete same" else "KA"
    p.do(lambda: move(left, 4), "move"); p.do(lambda: move(left, 5), "move")
    if [e for e in now if steps().get(e) != now[e]]: p.bad.append("going on lost or changed a step")
    if info()[0] != info()[1]: p.bad.append(f"slider {info()} after two more")
    n, ids = info()[1], steps()
    for q in [*range(p.base, n + 1), *range(n, p.base - 1, -1), n]:
        p.goto(q); p.look(f"goto {q}")
    if steps() != ids: p.bad.append("the walk changed the steps")
    print("ROW", "PASS" if not p.bad else "FAIL", kind, "Global" if glob else "own history", len(p.bad), "; ".join(p.bad[:4]))
    return p.bad


def test_every_kind_of_change_while_back():
    import traceback
    bad = []
    for kind in KINDS:
        for glob in (False, True):
            try: b = play_kind(kind, glob)
            except Exception as e: b = [repr(e)]; print("ROW FAIL", kind, glob, traceback.format_exc()[-300:].replace(chr(10), " | "))
            if b: bad.append((kind, glob))
    assert not bad, bad


def base_visit(ob, seed):
    """M.visit with a stroke on the base mesh: every level goes along."""
    H.enter(ob, "SCULPT"); tick()
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
        for v in ob.data.vertices[seed * 12:seed * 12 + 30]: v.co *= 1.1
        ob.data.update(); bpy.ops.object.mode_set(mode="SCULPT")
    H.enter(ob, "OBJECT"); tick()


def lift(ob, seed):
    """The base mesh changed in Object Mode, by a script."""
    ob.data.vertices[seed].co.z += 0.5; ob.data.update()


def edit(ob, seed):
    """The base mesh changed in Edit Mode."""
    import bmesh; H.enter(ob, "EDIT"); tick()
    bm = bmesh.from_edit_mesh(ob.data); bm.verts.ensure_lookup_table(); bm.verts[seed * 7].co *= 1.3; bmesh.update_edit_mesh(ob.data)
    H.enter(ob, "OBJECT"); tick()


def test_a_multires_sculpt_while_back_over_others():
    """The Back holds two whole meshes with all their levels: every level is compared, at every place, both ways.
    low: at a level that isn't the highest. "never sculpted": no step holds levels."""
    bad, visit = [], M.visit
    plays = {"base last": ((base_visit, visit, base_visit), (base_visit, visit), (visit, base_visit)),
             "visit last": ((base_visit, visit, visit), (base_visit, visit), (visit, visit)),
             "low": ((base_visit, visit, visit), (visit, base_visit), (base_visit, visit))}
    objects = {"lift last": ((base_visit, visit, lift), (base_visit, visit), (visit, lift)),
               "lift first": ((visit, lift, visit), (lift, visit), (edit, visit)),
               "never sculpted": ((lift, edit, lift), (lift, edit), (edit, lift))}

    def seen(ob):       # in Sculpt Mode Blender gives the mesh without its levels: read with the mode left
        if ob.mode != "SCULPT": return M.mesh_hash(ob)
        with runtime.suspended():
            bpy.ops.object.mode_set(mode="OBJECT"); x = M.mesh_hash(ob); bpy.ops.object.mode_set(mode="SCULPT")
        return x
    for glob, track in ((False, True), (True, True), (False, False), (True, False)):
        for name, (first, *later) in {**plays, **(objects if track else {})}.items():
            ob = M.setup(); C.scene.hindsight.use_global = glob
            if name == "low": ob.modifiers[0].levels = ob.modifiers[0].sculpt_levels = 1; tick()
            shown, tag = [M.mesh_hash(ob)], (name, "Global" if glob else "own", "Everything" if track else "sculpts")
            if track: L.track_all()
            tick(); bpy.ops.ed.undo_push(message="start"); base = info()[0]

            def act(do, seed):
                if do in (lift, edit) and ob.mode == "SCULPT": H.enter(ob, "OBJECT"); tick()
                do(ob, seed); C.view_layer.update(); L.tick_like(do.__name__); tick(); bpy.ops.ed.undo_push(message=do.__name__)
                shown.append(seen(ob))

            def look(p, why):
                if info()[0] - base != p or seen(ob) != shown[p]:
                    bad.append((*tag, why, p, info(), [q for q, x in enumerate(shown) if x == seen(ob)]))
            for i, do in enumerate(first, 1): act(do, i)
            was = steps()
            runtime.goto(C, base + 1, final=True); tick()
            if ob.mode == "SCULPT": H.enter(ob, "OBJECT"); tick(); tick()
            look(1, "Sculpt Mode of the slider left")
            if steps() != was: bad.append((*tag, "leaving Sculpt Mode made a step", info()))
            runtime.goto(C, base + 3, final=True); tick()
            for back, more in enumerate(later, 1):
                runtime.goto(C, base + back, final=True); tick(); look(back, "back")
                shown.append(shown[back])
                for do in more: act(do, len(shown)); look(len(shown) - 1, "changed there")
            n, was = len(shown) - 1, steps()
            if len({*shown}) != n - 1 or info()[1] - base != n: bad.append((*tag, "places", n, info(), len({*shown})))
            for p in (*range(n, -1, -1), *range(n + 1), 4, 3, 4, 0, 4, n, 4):
                runtime.goto(C, base + p, final=True); tick(); look(p, "walk")
            for p in (*range(n, -1, -1), *range(n + 1)):
                H.enter(ob, "SCULPT"); tick()
                runtime.goto(C, base + p, final=True); tick()
                mode = ob.mode
                H.enter(ob, "OBJECT"); tick(); tick(); look(p, f"{mode} left by hand")
            if steps() != was: bad.append((*tag, "the slider made or changed a step", [x for k, x in steps().items() if was.get(k) != x][:3]))
    print("BAD", len(bad), *bad[:12], sep="\n  ")
    assert not bad, bad[:4]


def test_a_multires_sculpt_while_back_over_another_objects():
    """Three objects with Multires in Global: the change while back is on another one than the last. saved: opened while back."""
    bad, names = [], [M.NAME, "Second", "Third"]
    for track, saved in ((True, False), (True, True), (False, False), (False, True)):
        ob = M.setup(); C.scene.hindsight.use_global = True
        for n in names[1:]:
            o = ob.copy(); o.data = ob.data.copy(); o.name = n; C.collection.objects.link(o)
        if track: L.track_all()
        for n in names:
            pick(n); H.enter(C.object, "SCULPT"); tick(); H.enter(C.object, "OBJECT"); tick()       # Sculpt Mode's own layers
        tag = ("Everything" if track else "sculpts", "opened" if saved else "")

        def all_seen():
            now, mode = C.object, C.object.mode
            with runtime.suspended():
                if mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
                x = [M.mesh_hash(bpy.data.objects[n]) for n in names]
                if mode != "OBJECT": bpy.ops.object.mode_set(mode=mode)
            assert C.object == now
            return x
        base, shown = info()[0], [all_seen()]

        def act(do, n, seed):
            if C.object.mode != "OBJECT": H.enter(C.object, "OBJECT"); tick()
            pick(names[n]); tick(); do(C.object, seed); C.view_layer.update(); L.tick_like(do.__name__); tick(); shown.append(all_seen())

        def look(p, why):
            x = all_seen()
            if info()[0] - base != p or x != shown[p]:
                bad.append((*tag, why, p, info()[0] - base, info()[1] - base, [n for n, a, b in zip(names, x, shown[p]) if a != b]))
        for i, n in enumerate((0, 1, 2, 0), 1): act(base_visit if n else M.visit, n, i)
        for back, do, n in ((2, M.visit, 1), (3, lift if track else base_visit, 0)):
            runtime.goto(C, base + back, final=True); tick(); look(back, "back")
            if saved:
                was, f = steps(), os.path.join(tempfile.mkdtemp(), "back.blend")
                bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); C.view_layer.update(); tick(); look(back, "opened")
                for p in (*range(len(shown)), back): runtime.goto(C, base + p, final=True); tick(); look(p, "walk after opening")
                if steps() != was: bad.append((*tag, "opening or the slider made or changed a step"))
            shown.append(shown[back]); act(do, n, 5 + back); look(len(shown) - 1, "changed there")
        n, was = len(shown) - 1, steps()
        if info()[1] - base != n: bad.append((*tag, "places", n, info(), base))
        for p in (*range(n, -1, -1), *range(n + 1), 0, 5, 0, 7): runtime.goto(C, base + p, final=True); tick(); look(p, "walk")
        if steps() != was: bad.append((*tag, "the slider made or changed a step"))
    print("BAD", len(bad), *bad[:12], sep="\n  ")
    assert not bad, bad[:4]


def test_a_back_is_named_by_its_place_in_the_list_shown():
    """Made in one list, read in the other: the row's number is the place that shows the same, no number where none does.
    The recorded step stays as it is."""
    for made_in, order, far in [(g, *x) for g in (True, False) for x in ((("KB", "KB", "KA", "KA", "KB", "KA"), 2), (("KB", "KA", "KB", "KA"), 1))]:
        Play(made_in)
        for n in order: move(n, 1); C.view_layer.update(); L.tick_like("move"); tick()
        pick("KA"); tick()
        runtime.goto(C, info()[0] - far, final=True); tick()
        move("KA", 2); C.view_layer.update(); L.tick_like("move"); tick()
        was, seen = steps(), set()
        for glob in (True, False):
            C.scene.hindsight.use_global = glob; pick("KA"); tick()
            rows = {pos: name for pos, name, _here in runtime.step_list(C, 99)}
            backs = {pos: name for pos, name in rows.items() if name.startswith("Back to")}
            assert len(backs) == 1, (made_in, glob, rows)
            for pos, name in backs.items():
                runtime.goto(C, pos, final=True); tick(); shown = scene()
                seen.add(name)
                if name == "Back to an earlier step":
                    for p in range(pos):
                        runtime.goto(C, p, final=True); tick()
                        assert scene() != shown, (made_in, glob, "no number, but place", p, "shows the same", rows)
                    assert glob and not made_in and far == 2, (made_in, glob, "no number", rows)
                    continue
                n = 0 if name == "Back to the start" else int(name.rsplit(" ", 1)[1])
                runtime.goto(C, n, final=True); tick()
                assert scene() == shown and n < pos, (made_in, glob, name, "goes to another place", rows)
        assert len(seen) == 2 and steps() == was, (made_in, seen, "the lists have to differ, the steps not")


def _before_another_mesh(mesh, later=False):
    """Three changes of B's mesh, B gets another mesh (later: and a change of that), the slider back to place `to`, a change: the Back shows B's own mesh as at that place, every other place what it showed, and
    the slider makes no step."""
    bad = []
    for glob in (False, True):
        for ticks in (True, False):
            for to in (0, 1, 3):
                for act in ("mesh", "move", "another"):
                    tag = f"global {glob} ticks {ticks} to {to} {act}"
                    H.fresh(); C.scene.hindsight.use_global = glob
                    a, b = H.make_mesh(300, name="A"), H.make_mesh(400, name="B")
                    C.view_layer.objects.active = b
                    L.track_all(); tick()
                    base, own = info()[0], b.data

                    def shift(x):
                        b.data.vertices[0].co.x += x; b.data.update()
                        assert runtime.commit(b, full=True) is not None, tag
                    shown = {base: scene()}
                    for x in (0.5, 1.5, 2.5):
                        shift(x); shown[info()[0]] = scene()
                    b.data = mesh(a)
                    L.tick_like("link"); tick()
                    shown[info()[1]] = scene()
                    if later:
                        shift(3.5); tick(); shown[info()[1]] = scene()
                    was, n = steps(), info()[1]
                    runtime.goto(C, base + to, final=True)
                    if ticks: tick()
                    if act == "mesh": shift(7.0)
                    elif act == "move": b.location.x = 9.0; L.tick_like("move")
                    else: b.data = a.data.copy(); L.tick_like("link")
                    tick()
                    backs = [e for e in runtime.history_of(b).entries if globaltl.back_number(e) is not None]
                    ops = {(e.meta.get("extra") or {}).get("op", e.meta.get("seq")) for e in backs}
                    at = n + 1          # one row, also across a change of mesh
                    if len(ops) != 1 or len(backs) != 1 or info()[0] != info()[1] or not at < info()[1] <= at + (2 if act == "another" and not glob else 1) or any(
                            steps().get(k) != v for k, v in was.items()):
                        bad.append((tag, "after the change", info(), n, len(backs), [v[0] for v in steps().values()]))
                    shown[at], shown[info()[1]] = shown.get(base + to), scene()
                    now, last = steps(), info()[1]
                    for p in [*range(last, base - 1, -1), *range(base, last + 1), last - 1]:
                        runtime.goto(C, p, final=True); tick()
                        if p in shown and (info()[0] != p or scene() != shown[p]):
                            bad.append((tag, "place", p, "of", last, info()))
                        if p == at and b.data != own:
                            bad.append((tag, "the Back has another mesh"))
                    if steps() != now:
                        bad.append((tag, "the slider made or changed a step", len(now), len(steps())))
                    runtime.goto(C, last, final=True); tick()
                    shift(9.0); tick()
                    if info() != (last + 1, last + 1) or any(steps().get(k) != v for k, v in now.items()):
                        bad.append((tag, "going on working", info(), last))
    for x in bad: print("KJ", x)
    assert not bad, bad[:4]


def test_a_change_while_back_before_another_mesh():
    """another object records the mesh"""
    _before_another_mesh(lambda a: a.data)


def test_a_change_while_back_before_a_mesh_of_its_own():
    """nobody else records it (a copy, Remesh, a modifier applied to a shared mesh)"""
    _before_another_mesh(lambda a: a.data.copy())


def test_a_change_while_back_before_a_mesh_of_its_own_that_changed():
    _before_another_mesh(lambda a: a.data.copy(), later=True)


def test_a_back_over_a_change_of_mesh_after_a_reopen():
    """Blender doesn't save the mesh nothing uses: the places before the Back show it all the same, and so does going on"""
    for glob in (False, True):
        for stand in (None, 1):         # saved at the end; saved below the Back, on the other mesh
            H.fresh(); C.scene.hindsight.use_global = glob
            a, b = H.make_mesh(300, name="A"), H.make_mesh(400, name="B")
            C.view_layer.objects.active = b
            L.track_all(); tick()
            base, shown = info()[0], {}

            def shift(x):
                me = bpy.data.objects["B"].data
                me.vertices[0].co.x += x; me.update()
                assert runtime.commit(bpy.data.objects["B"], full=True) is not None
                shown[info()[0]] = scene()
            shift(0.5); shift(1.5)
            b.data = a.data.copy(); L.tick_like("link"); tick(); shown[info()[1]] = scene()
            shift(3.5); tick()
            n = info()[1]
            runtime.goto(C, base + 1, final=True); tick()
            shift(7.0); tick()
            shown[n + 1], last = shown[base + 1], info()[1]
            if stand: runtime.goto(C, last - 1 - stand, final=True); tick()
            was, f = steps(), os.path.join(tempfile.mkdtemp(), "swap.blend")
            bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); C.view_layer.update(); tick()
            now = steps()       # (a loaded step prints its meshes another way: which steps, here; what they show, below)
            assert [(k, *v[:2]) for k, v in now.items()] == [(k, *v[:2]) for k, v in was.items()], (glob, stand, "the reopen")
            was = now
            for p in [*range(last, base, -1), *range(base + 1, last + 1)]:
                runtime.goto(C, p, final=True); tick()
                assert p not in shown or info()[0] == p and scene() == shown[p], (glob, stand, "place", p, "of", last, info())
            assert steps() == was, (glob, stand, "the slider")
            shift(9.0); tick()
            assert info() == (last + 1, last + 1) and all(steps().get(k) == v for k, v in was.items()), (glob, stand, info(), last)


H.run(test_a_change_in_object_mode_right_after_going_back_over_a_change_of_mesh)
H.run(test_a_move_that_ctrl_z_took_back_is_not_there_at_the_end)
H.run(test_a_scene_made_as_the_first_act_is_recorded)
H.run(test_a_scene_that_ctrl_z_brought_back_is_there_at_the_end)
H.run(test_a_change_while_back_before_another_mesh)
H.run(test_a_back_over_a_change_of_mesh_after_a_reopen)
H.run(test_a_change_while_back_before_a_mesh_of_its_own)
H.run(test_a_change_while_back_before_a_mesh_of_its_own_that_changed)
H.run(test_a_change_while_back_gets_a_back_place_before_it)
H.run(test_step_back_a_change_at_a_back_and_an_empty_back)
H.run(test_a_back_is_the_same_after_a_reopen)
H.run(test_a_back_is_named_by_its_place_in_the_list_shown)
H.run(test_every_kind_of_change_while_back)
H.run(test_a_multires_sculpt_while_back_over_others)
H.run(test_a_multires_sculpt_while_back_over_another_objects)
H.finish()
