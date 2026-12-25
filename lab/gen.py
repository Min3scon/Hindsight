"""gen.py new|base FIRST COUNT: random chains on one object (Record everything on/off, another mesh, a copy of the mesh, stroke,
Ctrl+Z, slider place by place or in one jump). The chain comes from its seed only, so both trees get the same one.
One line a chain: RESULT <seed> <own|Global> <faults> | <what was done>"""
import os, random, sys, traceback
which, first, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
here = os.path.dirname(os.path.abspath(__file__))
W, E = (os.environ["HS_W"], os.environ["HS_ENG"]) if which == "new" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
sys.path[:0] = [W + "/tests", W, E, here]
os.environ["HW"] = W
sys.argv = sys.argv[:1]
from undo_place_copy import *
from undo_place_copy import _id

print("RESULT product", which, runtime.__file__, flush=True)
OPS = ["switch"] * 2 + ["mesh"] * 3 + ["copy"] + ["stroke"] * 5 + ["undo"] * 2 + ["walk"] * 2 + ["jump"] * 3


def seqs(d):
    h = d.hist(NAME)
    return [e.seq for e in h.entries] if h is not None else []


def sizes():
    return {m.name_full: len(m.vertices) for m in bpy.data.meshes}


def slider(d, p, faults, i):
    h = d.hist(NAME)
    was, end = seqs(d), h.cursor
    p = min(p, len(was))
    waiting = d.truth.get((NAME, _id(h, end))) != d.look(NAME)      # what no step has yet: the jump may keep it as a step
    runtime.goto(C, p, True)
    C.view_layer.update()
    seen = d.truth.get((NAME, _id(h, h.cursor)))
    if seqs(d) != was:
        faults.append(f"{i}:{'kept' if seqs(d)[:len(was)] == was and waiting else 'STEPS'}")
    elif h.cursor != p:
        faults.append(f"{i}:REFUSED")
    if seen is not None and d.look(NAME) != seen:
        faults.append(f"{i}:{'waits' if waiting and h.cursor == end else 'LOOK'}")


def chain(d, r, faults, done):
    on, n = True, 60
    another(d, 65)
    known = sizes()
    for i in range(r.randint(8, 16)):
        op, x = r.choice(OPS), r.random()
        done.append(op)
        was = seqs(d)
        h = d.hist(NAME)
        ahead = h is not None and h.cursor < len(was)
        if op == "switch":
            on = not on
            datarec.set_file_tracked(on)
            did(d, "Switch")
        elif op == "mesh":
            n += 10
            another(d, n)
        elif op == "copy":
            ob = bpy.data.objects[NAME]
            ob.data = ob.data.copy()
            did(d, "Change Mesh")
        elif op == "stroke":
            try:
                stroke(d, i + 1)
            except AssertionError as e:
                w = str(e)
                faults.append(f"{i}:{'OFF' if 'is off' in w else 'STROKECUT' if 'gone' in w else 'NOTRECORDED' if 'not recorded' in w else 'NOTONSCREEN'}")
                if "is off" in w:
                    guard.reset()
            now = seqs(d)
            if not set(now) - set(was):
                faults.append(f"{i}:UNRECORDED")
            if now[:len(was)] != was:
                faults.append(f"{i}:{'gone' if 'undo' in done else 'GONE'}" if ahead else f"{i}:CUT")
            h = d.hist(NAME)
            if h.cursor != len(now):
                faults.append(f"{i}:NOTATEND")
        elif op == "undo":
            if not bpy.ops.ed.undo.poll():
                continue
            bpy.ops.ed.undo()
            if bpy.data.objects.get(NAME) is None:      # Ctrl+Z took the ball itself: nothing to go on with
                return
            C.view_layer.update()
            runtime._tick_once()
            datarec.tick()
        elif h is not None:
            for p in range(len(was), -1, -1) if op == "walk" else (round(x * len(was)),):
                slider(d, p, faults, i)
        if op not in ("undo",):
            now = sizes()
            if any(now.get(k, v) != v for k, v in known.items()):
                faults.append(f"{i}:SHAPE")
            known = now
        else:
            known = sizes()
    if d.hist(NAME) is not None:
        for p in (0, len(seqs(d)), *range(len(seqs(d)), -1, -1)):
            slider(d, p, faults, "end")


for seed in range(first, first + count):
    r = random.Random(seed)
    everywhere = seed % 2 == 1
    faults, done = [], []
    guard.reset()
    d = Desk((NAME, "Cube"), everywhere=everywhere)
    try:
        chain(d, r, faults, done)
    except Exception as e:
        at = [t.name for t in traceback.extract_tb(e.__traceback__)]
        faults.append(f"{len(done) - 1}:RAISED {type(e).__name__} {e} in {at[-3:]}"[:200].replace("\n", " ").replace("|", "/"))
    finally:
        d.close()
    print("RESULT", seed, "Global" if everywhere else "own", " ".join(dict.fromkeys(faults)) or "-", "|", " ".join(done), flush=True)
