"""s640c.py new|base part [args]   sessions that end in a killed process, opened again, every step compared by sha1"""
import shutil, os, sys, time, pickle, traceback, errno, subprocess, hashlib, random
if sys.argv[1] == "base" and not os.environ.get("HS_IS_BASE"):
    env = dict(os.environ, HS_IS_BASE="1", HS_NEW=os.environ["HS_W"], HS_W=os.environ["HS_BASE"], PYTHONPATH=os.environ["HS_BASE"] + os.pathsep + os.environ["HS_BASE_ENG"])
    sys.exit(subprocess.run([sys.executable, os.path.abspath(sys.argv[0]), *sys.argv[1:]], env=env).returncode)
ROOT = os.path.abspath(os.environ["HS_W"]); sys.path.insert(0, ROOT); os.chdir(ROOT)
import bpy
import hindsight
import tests.harness as H
from hindsight.bl import persistence as P, runtime as rt
from hindsight.core import journal
from tests import test_bl_first_crash as F, test_bl_recovery as R
from tests.test_bl_two_blenders import kill, say, wait_for
WHO = sys.argv[1]

def sha(s): return hashlib.sha1(b"".join(k.encode() + str((v.dtype, v.shape)).encode() + v.tobytes() for k, v in sorted(s.items()))).hexdigest()[:10]
def obs(): return sorted((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: o.name)
def state(): return {o.name: ([e.seq for e in h.entries], h.cursor) for o in obs() if (h := rt.history_of(o)) is not None}
def snap(o):
    if o.mode == "EDIT": o.update_from_editmode()
    return sha(H.snapshot(o))
def active(name, mode="OBJECT"):
    ob = bpy.data.objects[name]
    if bpy.context.object is not None and bpy.context.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.objects.active = ob
    if mode != "OBJECT": H.enter(ob, mode)
    return ob
def dump(path, known, more, st=None):
    with open(path + ".state", "wb") as fh: pickle.dump((st or state(), known, {o.name: snap(o) for o in obs()}, more), fh)
    P.current_journal() and P.current_journal().flush(); P.drain_journal_writer()

class Window:
    app = type("app", (), {"background": False, "__getattr__": lambda self, k: getattr(bpy.app, k)})()
    def __getattr__(self, k): return getattr(bpy, k)
TOLD = []
def opened(path):
    """open in a window: Hindsight's own show_recovered, its timer run by hand"""
    left, sl, reg = P._left, rt.say_left, bpy.app.timers.register
    later = []
    def was_background(): P.bpy = bpy; left(); P.bpy = Window()
    def said(seqs, unsure=False): TOLD.append(("ahead, unsure" if unsure else "ahead, left", sorted(seqs))); sl(seqs, unsure)
    def timer(fn, *a, **k): later.append(fn) if fn.__name__ == "later" else reg(fn, *a, **k)
    P._left, P.bpy, rt.say_left, bpy.app.timers.register = was_background, Window(), said, timer; TOLD.clear()
    try: bpy.ops.wm.open_mainfile(filepath=path)
    finally: P.bpy, P._left, rt.say_left, bpy.app.timers.register = bpy, left, sl, reg
    for fn in later:
        cells = dict(zip(fn.__code__.co_freevars, fn.__closure__))
        TOLD.append(("SHOWN", sorted(cells["seqs"].cell_contents) if "seqs" in cells else "")); cells["play"].cell_contents()

def pic(ob, known):
    x = sha(H.snapshot(ob)); return [k for k, v in known.items() if v == x][:3]
def tr(op, known, more):
    print("TR  ", op.ljust(6), {n: v for n, v in state().items() if n != "B"}, "pic", {o.name: pic(o, known) for o in obs() if o.name in "AL"}, "lost", more.get("lostrec", [])[-3:], flush=True)
def record(path, w):
    try: print("TR", w, "record", [(x[0], {k: v for k, v in x[1].items() if k in ("at", "seq", "branch", "keep", "left", "last", "no")}) for x in journal.headers(P.journal_path(path, False), True)], flush=True)
    except Exception as e: print("TR", w, "record", repr(e)[:150])
def child(path, ops):
    R.setup(); known, more, words = {}, {"nostep": []}, ops.split()
    if os.path.exists(path):
        if words[0] == "bg": bpy.ops.wm.open_mainfile(filepath=path)
        else: opened(path)
        with open(path + ".state", "rb") as fh: known = pickle.load(fh)[1]
    else:
        for n in "ABC": known[n] = sha(H.snapshot(H.make_mesh(1500, name=n)))
    more["start"], more["told"] = state(), list(TOLD)
    tr("OPENED", known, more); [print("TR    note", n[:200], flush=True) for n in R.notes()]
    seed = 10 + 10 * len(known)
    append = journal.Journal.append
    def failing(test, once=True):
        def f(self, rtype, header, payload=b""):
            if test(rtype, header):
                if once: journal.Journal.append = append
                raise OSError(errno.ENOSPC, "No space left on device")
            return append(self, rtype, header, payload)
        journal.Journal.append = f
    n_rec = [0]
    def lose(at, on):
        def f(self, rtype, header, payload=b""):
            n_rec[0] += 1
            if n_rec[0] == at or on and n_rec[0] > at:
                more.setdefault("lostrec", []).append((rtype, header.get("at", header.get("keep")), "branch" in header)); raise OSError(errno.ENOSPC, "No space left on device")
            return append(self, rtype, header, payload)
        journal.Journal.append = f
    more["saved"] = more["start"]; home = path
    push = "undo" in ops
    if push: bpy.ops.ed.undo_push(message="start")
    for op in words:
        a = bpy.context.view_layer.objects.active
        if op in ("bg", "win"): continue
        elif op == "global": rt.set_global(bpy.context, True)
        elif op == "local": rt.set_global(bpy.context, False)
        elif op == "save": a and active(a.name); bpy.ops.wm.save_as_mainfile(filepath=path); more["saved"] = state()
        elif op == "saveas": path = path[:-6] + "_x.blend"; dump(home, known, more); bpy.ops.wm.save_as_mainfile(filepath=path); more["saved"] = state()
        elif op == "leave":
            dump(path, known, more, more["saved"]); P.bpy = Window()
            try: bpy.ops.wm.read_homefile(use_empty=True)
            finally: P.bpy = bpy
            say(home + ".ready"); return
        elif op == "bgleave":        # a script in the background that ends normally
            dump(path, known, more); bpy.ops.wm.read_homefile(use_empty=True); say(home + ".ready"); return
        elif op.startswith("lost"): lose(int(op[4:].rstrip("+")), op.endswith("+"))
        elif op == "trunc": rt.confirm_truncate(a)
        elif op == "nostep": failing(lambda t, h: t == "STEP")
        elif op == "noopen": pass
        elif op in ("undo", "redo"):
            if getattr(bpy.ops.ed, op).poll(): getattr(bpy.ops.ed, op)()
        elif op == "delB":
            if "B" in bpy.data.objects:
                active("B"); bpy.ops.object.select_all(action="DESELECT"); bpy.data.objects["B"].select_set(True); bpy.ops.object.delete()
        elif op == "quit": dump(path, known, more); say(path + ".ready"); return
        elif op[0] == "@": op[1] in bpy.data.objects and active(op[1])
        elif op.isdigit(): rt.goto(bpy.context, int(op))
        elif op[0] == "s":
            if op[1] not in bpy.data.objects: continue
            ob = active(op[1], "SCULPT") if a is None or a.name != op[1] or a.mode != "SCULPT" else a
            seed += 1; got = {}
            try: R.stroke(ob, seed, got); known.update({k: sha(v) for k, v in got.items()})
            except AssertionError as e: more["nostep"].append(op)
        else: raise SystemExit("what is " + op)
        if push and op not in ("undo", "redo"): bpy.ops.ed.undo_push(message=op)
        tr(op, known, more)
    dump(path, known, more); say(home + ".ready"); time.sleep(100)

def crashes(tag, *sessions, env=None):
    path = F.new(tag)
    for ops in sessions: go(path, ops, env)
    return path
def go(path, ops, env=None):
    if os.path.exists(path + ".ready"): os.remove(path + ".ready")
    who, env = WHO, dict(os.environ, **(env or {}))
    if ops.startswith(("old:", "new:")):
        old, ops = ops[:4] == "old:", ops[4:]; who = "base" if old else "new"
        tree, eng = (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]) if old else (os.environ.get("HS_NEW", os.environ["HS_W"]), os.environ["HS_ENG"])
        env.update(HS_IS_BASE="1", HS_W=tree, PYTHONPATH=tree + os.pathsep + eng)
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), who, "child", path, ops], env=env)
    wait_for(path + ".ready", p)
    if ops.endswith(("quit", "leave", "bgleave")): print("   ended by itself:", p.wait(60))
    else: kill(p); p.wait(20); time.sleep(.3)

