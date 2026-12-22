"""Fails every line of Hindsight once, and looks whether the user's work survives.

Each action (a jump, a recorded step, a save ...) runs once under sys.settrace, which gives every line of hindsight/
it runs. Then it runs again once per line and per kind of exception, raising exactly there, on the line's first and
on its last pass (a loop that stops half-way is the dangerous one). After each: is every mesh the old or the new one
and the one the history stands at, is every step there and right, does recording go on, does a save and reopen give
the same, was the user told.

    python tools/chaos_lines.py --blender PATH [--actions jump_back,record] [--shard 0/4] [--limit 200] --out DIR
    python tools/chaos_lines.py --report DIR [DIR ...]       # the table, grouped by what broke and where

A line that kills Blender is a finding too: the outer process notes it and goes on with the next one.
shortcut: helper threads (journal writer, topology packing) aren't traced; threading.settrace if they are suspected.
"""
import argparse, collections, contextlib, csv, glob, hashlib, json, os, subprocess, sys, tempfile, zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PKG = os.path.join(ROOT, "hindsight") + os.sep
FIELDS = ["action", "file", "line", "func", "hit", "exc", "broke", "detail", "told"]
RESTART = 75            # exit code of a worker that wants a fresh Blender
STALL_S = 120           # one injection that takes longer hangs: the worker ends and it is noted


class Injected(Exception):
    """The fault put in."""


EXC = {"Exception": Injected, "KeyboardInterrupt": KeyboardInterrupt, "MemoryError": MemoryError}


# ---- inside Blender -------------------------------------------------------------------------------------------------

