"""Throwaway checker for PRs #328 and #350: try to lose work. One line per check; the summary comes last."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib, faulthandler, shutil, tempfile, traceback
import bpy, bmesh
from types import SimpleNamespace
import tests.harness as H
from hindsight.bl import guard, persistence, runtime, ui_menu
from hindsight.core import persist
from hindsight.core.types import SETTINGS

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hs_chk_")
OUT = []
CK = []
faulthandler.enable(sys.stdout)


def check(fn):
    CK.append(fn)
    return fn


def say(name, ok, text=""):
    OUT.append((ok, f"{'ok  ' if ok else 'BAD '} {name}: {str(text)[:300]}"))
    print(OUT[-1][1], flush=True)


SRC = open(persistence.__file__, encoding="utf-8").read().splitlines()


def listed(tag, items):
    for t in items:
        k = int(t.split(":")[1].split()[0])
        say(f"  {tag} {t.split(' off=')[0]}", False, SRC[k - 1].strip()[:90])


def at(n):
    return os.path.join(TMP, n)


def save(p, **kw):
    bpy.ops.wm.save_as_mainfile(filepath=p, **kw)


def opened(p):
    bpy.ops.wm.open_mainfile(filepath=p)


def nsteps():
    return sum(len(h.entries) for h in runtime.reg().all())


def notes():
    return [f"{s}:{t[:60]}" for s, t in runtime.load_notes]


def crash(path, name):
    persistence.drain_journal_writer()
    j = persistence._J["journal"]
    if j is not None and not j.closed:
        j.flush()
    other, jp = at(name), persistence.journal_path(path)
    shutil.copyfile(path, other)
    if os.path.isfile(jp):
        shutil.copyfile(jp, persistence.journal_path(other))
    opened(other)


def new(name="W", verts=1500):
    H.fresh()
    guard.reset()
    persistence._NESTED[0] = 0
    SETTINGS.crash_recovery = "INTERRUPTED"
    ob = H.make_mesh(verts, name=name)
    H.enter(ob, "SCULPT")
    return ob


def stroke(ob, seed):
    if ob.mode != "SCULPT":
        H.enter(ob, "SCULPT")
    H.fake_stroke(ob, seed, n=60)
    return runtime.commit(ob)


def same(a, b):
    try:
        H.assert_same(a, b)
        return True
    except AssertionError:
        return False


def walk(ob, states):
    """Positions whose mesh is not what it was, going back from the end and forward again."""
    name, bad = ob.name, []
    C.view_layer.objects.active = ob
    for i in [*range(len(states) - 1, -1, -1), *range(len(states))]:
        try:
            runtime.goto(C, i)
            o = bpy.data.objects[name]
            if not same(H.snapshot(o), states[i]):
                bad.append(i)
        except Exception as e:
            bad.append(f"{i}:{type(e).__name__}")
    return bad


def paused(steps, pos, name="Cube", ob=None):
    ob = ob or new(name)
    st = [H.snapshot(ob)]
    for s in range(steps):
        stroke(ob, s)
        st.append(H.snapshot(ob))
    runtime.goto(C, pos)
    runtime.turn_off(C, ob)
    return ob, st


def verdict(name, ob, st, n=None):
    h = runtime.history_of(ob)
    got = len(h.entries) if h else 0
    n = len(st) - 1 if n is None else n
    bad = walk(ob, st) if got == n else "not walked"
    say(name, got == n and not bad, f"{got} of {n} steps, wrong positions {bad}, notes {notes()}")


@check
def resume_middle_save_reopen_crash():
    for steps, pos in ((20, 5), (4, 0), (4, 3), (4, 4)):
        ob, st = paused(steps, pos)
        H.fake_stroke(ob, 500, n=60)
        st.append(H.snapshot(ob))
        p = at(f"mid{steps}_{pos}.blend")
        save(p)
        runtime.turn_on(C, ob)
        verdict(f"resume {pos}/{steps} after a paused save", ob, st)
        stroke(ob, 900)
        st.append(H.snapshot(ob))
        crash(p, f"mid{steps}_{pos}c.blend")
        verdict(f"  crash and reopen {pos}/{steps}", bpy.data.objects["Cube"], st)
        save(at("mid_again.blend"))
        opened(at("mid_again.blend"))
        verdict(f"  save and reopen {pos}/{steps}", bpy.data.objects["Cube"], st)


@check
def resume_middle_then_jump_and_stroke():
    ob, st = paused(6, 2)
    H.fake_stroke(ob, 500, n=60)
    st.append(H.snapshot(ob))
    runtime.turn_on(C, ob)
    runtime.goto(C, 6)
    say("jump back one after resuming", same(H.snapshot(ob), st[6]))
    runtime.goto(C, 7)
    stroke(ob, 901)
    st.append(H.snapshot(ob))
    verdict("stroke after resuming in the middle", ob, st)


@check
def topology_changed_while_paused_middle():
    ob, st = paused(5, 2)
    H.enter(ob, "OBJECT")
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges)[:40], cuts=1)
    bm.to_mesh(ob.data)
    bm.free()
    H.enter(ob, "SCULPT")
    st.append(H.snapshot(ob))
    runtime.turn_on(C, ob)
    verdict("topology changed while paused, middle", ob, st)


@check
def two_objects():
    for how in ("resume one", "save"):
        a, sa = paused(5, 2, "A")
        H.enter(a, "OBJECT")
        b = H.make_mesh(1200, name="B", location=(3, 0, 0))
        H.enter(b, "SCULPT")
        b, sb = paused(5, 1, "B", b)
        H.fake_stroke(b, 600, n=60)
        sb.append(H.snapshot(b))
        H.enter(a, "SCULPT")
        H.fake_stroke(a, 601, n=60)
        sa.append(H.snapshot(a))
        if how == "save":
            save(at("two.blend"))
            opened(at("two.blend"))
            a, b = bpy.data.objects["A"], bpy.data.objects["B"]
            ha, hb = runtime.history_of(a), runtime.history_of(b)
            say("two objects stay paused through a save", not ha.enabled and not hb.enabled)
        else:
            runtime.turn_on(C, a)
            hb = runtime.history_of(b)
            say("resuming A leaves B paused and whole", not hb.enabled and len(hb.entries) == 5 and same(H.snapshot(b), sb[-1]))
            H.enter(b, "SCULPT")
            runtime.turn_on(C, b)
        verdict(f"two objects, A, {how}", a, sa)
        verdict(f"two objects, B, {how}", b, sb)


def prefix(name, stop):
    src = open(os.path.join(os.path.dirname(__file__), name), encoding="utf-8").read()
    ns = {"__name__": "prefix", "__file__": __file__}
    exec(compile(src[:src.index(stop)], name, "exec"), ns)
    return ns


@check
def joined_in_the_middle():
    J = prefix("test_bl_join.py", "def test_join_unmerge_remerge")
    for how in ("resume", "save"):
        for who in ("B", "A", "AB"):
            new()
            J["_setup"]()
            C.view_layer.objects.active = bpy.data.objects["A"]
            h = runtime.history_of(bpy.data.objects["A"])
            n0 = len(h.entries)
            runtime.goto(C, 5)
            A, B = bpy.data.objects["A"], bpy.data.objects.get("B")
            C.view_layer.objects.active = A
            runtime.turn_off(C, A)
            for o in (A, B):
                if o.name in who:
                    H.enter(o, "SCULPT")
                    H.fake_stroke(o, 700, n=60)
                    H.enter(o, "OBJECT")
            want = {o.name: H.snapshot(o) for o in (A, B)}
            H.enter(A, "SCULPT")
            if how == "resume":
                runtime.turn_on(C, A)
            else:
                save(at(f"join_{who}.blend"))
            n1 = len(h.entries)
            for o in (A, B):
                if how == "resume":
                    H.enter(o, "SCULPT")
                    runtime.commit(o)
            n2, end = len(h.entries), h.cursor
            here = all(bpy.data.objects.get(k) is not None and same(H.snapshot(bpy.data.objects[k]), v) for k, v in want.items())
            runtime.goto(C, 0)
            runtime.goto(C, end)
            back = [k for k, v in want.items() if bpy.data.objects.get(k) is None or not same(H.snapshot(bpy.data.objects[k]), v)]
            say(f"joined, work on {who}, {how}", n1 > n0 and n2 >= n1 and here and not back,
                f"{n0} steps before, {n1} after, {n2} after the next look; meshes kept {here}; wrong after going back and forth {back}")


@check
def record_everything_object_mode():
    from hindsight.bl import datarec
    from tests import t1_gate_lib as L
    new("Cube")
    ob = bpy.data.objects["Cube"]
    H.enter(ob, "OBJECT")
    datarec.record_file_default()
    L.tick_like("baseline")
    xs = [round(ob.location.x, 3)]
    for i in range(1, 5):
        ob.location.x = i
        C.view_layer.update()
        datarec.commit(label="Move")
        xs.append(float(i))
    h = runtime.history_of(ob)
    n0 = len(h.entries)
    runtime.goto(C, 1)
    runtime.turn_off(C, ob)
    ob.location.x = 50
    C.view_layer.update()
    runtime.turn_on(C, ob)
    n1 = len(h.entries)
    got = []
    for i in range(n1 + 1):
        runtime.goto(C, i)
        got.append(round(ob.location.x, 3))
    say("Record everything, Object Mode, middle", n1 == n0 + 1 and got == xs + [50.0], f"{n0} -> {n1} steps, x {got}")


@check
def multires_paused_in_the_middle():
    M = prefix("test_bl_multires.py", "def three_visits")
    new()
    ob = M["setup"]()
    st = [None]
    for s in range(1, 5):
        st.append(M["visit"](ob, s))
    h = runtime.history_of(ob)
    n0 = len(h.entries)
    runtime.goto(C, 2)
    runtime.turn_off(C, ob)
    M["visit"](ob, 9)
    want = M["top_hash"](ob)
    runtime.turn_on(C, ob)
    kept, n1 = M["top_hash"](ob) == want, len(h.entries)
    say("multires paused in the middle, resume", n1 == n0 + 1 and kept, f"{n0} -> {n1} steps, paused work still there {kept}")


@check
def pause_new_file_reopen():
    ob, st = paused(5, 2)
    H.fake_stroke(ob, 500, n=60)
    st.append(H.snapshot(ob))
    p = at("pnf.blend")
    save(p)
    bpy.ops.wm.read_homefile(use_empty=True)
    say("New File holds nothing of the old file", nsteps() == 0, nsteps())
    opened(p)
    ob = bpy.data.objects["Cube"]
    say("still paused after New File and reopen", not runtime.history_of(ob).enabled)
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 502, n=60)
    st.append(H.snapshot(ob))
    runtime.turn_on(C, ob)
    verdict("pause, save, New File, reopen, stroke, resume", ob, st)


@check
def the_delete_buttons_answered_no():
    asked = []
    real = ui_menu._confirm
    for answer in ("no",):
        for op in ("reset_history", "delete_past"):
            ob, st = paused(5, 3)
            runtime.turn_on(C, ob)
            if answer == "no":
                ui_menu._confirm = lambda o, c, e, m: (asked.append(m), {'CANCELLED'})[1]
            try:
                r = getattr(ui_menu, 'HINDSIGHT_OT_' + op).invoke(SimpleNamespace(execute=lambda c: 'DELETED'), C, None)
            except Exception as e:
                r = f"{type(e).__name__} {str(e)[:60]}"
            finally:
                ui_menu._confirm = real
            if answer == "real":        # no window here: only say what came back
                say(f"{op}, real dialog in background (information)", True, f"{r}, {len(runtime.history_of(ob).entries)} steps")
            else:
                verdict(f"{op} answered no", ob, st)
    say("the questions", len(asked) == 2 and "5 steps" in asked[0] and "3 earlier steps" in asked[1], asked)


# ------------------------------------------------------------------------------------------------ #350
def refuse(kind, src):
    p = at("no_such.blend" if kind == "missing" else "half.blend")
    if kind == "broken":
        with open(src, "rb") as f, open(p, "wb") as g:
            d = f.read()
            g.write(d[:len(d) // 2])
    try:
        opened(p)
    except RuntimeError:
        return
    raise AssertionError("it opened")


def autosave(p):
    """Blender's autosave writes the file without the save handlers."""
    hs = [(lst, list(lst)) for lst in (bpy.app.handlers.save_pre, bpy.app.handlers.save_post, bpy.app.handlers.save_post_fail)]
    try:
        for lst, _ in hs:
            lst.clear()
        save(p, copy=True)
    finally:
        for lst, was in hs:
            lst.extend(was)


