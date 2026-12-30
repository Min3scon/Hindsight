# ml_f.py SAVERS PLAYS SCOPES : files really saved by main (--base), beta2 or ours; opened by ours (READERS=main,ours adds others); each in a process of its own.
# The ids are read from the saved data with every load handler of Hindsight off. ML lines: one for each file and scope. NEW lines: a made step's whole difference.
import hashlib, importlib.metadata, json, os, subprocess, sys, tempfile, traceback
from concurrent.futures import ThreadPoolExecutor
ME = os.path.abspath(__file__)
PLAYS = {"p1": "s:E d:C", "p2": "s:E d:C s:C", "p3": "s:E t:B:E d:C", "p4": "s:E t:B:E d:C s:C", "p5": "s:E d:C s:E", "p6": "s:E t:B:E s:B d:C s:C", "all": "s:E s:B t:B:E s:E s:B d:C s:C j:B s:C x:E s:B s:C", "back": "s:E t:B:E s:B s:E d:C s:C s:E s:B", "dup": "d:C s:C s:E t:B:E s:B s:C s:E", "del": "s:B s:E t:B:E s:B x:E s:B", "join": "s:E d:C j:B s:C s:E s:C", "link": "s:B t:B:E s:E s:B s:E"}
if sys.argv[1] not in ("save", "ids", "read"):
    V = importlib.metadata.version("bpy")[:3]; W, T, OUT = os.environ["HS_W"], tempfile.mkdtemp(), os.environ["HS_OUT"]
    trees = {"ours": (W, os.environ["HS_ENG"]), "main": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
    if "beta2" in sys.argv[1]:
        beta = "e6a8248079c736a24017e444e4302c1b051ae57d"; tb = os.path.join(os.path.dirname(W), "t_beta2"); trees["beta2"] = (tb, "")
        for a in (("fetch", "-q", "--depth", "1", "origin", beta), ("worktree", "add", "-q", "--detach", tb, beta)): subprocess.run(["git", "-C", W, *a], check=True)
    def go(mode, tree, *a):
        t, eng = trees[tree]; e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", PYTHONHASHSEED="7", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        try: r = subprocess.run([sys.executable, ME, mode, t, *a], env=e, capture_output=True, text=True, errors="replace", timeout=600); s = r.stdout + r.stderr
        except subprocess.TimeoutExpired: s = "ERR timeout"
        g = [l[4:] for l in s.splitlines() if l.startswith("GOT ")]
        out = json.loads(g[-1]) if g else {"err": s[-600:].replace("\n", " / ")}
        out["say"] = [l for l in s.splitlines() if l.startswith("SAY ")]
        return out
    def one(x):
        s, play, how = x; f = os.path.join(tempfile.mkdtemp(dir=T), "scene.blend"); L = []; k = f"{s}@{V} {play}/{how}"
        a = go("save", s, play, f, how)
        if "err" in a: return [f"ML SAVE {k} {a['err']}"]
        i = go("ids", "ours", play, f, how)
        if "err" in i: return [f"ML IDS {k} {i['err']}"]
        file = [tuple(r) for r in i["rows"]]; mem = [tuple(r) for r in a["rows"]]
        L.append(f"ML FILE {k} steps {len(file)} at {a['at']} | memory not file {sorted(set(mem) ^ set(file))[:3]} | saver's own moves {a['moved']}")
        for r in os.environ.get("READERS", "ours").split(","):
            for scope in sys.argv[3].split(","):
                b = go("read", r, play, f, how, scope)
                if "err" in b: L.append(f"ML READ {k} > {r} {scope} ERROR {b['err']}"); continue
                now, end = [tuple(q) for q in b["rows"]], [tuple(q) for q in b["rows1"]]
                wrong = [(q, o) for q, p in a["pics"].items() for o in p if q in b["glob"] and p[o] != b["glob"][q].get(o)]
                L.append(f"ML READ {k} > {r} {scope} {'OK ' if set(file) == set(now) == set(end) and len(end) == len(file) and not b['bad'] else 'RED'} opening made {sorted(set(now) - set(file))} lost {sorted(set(file) - set(now))} | the walk made {sorted(set(end) - set(now))} lost {sorted(set(now) - set(end))} | at {a['at']}>{b['at']} | shapes {len(wrong)} not as when made {wrong[:4]} | bad {b['bad'][:4]}")
                L += [f"  {k} > {r} {scope} {z}" for z in b["say"]]
        return L
    jobs = [(s, p, how) for s in sys.argv[1].split(",") for p in sys.argv[2].split(",") for how in ("moved", "top")]
    red = 0
    with ThreadPoolExecutor(3) as pool:
        for L in pool.map(one, jobs):
            for l in L: red += " RED " in l or "ERROR" in l; print(l[:6000], flush=True)
    sys.exit(red > 0)
mode, tree, play, file, how = sys.argv[1:6]; sys.path.insert(0, tree)
import bpy, hindsight, tests.harness as H
from hindsight.bl import datarec, runtime, prefs, persistence
assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(tree)), hindsight.__file__
C, D = bpy.context, bpy.data
if hasattr(datarec, "FORCE_SCOPE"): datarec.FORCE_SCOPE[0] = "EVERYTHING"
if not hasattr(prefs, "FORCE"): prefs.FORCE = {}
SEEN, bad = set(), []
def timer(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def pos(): i = runtime.scrub_info(C); return (i["pos"], i["len"]) if i else (0, 0)
def rows(reg=None): return sorted((h.uid, e.seq, str(e.target), str(e.kind), str(e.meta.get("label"))) for h in (reg or runtime.reg()).all() for e in h.entries)
def look(): return {o.name: f"{len(o.data.vertices)}:" + hashlib.md5(b"".join(k.encode() + v.tobytes() for k, v in H.snapshot(o).items() if k.startswith("position"))).hexdigest()[:5] for o in C.scene.objects if o.type == "MESH"}
def active(o):
    C.view_layer.objects.active = o
    for x in C.view_layer.objects: x.select_set(x == o)
def deep(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in list(a) + [k for k in b if k not in a] for x in ([(at + "/" + str(k)[:60], str(a.get(k, "-"))[:120], str(b.get(k, "-"))[:120])] if k not in a or k not in b else deep(a[k], b[k], at + "/" + str(k)[:60]))]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b): return [x for i, (p, q) in enumerate(zip(a, b)) for x in deep(p, q, at + "[%d]" % i)]
    try: same = bool(a == b)
    except Exception: same = repr(a) == repr(b)
    return [] if same and type(a) is type(b) else [(at, str(a)[:160], str(b)[:160])]
