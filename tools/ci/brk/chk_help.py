"""Throwaway checker for PRs #328 and #350: try to lose work. One line per check; the summary comes last."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import faulthandler, shutil, tempfile
import bpy
import tests.harness as H
from hindsight.bl import guard, persistence, runtime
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
    getattr(persistence, '_NESTED', [0])[0] = 0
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