def shapes(known):
    bad = []
    for name in state():
        ob = active(name); h = rt.history_of(ob); n = len(h.entries)
        for i in [n, *range(n, -1, -1), *range(1, n + 1)]:
            rt._goto_history(h, i, True)
            if h.cursor != i: bad.append(f"{name} stuck at {h.cursor} for {i}"); break
            want = known.get(h.entries[i - 1].seq if i else name)
            if want is not None and snap(ob) != want: bad.append(f"{name}@{i} seq {h.entries[i-1].seq if i else 0} WRONG")
    return bad

def judge(path, known, was, more):
    """-> (verdict, text)"""
    now, notes = state(), [n[:150] for n in R.notes()]
    bad = shapes(known)
    ob_was, ob_now = {n: v[0] for n, v in was.items() if v[0]}, {n: v[0] for n, v in now.items() if v[0]}
    lost = {n: sorted(set(v) - set(ob_now.get(n, []))) for n, v in ob_was.items() if set(v) - set(ob_now.get(n, []))}
    extra = {n: sorted(set(v) - set(ob_was.get(n, []))) for n, v in ob_now.items() if set(v) - set(ob_was.get(n, []))}
    told = bool(notes) or any(t[0].startswith("ahead") for t in TOLD)
    v = "WRONG SHAPE" if bad else ("LOST, told" if told else "LOST, SILENT") if lost else "EXTRA" if extra else "ok" if ob_was == ob_now else "ORDER"
    return v, f"was {was} now {now} lost {lost} extra {extra} {TOLD} notes {notes} {bad[:4]} nostep {more['nostep']} lostrec {more.get('lostrec')}"

