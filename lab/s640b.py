"""s640b.py new|base part [args]   sessions that end in a killed process, opened again, every step compared by sha1"""
import os, sys, time, pickle, traceback, errno, subprocess, hashlib, random
if sys.argv[1] == "base" and not os.environ.get("HS_IS_BASE"):
    env = dict(os.environ, HS_IS_BASE="1", HS_W=os.environ["HS_BASE"], PYTHONPATH=os.environ["HS_BASE"] + os.pathsep + os.environ["HS_BASE_ENG"])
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
def dump(path, known, more):
    with open(path + ".state", "wb") as fh: pickle.dump((state(), known, {o.name: snap(o) for o in obs()}, more), fh)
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

def child(path, ops):
    R.setup(); known, more, words = {}, {"nostep": []}, ops.split()
    if os.path.exists(path):
        if words[0] == "bg": bpy.ops.wm.open_mainfile(filepath=path)
        else: opened(path)
        with open(path + ".state", "rb") as fh: known = pickle.load(fh)[1]
    else:
        for n in "AB": known[n] = sha(H.snapshot(H.make_mesh(1500, name=n)))
    more["start"], more["told"] = state(), list(TOLD)
    seed = 10 + 10 * len(known)
    append = journal.Journal.append
    def failing(test, once=True):
        def f(self, rtype, header, payload=b""):
            if test(rtype, header):
                if once: journal.Journal.append = append
                raise OSError(errno.ENOSPC, "No space left on device")
            return append(self, rtype, header, payload)
        journal.Journal.append = f
    push = "undo" in ops
    if push: bpy.ops.ed.undo_push(message="start")
    for op in words:
        a = bpy.context.view_layer.objects.active
        if op in ("bg", "win"): continue
        elif op == "global": rt.set_global(bpy.context, True)
        elif op == "local": rt.set_global(bpy.context, False)
        elif op == "save": a and active(a.name); bpy.ops.wm.save_as_mainfile(filepath=path)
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
    dump(path, known, more); say(path + ".ready"); time.sleep(100)

def crashes(tag, *sessions, env=None):
    path = F.new(tag)
    for ops in sessions: go(path, ops, env)
    return path
def go(path, ops, env=None):
    if os.path.exists(path + ".ready"): os.remove(path + ".ready")
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), WHO, "child", path, ops], env=dict(os.environ, **(env or {})))
    wait_for(path + ".ready", p)
    if ops.endswith("quit"): print("   ended by itself:", p.wait(60))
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
    return v, f"was {was} now {now} lost {lost} extra {extra} {TOLD} notes {notes} {bad[:4]} nostep {more['nostep']}"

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

PEOPLE = {
 "back_stroke_save_stroke": ["sA sA sA save 1 sA save sA"],
 "back_stroke_save_back_stroke": ["sA sA sA save 1 sA save 1 sA sA"],
 "back_twice": ["sA sA sA sA save 2 sA 1 sA"],
 "back_twice_to_0": ["sA sA sA save 2 sA 0 sA sA"],
 "back_forth_back": ["sA sA sA sA save 1 3 2 sA 2 sA"],
 "saved_in_the_middle": ["sA sA sA sA 2 save 1 sA"],
 "global_two": ["global sA sB sA sB save 2 sA sB"],
 "global_two_one": ["global sA sB sA sB save 1 sA"],
 "global_two_twice": ["global sA sB sA sB save 3 sB 1 sB sA"],
 "undo": ["sA sA sA save 1 sA undo"],
 "undo2": ["sA sA sA save 1 sA sA undo undo undo"],
 "undo_redo_stroke": ["sA sA sA save 1 sA sA undo redo undo sA"],
 "undo_global": ["global sA sB sA save 1 sA sB undo undo sB"],
 "delete_other": ["global sA sB sA save 1 sA delB"],
 "delete_own": ["sA sB sB save @B 1 sB delB"],
 "delete_undo": ["global sA sB sB save 1 sB delB undo"],
 "delete_undo_stroke": ["sA sB sB save @B 1 sB delB undo sB"],
 "two_crashes": ["sA sA sA save 1 sA", "sA"],
 "two_crashes_nothing": ["sA sA sA save 1 sA sA", "win"],
 "two_crashes_back": ["sA sA sA save 1 sA sA", "0 sA sA"],
 "three_crashes_global": ["global sA sB sA sB save 2 sA sB", "1 sB sB", "win 2 sA"],
 "crash_save_crash": ["sA sA sA save 1 sA", "save sA", "1 sA"],
}
def p_people(a, b):
    for i, (tag, s) in enumerate(PEOPLE.items()):
        if i % int(b) == int(a): one(tag, *s)

def p_rand(first, count, secs="600"):
    """evenings by chance; one or two crashes"""
    t0, n = time.time(), {}
    for sd in range(int(first), int(first) + int(count)):
        if time.time() - t0 > float(secs): break
        r = random.Random(sd); ses = []
        for k in range(r.choice((1, 1, 2, 3))):
            w = ["win"] if k else (["global"] if r.random() < .5 else []) + [r.choice(("sA", "sB")) for _ in range(r.randint(2, 5))] + ["save"]
            for _ in range(r.randint(1, 7)):
                w.append(r.choices(("sA", "sB", str(r.randint(0, 4)), "undo", "redo", "save", "@A", "@B", "delB", "global", "local"), (6, 4, 6, 2, 1, 1.5, .7, .7, .3, .3, .3))[0])
            ses.append(" ".join(w))
        got = one(f"rand{sd}", *ses); v = got[2] if got else "ENDED"; n[v] = n.get(v, 0) + 1
    print("SUM", WHO, n)

def p_script():
    """a crash on a branch, then a script in the background that changes something and ends by itself"""
    for tag, s in {"script_reads": ["bg quit"], "script_strokes_A": ["bg sA quit"], "script_strokes_B": ["bg sB quit"], "script_back_and_stroke": ["bg 1 sA quit"],
                   "script_saves": ["bg sA save quit"], "script_killed": ["bg sA"], "script_deletes_B": ["bg delB quit"]}.items():
        for k, first in ("branch", "sA sA sA save 1 sA sA"), ("ahead", "sA save sA sA"), ("both", "global sA sB sA sB save 2 sA sB"):
            path = crashes(f"{tag}_{k}", first)
            with open(path + ".state", "rb") as fh: was = pickle.load(fh)[0]
            print(" --", tag, k, "crashed with", was)
            try:
                go(path, s[0])
                with open(path + ".state", "rb") as fh: x = pickle.load(fh)
                recs = journal.headers(P.journal_path(path, False)); print("   script saw", x[3]["start"], "ended with", x[0], "| left mark:", recs[-1][0] == "META" and bool(recs[-1][1].get("left")))
                look(f"{tag}_{k}", path); print("   the person's steps still there:", {n: [q for q in v[0] if q in state().get(n, ([],))[0]] == v[0] for n, v in was.items()}, TOLD, [n[:150] for n in R.notes()])
            except Exception as e: print("[ENDED]", tag, k, repr(e)[:300])
            H.fresh()

if __name__ == "__main__":
    if sys.argv[2] == "child": child(sys.argv[3], sys.argv[4])
    else:
        print("Blender", bpy.app.version_string, WHO, hindsight.__file__, flush=True)
        try: globals()["p_" + sys.argv[2]](*sys.argv[3:])
        except Exception: print(sys.argv[2], "FAILED", traceback.format_exc()[-1500:])