def new(tag):
    for h in runtime.reg().all():
        for i, e in enumerate(h.entries):
            if (h.uid, e.seq) in SEEN: continue
            SEEN.add((h.uid, e.seq)); out = []
            try:
                for r in getattr(h.step(i), "records", None) or [h.step(i)]:
                    ch = getattr(r, "changes", None)
                    if isinstance(ch, dict): out += ["%s %s: %s" % (str(getattr(r, "target", ""))[:6], k, deep(c[0], c[1])[:12]) for k, c in ch.items()]
                    else: out.append("%s %s" % (type(r).__name__, {s: str(getattr(r, s, None))[:80] for s in (getattr(type(r), "__slots__", None) or vars(r))}))
            except Exception as x: out.append(repr(x)[:200])
            who = [o.name for o in D.objects if runtime.obj_uid(o) in h.members]
            print("SAY NEW", tag, "list of", who, h.uid[:6], "seq", e.seq, e.kind, repr(e.meta.get("label")), "place", i, "of", len(h.entries), "extra", {k: str(v)[:80] for k, v in e.meta.items() if k != "label"}, "|", " ; ".join(out)[:3500].replace("\n", " "), flush=True)
def brief(e, st):
    out = []
    for r in getattr(st, "records", None) or []:
        for k, c in (getattr(r, "changes", None) or {}).items(): out += ["%s%s %s>%s" % (str(k[1])[:14], a[-12:], x[-14:], y[-14:]) for a, x, y in deep(c[0], c[1])[:3]]
    return "%s %s %s %s %s" % (e.seq, str(e.target)[:4], e.kind, e.meta.get("label"), out[:5])
