"""e640d.py new|base part [args]: hack-640c's sessions (exec'd, so a child is this file), plus evenings of my own, changed records"""
import os, sys, random, re, collections
HERE = os.path.dirname(os.path.abspath(__file__))
def EXTRA(op, known, more):
    if op == "linkL":
        o = bpy.data.objects["A"].copy(); o.name = "L"; bpy.context.scene.collection.objects.link(o)
    elif op[0] == "m":
        if op[1] not in bpy.data.objects: return True
        ob = active(op[1]); bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); n = len(state().get(op[1], ([],))[0])
        bpy.ops.transform.translate(value=(1, 0, 0)); h = rt.history_of(ob)
        if h is not None and len(h.entries) > n: known["loc", h.entries[-1].seq] = round(ob.location.x, 3)
    else: return False
    return True
src = open(os.path.join(HERE, "s640c.py"), encoding="utf-8").read().split('if __name__ == "__main__":')[0]
for a, b, n in (('dump(path, known, more, more["saved"]); P.bpy', 'more["leaving"] = state(); dump(path, known, more, more["saved"]); P.bpy', 1), ('elif op == "noopen": pass', 'elif EXTRA(op, known, more): pass\n        elif op == "noopen": pass', 1), ('more["saved"] = state()', 'more["saved"] = known["filed"] = state()', 2)):
    assert src.count(a) == n, (a, src.count(a)); src = src.replace(a, b)
exec(compile(src, os.path.abspath(__file__), "exec"), globals())
dsrc = open(os.path.join(HERE, "d640c.py"), encoding="utf-8").read().split('if __name__ == "__main__":')[0].replace("import s640c as S\nfrom s640c import *\n", "")
mine = '''"branch, script ends, opened again": lambda: [step(no=1), ("META", {"left": True, "script": True, "s": sid}, b""), again] * M,
     "branch, left, opened again": lambda: [step(no=1), ("META", {"left": True, "s": sid}, b""), again] * M,
     "last numbers": lambda: [("META", {"last": "%06d" % (i % 999999), "s": sid}, b"") for i in range(N)],
     "cleared and opened again": lambda: [("RESET", {"hist": u, "at": n, "s": sid, "no": 1}, b""), again] * (N // 2),
     "lost names its own": lambda: [("META", {"hist": u, "members": 2, "s": sid, "lost": {u: -2}}, b"") for i in range(N)],
     "sessions that name each other": lambda: [("META", {"hist": u, "members": 2, "s": f"x{i}", "from": [f"x{i-1}" if i else sid, SAVEID]}, b"") for i in range(N)],
     "branch taken and offered": lambda:'''
assert dsrc.count('"branch taken and offered": lambda:') == 1
exec(compile(dsrc.replace('"branch taken and offered": lambda:', mine).replace("    M = N // 3\n", "    M = N // 3; SAVEID = next(r[1].get('save_id') for r in reversed(recs) if r[0] == 'SAVE')\n"), "d640c", "exec"), globals())

def verdict(path, end):
    """end: crash, leave or script. -> (verdict, text)"""
    with open(path + ".state", "rb") as fh: was, known, _sn, more = pickle.load(fh)
    opened(path); now, notes = state(), [n[:230] for n in R.notes()]; shown = list(TOLD); bad = shapes(known); filed = known.get("filed", {})
    for name in state():
        ob = active(name); h = rt.history_of(ob)
        for i in range(len(h.entries), 0, -1):
            x = known.get(("loc", h.entries[i - 1].seq))
            if x is not None:
                rt._goto_history(h, i, True)
                if abs(ob.location.x - x) > .001: bad.append(f"{name}@{i} moved to {ob.location.x} for {x}")
    ids = {n: set(v[0]) for n, v in now.items()}; told = bool(notes) or any(t[0].startswith("ahead") for t in shown)
    lost = {n: sorted(set(v[0]) - ids.get(n, set())) for n, v in was.items() if set(v[0]) - ids.get(n, set())}
    saved = {n: sorted(q for q in v[0] if q not in ids.get(n, ()) and (end == "leave" or q in was.get(n, ((),))[0])) for n, v in filed.items()}
    saved = {n: v for n, v in saved.items() if v}
    screen = [n for n in now if end == "leave" and n in filed and now[n] != filed[n] and now[n][1] and now[n][0][now[n][1] - 1] not in filed[n][0]]
    place = [n for n in now if end == "crash" and n in was and now[n][1] != was[n][1]]
    # what isn't there: of the state before the last session, and of what a session closed without saving made itself
    away = {n: {q for v in (was, more.get("leaving", {})) for q in v.get(n, ([],))[0]} - ids.get(n, set()) for n in {*was, *more.get("leaving", {})}}
    false = [t for t in notes if (m := re.match(r"(\d+) (?:unsaved )?steps? of '(\w)' (?:from the interrupted session )?could not", t)) and int(m[1]) != len(away.get(m[2], ()))]
    v = "WRONG SHAPE" if bad else "SAVED LOST" if saved else ("LOST, told" if told else "LOST, SILENT") if lost else "ON SCREEN" if screen else "PLACE" if place else "ok"
    return v + (", NOTE FALSE" if false else ""), f"end {end} filed {filed} was {was} now {now} lost {lost} saved {saved} place {place} {shown} {notes} {bad[:3]} {more.get('lostrec')}"