@check
def refused_open_then_everything():
    for kind in ("broken", "missing"):
        for then in ("save", "save as", "autosave", "open another"):
            ob = new()
            st = [H.snapshot(ob)]
            for s in (1, 2):
                stroke(ob, s)
                st.append(H.snapshot(ob))
            p = at(f"ref_{kind}.blend")
            save(p)
            stroke(ob, 3)
            st.append(H.snapshot(ob))
            refuse(kind, p)
            tag = f"{kind} file refused, {then}"
            if then == "open another":
                save(at("another.blend"), copy=True)
                opened(at("another.blend"))
                verdict(tag, bpy.data.objects["W"], st)
                opened(p)
                say(tag + ", then the first again", nsteps() == 3, f"{nsteps()} steps, {notes()}")
                continue
            if then == "save":
                save(p)
            elif then == "save as":
                p = at("ref_as.blend")
                save(p)
            else:
                autosave(at("auto.blend"))
            stroke(ob, 4)
            st.append(H.snapshot(ob))
            crash(p, "ref_c.blend")
            verdict(tag + ", stroke, crash", bpy.data.objects["W"], st)


@check
def newer_file_kept_through_everything():
    ob = new()
    st = [H.snapshot(ob)]
    for s in (1, 2):
        stroke(ob, s)
        st.append(H.snapshot(ob))
    src = at("newer.blend")
    save(src)
    real = persist.registry_from_format5

    def newer(*_a, **_k):
        e = persist.NewerFormatError.__new__(persist.NewerFormatError)
        e.found = 99
        raise e
    for refused in ("none", "broken", "missing"):
        for then in ("save", "save twice", "save as"):
            p, q = at("newer_w.blend"), at("newer_as.blend")
            shutil.copyfile(src, p)
            new()
            stroke(bpy.data.objects["W"], 77)
            persist.registry_from_format5 = newer
            try:
                opened(p)
            finally:
                persist.registry_from_format5 = real
            told = notes()
            if refused != "none":
                refuse(refused, src)
            if then == "save as":
                p = q
            save(p)
            if then == "save twice":
                save(p)
            kept = notes() == told
            opened(p)
            say(f"newer file, {refused} refused, {then}", nsteps() == 2 and bool(told) and not walk(bpy.data.objects["W"], st),
                f"{nsteps()} of 2 steps, told {told}, note kept {kept}")