def told():
    for h in runtime.reg().all(): print("SAY LIST", h.uid[:4], "members", [m[:4] for m in h.members], h.cursor, "|", " | ".join(brief(e, h.step(i)) for i, e in enumerate(h.entries)), flush=True)
def objs(): return " ".join("%s=%s,%s,%s" % (runtime.obj_uid(o)[:4], o.name, round(o.location.x, 1), o.data.name) for o in C.scene.objects)
def to(q, tag=""):
    was = {(r[0], r[1]) for r in rows()}
    try: runtime.goto(C, q); timer()
    except Exception as e: bad.append(f"{tag} at {q} {e!r:.100} {[z.name for z in traceback.extract_tb(e.__traceback__)][-3:]}")
    if tag == "global 1": print("SAY AT", q, objs(), flush=True)
    new(f"{tag} at {q}"); now = {(r[0], r[1]) for r in rows()}
    if was - now: bad.append(f"{tag} at {q} lost {sorted(was - now)[:3]}")
    if pos()[0] != q: bad.append(f"{tag} stops {pos()} not {q}")
if mode == "ids":
    H.fresh()
    for l in (bpy.app.handlers.load_pre, bpy.app.handlers.load_post): l[:] = [f for f in l if "hindsight" not in getattr(f, "__module__", "")]
    bpy.ops.wm.open_mainfile(filepath=file)
    reg = persistence._load_registry(file, D.texts.get(persistence.TEXT_NAME))
    print("GOT " + json.dumps({"rows": rows(reg)}), flush=True); os._exit(0)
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
    if how == "moved": to(n - 1); to(n - 3); to(n - 2)
    m = rows(); bpy.ops.wm.save_as_mainfile(filepath=file)
    print("GOT " + json.dumps({"rows": rows(), "moved": [x for x in r if x not in m][:3] + [x for x in m if x not in r][:3] + bad[:2], "pics": pics, "at": pos()}), flush=True); os._exit(0)
H.fresh(); prefs.FORCE["record_scope"] = sys.argv[6]
if hasattr(datarec, "FORCE_SCOPE") and sys.argv[6] != "EVERYTHING": datarec.FORCE_SCOPE[0] = None
bpy.ops.wm.open_mainfile(filepath=file); timer(); C.scene.hindsight.use_global = True; at = pos(); n = at[1]; r = rows()
SEEN |= {(x[0], x[1]) for x in r}; glob = {}; told(); print("SAY AT opening", objs(), flush=True)
from hindsight.core.history import History
def push(self, *a, _f=History.push, **k):
    print("SAY PUSH", self.uid[:4], " < ".join("%s:%s" % (x.name, x.lineno) for x in reversed(traceback.extract_stack()[:-1]) if "hindsight" in x.filename)[:420], flush=True); return _f(self, *a, **k)
History.push = push
for turn in (1, 2):
    for q in [*range(n, -1, -1), *range(n + 1)]:
        to(q, f"global {turn}"); s = look()
        if glob.setdefault(q, s) != s: bad.append(f"there and back at {q} differ")
C.scene.hindsight.use_global = False
for name in sorted(o.name for o in C.scene.objects if o.type == "MESH"):
    if name not in D.objects: bad.append(f"{name} gone"); continue
    active(D.objects[name]); timer(); new(f"{name} chosen"); k = pos()[1]; own = {}
    for turn in (1, 2):
        for q in [*range(k, -1, -1), *range(k + 1)]:
            to(q, f"own {name} {turn}"); s = look().get(name)
            if own.setdefault(q, s) != s: bad.append(f"own {name} at {q}: there and back differ")
print("GOT " + json.dumps({"rows": r, "rows1": rows(), "at": at, "glob": glob, "bad": bad}), flush=True); os._exit(0)
