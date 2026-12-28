"""header2_play.py make ACT N SCOPE save|kill PATH      ACT: dup del join; SCOPE: on off
header2_play.py open PATH [again]                    which of the steps in PATH.json are there; the slider; go on; save; (again: only list)
HS_W: the tree, HS_ENG: the engine."""
import json, os, sys, time
W, ENG = os.environ["HS_W"], os.environ["HS_ENG"]
sys.path[:0] = [W, ENG]
os.environ["BROWSER"] = "cmd /c rem %s"
import hindsight
import tests.harness as H
sys.path[:] = [W, ENG] + [p for p in sys.path if p not in (W, ENG)]
import bpy
from tests import t1_gate_lib as L
from hindsight.bl import datarec, joinsep, persistence, prefs, runtime
if not hasattr(prefs, "FORCE"): prefs.FORCE = {}
D, O, C = bpy.data, bpy.ops, bpy.context
said = []
JD = sys.argv[-1 if sys.argv[1] == "make" else 2] + ".j"
os.makedirs(JD, exist_ok=True)
persistence.journal_dir = lambda: JD
prefs.FORCE["crash_recovery"] = "INTERRUPTED"
_tell = getattr(runtime, "_tell", None)
if _tell:
    def tell(kind, text, *a, **k):
        said.append((kind, text)); return _tell(kind, text, *a, **k)
    runtime._tell = tell


def out(*a):
    print("RESULT", *a, flush=True)


def look(n=3):
    for _ in range(n):
        C.view_layer.update(); runtime._tick_once(); datarec.tick()


def steps():
    return sorted({(e.seq, e.meta["label"], str(e.meta["kind"])) for h in runtime.reg().histories.values() for e in h.entries})


def groups():
    return runtime._groups(frozenset(runtime._visible_uids()))


def sig():
    m = D.objects.get("Mine")
    return [len(C.scene.objects), round(m.location.x, 3), round(m.data.vertices[0].co.z, 3), sum(len(o.data.vertices) for o in C.scene.objects if o.type == "MESH"),
            sum(len(o.modifiers) for o in C.scene.objects)]


def work(i, scope):
    m = D.objects["Mine"]
    if scope == "on" and i % 2:
        m.location.x = i + 1
        O.ed.undo_push(message="Move"); L.tick_like("Move")
    else:
        C.view_layer.objects.active = m
        m.data.vertices[0].co.z = i + 1; m.data.update()
        H.commit(m)
    look(2)


