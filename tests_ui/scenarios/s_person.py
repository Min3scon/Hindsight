"""Scenes as a person plays them (keys, strokes, slider, step list, Blender's undo). After every action: each object
is as it was when the step its history stands at was made, and no step is gone that the person didn't replace."""
import hashlib
import os

import bmesh
import bpy
from bpy_extras import view3d_utils

import common as C

SCENES = {
    "p01": "g s add g r dup g j2,5 U10 Y10 B g s A k k J1,3 u2 y2 del u1 r g save s J0,4 g r <1 >1 k",
    "p02": "k k k k J1,3,2,4 k U10 Y10 k k g j3 go k k B k k u3 y3 A j2,6 gn k save k J0,3 k U10 k",
    "p03": "g r k del u1 g del u1 U2 Y2 B s del u2 y1 A g j1 del u1 r add s del u1 g J0,3 U10 Y10 k save del u1 g",
    "p04": "e g x s j2,4 u2 y2 e tab J1,3 x U10 Y10 g B e x A s u3 k save e J0,2 u1 x g r",
    "p05": "g r s k <2 >1 <1 >2 g s <3 u1 >1 y1 B g r <2 A k >1 dup g r <2 U10 Y10 >2 s save <3 >3 g",
    "p06": "g B g r A s go J1,3 g gn k J0,2 B s go u2 y2 del u1 gn g A r go U10 Y10 J1,4 k save gn g r J0,3 s go",
    "p07": "w g m w J1,3 m s U10 Y10 w B w g A m u3 y2 j1,4 dup w m g j2 u1 save w J0,3 m r U10 g",
    "p08": "g dup g s dup r g A s J1,4 U10 Y10 B dup g del u1 s A del u2 y1 g j2,5 k save dup g J0,3 u3 g r",
    "p09": "k g r s J2 save g k J1 u1 save y1 r B g j1 save s A k j2,0,3 del u1 save g r U10 Y10 save k J0,2 g",
    "p10": "add k k U10 Y10 k k U10 k add s k U10 Y10 U10 Y10 A k k U10 Y3 g J0,2 k save k k U10 Y10 g k s",
    "p11": "g j0 g j0 r k j0,1,0,1 s g U2 Y1 k U1 Y2 j0,2,1 del U1 g del U2 Y1 B g J0,1 U3 Y10 A k save U10 g r s J1,3 g",
    "p12": "k add e s B m g A w j3,1 e go dup x del u1 k <2 U10 Y10 J2,5 B k s u2 save gn A g r x J0,3 del u1 w g",
    "a01": "g s aoff j1 del u1 u2 J2,0 y1 aon g J0,3",
    "a02": "g aoff g r aon j1 del u1 u2 y1 J0,3 g",
    "a03": "g s j1 aoff r del u2 J0,1 y1 aon g J0,3",
    "a04": "g ld g s A j1 del u1 u2 y1 g J0,3",
    "a05": "g ld g s j2 del u1 u3 y1 g J0,4 A k J1,3",
    "a06": "g s sc2 add g sc1 j1 del u1 u2 y1 g sc2 J0,2 sc1 g",
    "a07": "g s scl g sc1 j1 del u1 u2 y1 g sc2 J0,3 sc1 g",
    "a08": "par g B g A s j2 del u1 u2 y1 g J0,3 B g",
    "a09": "par g B g s j2 all del u1 u2 J1,3 y1 g J0,4",
    "f1": "g s fon s fdel j1,0,2 u1 g J0,3 B g",
    "f2": "g fon k s del foff j1 g u2 y1 J0,3 A g fon r foff J0,2 g",
    "c1": "g dup g s dup r g A s J1,4 del u1 s k save dup g J0,3",
    "c2": "g dup g k save dup g J0,3",
    "c3": "g dup g s k dup g J0,3",
    "b06": "g sc2 add g sc1 J0,2,0,2",
    "b07": "g sc2 add g sc1 g",
    "b09": "g s all del u1 J0,2",
    "b10": "g s j1 all del u1 u2 y1 g J0,3",
    "a10": "g s j1 ren del u1 u2 y1 g J0,3",
    "a11": "g s j1 del add nameA g u2 y1 J0,3 g",
    "a12": "g s j1 del add nameA s u1 u3 y2 J0,4 g",
    "a13": "gu0 g s j1 del j0,2 u1 y1 g gu1 g u2 J0,3",
    "a14": "us2 g s k j1 del u1 u2 y1 g J0,3",
    "a15": "us256 g s r k g s r g s r j3 del U10 Y10 U20 Y5 g J0,5",
    "a16": "scr g s j1 del u1 u2 y1 g J0,3 B g",
    "a17": "scrA g s j1 del u1 u2 y1 g J0,3",
    "a18": "scrU g s j1 del u1 u2 y1 g J0,3",
}