CODES = ("on_save_pre", "on_save_post", "_after_save", "_take_parts_back", "_keep_last_saved", "_before_save", "_bridge_paused",
         "_default_ids_back", "_mark_saved", "_drop_save_notes", "_writes_anything", "_parts_all_there", "_folder_message",
         "_open_journal", "_close_journal", "drain_journal_writer", "_drain_packer", "on_load_post", "_load_registry", "_new_session")


def tracing(fn, target=None):
    """Run fn; target None: the (function, line) pairs of persistence it runs through; else raise once at that pair."""
    seen, fired = [], []

    def local(frame, event, _arg):
        if event == "line":
            key = (frame.f_code.co_name, frame.f_lineno)
            if target is None:
                if key not in seen:
                    seen.append(key)
            elif key == target and not fired:
                fired.append(key)
                raise RuntimeError("injected")
        return local

    def glob(frame, event, _arg):
        c = frame.f_code
        return local if c.co_name in CODES and c.co_filename.endswith("persistence.py") else None
    sys.settrace(glob)
    try:
        fn()
    finally:
        sys.settrace(None)
    return seen if target is None else bool(fired)


def two_steps(p):
    ob = new()
    st = [H.snapshot(ob)]
    stroke(ob, 1)
    st.append(H.snapshot(ob))
    save(p)
    stroke(ob, 2)
    st.append(H.snapshot(ob))
    return ob, st


