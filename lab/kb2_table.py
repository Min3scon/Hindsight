"""The table: PART/OF. Each kind changed by hand as the first change after an act."""
import importlib.util, os, random, sys, tempfile, traceback
sys.path.insert(0, os.environ["HS_T"])
import hindsight, bpy
from hindsight.bl import datarec, runtime
s = importlib.util.spec_from_file_location("kbh", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kbh_tests.py")); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
C, D = bpy.context, bpy.data; V = bpy.app.version_string[:3]; K = m.KINDS
print("RESULT TREE", V, hindsight.__file__.replace(chr(92), "/").split("/hindsight/")[0][-12:])
def camera():
    bpy.ops.object.camera_add(); return (lambda: D.objects["Camera"].data), "lens", (20.0, 80.0), 35.0
def constraint():
    get = m.cube(); get().constraints.new("COPY_ROTATION").name = "Co"; return get, 'constraints["Co"].influence', (0.0, 1.0), 0.3
def width():
    get = m.cube(); get().modifiers.new("B", "BEVEL"); return get, 'modifiers["B"].width', (0.1, 0.9), 0.4
K.update({"camera": camera, "constraint": constraint, "modifier value": width, "one axis": K["location"]})
part, of = map(int, sys.argv[1].split("/"))
def opened(idb, path):
    p = os.path.join(tempfile.mkdtemp(), "x.blend"); bpy.ops.wm.save_as_mainfile(filepath=p); m.timer(); n = len(m.steps()); bpy.ops.wm.open_mainfile(filepath=p); m.timer(); assert len(m.steps()) == n, "steps by a reopen"
def jump(idb, path):
    n = len(m.steps())
    for p in (n - 1, n): runtime.goto(C, p); m.timer()
def played(idb, path):
    m.one(lambda: [m.frame(f) for f in [*range(1, 51), 9]], 0, "Play")
def undone(idb, path):
    bpy.ops.ed.undo_push(message="a"); o = C.view_layer.objects.active; o.delta_scale = (2, 2, 2); m.timer(); bpy.ops.ed.undo_push(message="b"); bpy.ops.ed.undo(); m.timer()
def out_in(idb, path):
    col = D.collections.new("Out"); C.scene.collection.children.link(col); ob = C.view_layer.objects.active
    if ob.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    for c in list(ob.users_collection): c.objects.unlink(ob)
    col.objects.link(ob); m.timer(); m.frame(7); datarec._RECENT.clear(); was = m.steps()
    for v in (True, False): C.view_layer.layer_collection.children["Out"].exclude = v; C.view_layer.update(); m.timer()
    name = path.rpartition(".")[2]; assert not [x for x in m.steps()[len(was):] if name in x[3]], "a step on the value by out and in"
ACTS = {"opened": opened, "jump": jump, "Play": played, "frame": lambda i, p: m.frame(9), "undo": undone, "out and in": out_in}
def cell(kind, act):
    idb, path, hand = m.ready(kind, 1 if kind == "one axis" else -1); datarec._RECENT.clear(); ACTS[act](idb, path); datarec._RECENT.clear()
    show = lambda: m.at(idb, path); before = show(); h = m.hist(); del_ = len(h.entries) - h.cursor
    was = m.steps(); m.put(idb, path, hand); now = m.steps(); keep = was[:len(was) - del_] if act == 'undo' else was
    assert now[:len(keep)] == keep and len(now) == len(keep) + 1, ('first change', len(keep), len(now), [x[3][:150] for x in now[len(keep):]])
    typed = show(); assert typed != before, "same value"
    was = m.steps(); got = []; e = len(was)
    while e > max(len(was) - 5, 1) and (runtime.goto(C, e), m.timer(), show())[2] != before: e -= 1
    e += 1
    for p in (e - 1, e, max(e - 2, 1), e - 1, e): runtime.goto(C, p); m.timer(); got.append(show()); assert m.steps() == was, "steps by a jump"
    assert got[1] == got[4] == typed and got[0] == got[3] == before, ("places", before, typed, got)
    datarec._RECENT.clear(); m.one(lambda: m.put(idb, path, m.half(hand)), 1, "goes on")
def quiet(kind):
    idb, path, hand = m.ready(kind); rnd = random.Random(5); m.one(lambda: [m.frame(rnd.randint(1, 60)) for _ in range(30)], 0, "scrubbing")
    if kind != "enum":
        try: fc = idb().driver_add(path)
        except TypeError: return
        for f in fc if isinstance(fc, list) else [fc]: f.driver.expression = "frame / 100"
        m.timer(); m.one(lambda: [m.frame(f) for f in range(1, 21)], 0, "driver")
if part < 0:
    for name in ("camera", "light"):
        idb, path, hand = m.ready(name)
        for w, f in (("Play", played), ("opened", opened), ("jump", jump), ("jump again", jump), ("out and in", out_in)):
            was = m.steps(); err = ""
            try: f(idb, path)
            except Exception as e: err = str(e)[:60]
            print("RESULT", V, name, w, "new", [x[3][:170] for x in m.steps() if x not in was][:2], err)
    sys.stdout.flush(); os._exit(0)
good = total = 0
for i, kind in enumerate(sorted(K)):
    if i % of != part: continue
    for act in [*ACTS, "quiet"]:
        total += 1
        try: quiet(kind) if act == "quiet" else cell(kind, act); good += 1
        except Exception as e: print("RESULT", V, "WRONG", kind, "|", act, "|", type(e).__name__, str(e)[:330].replace("\n", " "), "| line", traceback.extract_tb(e.__traceback__)[-1].lineno)

def typed(kind, *vals):
    idb, path, _h = m.ready(kind); first = len(m.steps()); want = [m.at(idb, path)]
    for p, v in vals:
        datarec._RECENT.clear(); m.one(lambda: m.put(idb, p, v), 1, (p, v)); want.append(m.at(idb, path))
    seen = m.walk(lambda: m.at(idb, path), first); assert [seen[first + i] for i in range(len(want))] == want, ("places", want, seen)
MORE = {"lens typed": lambda: typed("camera", ("lens", 35.0), ("angle", 1.0), ("lens", 60.0)),
        "bevel typed": lambda: typed("modifier value", ('modifiers["B"].width', 0.4), ('modifiers["B"].width', 0.6)),
        "switch on, off, on": lambda: typed("switch", ("hide_render", True), ("hide_render", False), ("hide_render", True))}
for name, f in MORE.items() if part == 0 else ():
    total += 1
    try: f(); good += 1
    except Exception as e: print("RESULT", V, "WRONG", name, "|", type(e).__name__, str(e)[:330].replace(chr(10), " "), "| line", traceback.extract_tb(e.__traceback__)[-1].lineno)
print("RESULT", V, "table", part, "right", good, "of", total); sys.stdout.flush(); os._exit(0)
