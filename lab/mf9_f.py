# ma8_f.py : files saved by one tree, read by others, also across Blender versions; every reader in a process of its own.
# F lines: saver@version play > reader@version : rows (by id and content), the places of the slider against what was on screen when it was made
import hashlib, importlib.metadata, json, os, subprocess, sys, tempfile, traceback
ME = os.path.abspath(__file__)
PLAYS = {p.replace(" ", "+").replace(":", ""): p for p in ("s:E t:B:E", "t:B:E s:E", "t:B:E s:B s:E", "s:B t:B:E s:E", "d:C s:E", "d:C s:C s:E", "s:B s:E t:B:E s:B x:E", "d:C j:B s:C")}
if len(sys.argv) < 4:
    V = importlib.metadata.version("bpy")[:3]; X = "4.2" if V == "5.3" else "5.3"; W, T, OUT = os.environ["HS_W"], tempfile.mkdtemp(), os.environ["HS_OUT"]
    beta = "e6a8248079c736a24017e444e4302c1b051ae57d"; tb = os.path.join(os.path.dirname(W), "t_beta2")
    s1 = "790981f782032637f3778b679ef9eca016e9745c"; t1 = os.path.join(os.path.dirname(W), "t_s1")
    for a in [x for c, t in ((beta, tb), (s1, t1)) for x in (("fetch", "-q", "--depth", "1", "origin", c), ("worktree", "add", "-q", "--detach", t, c))]: subprocess.run(["git", "-C", W, *a], check=True)
    trees = {"ours": (W, os.environ["HS_ENG"]), "main": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]), "beta2": (tb, ""), "s1": (t1, os.environ["HS_ENG"])}
    d = os.path.join(T, "v" + X); py = {V: sys.executable, X: d + "/bin/python"}
    for a in (["pip", "install", "-q", "uv"], ["uv", "venv", "-q", "--seed", "-p", "3.13" if X == "5.3" else "3.11", d], ["uv", "pip", "install", "-q", "-p", py[X], f"bpy=={X}.*"]):
        subprocess.run([sys.executable, "-m", *a], check=True)
    subprocess.run([py[X], W + "/tools/ci/install_deps.py", "--python", py[X]], check=True)
    def go(mode, tree, v, play, file):
        t, eng = trees[tree]; e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", PYTHONHASHSEED="7", SAVER=tree, BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        try: r = subprocess.run([py[v], ME, mode, t, play, file], env=e, capture_output=True, text=True, errors="replace", timeout=400); s = r.stdout + r.stderr
        except subprocess.TimeoutExpired: s = "ERR timeout"
        open(f"{OUT}/{mode}_{tree}_{v}_{play}_{os.path.basename(file)}.txt", "w").write(s)
        g = [l[4:] for l in s.splitlines() if l.startswith("GOT ")]
        return json.loads(g[-1]) if g else {"err": s[-300:]}
    old = V < "5.2"
    saves = [("main", V), ("beta2", V if old else X)]
    for play in PLAYS:
        for s, sv in saves:
            f = os.path.join(T, f"{s}{sv}{play}.blend"); a = go("save", s, sv, play, f)
            if "err" in a: print("F SAVE", s, sv, play, a["err"], flush=True); continue
            print("F SAVED", s, sv, play, "steps", len(a["rows"]), "at", a["at"], a["tree"][-24:], "cut or made by the moves before the save:", a["moved"], flush=True)
            R = {}
            for r, rv in [("ours", V)] + ([("main", V)] if s == "beta2" else []):
                R[r, rv] = b = go("read", r, rv, play, f)
                if "err" in b: print("F", s, sv, play, ">", r, rv, "ERROR", b["err"].replace("\n", " / "), flush=True); continue
                was, now = {tuple(x) for x in a["rows"]}, {tuple(x) for x in b["rows"]}; end = {tuple(x) for x in b["rows1"]}
                bad = [(q, o) for q, p in a["pics"].items() for o in sorted(set(p) | set(b["glob"].get(q, {}))) if p.get(o) != b["glob"].get(q, {}).get(o)] if b["n"] == a["at"][1] else ["n", b["n"], "not", a["at"][1]]
                had = {}
                for p in a["pics"].values():
                    for o, h in p.items(): had.setdefault('any', set()).add(h)
                never = [k for k, h in b["own"].items() if h and h not in had["any"]]
                ref = R.get((s, sv), {}); differ = [(k, h, ref["own"].get(k)) for k, h in b["own"].items() if ref["own"].get(k) != h] if "own" in ref else "no ref"
                print("F", s, sv, play, ">", r, rv, "lost", sorted(was - now)[:3], "made", sorted(now - was)[:3], "by the walk", sorted(now ^ end)[:3], "at", b["at"], "| GLOB wrong", len(bad), bad[:6],
                      "| OWN never had", never[:6], "| TRACE", b["trace"], "| OWN not as the saver's tree", len(differ), differ[:4], "| along", b["along"], "| dirty", b["dirty"], "| err", b["bad"][:2], flush=True)
    sys.exit(0)