@check
def an_error_at_every_line_of_a_save():
    p = at("inj.blend")
    two_steps(p)
    keys = tracing(lambda: save(p))
    lost, told, nexts = [], 0, []
    for k in keys:
        ob, st = two_steps(p)
        try:
            fired = tracing(lambda: save(p), k)
        except Exception as e:
            lost.append(f"{k} save raised {type(e).__name__}")
            continue
        said = [n for n in notes() if n[:4] in ("ERRO", "WARN")]
        shutil.copyfile(p, at("inj_1.blend"))
        jp = persistence.journal_path(p)
        with contextlib.suppress(OSError):
            persistence.drain_journal_writer()
            shutil.copyfile(jp, persistence.journal_path(at("inj_1.blend")))
        off = guard.failed()
        stroke(ob, 3)
        st.append(H.snapshot(ob))
        save(p)
        crash(p, "inj_2.blend")
        if nsteps() != 3 or walk(bpy.data.objects["W"], st):
            nexts.append(f"{k[0]}:{k[1]} {nsteps()}/3 off={list(off)}")
        opened(at("inj_1.blend"))
        n = nsteps()
        if n == 2 and not walk(bpy.data.objects["W"], st[:3]):
            pass
        elif said:
            told += 1
        else:
            lost.append(f"{k[0]}:{k[1]} {n}/2 fired={fired}")
    say(f"error at each of {len(keys)} lines of a save: file and journal", not lost, f"{len(lost)} silent, {told} said; {lost[:7]}")
    listed("silent", lost)
    listed("next", nexts)
    say("  the next save after it", not nexts, f"{len(nexts)} bad: {nexts[:7]}")