def look(tag, path):
    with open(path + ".state", "rb") as fh: was, known, _sn, more = pickle.load(fh)
    t = time.perf_counter(); opened(path); t = time.perf_counter() - t
    v, text = judge(path, known, was, more)
    print(f"[{v}] {WHO} {tag} {t:.1f}s {'' if v == 'ok' else text}", flush=True)
    if v == "ok": print("      ", {n: s[0] for n, s in state().items()}, "sha1", " ".join(str(known.get(e)) for n, s in state().items() for e in s[0]))
    return was, known, v

def one(tag, *s):
    print(" --", tag, s)
    try: r = look(tag, crashes(tag, *s))
    except Exception as e: print(f"[ENDED] {WHO} {tag}", repr(e)[:300], flush=True); r = None
    H.fresh(); return r

LEFT = {
 "left_other_object": ["sA sA sA sB save @A 1 sA leave", "win sB"],
 "left_same_object": ["sA sA sA save 1 sA leave", "win sA"],
 "left_only_look": ["sA sA sA save 1 sA leave", "win", "win"],
 "left_global": ["global sA sB sA sB save 2 sA leave", "win sB"],
 "left_then_script_saves": ["sA sA sA save 1 sA leave", "bg save quit"],
 "left_then_script_strokes_saves": ["sA sA sA sB save @A 1 sA leave", "bg sB save quit"],
 "left_then_script_strokes": ["sA sA sA sB save @A 1 sA leave", "bg sB quit"],
 "left_ahead_other_object": ["sA sA sB save sA leave", "win sB"],
 "left_ahead_script_saves": ["sA sA sA save sA leave", "bg save quit"],
 "left_twice": ["sA sA sA sB save @A 1 sA leave", "win sB leave", "win sB"],
}
TWELVE = {
 "1_back_crash_stroke_crash": ["sA sA sA save 1 sA", "win sA"],
 "1b_and_back_again": ["sA sA sA save 1 sA sA", "win 1 sA", "win 2 sA"],
 "2_three_branches": ["sA sA sA sA save 3 sA 2 sA 1 sA sA"],
 "2b_three_branches_crash": ["sA sA sA sA save 3 sA 2 sA 1 sA sA", "win 2 sA 1 sA 0 sA"],
 "3_global_three": ["global sA sB sC sA sB sC save 3 sC sA 1 sB", "win sC sA"],
 "3b_global_three_back": ["global sA sB sC sA sB sC save 4 sA sB sC", "win 2 sC", "win 1 sA sB"],
 "4_save_in_branch": ["sA sA sA save 1 sA sA 2 save sA"],
 "4b_save_in_branch_crash": ["sA sA sA save 1 sA sA 2 save 1 sA sA", "win 1 sA save 1 sA"],
 "5_old_file_after_save_as": ["sA sA sA save 1 sA saveas sA 1 sA"],
 "8_opened_by_old": ["sA sA sA save 1 sA", "old:win", "win sA"],
 "8b_old_strokes": ["sA sA sA save 1 sA", "old:win sA", "win"],
 "8c_old_strokes_new_strokes": ["sA sA sA save 1 sA sA", "old:win sA", "win sA"],
 "8d_made_by_old": ["old:sA sA sA save 1 sA sA", "win sA"],
 "8e_old_after_two": ["sA sA sA save 1 sA", "win sA", "old:win sA", "win sA"],
 "8f_old_saves": ["sA sA sA save 1 sA", "win sA", "old:win sA save sA", "win sA"],
 "13_later_steps_deleted": ["sA sA sA save 1 trunc"],
 "13b_later_steps_deleted_stroke": ["sA sA sA save 1 trunc", "win sA"],
 "14_ahead_and_branch_two": ["sA sA sB sB save @A 1 sA @B 1 sB sB", "win sA", "win sB"],
}
def p_bgleft():
    for tag, s in {"script_reads": "bg bgleave", "script_strokes_same": "bg sA bgleave", "script_strokes_other": "bg sB bgleave", "script_saves": "bg save bgleave", "script_strokes_other_saves": "bg sB save bgleave"}.items():
        for k, first in {"branch": "sA sA sA sB save @A 1 sA sA", "ahead": "sA sB save sA sA"}.items():
            path = crashes(f"{tag}_{k}", first); was = pickle.load(open(path + ".state", "rb"))[0]
            try:
                go(path, s); known = pickle.load(open(path + ".state", "rb"))[1]; opened(path); now = state()
                there = all(q in now.get(n, ([],))[0] for n, v in was.items() for q in v[0]); bad = shapes(known)
                print(f"[{'WRONG SHAPE' if bad else 'ok' if there else 'LOST, told' if R.notes() else 'LOST, SILENT'}] {WHO} {tag}_{k} crashed {was} now {now} {TOLD} notes {[x[:110] for x in R.notes()]} {bad[:3]}", flush=True)
            except Exception as e: print("[ENDED]", WHO, tag, k, repr(e)[:300], flush=True)
            H.fresh()