def evening(sd):
    r = random.Random(f"640d{sd}"); glob_, link = r.random() < .4, r.random() < .35; names = "AB" + ("L" if link else "C")
    first = ["global"] * glob_ + ["linkL"] * link + ["s" + r.choice(names) for _ in range(r.randint(2, 5))] + ["save"]; ses, end, n = [], "crash", r.choice((1, 2, 2, 3, 3, 4))
    for k in range(n):
        bg = k > 0 and r.random() < .25; w = first if not k else ["bg" if bg else "win"]
        if r.random() < .1: w.append(f"lost{r.randint(1, 8)}" + r.choice(("", "+")))
        for _ in range(r.randint(1, 6)):
            w.append(r.choices(("sA", "sB", "s" + names[2], str(r.randint(0, 4)), "save", "mA", "undo", "redo", "@A", "@B"), (6, 4, 3, 6, 1.2, 1.5, 1.5, .5, .5, .5))[0])
        if bg: e = r.choice(("bgleave", "save bgleave", "")); end = "script"
        else: e = "leave" if r.random() < .25 else ""; end = "leave" if e else "crash"
        if k == n - 1 and not e and not bg and r.random() < .2: w += ["saveas"] + r.choices(("sA", "sB", "1"), k=2)
        ses.append(" ".join(w + e.split()))
    return ses, end, r.random() < .15
def run(tag, ses, end, clock=False):
    try:
        path = F.new(tag)
        for i, s in enumerate(ses):
            if clock and i:
                d = os.path.dirname(P.journal_path(path, False))
                for f in os.listdir(d): os.utime(os.path.join(d, f), (time.time() - 90000,) * 2)
            print('TR ==', s, flush=True); go(path, s); record(path, 'after')
        import shutil as sh; d = path[:-6] + '_only.blend'; sh.copy(path, d); bpy.ops.wm.open_mainfile(filepath=d); print('TR FILE ALONE', state(), flush=True)
        v, text = verdict(path[:-6] + "_x.blend" if "saveas" in ses[-1] else path, end)
    except Exception as e: v, text = "ENDED", repr(e)[:300]
    H.fresh(); print(f"RESULT [{v}] {WHO} {tag} {str(ses) + ' ' + text}", flush=True); return v
def p_even(first, count, secs="1500"):
    t0, c = time.time(), collections.Counter()
    for sd in range(int(first), int(first) + int(count)):
        if time.time() - t0 > float(secs): break
        c[run(f"even{sd}", *evening(sd))] += 1
    print("SUM", WHO, dict(c), flush=True)
def p_x22(a, b):
    for n in range(int(a), int(b)): run(f"x{n}", evening(22)[0][:3] + [f"win lost{n}+ sA 3 0 sL sA leave"], "leave")
def p_full(a, b, *w):
    """closed without saving on a disk that is full from record n of that session on"""
    for n in range(int(a), int(b)): run(f"f{n}", ["sA sA sA save", f"win lost{n}+ " + (" ".join(w) or "1 sA") + " leave"], "leave")
def p_left2():
    for tag, end, *s in (("undo_then_left", "leave", "sA sA sA save 1 sA undo sA leave"), ("crash_branch_then_left", "leave", "sA sA sA save 1 sA", "win sA leave"), ("crash_branch_left_crash", "crash", "sA sA sA save 1 sA", "win sA leave", "win sB"),
        ("left_script_left_crash", "crash", "sA sA sA sB save @A 1 sA leave", "bg sB bgleave", "win sB leave", "win sB"), ("left_global_script_save", "script", "global sA sB sA sB save 1 sB leave", "bg sA save bgleave"), ("left_two_objects_crash", "crash", "sA sA sB sB save @A 1 sA @B 1 sB leave", "win sC"),
        ("left_zero_crash_same", "crash", "sA sA save 0 sA leave", "win 1 sA"), ("left_branch_linked", "crash", "linkL sA sL sA save 1 sL leave", "win sB"), ("left_script_killed", "script", "sA sA sA save 1 sA leave", "bg sB"), ("left_five", "crash", "sA sA sA sB save @A 1 sA leave", "win 1 sA leave", "win 2 sA leave", "win 0 sA leave", "win sB"),
        ("crash_script_saves_left", "leave", "sA sA sA save 1 sA", "bg save bgleave", "win 1 sA leave"), ("left_saveas", "crash", "sA sA sA save 1 sA leave", "win sB saveas sA")): run(tag, s, end)
