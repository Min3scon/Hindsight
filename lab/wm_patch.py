"""wm_patch.py TREE: puts the traced play in the place of the tree's scenario addon_modal (its own acts stay as they are)."""
import sys, os
here, tree = os.path.dirname(os.path.abspath(__file__)), sys.argv[1]
t = open(here + "/wm_scenario.py", encoding="utf-8").read()


def rep(a, b):
    global t
    assert t.count(a) == 1, (t.count(a), a)
    t = t.replace(a, b)


TRACE = '''
TR = {"tick": None, "gaps": [], "upd": [], "t0": time.time(), "say": print}


def trace(datarec, say):
    """Every step made with its time, every gap between two looks of the timer over 0.12 s."""
    TR["say"] = say
    now = lambda: round(time.time() - TR["t0"], 3)
    tick, fin, com, note = datarec.tick, datarec.finish_operation, datarec.commit, datarec._note_update

    def t_tick(*a, **k):
        n = time.time()
        if TR["tick"] and n - TR["tick"] > 0.12 and not k and not a:
            TR["gaps"].append((now(), round(n - TR["tick"], 2)))
        r = tick(*a, **k)
        if time.time() - n > 0.12:
            say("  LONGTICK at", now(), "took", round(time.time() - n, 2))
        TR["tick"] = time.time()
        return r

    def names(uids):
        out = []
        for u in uids:
            ob = next((x for c in (bpy.data.objects, bpy.data.scenes) for x in c if datarec.idmap.uid_of(x) == u), None)
            out.append(ob.name if ob else str(u)[:6])
        return out

    def wrap(word, f):
        def g(*a, **k):
            d, c, s = dict(datarec._DIRTY), dict(datarec._CLOCK), set(steps())
            t = time.time()
            r = f(*a, **k)
            new = [x for x in steps() if x not in s]
            ops = bpy.context.window_manager.operators
            say("  " + word, "at", now(), "took", round(time.time() - t, 3), "label", k.get("label") or (a[0] if a else ""), "dirty", {n: round(t - v, 3) for n, v in zip(names(d), d.values())},
                "clock", {x: (round(t - y, 3) if x in ("last", "batch") and y else y) for x, y in c.items() if x not in ("seen", "next")}, "lastop", ops[-1].bl_idname if len(ops) else None, "steps", len(new))
            for h, q, lab, rec in full(new):
                say("     STEP", lab, "of", h, "|", rec)
            return r
        return g

    def t_note(n):
        TR["upd"].append(now())
        return note(n)
    datarec.tick, datarec.finish_operation, datarec.commit, datarec._note_update = t_tick, wrap("FINISH", fin), wrap("SETTLED", com), t_note


def short(v):
    s = repr(v)
    return s if len(s) < 260 else s[:170] + " ~ " + s[-80:]


def full(ks):
    """target and fields of each step: a long value is cut in its middle, both sides of a change are shown."""
    out, ks = [], set(ks)
    for h in C.mod("runtime").reg().histories.values():
        for i, e in enumerate(h.entries):
            if (h.uid, e.seq) in ks:
                st = h.step(i)
                who = next((x.name for c in (bpy.data.objects, bpy.data.scenes) for x in c if C.mod("datarec").idmap.uid_of(x) == h.uid), "gone")
                rec = []
                for r in st.records:
                    ch = getattr(r, "changes", None)
                    rec.append(type(r).__name__ + " " + str(getattr(r, "adapter", "")) + " " + ("; ".join(f"{f}: {short(b[0])} -> {short(b[1])}" for f, b in ch.items()) if isinstance(ch, dict) else short(r)))
                out.append((who + " " + h.uid[:6], e.seq, st.label, rec))
    return out


def gaps(word):
    g, u = TR["gaps"], TR["upd"]
    TR["say"]("  GAPS", word, "worst", max([x[1] for x in g] or [0]), "over 0.3:", [x for x in g if x[1] > 0.3], "| updates", len(u), "last", u[-1:] or None, "| now", round(time.time() - TR["t0"], 3))
    TR["gaps"], TR["upd"] = [], []


def what(ks):'''
rep("\ndef what(ks):", TRACE)
rep('    def running():\n', '    trace(datarec, say)\n    say("LOADED", hash_of(datarec.__file__), "collections kept", len(bpy.data.collections))\n\n    def running():\n')
rep("\ndef steps():", '''
def hash_of(f):
    import hashlib
    return hashlib.sha1(open(f, "rb").read().replace(b"\\r\\n", b"\\n")).hexdigest()[:10]


def steps():''')
rep("            was = steps()\n            yield from play(f)\n", '            was = steps()\n            say("ACTING", kind, name, round(time.time() - TR["t0"], 3))\n            yield from play(f)\n')
rep("        was = steps()\n        for k in range(3):\n            yield from C.real_stroke(d, k)\n",
    '        was = steps()\n        gaps("before the strokes")\n        for k in range(3):\n            say("STROKE", k, "at", round(time.time() - TR["t0"], 3))\n            yield from C.real_stroke(d, k)\n')
rep('        say("BRUSH", kind,', '        gaps("strokes")\n        say("BRUSH", kind,')
rep('    for kind in ("none", "timer"):\n        for tool in', '    for kind in os.environ["WM_DRAGS"].split():\n        for tool in')
rep("for pause, esc in ((0, False), (3, False), (0, True), (3, True)):", "for pause, esc in ((0, False), (0, True)):")
rep("                yield from fresh()\n                helper(kind)\n                yield 1.0\n                x, y = middle()", '                say("FRESH", tool, "at", round(time.time() - TR["t0"], 3))\n                yield from fresh()\n                helper(kind)\n                yield 1.0\n                gaps("before the drag")\n                x, y = middle()')
rep("                mid = steps()\n", '                mid = steps()\n                say("LETGO at", round(time.time() - TR["t0"], 3))\n')
rep('                op(bpy.ops.transform.translate, value=(0, 1, 0))       # the work goes on\n', '                gaps("drag")\n                op(bpy.ops.transform.translate, value=(0, 1, 0))       # the work goes on\n')
open(tree + "/tests_ui/scenarios/s_addon_modal.py", "w", encoding="utf-8", newline="\n").write(t)
compile(t, "s", "exec")
print("patched", len(t))