def worker(a):
    import faulthandler
    import bpy
    import numpy as np
    import tests.harness as H
    from hindsight.bl import datarec, guard, log, runtime
    from hindsight.core.types import SETTINGS
    faulthandler.enable()       # a crash of Blender prints where Python was
    C = bpy.context
    TMP = tempfile.mkdtemp(prefix="chaos_")
    TOLD = []
    emit = log._emit

    def note(level, text):
        if level.strip().upper() in ("WARN", "WARNING", "ERROR"):
            TOLD.append(str(text))
        emit(level, text)
    log._emit = note
    n_file = [0]

    def path():
        n_file[0] += 1
        return os.path.join(TMP, f"f{n_file[0]}.blend")

    def shape(name):
        """{channel: digest} of the object's mesh, None when it isn't there."""
        ob = bpy.data.objects.get(name)
        if ob is None or ob.type != "MESH":
            return None
        return {k: hashlib.md5(np.ascontiguousarray(v).tobytes()).hexdigest()[:12] for k, v in H.snapshot(ob).items()}

    def hist(name):
        ob = bpy.data.objects.get(name)
        return None if ob is None else runtime.history_of(ob)

    def settle():
        """What Blender does by itself right after: an update, then the timer."""
        with contextlib.suppress(Exception):
            C.view_layer.update()
        runtime.tick()
        runtime.tick()

    def active(name, mode="SCULPT"):
        H.enter(bpy.data.objects[name], mode)

    class W:
        """One prepared scene: A (sculpted, with a step that changes the topology) and B, and what each step looked like."""

        def __init__(self):
            H.fresh()
            guard.reset()
            SETTINGS.crash_recovery = "INTERRUPTED"
            runtime.DEBOUNCE = 0.0
            datarec.SETTLE = 0.0
            self.shapes = {}
            for i, name in enumerate(("A", "B")):
                H.make_mesh(60, name=name, location=(3 * i, 0, 0))
                active(name)
                self.shapes[name] = [shape(name)]
                for s in range(2):
                    self.stroke(name, 10 * i + s, "position" if s else "mask")
            active("A", "OBJECT")
            self.subdivide("A")
            active("A")
            self.stroke("A", 5)

        def stroke(self, name, seed, channel="position", keep=True):
            ob = bpy.data.objects[name]
            H.fake_stroke(ob, seed, channel=channel)
            step = H.commit(ob)
            if keep:
                assert step is not None, (name, seed)
                self.shapes[name].append(shape(name))
            return step

        def subdivide(self, name):
            import bmesh
            ob = bpy.data.objects[name]
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bmesh.ops.subdivide_edges(bm, edges=bm.edges[:6], cuts=1)
            bm.to_mesh(ob.data)
            bm.free()
            ob.data.update()
            assert H.commit(ob) is not None, "the topology step wasn't recorded"
            self.shapes[name].append(shape(name))

    def op(fn, **kw):
        return lambda w: fn(**kw)

    def quiet(w):
        pass

    def at_start(w):
        runtime.goto(C, 0)

    def global_on(w):
        runtime.set_global(C, True)

    def edit_a(w):                                      # the user's stroke: the mesh is the new one from here on
        H.fake_stroke(bpy.data.objects["A"], 77)
        bpy.data.objects["A"].data.update_tag()
        w.shapes["A"].append(shape("A"))

    def record(w):
        C.view_layer.update()
        runtime.tick()

    def saved(w):
        active("A", "OBJECT")
        w.file = path()
        bpy.ops.wm.save_as_mainfile(filepath=w.file)

    def unsaved_steps(w):
        """Saved, then two more strokes the crash journal alone holds; the mesh in the file is the older one."""
        saved(w)
        active("A")
        w.at_open = len(w.shapes["A"]) - 1
        w.stroke("A", 21)
        w.stroke("A", 22)
        active("A", "OBJECT")

    def objects_mode(w):
        active("A", "OBJECT")
        bpy.data.objects["B"].select_set(True)

    def undo_ready(w):
        active("A", "OBJECT")
        bpy.ops.ed.undo_push(message="before")
        H.fake_stroke(bpy.data.objects["A"], 88)
        bpy.data.objects["A"].data.update_tag()
        runtime.commit(bpy.data.objects["A"])
        w.shapes["A"].append(shape("A"))
        bpy.ops.ed.undo_push(message="stroke")

    def movie(on):
        return lambda w: setattr(C.scene.hindsight, "movie_mode", on)

    def movie_ready(w):
        global_on(w)
        active("A", "OBJECT")
        bpy.ops.hindsight.create_time_lapse()
        C.scene.hindsight.movie_mode = True

    O = bpy.ops
    # name -> (what comes before, the action, "gone": objects it may take away, "wiped": histories it may take away)
    ACTIONS = {
        "record": (edit_a, record, "", ""),
        "jump_back": (quiet, lambda w: O.hindsight.goto(position=1), "", ""),
        "jump_forward": (at_start, lambda w: O.hindsight.goto(position=4), "", ""),
        "global_jump": (global_on, lambda w: O.hindsight.goto(position=1), "", ""),
        "save": (lambda w: active("A", "OBJECT"), lambda w: O.wm.save_as_mainfile(filepath=path()), "", ""),
        "open": (saved, lambda w: O.wm.open_mainfile(filepath=w.file), "", ""),
        "recover": (unsaved_steps, lambda w: O.wm.open_mainfile(filepath=w.file), "", ""),
        "undo": (undo_ready, lambda w: O.ed.undo(), "", ""),
        "join": (objects_mode, lambda w: O.hindsight.join(), "B", "A B"),
        "delete_steps": (quiet, lambda w: runtime.delete_past(C, bpy.data.objects["A"]), "", "A"),
        "delete_object": (objects_mode, lambda w: (O.object.delete(), settle()), "A B", "A B"),
        "remove_data": (saved, lambda w: O.hindsight.remove_data(), "", "A B"),
        "movie_start": (movie_ready, lambda w: (movie(False)(w), movie(True)(w)), "", ""),
        "movie_end": (movie_ready, movie(False), "", ""),
    }

    def traced(fn, w, target=None, exc=None):
        """Runs fn(w); returns ({(file, line): [passes, function]}, what came out). target: raise there, at that pass."""
        seen, fired = {}, [False]

        def local(frame, event, _arg):
            if event == "line":
                key = (frame.f_code.co_filename[len(PKG):].replace(os.sep, "/"), frame.f_lineno)
                e = seen.setdefault(key, [0, frame.f_code.co_name])
                e[0] += 1
                if target is not None and not fired[0] and key == target[:2] and e[0] == target[2]:
                    fired[0] = True
                    raise exc("chaos")
            return local

        out = None
        sys.settrace(lambda frame, _e, _a: local if frame.f_code.co_filename.startswith(PKG) else None)
        try:
            fn(w)
        except BaseException as e:      # noqa: BLE001 - KeyboardInterrupt is one of the faults
            out = e
        finally:
            sys.settrace(None)
        return seen, out, fired[0]

    def judge(w, new, gone, wiped, out):
        """[(what broke, detail)], most serious first. new: where the action ends without a fault, see expected()."""
        new = {n: w.shapes[n][i] if isinstance(i, int) else i for n, i in new.items()}
        bad = []
        names = [n for n in ("A", "B")]
        old = w.old
        sides = set()
        for n in names:
            now = shape(n)
            if now is None:
                if n not in gone.split():
                    bad.append(("object_gone", n))
                continue
            if now != old[n] and now != new[n]:
                keys = sorted(k for k in now if now[k] != (old[n] or {}).get(k))[:4]
                known = now in w.shapes[n]
                bad.append(("mesh_other_step" if known else "mesh_half", f"{n}: {keys}"))
            elif old[n] != new[n]:
                sides.add("old" if now == old[n] else "new")
            h = hist(n)
            if h is not None and not wiped and h.cursor < len(w.shapes[n]) and len(h.entries) == len(w.shapes[n]) - 1 \
                    and now != w.shapes[n][h.cursor] and now in w.shapes[n]:
                bad.append(("mesh_not_at_cursor", f"{n}: cursor {h.cursor}"))
        if len(sides) > 1:
            bad.append(("objects_apart", "one object moved, the other didn't"))
        settle()

        def walk(when):
            for n in names:
                if bpy.data.objects.get(n) is None or n in wiped.split():
                    continue
                h = hist(n)
                want = len(w.shapes[n]) - 1
                if h is None or len(h.entries) < want:
                    bad.append(("steps_lost" + when, f"{n}: {0 if h is None else len(h.entries)} of {want}"))
                    continue
                if len(h.entries) > want:
                    bad.append(("step_extra" + when, f"{n}: {len(h.entries)} for {want}"))
                C.scene.hindsight.use_global = False
                C.scene.hindsight.movie_mode = False
                active(n)
                wrong = []
                for i in [*range(want + 1), 0, want]:
                    runtime.goto(C, i)
                    if shape(n) != w.shapes[n][i]:
                        wrong.append(i)
                if wrong:
                    bad.append(("step_wrong" + when, f"{n}: positions {sorted(set(wrong))} of {want}"))
                runtime.goto(C, len(h.entries))
        for name, part in (("", lambda: walk("")), ("recording", lambda: goes_on()), ("save", lambda: reopen())):
            try:
                def goes_on():
                    ob = bpy.data.objects.get("A") or bpy.data.objects.get("B")
                    if ob is None:
                        return
                    active(ob.name)
                    h = runtime.history_of(ob)
                    n0 = len(h.entries) if h is not None else 0
                    H.fake_stroke(ob, 99)
                    ob.data.update_tag()
                    settle()
                    h = runtime.history_of(ob)
                    if (len(h.entries) if h is not None else 0) != n0 + 1:
                        bad.append(("recording_off", ", ".join(f[1] for f in guard.failed()) or "no guard tripped"))
                    elif not wiped:
                        w.shapes[ob.name] = w.shapes[ob.name] + [shape(ob.name)]

                def reopen():
                    if bpy.data.objects.get("A") is not None:
                        active("A", "OBJECT")
                    p = path()
                    O.wm.save_as_mainfile(filepath=p)
                    O.wm.open_mainfile(filepath=p)
                    # only what the walk before the save didn't already show
                    if not any(b.startswith("step") or b == "recording_off" for b, _d in bad):
                        walk("_reopened")
                part()
            except Exception as e:      # noqa: BLE001 - the check itself can't go on: that is what the user meets
                bad.append((f"next_{name or 'jump'}_fails", f"{type(e).__name__}: {str(e).strip().splitlines()[-1][:120]}"))
        return bad

    def expected(w):
        """The step each mesh stands at now; its shape if it is none of them. Not the shape itself: run 1 showed that two
        runs of the same preparation don't always give the same bytes."""
        return {n: w.shapes[n].index(now) if (now := shape(n)) in w.shapes[n] else now for n in ("A", "B")}

    def told(out, texts):
        """How the user heard of it: no, plain, technical (an exception's name), twice."""
        said = [t for t in texts if "chaos" not in t and "Injected" not in t and "Traceback" not in t]
        if len(said) > 1:
            return f"{len(said)} messages"
        return "plain" if said else "technical" if texts or out is not None else "no"

    def prepare(name):
        before, act, gone, wiped = ACTIONS[name]
        w = W()
        before(w)
        w.old = {n: shape(n) for n in ("A", "B")}
        TOLD.clear()
        return w, act, gone, wiped

    skip = set(json.loads(open(a.done).read())) if a.done and os.path.exists(a.done) else set()
    k, n = (int(x) for x in a.shard.split("/"))
    for name in ACTIONS if a.actions in ("", "all") else a.actions.split(","):
        w, act, gone, wiped = prepare(name)
        seen, out, _f = traced(act, w)
        new = expected(w)
        if name == "recover":
            w.old["A"] = w.shapes["A"][w.at_open]
        said, bad = list(TOLD), judge(w, new, gone, wiped, out)
        print(f"CHAOS {name}: {len(seen)} lines, without a fault: {out!r} {bad} told {said[:2]}", flush=True)
        if bad or out is not None:      # the tool's own mistake (or a real bug): every row would repeat it
            write(a.out, k, {"action": name, "exc": "none", "broke": "CLEAN RUN " + (bad[0][0] if bad else "raised"),
                             "detail": str(bad or repr(out))[:300]})
        todo = [(f, ln, hit, e) for (f, ln), (c, _fn) in sorted(seen.items()) for hit in sorted({1, c}) for e in EXC]
        todo = [t for t in todo if zlib.crc32(repr(t[:3]).encode()) % n == k]
        if a.limit:                     # spread over the whole action
            todo = todo[::max(1, len(todo) // a.limit)][:a.limit]
        before_it = None
        for t in todo:
            key = json.dumps([name, *t])
            if key in skip:
                continue
            with open(a.current, "w") as fh:
                fh.write(key)
            faulthandler.dump_traceback_later(STALL_S, exit=True)
            row = {"action": name, "file": t[0], "line": t[1], "func": seen[t[:2]][1], "hit": t[2], "exc": t[3]}
            try:
                w, act, gone, wiped = prepare(name)
            except Exception as e:      # noqa: BLE001
                if before_it is None:
                    raise
                # the fault before this one left something behind that a new file doesn't clear: start Blender again
                write(a.out, k, {**before_it, "broke": "leaks_into_new_file", "told": "",
                                 "detail": f"the next file can't be recorded: {type(e).__name__}: {e}"[:300]})
                os.remove(a.current)
                os._exit(RESTART)
            before_it = dict(row)
            try:
                if name == "recover":
                    w.old["A"] = w.shapes["A"][w.at_open]
                _s, out, fired = traced(act, w, t[:3], EXC[t[3]])
                texts = list(TOLD)
                bad = judge(w, new, gone, wiped, out) if fired else [("not_reached", "")]
                row.update(broke=" ".join(b for b, _d in bad), detail="; ".join(d for _b, d in bad)[:300],
                           told=told(out, texts))
            except BaseException as e:  # noqa: BLE001
                row.update(broke="TOOL", detail=f"{type(e).__name__}: {e}"[:300])
            write(a.out, k, row)
    print("CHAOS DONE", flush=True)
    faulthandler.cancel_dump_traceback_later()
    os._exit(0)


def write(out, shard, row):
    p = os.path.join(out, f"rows-{shard}.tsv")
    new = not os.path.exists(p)
    with open(p, "a", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, FIELDS, delimiter="\t", restval="")
        if new:
            wr.writeheader()
        wr.writerow({k: str(v).replace("\n", " ") for k, v in row.items()})


# ---- outside Blender ------------------------------------------------------------------------------------------------

def supervise(a):
    os.makedirs(a.out, exist_ok=True)
    a.out = os.path.abspath(a.out)
    shard = a.shard.split("/")[0]
    current, done = os.path.join(a.out, f"current-{shard}"), os.path.join(a.out, f"done-{shard}.json")
    log = os.path.join(a.out, f"log-{shard}.txt")
    died = 0
    while True:
        rows = read([a.out], f"rows-{shard}.tsv")
        with open(done, "w") as fh:
            json.dump([json.dumps([r["action"], r["file"], int(r["line"]), int(r["hit"]), r["exc"]])
                       for r in rows if r["line"]], fh)
        with contextlib.suppress(OSError):
            os.remove(current)
        cmd = [a.blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", os.path.abspath(__file__), "--",
               "--worker", "--actions", a.actions, "--shard", a.shard, "--limit", str(a.limit), "--out", a.out,
               "--done", done, "--current", current]
        with open(log, "a", encoding="utf-8", errors="replace") as fh:
            code = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT).returncode
        with open(log, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if code == 0 and "CHAOS DONE" in text[-400:]:
            break
        if code == RESTART:
            continue
        if not os.path.exists(current):
            print(text[-3000:])
            sys.exit(f"the worker ended with {code} before its first injection")
        with open(current) as fh:
            name, f, line, hit, exc = json.loads(fh.read())
        write(a.out, shard, {"action": name, "file": f, "line": line, "hit": hit, "exc": exc, "broke": "BLENDER_DIED",
                             "detail": f"exit {code}"})
        died += 1
        if died > 200:
            sys.exit("Blender died 200 times")
    for ln in text.splitlines():
        if ln.startswith("CHAOS "):
            print(ln[:600])
    report([a.out], f"rows-{shard}.tsv")


def read(dirs, pattern="rows-*.tsv"):
    rows = []
    for d in dirs:
        for p in glob.glob(os.path.join(d, "**", pattern), recursive=True):
            with open(p, newline="", encoding="utf-8") as fh:
                rows += csv.DictReader(fh, delimiter="\t")
    return rows


ORDER = ["CLEAN", "TOOL", "BLENDER_DIED", "object_gone", "mesh_half", "leaks_into", "steps_lost", "step_wrong", "mesh_other_step",
         "mesh_not_at_cursor", "objects_apart", "step_extra", "next_", "recording_off"]


def report(dirs, pattern="rows-*.tsv"):
    """One line per (what broke first, action, function), the most serious first."""
    rows = read(dirs, pattern)
    print(f"{len(rows)} injections, {sum(not r['broke'] for r in rows)} harmless, "
          f"{sum(r['broke'] == 'not_reached' for r in rows)} not reached")
    groups = collections.defaultdict(list)
    for r in rows:
        if r["broke"] and r["broke"] != "not_reached":
            groups[r["broke"].split()[0], r["action"], f"{r['file']}:{r['func']}"].append(r)

    def rank(key):
        return next((i for i, o in enumerate(ORDER) if key[0].startswith(o)), len(ORDER)), -len(groups[key])
    for key in sorted(groups, key=rank):
        g = groups[key]
        lines = sorted({int(r["line"]) for r in g if r["line"]})
        print("\t".join([*key, f"{len(g)}x", "lines " + ",".join(map(str, lines[:8])),
                         "told: " + ",".join(sorted({r["told"] for r in g})), g[0]["detail"][:110]]))
    return bool(groups) or not rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blender")
    ap.add_argument("--report", nargs="+")
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--actions", default="")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="chaos-out")
    ap.add_argument("--done")
    ap.add_argument("--current")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    if args.report:
        sys.exit(1 if report(args.report) else 0)
    elif args.worker:
        worker(args)
    else:
        supervise(args)
