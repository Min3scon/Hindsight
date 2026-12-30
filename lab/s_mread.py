"""args: case = PLAY+PLAY, glob=1. One line a play: after each act place/steps, the shape's letter, the mode."""
import os, random, tempfile
import bpy
import numpy as np
import common as C

PLAYS = {
    "b": "E s1 s2 s3 g1 s4 s5 z z z z z y y y y y O",
    "fast": "E s1 s2 s3 Z10 O",
    "stroking": "E s1 q2 O",
    "redo1": "E s1 s2 z z y y y z O",
    "save": "E s1 w s2 z O",
    "load": "E s1 s2 w L z O",
    "loadobj": "E s1 O w L E z O",
    "far": "E s1 z z z O",
    "level": "E s1 m1 s2 z z z O",
    "sub": "E s1 u z z O",
    "apply": "E s1 a z z O",
    "gone": "E s1 x z z O",
    "other": "E s1 o E s2 o E z z O",
    "off": "E s1 g1 z O",
    "nogu": "E s1 s2 z z O",
    "undo0": "E s1 s2 z z O",
    "plain": "E s1 s2 z z y s3 g1 y O z",
    "dyn": "E s1 s2 z z y O z",
    "edit": "T t t z z y O z",
    "frame": "E s1 F s2 z F z O",
}