def p_left():
    for tag, s in LEFT.items(): one(tag, *s)
def p_twelve(a, b):
    for i, (tag, s) in enumerate(TWELVE.items()):
        if i % int(b) == int(a): one(tag, *s)
def p_odd():
    path = crashes("5_new_name", "sA sA sA save 1 sA saveas sA 1 sA"); look("5_new_name", path[:-6] + "_x.blend"); H.fresh()
    # 9: copied with its record to another folder
    for keep in (True, False):
        path = crashes("9_copied", "sA sA sA save 1 sA sA"); there = os.path.join(os.path.dirname(path), f"else{keep}"); os.makedirs(there, exist_ok=True)
        new = os.path.join(there, "copy.blend"); shutil.copy(path, new); shutil.copy(path + ".state", new + ".state")
        old_j = P.journal_path(path, False); shutil.copy(old_j, P.journal_path(new, False))
        if not keep: os.remove(path); os.remove(old_j)
        try: look(f"9_copied_with_record old there {keep}", new); H.fresh(); keep and look("9_the_first_place", path)
        except Exception as e: print("[ENDED] 9", repr(e)[:300])
        H.fresh()
    # 10: the clock set back a day before the second session
    path = crashes("10_clock", "sA sA sA save 1 sA"); jp = P.journal_path(path, False); d = os.path.dirname(jp)
    old = {f: os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d)}; go(path, "win sA 1 sA")
    for f in os.listdir(d):
        q = os.path.join(d, f)
        if os.path.getmtime(q) != old.get(f): os.utime(q, (time.time() - 90000,) * 2)
    look("10_clock_back", path); H.fresh()
    # 7: two Blenders with the same file
    for i, (one_, two, order) in enumerate((("win 1 sA", "win sA", "12"), ("win 1 sA", "win 1 sA sA", "21"), ("win 1 sA sA sA", "win", "12"))):
        path = crashes("7_two", "sA sA sA save"); ps = []
        for k, ops in enumerate((one_, two)):
            if os.path.exists(path + ".ready"): os.remove(path + ".ready")
            p = subprocess.Popen([sys.executable, os.path.abspath(__file__), WHO, "child", path, ops], env=dict(os.environ)); wait_for(path + ".ready", p); ps.append(p); shutil.copy(path + ".state", f"{path}.state{k + 1}")
        for c in order: kill(ps[int(c) - 1]); ps[int(c) - 1].wait(20); time.sleep(1.2)
        st = [pickle.load(open(f"{path}.state{k}", "rb")) for k in (1, 2)]; print(" -- 7", i, [x[0] for x in st])
        # each Blender numbers its own steps, so a number may stand for either shape
        opened(path); now = state(); bad = {k: shapes(st[k][1])[:3] for k in (0, 1)}
        print(f"[{'ok' if not all(bad.values()) else 'WRONG SHAPE'}] {WHO} 7_two_{i} now {now} {TOLD} {[n[:170] for n in R.notes()]} fits {[k + 1 for k in bad if not bad[k]]} {bad if all(bad.values()) else ''}", flush=True); H.fresh()
    # a file with -kept in its own name and a second Blender's record
    path = F.new("my-kept"); go(path, "sA sA sA save 1 sA"); jp = P.journal_path(path, False); look("name_with_kept", path); print("    record's name", os.path.basename(jp)); H.fresh()