def make(act, n, scope, end, path):
    n = int(n)
    H.fresh()
    for o in list(D.objects):
        D.objects.remove(o)
    items = [x[0] for x in prefs.RECORD_SCOPE_ITEMS]
    prefs.FORCE["record_scope"] = "EVERYTHING" if scope == "on" else [x for x in items if x != "EVERYTHING"][0]
    prefs.FORCE["record_kinds"] = None
    C.scene.hindsight.use_global = True
    col = C.scene.collection
    me = D.meshes.new("One"); me.from_pydata([(0, 0, 0)], [], [])
    mat = D.materials.new("Mat")
    for i in range(n):
        o = D.objects.new("o%05d" % i, me if act != "join" else me.copy())
        col.objects.link(o)
        if act == "join":
            o.data.materials.append(mat); o.modifiers.new("Bevel", "BEVEL"); o.modifiers.new("Sub", "SUBSURF")
    mine = D.meshes.new("Mine"); mine.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    col.objects.link(D.objects.new("Mine", mine))
    C.view_layer.update()
    if scope == "on":
        for o in C.scene.objects:
            datarec.set_tracked(o, True)
        datarec.set_tracked(C.scene, True)
    look()
    O.wm.save_as_mainfile(filepath=path); look()
    base = {s[0] for s in steps()}
    sigs = [sig()]
    for i in range(9 if act == "join" else 10):
        work(i, scope); sigs.append(sig())
    for o in C.view_layer.objects:
        o.select_set(o.name != "Mine")
    a = D.objects["o00000"]
    C.view_layer.objects.active = a
    if act == "join":           # the join merges histories only when a member has one
        a.data.vertices[0].co.z = 1; a.data.update(); H.commit(a)
        sigs.append(sig())
    look()
    at, was, t = len(groups()), {s[0] for s in steps()}, time.perf_counter()
    did = {"dup": lambda: O.object.duplicate(), "del": lambda: O.object.delete(), "join": lambda: joinsep.join_with_history(C)}[act]()
    t1 = time.perf_counter()
    O.ed.undo_push(message=act); L.tick_like({"dup": "Duplicate Objects", "del": "Delete", "join": "Join"}[act]); look()
    t2 = time.perf_counter()
    big = [s for s in steps() if s[0] not in was]
    out("act", act, n, scope, "did", did, "objects", len(C.scene.objects), "the act %.2f s, the recording after it %.2f s" % (t1 - t, t2 - t1), "steps", len(big), big[:2], "places +%d" % (len(groups()) - at))
    sigs.append(sig())
    for i in range(10, 20):
        work(i, scope); sigs.append(sig())
    t = time.perf_counter()
    persistence.drain_journal_writer() if hasattr(persistence, "drain_journal_writer") else time.sleep(2)
    json.dump({"steps": [s for s in steps() if s[0] not in base], "sigs": sigs, "big": [b[0] for b in big], "scope": scope}, open(path + ".json", "w"))
    if end == "save":
        O.wm.save_mainfile(); out("saved in %.2f s, %d KB" % (time.perf_counter() - t, os.path.getsize(path) // 1024))
    look()
    words()


def words():
    for k, x in dict.fromkeys(tuple(x) for x in said):
        out("  said:", k, x[:230])
    for x in runtime.load_notes:
        out("  note:", x[0], str(x[1])[:230])


def there(want, big):
    have = {s[0]: s for s in steps()}
    gone = [s for s in want if s[0] not in have]
    b4, af = [s for s in gone if big and s[0] < min(big)], [s for s in gone if big and s[0] > max(big)]
    blobs = [e for h in runtime.reg().histories.values() for e in h.entries if e.seq in big]
    return "there %d of %d; lost: before %d, the act %d, after %d; the act's label %s, unknown %s" % (
        len(want) - len(gone), len(want), len(b4), len(gone) - len(b4) - len(af), len(af), sorted({e.meta["label"] for e in blobs}), [runtime.is_unknown(e._bc[0]) for e in blobs if e._bc[0]][:1])


def open_(path, again=None):
    j = json.load(open(path + ".json"))
    prefs.FORCE["record_scope"] = "EVERYTHING" if j["scope"] == "on" else [x[0] for x in prefs.RECORD_SCOPE_ITEMS if x[0] != "EVERYTHING"][0]
    H.fresh()
    O.wm.open_mainfile(filepath=path); look()
    out("open", again or "", there(j["steps"], j["big"]), "| scene as left:", sig() == j["sigs"][-1])
    words(); said.clear()
    if again:
        return
    before, last, bad = steps(), len(groups()), []
    k = len(j["sigs"])
    for g in list(range(last, max(-1, last - k), -1)) + [last]:
        try:
            runtime.global_goto(C, g, True); look()
        except Exception as e:
            bad.append((g, repr(e)[:80])); break
        w = j["sigs"][k - 1 - (last - g)]
        if sig() != w:
            bad.append((g, sig(), w))
        if steps() != before:
            bad.append((g, "steps changed", len(set(steps()) ^ set(before)))); before = steps()
    out("slider over", k, "places: wrong", len(bad), bad[:2])
    s0 = {s[0] for s in steps()}
    for i in range(30, 33):
        work(i, j["scope"])
    new = [s for s in steps() if s[0] not in s0]
    lost = s0 - {s[0] for s in steps()}
    t = time.perf_counter()
    O.wm.save_mainfile()
    out("go on: new steps", len(new), "lost", len(lost), "| saved %.2f s" % (time.perf_counter() - t))
    look(); words()
    j["steps"] += new; j["sigs"].append(sig())
    json.dump(j, open(path + ".json", "w"))


if __name__ == "__main__":
    out("tree", hindsight.__file__, bpy.app.version_string)
    try:
        {"make": make, "open": open_}[sys.argv[1]](*sys.argv[2:])
    except BaseException as e:
        import traceback
        traceback.print_exc(); out("DIED", repr(e)[:200])
    sys.stdout.flush()
    os._exit(0)
