"""Throwaway check of PR 344 (chk-344b): the real beta 2 opens a file, makes a stroke, saves. One CHK line per case."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import subprocess, tarfile, tempfile, time, traceback
import bpy
import tests.harness as H
from hindsight.bl import runtime, prefs, datarec
from hindsight.core.step import is_wall
from hindsight.core.types import SETTINGS
C = bpy.context
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
T = tempfile.mkdtemp(prefix="chkb_")
TAG = "v1.0.0-beta.2"

import builtins
def print(*a, **k):
    k.pop("flush", None); builtins.print(*a, flush=True)
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ci-out"); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, os.path.basename(__file__)[:-3] + ".txt"), "a", encoding="utf8") as f: f.write(" ".join(map(str, a)) + "\n")
for a in (["fetch", "-q", "--depth", "1", "origin", "tag", TAG], ["archive", "-o", T + "/b2.tar", TAG]):
    subprocess.run(["git", "-c", "safe.directory=*", *a], cwd=ROOT, check=True)
tarfile.open(T + "/b2.tar").extractall(T + "/b2")
open(T + "/b2.py", "w").write('''
import sys, os
CODE, SRC, DST, HOW = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, CODE)
import bpy, hindsight
import tests.harness as H
from hindsight.bl import runtime
H.fresh()
bpy.context.preferences.filepaths.save_version = 1
bpy.ops.wm.open_mainfile(filepath=SRC)
print("B2", hindsight.__file__, "histories", len(runtime.reg().histories), [t[:70] for s, t in runtime.load_notes])
obs = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.data.name.startswith("Ob")]
def stroke(k):
    ob = obs[0]; bpy.context.view_layer.objects.active = ob
    H.enter(ob, "SCULPT"); H.fake_stroke(ob, k, n=30); runtime.commit(ob); H.enter(ob, "OBJECT")
stroke(90)
if HOW == "saveas":
    bpy.ops.wm.save_as_mainfile(filepath=DST)
else:
    bpy.ops.wm.save_mainfile()
if HOW == "twice":
    stroke(91); bpy.ops.wm.save_mainfile()
''')


def beta2(src, dst, how):
    r = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "--python", T + "/b2.py",
                        "--", T + "/b2", src, dst, how], capture_output=True, text=True, errors="replace", timeout=600)
    if r.returncode:
        raise RuntimeError("beta 2: " + (r.stdout + r.stderr)[-500:])
    return next((x for x in r.stdout.splitlines() if x.startswith("B2")), "no B2 line")


def look():
    out = {}
    for o in bpy.context.scene.objects:
        if o.type == "MESH":
            d = {k: v.tobytes() for k, v in H.snapshot(o).items() if "select" not in k and not k.startswith("attr:.")}
            d["loc"] = tuple(round(x, 5) for x in o.location)
            out[o.name] = d
    return out


def setup(tr=False, crash="LAST_SAVED"):
    H.fresh()
    SETTINGS.crash_recovery = crash
    C.preferences.filepaths.save_version = 1
    if tr:
        prefs.FORCE["record_scope"] = "EVERYTHING"


def main():
    hs = list(runtime.reg().histories.values())
    return max(hs, key=lambda h: len(h.entries)) if hs else None


def stroke(ob, k):
    H.enter(ob, "SCULPT"); H.fake_stroke(ob, k, n=60); runtime.commit(ob); H.enter(ob, "OBJECT")


def topo(ob):
    import bmesh
    H.enter(ob, "OBJECT")
    bm = bmesh.new(); bm.from_mesh(ob.data); bm.faces.ensure_lookup_table()
    bmesh.ops.poke(bm, faces=[bm.faces[0]]); bm.to_mesh(ob.data); bm.free(); ob.data.update()
    runtime.commit(ob, full=True)


def move(ob, x):
    ob.location.x = x; C.view_layer.update(); datarec.catch_up(ob, "x")


def build(kind, name="Ob"):
    tr = kind.startswith("tr"); setup(tr)
    ob = H.make_mesh(600, name=name)
    ob.data.name = name
    if tr:
        datarec.set_tracked(ob, True)
    H.enter(ob, "OBJECT"); runtime.ensure_state(ob, refresh=True)
    stroke(ob, 1)
    if "topo" in kind: topo(ob)
    if tr: move(ob, 1.5)
    stroke(ob, 2)
    if "late" in kind: topo(ob)
    if tr: move(ob, -2.5)
    stroke(ob, 3)
    if kind == "joined":
        o = H.make_mesh(300, name="Z"); runtime.ensure_state(o, refresh=True); stroke(o, 5); stroke(o, 6)
        for x in (ob, o): x.select_set(True)
        C.view_layer.objects.active = ob
        bpy.ops.hindsight.join("EXEC_DEFAULT"); runtime._tick_once()
        stroke(ob, 7)
    h = main(); H.enter(ob, "OBJECT"); st = {}
    for i in range(len(h.entries), -1, -1):
        runtime.goto(C, i); st[i] = look()
    runtime.goto(C, 1 if "back" in kind else len(h.entries))
    path = os.path.join(tempfile.mkdtemp(prefix="c_", dir=T), "scene.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path, st, [e.seq for e in h.entries], st[h.cursor]


def check(tag, path, st, seqs, tr, expect_all=None):
    setup(tr); t = time.time(); bpy.ops.wm.open_mainfile(filepath=path); t = time.time() - t
    h = main()
    if h is None:
        print("CHK !! " + tag, "| NO HISTORY", runtime.load_notes, flush=True); return None
    now = look(); n0 = len(seqs); bad = []
    kept = [e.seq for e in h.entries][:n0] == seqs
    lo, hi = h.reach(); walls = [i for i, e in enumerate(h.entries) if is_wall(e._bc[0])]
    for e in h.entries[:n0]:
        try: e.load()
        except Exception as x: bad.append(("load", str(x)[:60]))
    for i in [*range(hi, lo - 1, -1), *range(lo, hi + 1)]:
        runtime.goto(C, i); s = look()
        w = now if i == len(h.entries) else st.get(i) if i <= n0 else None
        if h.cursor != i: bad.append((i, "cursor", h.cursor))
        elif w is not None and s != w:
            bad.append((i, [(k, [c for c in w.get(k, {}) if s.get(k, {}).get(c) != w[k][c]][:3]) for k in w if s.get(k) != w[k]]))
    runtime.goto(C, 0); stop = h.cursor; runtime.goto(C, len(h.entries))
    if look() != now: bad.append("end differs")
    notes = [(s, t2[:110]) for s, t2 in runtime.load_notes]
    ok = kept and not bad and (stop == 0 or notes and "you can't go back" in str(notes))
    print("CHK" + ("   " if ok else " !! ") + tag, f"| kept {kept} {n0}->{len(h.entries)} walls {walls} reach {(lo, hi)} jump0->{stop} {t:.1f}s",
          "bad", str(bad)[:300], "notes", notes, flush=True)
    return h


def case(tag, fn):
    try: fn(tag)
    except Exception as e:
        tb = traceback.extract_tb(e.__traceback__)[-1]
        print("CHK !! " + tag, "| RAISED", type(e).__name__, str(e)[-400:].replace("\n", " "), os.path.basename(tb.filename), tb.lineno, flush=True)


def trip(kind, how, name="Ob"):
    def go(tag):
        path, st, seqs, _ = build(kind, name); tr = kind.startswith("tr")
        dst = os.path.join(os.path.dirname(path), "copy.blend") if how == "saveas" else path
        said = beta2(path, dst, how)
        if kind == "strokes": print("CHK    ", said)
        h = check(tag, dst, st, seqs, tr)
        if h is None: return
        bpy.ops.wm.save_mainfile(); n1 = [e.seq for e in h.entries]
        setup(tr); bpy.ops.wm.open_mainfile(filepath=dst); h = main()
        ob = next(o for o in C.scene.objects if o.type == "MESH"); C.view_layer.objects.active = ob
        again = [e.seq for e in h.entries] == n1; note2 = [t[:50] for _s, t in runtime.load_notes]
        stroke(ob, 55); bpy.ops.wm.save_mainfile(); n2 = [e.seq for e in h.entries]
        beta2(dst, dst, "over" if how != "twice" else "twice")
        setup(tr); bpy.ops.wm.open_mainfile(filepath=dst); h = main()
        ok = again and h is not None and [e.seq for e in h.entries][:len(n2)] == n2
        print("CHK" + ("   " if ok else " !! ") + tag + " second trip", f"| reopened same {again} notes then {note2}; {len(n2)}->{h and len(h.entries)} reach {h and h.reach()}",
              [(s, t[:110]) for s, t in runtime.load_notes], flush=True)
    return go


for kind in ("strokes", "topo", "back", "backtopo", "backlate", "tr", "trback", "joined"):
    for how in ("over", "twice", "saveas"):
        case(f"{kind}/{how}", trip(kind, how))
case("odd name", trip("strokes", "over", "Ob \U0001F600 \"q' " + "x" * 40))


def blend1(tag):
    for what in ("cut", "junk", "folder"):
        path, st, seqs, _ = build("strokes"); beta2(path, path, "over"); b = path + "1"
        data = open(b, "rb").read(); os.remove(b)
        if what == "folder": os.mkdir(b)
        else: open(b, "wb").write(data[:len(data) // 2] if what == "cut" else b"junk" * 999)
        check(f"{tag} {what}", path, st, seqs, False)
case("blend1", blend1)


def second_wall(tag):
    path, st, seqs, _ = build("strokes")
    for k in (1, 2):
        beta2(path, path, "twice"); setup(); bpy.ops.wm.open_mainfile(filepath=path); h = main()
        ob = C.scene.objects["Ob"]; C.view_layer.objects.active = ob; stroke(ob, 60 + k); stroke(ob, 70 + k)
        if k == 2: runtime.goto(C, h.reach()[1] - 1)      # an older wall, saved with the cursor back
        bpy.ops.wm.save_mainfile()
    beta2(path, path, "over"); n = [e.seq for e in h.entries]
    check(tag, path, {}, n, False)
case("two walls, cursor back, outside again", second_wall)


def many(tag):
    for n in (300, 1200):
        setup(True); first = H.make_mesh(600, name="Zz"); first.data.name = "Ob"
        dup = [bpy.data.objects.new(f"D{i:05}", first.data) for i in range(n)]
        for o in dup: C.collection.objects.link(o)
        for o in (first, *dup):
            datarec.set_tracked(o, True)
        runtime.ensure_state(first, refresh=True); stroke(first, 1)
        for o in dup: o.location.x += 1; datarec.catch_up(o, "x")
        path = os.path.join(tempfile.mkdtemp(prefix="m_", dir=T), "m.blend"); bpy.ops.wm.save_as_mainfile(filepath=path)
        ts = []
        for change in (False, True):
            if change:
                H.fresh(register=False); bpy.ops.wm.open_mainfile(filepath=path); C.scene.objects["Zz"].data.vertices[0].co.z += 1; bpy.ops.wm.save_mainfile()
            setup(True); t = time.time(); bpy.ops.wm.open_mainfile(filepath=path); ts.append(time.time() - t)
        print("CHK" + ("   " if ts[1] < ts[0] * 2 + 1 else " !! ") + tag, n, f"| histories {len(runtime.reg().histories)} unchanged {ts[0]:.2f}s changed {ts[1]:.2f}s notes {len(runtime.load_notes)}", flush=True)
case("many duplicates", many)
print("CHK DONE", flush=True)


def show():
    assert False, "red on purpose"


H.run(show)
H.finish()
