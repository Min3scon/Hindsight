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
    "off2": "E s1 G z O",
    "redo2": "E s1 s2 s3 g1 s4 y z z y y O",
    "fa": "g0 E O E z z g3 g3 y w g2 s5 O",
    "fb": "z g0 s4 s3 g2 O",
    "fc": "z s4 O",
    "fd": "z g0 s4 O",
    "fe": "z g3 g0 s4 O",
    "ff": "z g3 s4 O",
    "fg": "E g0 s4 O",
    "fh": "E g2 s5 O",
    "fi": "E O E z z g2 s5 O",
    "fj": "z w s4 O",
    "fk": "z g2 s4 O",
    "kill": "w E s1 O E s2 s3 z L g9 E s4 z O",
    "movie": "E s1 M s2 z O M E s3 z O",
    "movie2": "E s1 s2 M z M z O",
    "linked": "E s1 s2 z O o E s3 z z O o E z O",
    "muted": "E s1 v s2 z v z O",
    "muted0": "v E s1 s2 z O v",
    "zero": "E s1 m0 s2 z z O",
    "zero0": "m0 E s1 s2 z O",
    "hide": "E s1 s2 h z h O",
    "hide2": "E s1 h O h",
    "lapse": "E s1 P s2 z O",
    "movoff": "M E s1 M s2 z O",
    "mrrec": "E R s1 g1 g3 O R g1 g9",
    "plainrec": "E R s1 g1 g3 O R g1 g9",
    "mrrec2": "E s1 R s2 g1 g9 O R",
    "del": "E s1 D s2 z O",
    "clear": "E s1 C s2 z O",
    "nb": "z g0 s4 s3 g2 O",
    "lapse0": "E P s2 z O",
    "lapseO": "P",
    "plainlapse": "E s1 P s2 z O",
    "plainlapse0": "E P s2 z O",
    "plainlapseO": "P",
    "recl": "l R E s1 g2 g4 g1 g9 O R",
    "plainrecl": "l R E s1 g2 g4 g1 g9 O R",
    "recA": "l R e s4 g2 g4 g1 g9 O R",
    "recB": "E s3 O l R E s4 g3 g5 g1 g9 O R",
    "recC": "E s3 O l R e s4 g3 g5 g1 g9 O R",
    "plainrecC": "E s3 O l R e s4 g3 g5 g1 g9 O R",
    "recQ": "E R S1 g0 g9 g1 g9 O R",
    "plainrecQ": "E R S1 g0 g9 g1 g9 O R",
    "recQM": "E R S1 M g1 g9 M O R g1 g9",
    "plainrecQM": "E R S1 M g1 g9 M O R g1 g9",
    "recQP": "E R S1 P M g0 g1 g2 g3 g9",
    "plainrecQP": "E R S1 P M g0 g1 g2 g3 g9",
    "evening": "E s1 s2 s3 s4 s5 z z y w g0 s6 s2 z O E s3 M F F M s4 g9 O w L g0 g1 g2 g3 g4 g5 g9",
    "recM": "E R s1 M g1 g9 M O R g1 g9",
    "plainrecM": "E R s1 M g1 g9 M O R g1 g9",
    "recP": "E R s1 P g1 g9 O R g1 g9",
    "plainrecP": "E R s1 P g1 g9 O R g1 g9",
    "recOM": "R E s1 O M g1 g9 M R g1 g9",
    "plainrecOM": "R E s1 O M g1 g9 M R g1 g9",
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
    letters, tr = {}, []

    def spy(mod, name, only=None):
        f = getattr(mod, name)

        def g(*a, **k):
            r = f(*a, **k)
            if only is None or only(a, k, r):
                tr.append("%s%s>%s" % (name, a[1:3] if name in ("commit", "_jump") else "", getattr(r, "seq", r) if not isinstance(r, dict) else ""))
            return r
        setattr(mod, name, g)
    for n in ("begin_visit", "end_visit", "leave", "rebase", "hold", "take_running"):
        if hasattr(M, n):
            spy(M, n)
    spy(R, "commit", lambda a, k, r: k.get("_mr_step") is not None or r is not None)
    spy(R, "_jump")
    said = R.tell
    R.tell = lambda *a, **k: (tr.append("TELL " + str(a[0])[:70]), said(*a, **k))[1]

    def flags():
        o = act_ob()
        u = R.obj_uid(o) if o is not None else None
        h = R.history_of(o) if o is not None else None
        return "%s base=%s%s%s%s%s%s trk=%s hist=%s" % (
            u and u[-3:], M._BASE[u][0][0].hex()[:4] if u in M._BASE else "-", " PEND" if u in M._PENDING else "", " SEEN" if u in R._STROKE_SEEN else "",
            " WROTE" if u in R._WROTE else "", " NAT" if u in R._NATIVE_PENDING else "", " TAKEN" if u in getattr(M, "_TAKEN", ()) else "",
            R._TRACK["mode"], h and "%d/%d%s" % (h.cursor, len(h.entries), "" if h.enabled else "off"))

    def diff():
        o = act_ob()
        u = o and R.obj_uid(o)
        if u not in M._BASE or not hasattr(M, "differs"):
            return "-"
        now, was = [], []
        a = M.hash_of(M._mesh_bytes(o), now)
        b = M.hash_of(M.unpack(M._BASE[u][1]), was)
        la, lb = [len(x) for x in now], [len(x) for x in was]
        s = "structs%d n%d/%d" % (a.structs == b.structs if hasattr(a, "structs") else -1, len(la), len(lb))
        if la != lb:
            return s + " LENS " + str([(i, x, y) for i, (x, y) in enumerate(zip(la, lb)) if x != y][:4])
        got = []
        for i, (x, y) in enumerate(zip(now, was)):
            if x.tobytes() != y.tobytes():
                if len(x) % 4:
                    s += " odd%d(%d)" % (i, len(x))
                    continue
                p, q = x.view(np.float32), y.view(np.float32)
                k = x.view(np.uint32) != y.view(np.uint32)
                with np.errstate(all="ignore"):
                    far = np.abs(p[k] - q[k])
                    j = int(np.nanargmax(far)) if len(far) else 0
                    tiny = [int(((v[k] != 0) & (np.abs(v[k]) < 1e-37)).sum()) for v in (p, q)]
                    got.append((sum(tiny) > 0, float(far[j]), "blk%d(%d) off%d max%.2e %.6g/%.6g tiny%s %s" % (
                        i, len(x), k.sum(), far[j], p[k][j], q[k][j], tiny, x.view(np.uint32)[k][:2].tolist() if sum(tiny) else "")))
        got.sort(key=lambda g: (g[0], g[1]), reverse=True)
        s += " DIFFERS%s blocks%d " % (M.differs(o, M._mesh_bytes(o), M._BASE[u]), len(got)) + "; ".join(g[2] for g in got[:4])
        return s

    def held(e):
        st = e.step or (e.get() if hasattr(e, "get") else None)
        x = getattr(st, "extra", None) or {}
        out = []
        for k, v in x.items():
            out.append("%s=%s" % (k, sorted(map(str, v))[:5] if isinstance(v, (dict, list, set, tuple)) else v))
        return out or [str(e.meta)]

    def ids():
        return {(h.uid, e.seq) for h in set(R.reg().histories.values()) for e in h.entries}

    def key_of(o):
        h = R.history_of(o)
        return h and (h.uid, h.entries[h.cursor - 1].seq if h.cursor else 0)

    def vec():
        o = act_ob()
        if o is None or o.type != "MESH":
            return np.zeros(3, np.float32)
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
        if act_ob() is None or act_ob().type != "MESH":
            return "-"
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
            if name[:5] != "plain" and name not in ("dyn", "edit"):
                for twin in range(2 if name in ("other", "linked") or name[0] in "rf" and name != "far" and name != "fast" and name != "frame" else 1):
                    if twin:
                        bpy.ops.object.duplicate(linked=name == "linked")
                    else:
                        o.modifiers.new("Multires", "MULTIRES")
                        for _ in range(2):
                            bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
            bpy.context.scene.hindsight.use_global = glob
            bpy.ops.ed.undo_push(message="made")
        yield 0.8
        if name[:3] == "off":                     # another object has steps, this one is switched off before it has any
            return
        for k in (7, 8):
            mode("SCULPT")
            yield 0.8
            yield from C.real_stroke(d, k)
            yield 0.3
            mode("OBJECT")
            yield 0.8
        prefs.record_dyntopo = False

    def sculpt():
        return act_ob() is not None and act_ob().mode == "SCULPT"

    def do(a):
        w = 0.9
        if act_ob() is None and a not in ("z", "y", "Z10", "w", "L", "F") and a[0] not in "gG":
            if bpy.context.view_layer.objects.get("Blob") is None:
                return False
            with d.override():
                bpy.context.view_layer.objects.active = bpy.data.objects["Blob"]
                bpy.data.objects["Blob"].select_set(True)
            yield 0.3
        if a[0] in "sq" and not sculpt():      # the acts come from the seed alone: a stroke enters Sculpt Mode itself
            line.append("(E)")
            mode("SCULPT")
            yield 0.9
        if a == "e":
            C.set_mode(d, "SCULPT")
        elif a in "EOT":
            m = {"E": "SCULPT", "O": "OBJECT", "T": "EDIT"}[a]
            if act_ob().mode != m:
                mode(m)
                if a == "E" and name == "dyn":
                    with d.override():
                        if not bpy.context.object.use_dynamic_topology_sculpting:
                            bpy.ops.sculpt.dynamic_topology_toggle()
        elif a[0] in "sq":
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
        elif a[0] in "gG":
            i = C.info(d)
            if not i or not i["len"]:
                return False
            with d.override():
                bpy.ops.hindsight.goto(position=i["len"] - 1 if a == "G" else max(0, min(i["len"], n0 + int(a[1:]))))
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
        elif a == "R":
            h = R.history_of(act_ob())
            with d.override():
                (R.turn_off if h is None or h.enabled else R.turn_on)(bpy.context, act_ob())
        elif a == "l":
            o = act_ob()
            with d.override():
                bpy.ops.object.light_add(type="POINT", location=(5, 5, 5))
                bpy.context.object.data.energy = 50
                bpy.ops.ed.undo_push(message="light")
            yield 1.5
            with d.override():
                bpy.context.view_layer.objects.active = o
        elif a in "PDC":
            with d.override():
                op = {"P": "create_time_lapse", "D": "delete_past", "C": "reset_history"}[a]
                if not getattr(bpy.ops.hindsight, op).poll():       # the object's own list has no time lapse
                    return False
                getattr(bpy.ops.hindsight, op)("EXEC_DEFAULT", True)
            w = 2.0
        elif a == "F":
            with d.override():
                bpy.context.scene.frame_set(bpy.context.scene.frame_current + 1)
        else:
            with d.override():
                if a in "vhM":
                    if a == "v":
                        m = next(m for m in act_ob().modifiers if m.type == "MULTIRES")
                        m.show_viewport = not m.show_viewport
                    elif a == "h":
                        o = bpy.data.objects["Blob"]
                        o.hide_set(not o.hide_get())
                    else:
                        bpy.context.scene.hindsight.movie_mode = not bpy.context.scene.hindsight.movie_mode
                    bpy.ops.ed.undo_push(message=a)
                elif a[0] == "m":
                    M.modifier(act_ob()).sculpt_levels = int(a[1])
                    bpy.ops.ed.undo_push(message="Level")
                elif a == "u":
                    bpy.ops.object.multires_subdivide("EXEC_DEFAULT", True, modifier="Multires", mode="CATMULL_CLARK")
                elif a == "a":
                    bpy.ops.object.multires_base_apply("EXEC_DEFAULT", True, modifier="Multires")
                elif a == "x":
                    bpy.ops.object.modifier_remove("EXEC_DEFAULT", True, modifier="Multires")
        yield w

    line = []
    for name in d.args.get("case", "b").split("+"):
        line, bad, more = [], [], []
        try:
            yield from fresh(name)
            if name[:3] == "off":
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
            if name == "kill":
                from importlib import import_module
                import_module(M.__name__.split(".bl.")[0] + ".core.types").SETTINGS.crash_recovery = "INTERRUPTED"
            if name == "nogu":
                edit.use_global_undo = False
            if name == "undo0":
                edit.undo_steps = 0
            rnd = random.Random(name)                  # the seed alone: the same acts for every commit
            acts = PLAYS[name].split() if name in PLAYS else [
                rnd.choice("s1 s2 s3 s4 s5 s6 z z z y y g0 g1 g2 g3 O E E w o{}".format(" M M P F" if name[:2] == "rk" else "").split()) for _ in range(25)] + ["O"]
            i = C.info(d) or {"pos": 0, "len": 0}
            n0 = i["len"] - 2 if name[:3] != "off" else 0
            shapes, net, was = {key_of(act_ob()): letter()}, 0, ids()
            line.append("%d/%d%s" % (i["pos"] - n0, i["len"] - n0, letter()) + ("" if C.info(d) else "NOHIST"))
            quiet, L = False, ""
            for k, a in enumerate(acts):
                before, was_sculpt, pos0 = L if quiet else letter(), sculpt(), (C.info(d) or {"pos": 0})["pos"]
                r = yield from do(a.lower() if a[0] == "S" else a)
                quiet = a[0] == "S"          # measuring flushes the sculpt session, which a person's Blender doesn't
                if quiet:
                    line.append(a)
                    net, L = net + 1, before
                    continue
                if r is False:
                    continue
                i, now, L, key = C.info(d) or {"pos": 0, "len": 0}, ids(), letter(), act_ob() and key_of(act_ob())
                line.append("%s:%d/%d%s%s" % (a, i["pos"] - n0, i["len"] - n0, L, act_ob().mode[0] if act_ob() else "-"))
                if name[0] in "fn" or name in ("level", "far", "off", "off2", "redo2") or tr and any("TELL" in x for x in tr):
                    more.append("%d %s: %s | %s%s" % (k, a, flags(), " ".join(tr), " | " + diff() if name in ("level", "far") else ""))
                tr.clear()
                new = now - was
                if new and ("lapse" in name or "rec" in name):
                    sh = bpy.context.scene.hindsight
                    more.append("%d %s NEW %s | step %s keys %s" % (k, a, [
                        (e.meta.get("label"), e.meta.get("kind"), h.uid[-3:], [str(x)[:90] for x in held(e)][:6])
                        for h in set(R.reg().histories.values()) for e in h.entries if (h.uid, e.seq) in new], sh.movie_step,
                        [tuple(kp.co) for kp in getattr(C.mod("movie")._step_fcurve(bpy.context.scene), "keyframe_points", ())]))
                if was - now and not new:
                    bad.append("%d %s steps gone" % (k, a))
                if new and not net and a[0] != "o":
                    bad.append("%d %s a step from nothing" % (k, a))
                if a[0] in "gOo" and net > 0 and not new and was_sculpt:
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
        for x in more:
            print("MR-T", name, x, flush=True)
    d.check("ran", True)
