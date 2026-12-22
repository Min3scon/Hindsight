"""A person at work in a real Blender window: what s_day1 to s_day5 share.

Every action goes through ``act``. After it the scene is read with Blender's own data only (no Hindsight code) and
kept as the truth of the step the history is on. Whenever the history comes back to that step (Ctrl+Z, slider, a
reopened file) the scene must be the same again. Four kinds of finding, in <out>/day.json and the log:
  FAULT   a step gives back something else, steps vanish, an error in the console
  SILENT  an action changed the scene and no step was made: a jump away and back loses it
  PUZZLE  a user would not understand it (an action refused, no slider while there is history)
  SLOW    an action or a jump that took over 1.5 s
"""
import copy
import hashlib
import json
import math
import os
import random
import time

import bmesh
import bpy
import common as C
import numpy as np

DIGITS = dict(zip("0123456789", C._DIGITS))
DIGITS.update({"-": "MINUS", ".": "PERIOD"})


def _h(*parts):
    h = hashlib.blake2b(digest_size=8)
    for p in parts:
        h.update(p.tobytes() if isinstance(p, np.ndarray) else repr(p).encode())
    return h.hexdigest()


def _get(coll, attr, n, dtype=np.float32):
    a = np.zeros(len(coll) * n, dtype)
    coll.foreach_get(attr, a)
    return np.round(a, 4) + 0.0 if dtype == np.float32 else a


def _props(x):
    out = []
    for p in x.bl_rna.properties:
        if p.is_readonly or p.type not in {"FLOAT", "INT", "BOOLEAN", "ENUM"}:
            continue
        if p.identifier in {"show_expanded", "is_active", "execution_time", "show_in_editmode", "show_on_cage"}:
            continue
        v = getattr(x, p.identifier)
        if getattr(p, "is_array", False):
            v = tuple(round(float(q), 4) for q in v)
        out.append((p.identifier, round(v, 4) if isinstance(v, float) else str(v)))
    return out


def _curves(action):
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    return [f for la in action.layers for s in la.strips for b in s.channelbags for f in b.fcurves]


def _anim(idb):
    ad = idb.animation_data if idb else None
    if not ad:
        return None
    keys = [] if not ad.action else [(f.data_path, f.array_index, [tuple(round(c, 3) for c in k.co)
                                                                 for k in f.keyframe_points])
                                     for f in _curves(ad.action)]
    return sorted(keys), sorted((f.data_path, f.array_index, f.driver.expression) for f in ad.drivers)


def read_object(ob):
    """Everything of one object a user can see, as {part: hash}. shortcut: multires displacement can't be read
    through Python, so only the evaluated shape in Object Mode covers it."""
    r = {"place": _h([[round(c, 4) + 0.0 for c in row] for row in ob.matrix_basis]),
         "parent": ob.parent.name if ob.parent else None,
         "modifiers": _h([(m.type, m.name, _props(m)) for m in ob.modifiers]),
         "constraints": _h([(c.type, c.name, _props(c)) for c in ob.constraints]),
         "materials": _h([(s.material.name, [round(c, 4) for c in s.material.diffuse_color]) if s.material else None
                          for s in ob.material_slots]),
         "animation": _h(_anim(ob))}
    if ob.type == "ARMATURE":
        if ob.mode != "EDIT":
            r["bones"] = _h([(b.name, [round(c, 4) for c in (*b.head_local, *b.tail_local)]) for b in ob.data.bones])
        r["pose"] = _h([(b.name, [[round(c, 4) + 0.0 for c in row] for row in b.matrix_basis],
                         [(c.type, _props(c)) for c in b.constraints]) for b in ob.pose.bones])
    if ob.type != "MESH":
        return r
    me = ob.data
    if ob.mode == "EDIT":
        bm = bmesh.from_edit_mesh(me)
        r["points"] = _h([[round(c, 4) + 0.0 for c in v.co] for v in bm.verts])
        r["faces"] = _h([([v.index for v in f.verts], f.material_index, f.smooth) for f in bm.faces])
        return r
    r["points"] = _h(_get(me.vertices, "co", 3))
    r["faces"] = _h(_get(me.loops, "vertex_index", 1, np.int32), _get(me.polygons, "loop_start", 1, np.int32),
                    _get(me.polygons, "material_index", 1, np.int32), _get(me.polygons, "use_smooth", 1, bool))
    mask = me.attributes.get(".sculpt_mask")
    r["mask"] = _h(_get(mask.data, "value", 1)) if mask and np.any(_get(mask.data, "value", 1)) else None
    r["weights"] = _h([g.name for g in ob.vertex_groups],
                      [[(g.group, round(g.weight, 4)) for g in v.groups] for v in me.vertices]
                      if ob.vertex_groups else None)
    sk = me.shape_keys
    r["shape keys"] = _h([(k.name, round(k.value, 4), _h(_get(k.data, "co", 3))) for k in sk.key_blocks],
                         _anim(sk)) if sk else None
    if ob.mode == "OBJECT" and any(m.type == "MULTIRES" for m in ob.modifiers):
        ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        r["evaluated"] = _h(_get(ev.to_mesh().vertices, "co", 3))
        ev.to_mesh_clear()
    return r