@check
def an_error_at_every_line_of_a_load():
    a, b = at("la.blend"), at("lb.blend")
    ob = new("Other", 900)
    stroke(ob, 5)
    save(b)
    two_steps(a)
    keys = tracing(lambda: opened(b))
    mixed = []
    for k in keys:
        new("Other", 900)
        two_steps(a)
        old = {h.uid for h in runtime.reg().all()}
        tracing(lambda: opened(b), k)
        if old & {h.uid for h in runtime.reg().all()}:
            mixed.append(f"{k[0]}:{k[1]}")
    say(f"error at each of {len(keys)} lines of a load: no old history in the new file", not mixed, mixed[:9])


@check
def save_copy_of_an_unsaved_file():
    ob = new()
    st = [H.snapshot(ob)]
    for s in (1, 2):
        stroke(ob, s)
        st.append(H.snapshot(ob))
    copy = at("ucopy.blend")
    save(copy, copy=True)
    say("the session stays unsaved", bpy.data.filepath == "" and persistence._J["path"] == persistence.journal_path(""))
    stroke(ob, 3)
    st.append(H.snapshot(ob))
    persistence.drain_journal_writer()
    say("the unsaved session's journal has its records", os.path.getsize(persistence.journal_path("")) > 0)
    own = at("ureal.blend")
    save(own)
    stroke(ob, 4)
    st.append(H.snapshot(ob))
    crash(own, "ureal_c.blend")
    verdict("then a real save, a stroke, a crash", bpy.data.objects["W"], st)
    crash(copy, "ucopy_c.blend")
    verdict("the copy opens as it was copied", bpy.data.objects["W"], st[:3])


@check
def owner_point_a_change_that_could_not_be_recorded():
    for topo in (False, True):
        ob, st = paused(4, 4)
        H.fake_stroke(ob, 500, n=60)
        if topo:
            H.enter(ob, "OBJECT")
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bmesh.ops.subdivide_edges(bm, edges=list(bm.edges)[:40], cuts=1)
            bm.to_mesh(ob.data)
            bm.free()
            H.enter(ob, "SCULPT")
        st.append(H.snapshot(ob))
        p, tag = at("owner.blend"), "new topology" if topo else "a stroke"
        real = persistence._bridge_paused

        def boom(*_a):
            raise RuntimeError("injected")
        persistence._bridge_paused = boom
        try:
            save(p)
        finally:
            persistence._bridge_paused = real
        say(f"owner point, {tag}: told at the save", any("last change may be missing" in t for _, t in runtime.load_notes), notes())
        shutil.copyfile(p, at("owner1.blend"))
        guard.reset()
        save(p)
        verdict(f"owner point, {tag}: saved again", ob, st)
        opened(at("owner1.blend"))
        ob = bpy.data.objects["Cube"]
        h = runtime.history_of(ob)
        n = len(h.entries) if h else 0
        said = notes()
        bad = [i for i in walk(ob, st[:n + 1])] if h else None
        say(f"owner point, {tag}: that file reopened, going back", n >= 4 and not bad, f"{n} steps, wrong positions {bad}, told on opening {said}")