mode, tree, play, file = sys.argv[1:5]; sys.path.insert(0, tree)
import bpy, hindsight, tests.harness as H
from hindsight.bl import datarec, runtime, prefs
assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(tree)), hindsight.__file__
C, D = bpy.context, bpy.data
if hasattr(datarec, 'FORCE_SCOPE'): datarec.FORCE_SCOPE[0] = 'EVERYTHING'
if not hasattr(prefs, 'FORCE'): prefs.FORCE = {}
ALONG = {}; SEEN, TRACE = set(), []
def timer(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def pos(): i = runtime.scrub_info(C); return (i["pos"], i["len"]) if i else (0, 0)
def rows(): return sorted((h.uid, e.seq, str(e.target), str(e.kind), str(e.meta.get("label"))) for h in runtime.reg().all() for e in h.entries)
def look(): return {o.name: f"{len(o.data.vertices)}:" + hashlib.md5(b"".join(k.encode() + v.tobytes() for k, v in H.snapshot(o).items() if k.startswith("position"))).hexdigest()[:5] for o in C.scene.objects if o.type == "MESH"}
def active(o):
    C.view_layer.objects.active = o
    for x in C.view_layer.objects: x.select_set(x == o)
bad = []
def to(q):
    try: runtime.goto(C, q); timer()
    except Exception as e: bad.append(f"at {q} {e!r:.100} {[z.name for z in traceback.extract_tb(e.__traceback__)][-3:]}")
    for h in runtime.reg().all():
        for i, e in enumerate(h.entries):
            if (h.uid, e.seq) not in SEEN:
                SEEN.add((h.uid, e.seq))
                if len(TRACE) < 3 and "Back" not in str(e.meta.get("label")): TRACE.append(f"at {q}: {e.kind} {e.meta.get('label')} " + " ; ".join(f"{getattr(r, 'adapter', type(r).__name__)} {str(r.target)[:4]} {str(getattr(r, 'changes', None) or [k for k in getattr(type(r), '__slots__', ())])[:170]}" for r in h.step(i).records))
    if pos()[0] != q: bad.append(f"stops {pos()} not {q}")
if mode == "save":
    H.fresh(); C.scene.hindsight.use_global = True; prefs.FORCE["record_scope"] = "EVERYTHING"; pics = {}
    H.make_mesh(80, name="B", location=(3, 0, 0)); H.make_mesh(50, name="J", location=(6, 0, 0)); E = H.make_mesh(30, name="E")
    for o in D.objects: datarec.set_tracked(o, True)
    datarec.set_tracked(C.scene, True)
    def note(label, o): active(o); C.view_layer.update(); datarec.finish_operation(label); timer(); bpy.ops.ed.undo_push(message=label); pics[pos()[0]] = look()
    note("Add", E)
    for n, op in enumerate(PLAYS[play].split()):
        k, a, *b = op.split(":"); o = D.objects.get(a)
        if k == "s": active(o); H.enter(o, "SCULPT"); H.fake_stroke(o, n + 3, n=9); H.commit(o); H.enter(o, "OBJECT"); note("Stroke", o)
        elif k == "t": o.data = D.objects[b[0]].data; note("Link", o)
        elif k == "d": c = D.objects["E"].copy(); c.name = a; C.collection.objects.link(c); note("Duplicate Linked", c)
        elif k == "x": D.objects.remove(o); note("Delete", D.objects["B"])
        elif k == "j": active(o); D.objects["J"].select_set(True); bpy.ops.object.join(); note("Join", D.objects[a])
    r = rows(); n = pos()[1]
    if "ours" != os.environ["SAVER"]: pass
    elif play == "all": to(n - 4); to(n)
    else: to(n - 1); to(n - 3); to(n - 2)
    m = rows(); bpy.ops.wm.save_as_mainfile(filepath=file)
    print("GOT " + json.dumps({"rows": m, "moved": [x for x in r if x not in m][:3] + [x for x in m if x not in r][:3] + bad[:2], "pics": pics, "at": pos(), "tree": hindsight.__file__}), flush=True); os._exit(0)
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; dirty = []
bpy.ops.wm.open_mainfile(filepath=file); dirty.append(D.is_dirty); timer(); dirty.append(D.is_dirty); r = rows()
C.scene.hindsight.use_global = True; at = pos(); n = at[1]
timer(); dirty.append(D.is_dirty); bpy.ops.wm.open_mainfile(filepath=file); timer(); p = pos()[0]
to(p - 1); dirty += ["jump", D.is_dirty]
try: bpy.ops.ed.undo(); timer(); dirty += ["undo", D.is_dirty, pos()[0] - p]
except Exception as e: dirty += ["undo", repr(e)[:60]]
bpy.ops.wm.open_mainfile(filepath=file); timer(); C.scene.hindsight.use_global = True; bpy.ops.ed.undo_push(message="open"); glob, own = {}, {}; SEEN |= {(h.uid, e.seq) for h in runtime.reg().all() for e in h.entries}
for q in [*range(n, -1, -1), *range(n + 1)]:
    to(q); s = look()
    if glob.setdefault(q, s) != s: bad.append(f"there and back at {q} differ")
C.scene.hindsight.use_global = False
for name in sorted(o.name for o in C.scene.objects if o.type == "MESH"):
    if name not in D.objects: bad.append(f"{name} gone"); continue
    active(D.objects[name]); timer(); k = pos()[1]
    for q in [*range(k, -1, -1), *range(k + 1)]:
        to(q); s = look().get(name); ALONG[f"{name}|{q}"] = sum(h.cursor < len(h.entries) for h in runtime.reg().all())
        if own.setdefault(f"{name}|{q}", s) != s: bad.append(f"own {name} at {q}: there and back differ")
print("GOT " + json.dumps({"rows": r, "rows1": rows(), "at": at, "n": n, "glob": glob, "own": own, "trace": TRACE, "along": max(ALONG.values(), default=0), "dirty": [int(x) if isinstance(x, bool) else x for x in dirty], "bad": bad}), flush=True); os._exit(0)
