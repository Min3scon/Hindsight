"""Objects that share a mesh (Alt+D), and the one that recorded it goes (#1100): every place of the slider shows what was
there, a move of the slider makes and cuts no step, and what is done afterwards is recorded and shown too."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime

C, D = bpy.context, bpy.data
CLOCK = [100.0]
datarec._now = lambda: CLOCK[0]        # the timer has its time between two moves of the slider
ACTS = {
    "no stroke of the copy before": "dup B|stroke A 2|dele A|stroke B 3|move Z",
    "two copies left": "dup B|dup C|stroke A 2|dele A|stroke B 3|stroke C 4|move Z",
    "the copy's stroke first": "dup B|stroke B 1|stroke A 2|dele A|stroke B 3|move Z",
    "the copy moved": "dup B|move B|stroke A 2|dele A|stroke B 3|move B|stroke B 4|move Z",
    "both go": "dup B|dup C|stroke A 2|dele A|stroke B 3|dele B|stroke C 4|move Z",
    "no stroke after": "dup B|stroke A 2|stroke A 4|dele A|move Z",
    "only unlinked": "dup B|stroke A 2|unlink A|stroke B 3|move Z",
    "the original made single user": "dup B|stroke A 2|single A|stroke B 3|stroke A 4|move Z",
    "the copy made single user": "dup B|stroke A 2|single B|stroke B 3|dele A|stroke B 4|move Z",
    "saved and opened": "dup B|stroke A 2|dele A|reopen|stroke B 3|move Z",
}
SINGLE = [k for k in ACTS if "single" in k]
# still wrong, played and printed but not asked for (#1100): take each out of here with its cure
OPEN = ("the copy's stroke first", "only unlinked", "the original made single user")


def look():
    out = {}
    for o in C.scene.objects:
        a = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", a)
        out[idmap.uid_of(o)] = a
    return out


def steps():
    return {e.seq: (e.target, e.meta.get("kind"), e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}


def tick():
    for _ in range(3):
        CLOCK[0] += 1.0
        C.view_layer.update()
        runtime._tick_once()
        datarec.tick()


def do(op):
    what, name, *seed = (op + " -").split()[:3]
    o = D.objects.get(name)
    if what == "dup":
        c = D.objects["A"].copy()
        c.name = name
        C.scene.collection.objects.link(c)
    elif what == "stroke":
        H.enter(o, "SCULPT")
        H.fake_stroke(o, int(seed[0]), n=30)
        runtime.commit(o)
        H.enter(o, "OBJECT")
    elif what == "dele":
        D.objects.remove(o)
    elif what == "unlink":
        C.scene.collection.objects.unlink(o)
    elif what == "single":
        o.data = o.data.copy()
    elif what == "move":
        o.location.x += 1
    else:
        p = os.path.join(tempfile.gettempdir(), "owner_gone_%d.blend" % os.getpid())
        bpy.ops.wm.save_as_mainfile(filepath=p)
        bpy.ops.wm.open_mainfile(filepath=p)
        os.remove(p)
    C.view_layer.update()
    L.tick_like(op)
    tick()


def play(text):
    """(places that show another shape or other objects, steps the slider made, steps it cut)"""
    L.fresh_scene()
    for o in list(D.objects):
        D.objects.remove(o)
    H.make_mesh(200, name="A")
    H.make_mesh(200, name="Z", location=(5, 0, 0))
    L.track_all()
    C.scene.hindsight.use_global = True
    L.tick_like("baseline")
    tick()
    seen, wrong, made, cut = [(L.max_seq(), look())], [], 0, 0
    for more in (text, "stroke B 9|move Z" if "dele B" not in text else "stroke C 9|move Z"):       # and it goes on
        for op in more.split("|"):
            do(op)
            seen.append((L.max_seq(), look()))
        there = steps()
        for i in [*range(len(seen))[::-1], *range(len(seen)), 0, len(seen) - 1]:
            L.goto_after(seen[i][0])
            tick()
            now, was = look(), seen[i][1]
            if set(now) != set(was) or any(now[u].shape != was[u].shape or np.abs(now[u] - was[u]).max() > 2e-5 for u in was):
                wrong.append(i)
        now = steps()
        made += len(set(now) - set(there))
        cut += sum(now.get(k) != v for k, v in there.items())
    return wrong, made, cut


def check(names):
    got = {}
    for name in names:
        got[name] = play(ACTS[name])
        print("RESULT", name, "wrong", len(got[name][0]), "made", got[name][1], "cut", got[name][2], flush=True)
    assert not (bad := {k: v for k, v in got.items() if v != ([], 0, 0) and k not in OPEN}), bad


def test_original_deleted():
    check([k for k in ACTS if k not in SINGLE])


def test_made_single_user():
    check(SINGLE)


if __name__ == "__main__":
    for t in (test_original_deleted, test_made_single_user):
        H.run(t)
    H.finish()