def look(ob):
    me = ob.data
    if ob.mode == "EDIT":
        bm = bmesh.from_edit_mesh(me)
        dl = bm.verts.layers.deform.active
        co = [round(c, 4) for v in bm.verts for c in v.co]
        fa = sorted(tuple(sorted(v.index for v in f.verts)) for f in bm.faces)
        wt = [(v.index, round(w, 3)) for v in bm.verts if dl for w in v[dl].values()]
    else:
        co = [round(c, 4) for v in me.vertices for c in v.co]
        fa = sorted(tuple(sorted(p.vertices)) for p in me.polygons)
        wt = [(v.index, round(g.weight, 3)) for v in me.vertices for g in v.groups]
    h = [hashlib.sha1(repr(x).encode()).hexdigest()[:6] for x in ([c + 0.0 for c in co], fa, wt)]
    val = [round(v, 3) + 0.0 for v in (*ob.location, *ob.rotation_euler, *ob.scale)]
    return (*h, *val, *((m.type, getattr(m, "levels", 0)) for m in ob.modifiers))


class Play:
    def __init__(self, d):
        self.d, self.truth, self.mine, self.notes, self.bad = d, {}, set(), [], []
        self.off, self.trace, self.paused = False, [], set()

    def state(self):
        """{uid: (step ids, cursor, look or names, away)}"""
        R, out, uids = C.mod("runtime"), {}, {}
        obs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        self.before, self.seen, self.name = getattr(self, "seen", {}), {o.name: look(o) for o in obs}, {}
        for o in obs:
            h = R.history_of(o)
            if h is not None:
                uids[h.uid], self.name[h.uid] = self.seen[o.name], o.name
        self.mine |= set(uids)
        names = tuple(sorted(o.name for o in obs))
        for uid, h in R._REG.histories.items():
            if uid not in uids and uid in self.mine:
                now = None                              # its object isn't in the scene at the moment
            else:
                now = uids.get(uid, names if len(bpy.data.scenes) == 1 else None)
            away = h.away() if hasattr(h, "away") else bool(getattr(h, "loose", ()))
            ids = [(e.meta.get("label"), round(e.meta.get("time") or 0, 2)) for e in h.entries]
            out[uid] = (ids, h.cursor, now, away)
            self.trace.append(f"{str(uid)[:4]} {h.cursor}/" + ",".join(f"{e.seq}:{e.meta.get('label')}:{e.meta.get('time') or 0:.2f}" for e in h.entries))
        return out

    def where(self):
        ob, w = bpy.context.view_layer.objects.active, bpy.context.window_manager.windows
        return (ob and (ob.name, ob.mode, ob.select_get(), ob.visible_get()), bpy.context.area and bpy.context.area.type,
                [m.bl_idname for x in w for m in getattr(x, "modal_operators", ())], len(w))

    def active(self):
        ob = bpy.context.view_layer.objects.active
        h = ob and C.mod("runtime").history_of(ob)
        return h.uid if h else None

    def key(self, uid, s):
        return uid, s[0][s[1] - 1] if s[1] else "start"

    def say(self, what, why):
        self.bad.append(f"{what}:{why}")

    def change(self, what, was):
        """The person made a change: a step, and only steps after the old position are gone"""
        now = self.state()
        self.trace.append(what)
        if self.off or self.active() in self.paused:                     # recording is paused: no step is right, none may go
            new = [i[0] for u, s in now.items() for i in s[0] if i not in was.get(u, ([],))[0]]
            if new:
                self.say(what, f"STEP while paused {new}")
            return self.together(what, was)
        if {u: s[2] for u, s in was.items()} == {u: s[2] for u, s in now.items()} and \
                sum(len(s[0]) for s in now.values()) == sum(len(s[0]) for s in was.values()):
            return self.notes.append(f"noop {what} {self.where()}")
        for uid, s in was.items():
            gone = [i for i in s[0][:s[1]] if i not in now.get(uid, ([],))[0]]
            if gone:
                self.say(what, f"CUT {len(gone)} before the position {[g[0] for g in gone]}")
        for uid in set(now) - set(was):         # its first step: the start is what was there before
            if self.before.get(self.name.get(uid)) is not None:
                self.truth.setdefault((uid, "start"), self.before[self.name[uid]])
        for uid, s in now.items():
            new = [i for i in s[0] if i not in was.get(uid, ([],))[0]]
            if s[2] is not None and (new or self.key(uid, s) not in self.truth):
                self.truth[self.key(uid, s)] = s[2]
        if not any(i not in was.get(u, ([],))[0] for u, s in now.items() for i in s[0]):
            self.say(what, "NOSTEP")

    def together(self, what, was, strict=False):
        now = self.state()
        for uid, s in was.items():
            gone = [i[0] for i in s[0] if i not in now.get(uid, ([],))[0]]
            if gone:
                self.say(what, f"LOST {gone}")
        for uid, s in now.items():
            k = self.key(uid, s)
            if s[2] is None or self.off or uid in self.paused:
                continue
            if k not in self.truth:
                self.truth[k] = s[2]
                self.notes.append(f"own {what} {k[1][0] if s[1] else k[1]}")
            elif self.truth[k] != s[2] and (strict or not s[3]):
                fits = [i for i in range(len(s[0]) + 1) if self.truth.get(self.key(uid, (s[0], i))) == s[2]]
                self.say(what, f"WRONG at {s[1]}/{len(s[0])}, on screen {fits}")

    def mid(self):
        win, area, reg, ui, space = self.d.view3d()
        return dict(x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)

    def mode(self, m):
        ob = bpy.context.view_layer.objects.active
        if ob and ob.mode != m:
            with self.d.override():
                bpy.ops.object.mode_set('EXEC_DEFAULT', True, mode=m)
        yield 0.4

    def keys(self, *ks):
        self.d.ev("MOUSEMOVE", **self.mid())
        yield 0.1
        for k in ks:
            if k.startswith("="):
                C.type_text(self.d, k[1:])
            else:
                self.d.key(k)
            yield 0.25

    def pick(self, name):
        yield from self.mode("OBJECT")
        ob = bpy.data.objects.get(name)
        if ob is None:
            return self.notes.append("nopick " + name)
        win, area, reg, ui, space = self.d.view3d()
        p = view3d_utils.location_3d_to_region_2d(reg, space.region_3d, ob.matrix_world.translation)
        yield from self.d.click(reg, p.x, p.y)
        yield 0.5
        a = bpy.context.view_layer.objects.active
        if a is None or a.name != name:
            self.notes.append(f"missed {name} {self.where()}")
            self.d.shot("missed")
            with self.d.override():
                bpy.ops.object.select_all(action="DESELECT")
                ob.select_set(True)
                bpy.context.view_layer.objects.active = ob
                bpy.ops.ed.undo_push(message="Select")
            yield 0.4

    def click_list(self, pos):
        """The step list's button for a position, found the way a person sees it: by what is under the mouse"""
        d = self.d
        yield from C.show_sidebar_tab(d, "Undo History")
        win, area, reg, ui, space = d.view3d()
        wm = bpy.context.window_manager
        for y in range(ui.y + ui.height - 30, ui.y + 10, -9):
            d.ev("MOUSEMOVE", x=ui.x + ui.width // 2 - 20, y=y)
            yield 0.05
            wm.clipboard = ""
            with d.override(region_type="UI"):
                try:
                    bpy.ops.ui.copy_python_command_button()
                except RuntimeError:
                    continue
            if f"hindsight.goto(position={pos})" in wm.clipboard:
                d.ev("LEFTMOUSE", "PRESS")
                yield 0.05
                d.ev("LEFTMOUSE", "RELEASE")
                yield 1.0
                return
        self.notes.append(f"LISTBYOP {pos}")
        with d.override():
            bpy.ops.hindsight.goto('INVOKE_DEFAULT', True, position=pos)
        yield 1.0

    def extra(self, t):
        ctx, O = bpy.context, bpy.data.objects
        if t == "add":
            self.adds = getattr(self, "adds", 0) + 1
            bpy.ops.mesh.primitive_uv_sphere_add('INVOKE_DEFAULT', True, segments=32, ring_count=16, location=(0, -3 * self.adds, 0))
            bpy.ops.view3d.view_selected()
        elif t == "ld":
            bpy.ops.object.duplicate_move_linked('EXEC_DEFAULT', True, TRANSFORM_OT_translate={"value": (0, 1, 0)})
        elif t == "all":
            bpy.ops.object.select_all('EXEC_DEFAULT', True, action="SELECT")
        elif t == "par":
            O["B"].select_set(True)
            bpy.ops.object.parent_set('EXEC_DEFAULT', True, type="OBJECT", keep_transform=True)
            O["B"].select_set(False)
        elif t in ("ren", "nameA"):
            ctx.view_layer.objects.active.name = "Z" if t == "ren" else "A"
            bpy.ops.ed.undo_push(message="Rename")
        elif t == "fon":
            if "Left out" not in bpy.data.collections:
                bpy.ops.object.move_to_collection('EXEC_DEFAULT', True, collection_index=0, is_new=True, new_collection_name="Left out")
                ctx.view_layer.active_layer_collection = ctx.view_layer.layer_collection.children["Left out"]
                self.notes.append(f"filter_add {bpy.ops.hindsight.filter_add('INVOKE_DEFAULT', True)}")
            ctx.scene.hindsight.filter_mode = "BLACKLIST"
            bpy.ops.ed.undo_push(message="Filter")
            self.notes.append(f"left out: {[c.name for c in bpy.data.collections if c.name == 'Left out']} {ctx.scene.hindsight.filter_mode}")
        elif t in ("foff", "fdel"):
            ctx.scene.hindsight.filter_mode = "NONE"
            bpy.ops.ed.undo_push(message="Filter")
            if t == "fdel":
                bpy.ops.object.delete('EXEC_DEFAULT', True)
        elif t == "scl":
            bpy.ops.scene.new('EXEC_DEFAULT', True, type="LINK_COPY")
        elif t == "sc2" and len(bpy.data.scenes) == 1:
            bpy.ops.scene.new('EXEC_DEFAULT', True, type="EMPTY")
            ctx.window.scene.hindsight.use_global = True
        else:
            ctx.window.scene = bpy.data.scenes[0 if t == "sc1" else 1]
            bpy.ops.ed.undo_push(message="Scene")

    def act(self, t):
        d, was = self.d, self.state()
        ob = bpy.context.view_layer.objects.active
        if t in ("g", "r", "s", "e", "x", "m", "dup", "del", "ld", "k", "w") and (ob is None or not ob.select_get()):
            self.notes.append(f"nothing selected before {t} {self.where()}")     # a person clicks an object first
            yield from self.act("A" if "A" in bpy.data.objects else "B")
        if t in ("A", "B"):
            yield from self.pick(t)
            with d.override():
                bpy.ops.view3d.view_selected()
        elif t in ("add", "ld", "all", "par", "ren", "nameA", "sc1", "sc2", "scl", "fon", "foff", "fdel"):
            yield from self.mode("OBJECT")
            was = self.state()
            with d.override():
                self.extra(t)
            yield 1.2
            self.change(t, was) if t in ("add", "ld", "par") else self.together(t, was)
        elif t in ("go", "gn"):
            if bpy.context.scene.hindsight.use_global != (t == "go"):
                with d.override():
                    bpy.ops.hindsight.toggle_global('INVOKE_DEFAULT', True)
            yield 0.8
            if bpy.context.scene.hindsight.use_global != (t == "go"):
                self.notes.append("toggle failed " + t)
            self.together(t, was)
        elif t[0] in "<>":
            for k in range(int(t[1:])):
                with d.override():
                    try:
                        getattr(bpy.ops.hindsight, "step_back" if t[0] == "<" else "step_forward")('INVOKE_DEFAULT', True)
                    except RuntimeError as e:
                        self.notes.append(f"{t} refused {str(e)[:60]}")
                yield 0.7
                self.together(f"{t}#{k + 1}", was, strict=True)
                was = self.state()
        elif t in ("aoff", "aon"):
            uid = self.active()
            with d.override():
                getattr(bpy.ops.hindsight, "turn_off" if t == "aoff" else "turn_on")('INVOKE_DEFAULT', True)
            yield 1.0
            if t == "aoff":
                self.paused.add(uid)
            else:
                self.paused.clear()
                self.change(t, was)
        elif t[:2] in ("gu", "us"):
            ed = bpy.context.preferences.edit
            if t[:2] == "gu":
                ed.use_global_undo = t == "gu1"
            else:
                ed.undo_steps = int(t[2:])
            yield 0.3
        elif t.startswith("scr"):
            def after(*a):
                A, B = bpy.data.objects.get("A"), bpy.data.objects.get("B")
                if A is None or B is None:
                    return
                if t == "scr" and abs(B.location.z - A.location.x) > 1e-5:
                    B.location.z = A.location.x
                elif t == "scrA" and A.scale.x > 1.15:
                    A.scale.x = 1.15
                elif t == "scrU":
                    A.location.y += 0.01
            H = bpy.app.handlers
            (H.undo_post if t == "scrU" else H.depsgraph_update_post).append(after)
            yield 0.3
        elif t in ("g", "r", "s", "e", "x", "m", "dup", "del"):
            yield from self.mode("OBJECT")
            was, self.n = self.state(), getattr(self, "n", 0) + 1
            ks = {"g": ("G", "=x0." + str(self.n), "RET"), "r": ("R", "=z" + str(9 + self.n), "RET"),
                  "s": ("S", "=1." + str(self.n), "RET"), "e": ("TAB", "A", "S", "=z0.7", "RET", "TAB"),
                  "x": ("TAB", "A", "E", "=0.2", "RET", "TAB"), "dup": None, "del": ("DEL",), "m": None}[t]
            if t == "m":
                d.ev("MOUSEMOVE", **self.mid())
                yield 0.1
                d.key(("ONE", "TWO", "THREE")[self.n % 3], ctrl=True)
            elif t == "dup":
                d.ev("MOUSEMOVE", **self.mid())
                yield 0.1
                d.key("D", shift=True)
                yield 0.3
                yield from self.keys("=y1", "RET")
            else:
                yield from self.keys(*ks)
            yield 1.0
            self.change(t, was)
        elif t in ("k", "K", "w"):
            yield from self.mode("WEIGHT_PAINT" if t == "w" else "SCULPT")
            self.n = getattr(self, "n", 0) + 1
            was = self.state()
            yield from C.real_stroke(d, self.n)
            yield 0.6
            self.change(t, was)
            if t != "K":
                was = self.state()
                yield from self.mode("OBJECT")
                self.together(t + "-out", was)
        elif t[0] in "jJ":
            i = C.info(d)
            if i is None:
                return self.notes.append("noslider " + t)
            to = [min(int(p), i["len"]) for p in t[1:].split(",")]
            for p in to:
                self.trace.append(f"to {p}")
                yield from C.drag_slider_to(d, p)
                yield 1.2 if t[0] == "J" else 0.6
                at = (C.info(d) or {}).get("pos")
                if at != p:
                    self.say(t, f"slider at {at}")
                self.together(t, was, strict=True)
                was = self.state()
        elif t[0] == "l":
            yield from self.click_list(int(t[1:]))
            self.together(t, was, strict=True)
        elif t == "uh":
            first = self.first
            for item in (1, 2, 3):
                with d.override():
                    bpy.ops.ed.undo_history(item=item)
                yield 1.0
                if look(bpy.data.objects["A"]) == first:
                    break
            self.notes.append(f"undo history item {item}")
            self.together(t, was)
        elif t[0] in "uyUY":
            d.ev("MOUSEMOVE", **self.mid())
            yield 0.2
            for k in range(int(t[1:])):
                d.key("Z", ctrl=True, shift=t[0] in "yY")
                yield 0.9 if t[0] in "uy" else 0.03
                if t[0] in "uy":
                    self.together(f"{t}#{k + 1}", was)
                    was = self.state()
            yield 1.5
            self.together(t, was)
        elif t == "tab":
            yield from self.keys("TAB", "TAB")
            yield 0.6
            self.together(t, was)
        elif t in ("off", "on"):
            with d.override():
                getattr(bpy.ops.hindsight, "turn_" + t)('INVOKE_DEFAULT', True)
            yield 1.0
            self.off = t == "off"
            if t == "on":
                self.change(t, was)
        elif t == "save":
            with d.override():
                bpy.ops.wm.save_mainfile()
                bpy.ops.wm.open_mainfile(filepath=bpy.data.filepath, load_ui=False)
            yield 1.5
            self.together(t, was)


def why(p):
    """What a step that is made holds, and who made it; who marked an object as changed"""
    import sys
    import traceback
    D, R = C.mod("datarec"), C.mod("runtime")
    real, marked, old = D._commit, {}, D._DIRTY

    def who(n=9):
        return "<".join(f"{f.name}:{f.lineno}" for f in traceback.extract_stack()[-n:-2][::-1])

    class Dirty(dict):
        def __setitem__(self, k, v):
            marked[k] = who()
            super().__setitem__(k, v)

    new = Dirty(old)
    for m in list(sys.modules.values()):
        if getattr(m, "_DIRTY", None) is old:
            m._DIRTY = new

    def _commit(label, *a, **k):
        at = {u[:4]: (h.cursor, len(h.entries)) for u, h in R._REG.histories.items()}
        ob = bpy.data.objects.get("A")
        scr = ob and [round(v, 4) for v in (*ob.location, *ob.scale)]
        out = real(label, *a, **k)
        for st in out or ():
            recs = [f"{r.target[:4]}.{r.adapter} " + str({q: (str(x)[:150], str(y)[:150]) for q, (x, y) in list(r.changes.items())[:6]})
                    for r in (st.records or ())]
            p.trace.append(f"MADE {label} seq {st.seq} kind {st.kind} of {str(st.target)[:4]} cursors {at} A {scr} "
                           f"extra {sorted(st.extra or {})} recs {recs[:4]} by {who()} MARKED {marked.get(st.target)}")
        return out
    D._commit = _commit


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    name, g = d.args["scene"], d.args.get("g") == "1"
    C.fresh_sphere(d, "A", segments=64, rings=32)
    with d.override():
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.8, location=(0, 3, 0))
        bpy.context.active_object.name = "B"
        for n in "AB":
            bpy.data.objects[n].vertex_groups.new(name="G")
        bpy.ops.object.select_all(action="DESELECT")
        a = bpy.data.objects["A"]
        a.select_set(True)
        bpy.context.view_layer.objects.active = a
        bpy.ops.view3d.view_selected()
        bpy.context.scene.hindsight.use_global = g
        path = os.path.join(d.out, "scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    yield 1.0
    bpy.context.view_layer.objects.active = bpy.data.objects["A"]
    p = Play(d)
    for u, s in p.state().items():
        p.truth[p.key(u, s)] = s[2]
    yield from C.warm_up(d)
    if d.args.get("why") == "1":
        why(p)
    for n, t in enumerate(SCENES[name].split()):
        yield from p.act(t)
        if n == 0:
            p.first = look(bpy.data.objects["A"])
    yield from p.mode("OBJECT")
    g = bpy.context.scene.hindsight.use_global
    for who in ("",) if g else ("A", "B"):           # at the end every position, one after the other, by the slider
        if who:
            if who not in bpy.data.objects:
                continue
            yield from p.pick(who)
        i = C.info(d)
        if i and i["len"]:
            yield from p.act("j" + ",".join(str(q) for q in (0, *range(i["len"], -1, -1), i["len"])))
    d.note("play", {"bad": p.bad, "notes": p.notes, "trace": p.trace, "steps": sum(len(s[0]) for s in p.state().values())})
    d.check("every step and every shape", not p.bad, p.bad)
    d.shot("end")