def p_full(secs="1400"):
    """the disk is full at one record, or from it on, in the first or in the second session"""
    t0 = time.time()
    for n in range(1, 9):
        for on in ("", "+"):
            for tag, ses in (("first", [f"sA sA sA save 1 lost{n}{on} sA sA 1 sA 2 sA sA"]), ("second", ["sA sA sA save 1 sA sA", f"win lost{n}{on} sA 1 sA 2 sA sA"]),
                             ("global", [f"global sA sB sC sA sB sC save 3 lost{n}{on} sC sA 1 sB sC 2 sA"]), ("then", [f"sA sA sA save 1 lost{n}{on} sA sA 2 sA", "win sA 1 sA"])):
                if time.time() - t0 > float(secs): print("STOPPED", n, on, tag); return
                one(f"full_{tag}_{n}{on}", *ses)
def p_rand(first, count, secs="1500"):
    t0, n = time.time(), {}
    for sd in range(int(first), int(first) + int(count)):
        if time.time() - t0 > float(secs): break
        r = random.Random(sd); ses = []
        for k in range(r.choice((1, 2, 2, 3))):
            w = ["win"] if k else (["global"] if r.random() < .5 else []) + [r.choice(("sA", "sB", "sC")) for _ in range(r.randint(2, 6))] + ["save"]
            if r.random() < .25: w.append(f"lost{r.randint(1, 8)}" + r.choice(("", "+")))
            for _ in range(r.randint(1, 7)):
                w.append(r.choices(("sA", "sB", "sC", str(r.randint(0, 4)), "save", "@A", "@B", "trunc"), (6, 4, 2, 7, 1.2, .7, .7, .3))[0])
            if r.random() < .15: w.append("leave")
            ses.append(" ".join(w))
        got = one(f"rand{sd}", *ses); v = got[2] if got else "ENDED"; n[v] = n.get(v, 0) + 1
    print("SUM", WHO, n)

if __name__ == "__main__":
    if sys.argv[2] == "child": child(sys.argv[3], sys.argv[4])
    else:
        print("Blender", bpy.app.version_string, WHO, hindsight.__file__, flush=True)
        try: globals()["p_" + sys.argv[2]](*sys.argv[3:])
        except Exception: print(sys.argv[2], "FAILED", traceback.format_exc()[-1500:])