class Person:
    def __init__(self, d, name, seed=1):
        self.d, self.name, self.n, self.rnd = d, name, 0, random.Random(seed)
        self.truth, self.saved, self.lost = {}, {}, {}
        self.log, self.found, self.t_part = [], [], time.time()

    # ---------------------------------------------------------------- reading
    def where(self):
        """(whose history, position, length) as the slider and the panel show it."""
        i = C.info(self.d)
        if i is None:
            return None, 0, 0
        ob = bpy.context.view_layer.objects.active
        return ("ALL" if i["global"] else ob.name if ob else "?"), i["pos"], i["len"]

    def scene_now(self, key):
        obs = bpy.context.scene.objects if key == "ALL" else [o for o in [bpy.data.objects.get(key or "")] if o]
        if any(o.mode == "SCULPT" and o.use_dynamic_topology_sculpting for o in obs):
            with self.d.override():
                bpy.ops.ed.flush_edits()
        return {(o.name, part): v for o in obs for part, v in read_object(o).items()}

    @staticmethod
    def differs(a, b):
        """Parts that differ; points and faces are read differently in Edit Mode, so only what both have."""
        names = {k[0] for k in a} ^ {k[0] for k in b}
        return sorted({f"{n}: is there only once" for n in names}
                      | {f"{k[0]}: {k[1]}" for k in a.keys() & b.keys() if a[k] != b[k]})

    def report(self, kind, label, detail):
        self.found.append({"kind": kind, "action": self.n, "label": label, "detail": str(detail)[:700],
                           "before": [x["label"] for x in self.log[-8:]]})
        self.d.log(f"{kind} #{self.n} {label}: {str(detail)[:300]}")

    # ---------------------------------------------------------------- acting
    def act(self, label, fn, settle=0.3):
        self.n += 1
        before, mark, t = self.where(), self.d.console_mark(), time.time()
        try:
            r = fn()
            if hasattr(r, "__next__"):
                yield from r
        except Exception as e:
            self.report("PUZZLE", label, "refused: " + repr(e)[:250])
        yield settle
        took = time.time() - t - settle
        text = self.d.console_since(mark)
        if "Traceback" in text:
            self.report("FAULT", label, "error in the console: " + text[text.rfind("Traceback"):][-600:])
        after = self.where()
        self.log.append({"n": self.n, "label": label, "mode": bpy.context.mode, "at": after, "s": round(took, 2)})
        if took > 1.5 and not label.startswith(("render", "save", "open")):
            self.report("SLOW", label, f"{took:.1f} s")
        self.judge(label, before, after)
        if self.n % 25 == 0:
            self.d.shot(f"{self.name}_{self.n:03d}")
            yield 0.1

    def judge(self, label, before, after):
        key, pos, n = after
        if key is None:
            return
        now, t = self.scene_now(key), self.truth.setdefault(key, {})
        if pos == n and (key != before[0] or n != before[2] or pos != before[1]) and not label.startswith("go:"):
            for p in [p for p in t if p >= pos]:      # a new step: what lay ahead of it is gone
                del t[p]
            t[pos] = now
        elif key == before[0] and pos == before[1] and n == before[2]:
            diff = self.differs(t[pos], now) if pos in t else []
            if diff:
                self.lost.setdefault((key, pos), set()).update(diff)
                self.report("SILENT", label, f"step {pos} of {n}: {diff}")
            t[pos] = now
        else:
            if key == before[0] and n < before[2] and label.startswith("go:"):
                self.report("FAULT", label, f"history went from {before[2]} to {n} steps by looking")
            self.compare(label, key, pos, now)

    def compare(self, label, key, pos, now):
        known = self.truth.get(key, {}).get(pos)
        if known is None:
            return None
        diff = self.differs(known, now)
        if diff:
            self.report("FAULT", label, f"step {pos} is not what it was then: {diff}"
                        + (" (changed there without a step)" if (key, pos) in self.lost else ""))
            self.truth[key][pos] = now                # one report per step, not one per visit
        return not diff

    # ---------------------------------------------------------------- hands
    def op(self, idname, label=None, **kw):
        """A menu entry or a button: the operator with its own undo push, in the 3D view."""
        def go():
            with self.d.override():
                a, b = idname.split(".")
                if "CANCELLED" in getattr(getattr(bpy.ops, a), b)("EXEC_DEFAULT", True, **kw):
                    raise RuntimeError("cancelled")
        yield from self.act(label or idname + (" " + str(kw)[:60] if kw else ""), go)

    def field(self, label, fn):
        """A value typed into a field: the change, then the undo push Blender's own interface makes."""
        def go():
            fn(bpy.context.view_layer.objects.active)
            with self.d.override():
                bpy.ops.ed.undo_push(message=label)
        yield from self.act("set " + label, go)

    def hover(self):
        win, area, reg, ui, space = self.d.view3d()
        self.d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)

    def keys(self, text, label=None):
        """'G X 1.5 RET', 'ctrl+Z', 'ctrl+shift+Z': real key events over the 3D view."""
        def go():
            self.hover()
            yield 0.03
            for word in text.split():
                *mods, k = word.split("+")
                kw = {m: True for m in mods}
                if k[0] in "0123456789-." and not mods:
                    for ch in k:
                        self.d.ev(DIGITS[ch], "PRESS", unicode=ch)
                        self.d.ev(DIGITS[ch], "RELEASE")
                else:
                    self.d.key(k, **kw)
                yield 0.05
        yield from self.act(label or "keys " + text, go)

    def undo(self, times=1):
        for _ in range(times):
            yield from self.keys("ctrl+Z", "go: Ctrl+Z")

    def redo(self, times=1):
        for _ in range(times):
            yield from self.keys("ctrl+shift+Z", "go: Ctrl+Shift+Z")

    def stroke(self, times=1, ctrl=False, quick=False):
        def go():
            win, area, reg, ui, space = self.d.view3d()
            a, r = self.rnd.uniform(0, math.pi), min(reg.width, reg.height) * self.rnd.uniform(0.05, 0.14)
            cx = reg.width * 0.5 + self.rnd.uniform(-1, 1) * reg.height * 0.12
            cy = reg.height * 0.5 + self.rnd.uniform(-1, 1) * reg.height * 0.12
            pts = [(cx + r * math.cos(a) * (i / 6 - 1), cy + r * math.sin(a) * (i / 6 - 1)) for i in range(13)]
            yield from self.d.drag(reg, pts, step_wait=0.012, ctrl=ctrl)
        if not getattr(self.d, "_warmed", False):
            self.d._warmed = True
            yield from C.warm_up(self.d)
        for _ in range(times):
            yield from self.act(f"stroke in {bpy.context.mode}", go, settle=0.02 if quick else 0.4)

    def mode(self, m):
        yield from self.op("object.mode_set", "mode " + m, mode=m)

    def pick(self, *names):
        """Click objects: select them, the last one active."""
        def go():
            for o in bpy.context.scene.objects:
                o.select_set(o.name in names)
            bpy.context.view_layer.objects.active = bpy.data.objects[names[-1]]
            with self.d.override():
                bpy.ops.ed.undo_push(message="Select")
        yield from self.act("select " + ", ".join(names), go)

    def slide(self, share=None, pos=None):
        """Drag the slider with the mouse to a share of the history or to a step."""
        key, at, n = self.where()
        if not n:
            return
        want = pos if pos is not None else round(share * n)

        def go():
            if C.slider_layout(self.d) is None:
                self.report("PUZZLE", "slider", f"no slider in {bpy.context.mode} with {n} steps")
                with self.d.override():
                    C.mod("runtime").goto(bpy.context, want)
            else:
                yield from C.drag_slider_to(self.d, want)
        yield from self.act(f"go: slider to {want} of {n}", go, settle=0.25)

    def look_back(self, places=3):
        """Compare versions: a few places in the past, then back to now."""
        for _ in range(places):
            yield from self.slide(share=self.rnd.random())
        yield from self.slide(share=1)

    def walk(self, title, most=22):
        """Does every step give back what was there then? Up to `most` known steps in a mixed order."""
        self.d.shot(f"{self.name}_{title}")
        key, at, n = self.where()
        known = sorted(self.truth.get(key, {}))
        some = known if len(known) <= most else self.rnd.sample(known, most)
        self.rnd.shuffle(some)
        bad = len([f for f in self.found if f["kind"] == "FAULT"])
        for p in some:
            yield from self.slide(pos=p)
        yield from self.slide(pos=at)
        bad = len([f for f in self.found if f["kind"] == "FAULT"]) - bad
        self.d.check(f"{title}: {len(some)} of {len(known)} known steps ({n} in all) are what they were", not bad, bad)

    # ---------------------------------------------------------------- files
    def save(self, path=None):
        self.path = path or getattr(self, "path", None) or os.path.join(self.d.out, self.name + ".blend")
        self.saved = copy.deepcopy(self.truth)
        if path is None and bpy.data.filepath:
            yield from self.keys("ctrl+S", "save Ctrl+S")
        else:
            yield from self.op("wm.save_as_mainfile", "save as", filepath=self.path)

    def open(self, path=None, label="open the saved file"):
        self.truth = copy.deepcopy(self.saved)

        def go():
            with self.d.override():
                bpy.ops.wm.open_mainfile(filepath=path or self.path)
            yield 1.5
        yield from self.act("go: " + label, go)
        yield from C.show_sidebar_tab(self.d)

    # ---------------------------------------------------------------- the day
    def start(self):
        yield 1.0
        C.dismiss_splash(self.d)
        yield 0.5
        yield from C.show_sidebar_tab(self.d)
        self.d.shot(f"{self.name}_000")

    def end(self):
        kinds = {k: sum(f["kind"] == k for f in self.found) for k in ("FAULT", "SILENT", "PUZZLE", "SLOW")}
        with open(os.path.join(self.d.out, "day.json"), "w", encoding="utf-8") as f:
            json.dump({"actions": self.n, "kinds": kinds, "found": self.found, "log": self.log}, f, indent=1)
        self.d.shot(f"{self.name}_end")
        self.d.check(f"{self.name}: at least 200 actions", self.n >= 200, self.n)
        self.d.check(f"{self.name}: no fault", not kinds["FAULT"], kinds)
        yield 0.2