def p_b2(secs="700"):
    c = collections.Counter(); path = crashes("cut", "sA sA save 1 sA sA"); jp = P.journal_path(path, False); raw, blend = open(jp, "rb").read(), open(path, "rb").read()
    was, known, _s, _m = pickle.load(open(path + ".state", "rb")); known.pop("filed", None); t0, at = time.time(), list(range(0, len(raw), 100)); random.Random(640).shuffle(at); worst = 0
    def put(data=None, recs=None):
        H.fresh(); open(path, "wb").write(blend)
        write(jp, recs or [])
        if data is not None: open(jp, "wb").write(data)
    def see(tag, knowns, was, quiet=False):
        t = time.time()
        try:
            opened(path); t = time.time() - t; now, notes, shown = state(), [n[:140] for n in R.notes()], list(TOLD); bad = [shapes(k) for k in knowns]; ids = {n: set(v[0]) for n, v in now.items()}
            lost = {n: sorted(set(v[0]) - ids.get(n, set())) for n, v in was.items() if set(v[0]) - ids.get(n, set())}
            v = "WRONG SHAPE" if all(bad) else "SILENT" if lost and not notes else "ok"; text = f"{now} lost {lost} {shown} {notes} {bad[0][:2]}"
        except Exception as e: t = time.time() - t; v, text = "ERROR", repr(e)[:250]
        c[tag.split()[0] + " " + v] += 1
        if not quiet or v in ("WRONG SHAPE", "ERROR") and c[tag.split()[0] + " " + v] < 4: print(f"RESULT [{v}] {WHO} {tag} {t:.1f}s {text}", flush=True)
        return t
    done = 0
    for a in at:
        if time.time() - t0 > float(secs): break
        put(raw[:a]); worst = max(worst, see(f"cut {a}", [known], was, True)); done += 1
    print(f"RESULT cuts {WHO} {done} of {len(at)} slowest {worst:.1f}s", dict(c), flush=True)
    recs = [tuple(x[:3]) for x in journal.headers(jp, True)] if False else None; put(raw); recs = [tuple(x[:3]) for x in journal.headers(jp, True)]; k = len(recs) - 2; sid = recs[-1][1].get("s"); u = next(h["hist"] for _t, h, _p in recs if h.get("hist"))
    journal.RTYPES["LATER"] = 200
    for tag, new in (("newer kind", recs[:k] + [("LATER", {"hist": u, "s": sid, "what": [1]}, b"x" * 99)] + recs[k:]), ("newer keys", recs[:k] + [("META", {"format": 99, "s": sid, "zoom": {"a": 1}}, b"")] + recs[k:]),
                     ("newer save", [(t, dict(h, format=99, v=99) if t == "SAVE" else h, p) for t, h, p in recs]), ("big header", recs[:k] + [("META", {"hist": u, "members": 2, "s": sid, "x": "a" * 50_000_000}, b"")] + recs[k:]),
                     ("big step", recs[:k] + [("STEP", recs[k][1], b"\0" * 50_000_000)] + recs[k:]), ("big last", recs + [("META", {"last": "9" * 4000, "s": sid}, b"")]), ("odd last", recs + [("META", {"last": [1], "s": sid}, b"")])):
        put(recs=new); see(tag, [known], was)
    del journal.RTYPES["LATER"]
    d = os.path.dirname(jp); put(raw); [os.chmod(os.path.join(d, f), 0o444) for f in os.listdir(d)]; os.chmod(d, 0o555)
    try: see("readonly", [known], was); got = {}; R.stroke(active("A", "SCULPT"), 77, got); print("RESULT readonly stroke recorded", WHO, len(got), state(), [n[:140] for n in R.notes()][-2:])
    except Exception as e: print("RESULT readonly", WHO, "ERROR", repr(e)[:250])
    os.chmod(d, 0o755); [os.chmod(os.path.join(d, f), 0o644) for f in os.listdir(d)]; H.fresh()
    path = F.new("mix"); go(path, "sA sA sB save"); jp = P.journal_path(path, False); blend, j0 = open(path, "rb").read(), open(jp, "rb").read(); both = []
    n0 = len(list(journal.headers(jp, True)))
    for s in ("win 1 sA sA", "win sA sB"):
        put(j0); go(path, s); st = pickle.load(open(path + ".state", "rb")); st[1].pop("filed", None); both.append(([tuple(x[:3]) for x in journal.headers(jp, True)], st[1], st[0]))
    for i in range(120):
        r = random.Random(i); a, b = [list(x[0][n0:]) for x in both]; new = list(both[0][0][:n0])
        while a or b: new.append((a if a and (not b or r.random() < .5) else b).pop(0))
        put(recs=new); see(f"mix {i}", [both[0][1], both[1][1]], {}, True)
    print("SUM", WHO, dict(c), flush=True)
if __name__ == "__main__":
    if sys.argv[2] == "child": child(sys.argv[3], sys.argv[4])
    else:
        print("Blender", bpy.app.version_string, WHO, hindsight.__file__, flush=True)
        try: globals()["p_" + sys.argv[2]](*sys.argv[3:])
        except Exception: print(sys.argv[2], "FAILED", traceback.format_exc()[-1500:])