@check
def a_mode_visit_while_paused():
    for pos in (5, 2):
        ob, st = paused(5, pos)
        H.fake_stroke(ob, 500, n=60)
        st.append(H.snapshot(ob))
        H.enter(ob, "OBJECT")
        H.enter(ob, "SCULPT")
        runtime.turn_on(C, ob)
        h = runtime.history_of(ob)
        n = len(h.entries)
        bad = walk(ob, st[:n + 1])
        say(f"stroke while paused, Object Mode and back, resume at {pos}/5", n == 6 and not bad, f"{n} of 6 steps, wrong positions {bad}, notes {notes()}")


@check
def joined_detail():
    J = prefix("test_bl_join.py", "def test_join_unmerge_remerge")
    for how in ("resume", "save"):
        new()
        J["_setup"]()
        C.view_layer.objects.active = bpy.data.objects["A"]
        h = runtime.history_of(bpy.data.objects["A"])
        runtime.goto(C, 5)
        A, B = bpy.data.objects["A"], bpy.data.objects["B"]
        runtime.turn_off(C, A)
        H.fake_stroke(B, 700, n=60)
        before = [e.kind for e in h.entries]
        if how == "resume":
            C.view_layer.objects.active = A
            runtime.turn_on(C, A)
            C.view_layer.objects.active = B
            H.fake_stroke(B, 701, n=60)
            runtime.commit(B, label="Next stroke")
        else:
            save(at("jd.blend"))
        after = [e.kind for e in h.entries]
        end = h.cursor
        names = [sorted(o.name for o in bpy.data.objects)]
        C.view_layer.objects.active = bpy.data.objects["A"]
        for i in (end - 1, 0, end):
            runtime.goto(C, i)
            names.append((i, sorted(o.name for o in bpy.data.objects)))
        say(f"joined detail, {how}", False, f"{before} -> {after}; objects {names}; notes {notes()}")


@check
def multires_detail():
    M = prefix("test_bl_multires.py", "def three_visits")
    for pos in (4, 2):
        new()
        ob = M["setup"]()
        for s in range(1, 5):
            M["visit"](ob, s)
        h = runtime.history_of(ob)
        runtime.goto(C, pos)
        runtime.turn_off(C, ob)
        M["visit"](ob, 9)
        want = M["top_hash"](ob)
        runtime.turn_on(C, ob)
        n1 = len(h.entries)
        last = M["visit"](ob, 10)[0]
        n2, end = len(h.entries), h.cursor
        runtime.goto(C, end - 1)
        was = M["top_hash"](ob)
        runtime.goto(C, end)
        say(f"multires detail, paused at {pos}/4", False, f"steps 4 -> {n1} on resume -> {n2} after one more visit; one back shows the paused work {was == want}; forward right {M['top_hash'](ob) == last}; notes {notes()}")


@check
def one_function_fails():
    for owner, name in ((runtime, "saved_prints"), (persistence, "_writes_anything"), (persist, "take_back")):
        p = at("one.blend")
        ob, st = two_steps(p)
        real = getattr(owner, name)

        def boom(*_a, **_k):
            raise MemoryError("injected")
        setattr(owner, name, boom)
        try:
            save(p)
        finally:
            setattr(owner, name, real)
        said, off = notes(), [f[1] for f in guard.failed()]
        crash(p, "one_1.blend")
        n1 = nsteps()
        ob, st = two_steps(p)
        setattr(owner, name, boom)
        try:
            save(p)
        finally:
            setattr(owner, name, real)
        stroke(ob, 3)
        save(p)
        said2 = notes()
        crash(p, "one_2.blend")
        say(f"ONE {name} fails once", n1 == 2 and nsteps() == 3, f"that file {n1}/2, notes {said}, failed features {off}; the next good save {nsteps()}/3, notes {said2}")


try:
    for fn in CK:
        print('ok   >>', fn.__name__, flush=True)
        try:
            fn()
        except Exception:
            say(fn.__name__, False, "CRASHED " + " | ".join(traceback.format_exc().strip().splitlines()[-4:]))
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print("PASS ran")
print(f"==== {sum(o for o, _ in OUT)} ok, {sum(not o for o, _ in OUT)} BAD")
sys.stdout.flush()
os._exit(1 if any(not o for o, _ in OUT) else 0)