def run(d):
    glob = d.args.get("glob") == "1"
    R, prefs = C.mod("runtime"), C.mod("prefs").get_prefs()
    M = C.mod("multires")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    prefs.record_multires = True
    path = os.path.join(tempfile.mkdtemp(), "play.blend")
    edit = bpy.context.preferences.edit
    act_ob = lambda: bpy.context.view_layer.objects.active
    letters = {}

    def ids():
        return {(h.uid, e.seq) for h in set(R.reg().histories.values()) for e in h.entries}

    def key_of(o):
        h = R.history_of(o)
        return h and (h.uid, h.entries[h.cursor - 1].seq if h.cursor else 0)

    def vec():
        o = act_ob()
        with d.override():
            if o.mode == "SCULPT":
                R._flush_dyntopo(o)
            if o.mode == "EDIT":
                o.update_from_editmode()
            co = np.empty(len(o.data.vertices) * 3, np.float32)
            o.data.vertices.foreach_get("co", co)
            m = M.modifier(o)
            if m is None:
                return co
            raw, n = M._mesh_bytes(o), 12 * (2 ** (m.total_levels - 1) + 1) ** 2
            from importlib import import_module
            hs = import_module(M.__name__.rsplit(".", 1)[0] + ".adapters.snapdigest")._heads(raw)[0]
            got = [raw[p + hs:p + k] for p, c, k in M.blend_blocks(raw) if c == b"DATA" and k - hs == n]
        return np.concatenate([co, np.frombuffer(b"".join(got), np.float32)])

    def letter():
        v, seen = vec(), letters.setdefault(act_ob().name, [])
        tol = 6e-3 if np.abs(v).max() > 100 else 1e-4
        for i, x in enumerate(seen):
            if len(x) == len(v) and np.nanmax(np.abs(x - v)) < tol:
                return chr(65 + i) if i < 26 else str(i)
        seen.append(v)
        return chr(64 + len(seen)) if len(seen) < 27 else str(len(seen) - 1)

    def mode(m):
        with d.override():
            bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode=m)

    def fresh(name):
        letters.clear()
        edit.use_global_undo, edit.undo_steps = True, 32
        if act_ob() is not None and C.info(d) and glob:
            with d.override():
                bpy.ops.hindsight.goto(position=C.info(d)["len"])
            yield 0.6
        o = C.fresh_sphere(d, segments=32, rings=16)
        C.frame_view(d)
        with d.override():
            if name == "far":
                for v in o.data.vertices:
                    v.co.x += 1000
                o.location.x = -1000
            if name not in ("plain", "dyn", "edit"):
                for twin in range(2 if name == "other" or name[0] == "r" else 1):
                    if twin:
                        bpy.ops.object.duplicate()
                    else:
                        o.modifiers.new("Multires", "MULTIRES")
                        for _ in range(2):
                            bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
            bpy.context.scene.hindsight.use_global = glob
            bpy.ops.ed.undo_push(message="made")
        yield 0.8
        if name == "off":                     # another object has steps, this one is switched off before it has any
            return
        for k in (7, 8):
            mode("SCULPT")
            yield 0.8
            yield from C.real_stroke(d, k)
            yield 0.3
            mode("OBJECT")
            yield 0.8
        prefs.record_dyntopo = False

    def do(a):
        w = 0.9
        if a in "EOT":
            m = {"E": "SCULPT", "O": "OBJECT", "T": "EDIT"}[a]
            if act_ob().mode != m:
                mode(m)
                if a == "E" and name == "dyn":
                    with d.override():
                        if not bpy.context.object.use_dynamic_topology_sculpting:
                            bpy.ops.sculpt.dynamic_topology_toggle()
        elif a[0] in "sq":
            if act_ob().mode != "SCULPT":
                return False
            if a[0] == "q":                   # Ctrl+Z while the stroke runs
                for i, w_ in enumerate(C.real_stroke(d, int(a[1:]))):
                    if i == 12:
                        d.key("Z", ctrl=True)
                    yield w_
            else:
                yield from C.real_stroke(d, int(a[1:]))
            w = 0.5
        elif a == "t":
            with d.override():
                bpy.ops.mesh.select_all("EXEC_DEFAULT", True, action="SELECT")
                bpy.ops.transform.resize("EXEC_DEFAULT", True, value=(1.1, 1, 1))
        elif a == "Z10":
            for _ in range(10):
                d.key("Z", ctrl=True)
                yield 0.03
            w = 4.0
        elif a in "zy":
            d.key("Z", ctrl=True, shift=a == "y")
        elif a[0] == "g":
            i = C.info(d)
            if not i or not i["len"]:
                return False
            with d.override():
                bpy.ops.hindsight.goto(position=min(i["len"], n0 + int(a[1:])))
        elif a in "wL":
            with d.override():
                if a == "w":
                    bpy.ops.wm.save_as_mainfile(filepath=path)
                else:
                    bpy.ops.wm.open_mainfile(filepath=path)
            w = 2.0
        elif a == "o":
            o = act_ob()
            other = next((x for x in bpy.context.view_layer.objects if x.type == "MESH" and x != o), None)
            if other is None:
                return False
            if o.mode != "OBJECT":
                mode("OBJECT")
                yield 0.6
            with d.override():
                o.select_set(False)
                other.select_set(True)
                bpy.context.view_layer.objects.active = other
                bpy.ops.ed.undo_push(message="Select")
        elif a == "F":
            with d.override():
                bpy.context.scene.frame_set(bpy.context.scene.frame_current + 1)
        else:
            with d.override():
                if a == "m1":
                    M.modifier(act_ob()).sculpt_levels = 1
                    bpy.ops.ed.undo_push(message="Level")
                elif a == "u":
                    bpy.ops.object.multires_subdivide("EXEC_DEFAULT", True, modifier="Multires", mode="CATMULL_CLARK")
                elif a == "a":
                    bpy.ops.object.multires_base_apply("EXEC_DEFAULT", True, modifier="Multires")
                elif a == "x":
                    bpy.ops.object.modifier_remove("EXEC_DEFAULT", True, modifier="Multires")
        yield w

    for name in d.args.get("case", "b").split("+"):
        line, bad = [], []
        try:
            yield from fresh(name)
            if name == "off":
                R.set_global(bpy.context, True)
                with d.override():            # a step in the list that is not this object's
                    bpy.ops.object.light_add(type="POINT", location=(5, 5, 5))
                    act_ob().data.energy = 50
                    bpy.ops.ed.undo_push(message="light")
                yield 1.5
                with d.override():
                    o = bpy.data.objects["Blob"]
                    bpy.context.view_layer.objects.active = o
                    R.turn_off(bpy.context, o)
                yield 0.5
            if name == "nogu":
                edit.use_global_undo = False
            if name == "undo0":
                edit.undo_steps = 0
            rnd = random.Random(name)
            acts = PLAYS[name].split() if name in PLAYS else [
                rnd.choice("s1 s2 s3 s4 s5 s6 z z z y y g0 g1 g2 g3 O E E w o".split()) for _ in range(25)] + ["O"]
            i = C.info(d) or {"pos": 0, "len": 0}
            n0 = i["len"] - 2 if name != "off" else 0
            shapes, net, was = {key_of(act_ob()): letter()}, 0, ids()
            line.append("%d/%d%s" % (i["pos"] - n0, i["len"] - n0, letter()))
            for k, a in enumerate(acts):
                before, sculpt, pos0 = letter(), act_ob().mode == "SCULPT", (C.info(d) or {"pos": 0})["pos"]
                r = yield from do(a)
                if r is False:
                    continue
                i, now, L, key = C.info(d) or {"pos": 0, "len": 0}, ids(), letter(), key_of(act_ob())
                line.append("%s:%d/%d%s%s" % (a, i["pos"] - n0, i["len"] - n0, L, act_ob().mode[0]))
                new = now - was
                if was - now and not new:
                    bad.append("%d %s steps gone" % (k, a))
                if new and not net and a[0] != "o":
                    bad.append("%d %s a step from nothing" % (k, a))
                if a[0] in "gOo" and net > 0 and not new and sculpt:
                    bad.append("%d %s strokes in no step" % (k, a))
                if a == "z" and net > 0 and (i["pos"] != pos0 or L == before):
                    bad.append("%d z not the stroke" % k)
                net = net + 1 if a[0] == "s" and L != before else net - 1 if a == "z" and net > 0 else 0 if a[0] in "gOoL" or new else net
                if a == "y" and not new and i["pos"] == pos0 and L != before:
                    net += 1
                if not net and key and shapes.setdefault(key, L) != L:
                    bad.append("%d %s step shows %s, was %s" % (k, a, L, shapes[key]))
                was = now
        except Exception as e:
            bad.append("ERROR %r" % e)
        print("MR", name, "g" if glob else "o", "BAD " + "; ".join(bad[:3]) if bad else "ok", "|", " ".join(line), flush=True)
    d.check("ran", True)
