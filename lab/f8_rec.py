"""beta2.py all | make SC | open SC WHO | cmp SC: a record written by v1.0.0-beta.2 in a process that is killed, opened by three trees"""
import glob, hashlib, json, os, random, shutil, struct, subprocess, sys, tempfile, time
BETA = "e6a8248079c736a24017e444e4302c1b051ae57d"
W, OUT = os.environ["HS_W"], os.environ["HS_OUT"]; HEAD = struct.Struct("<4sBIQ"); ME = os.path.abspath(__file__)
mode = sys.argv[1]; sc = sys.argv[2] if len(sys.argv) > 2 else ""; D = os.path.join(OUT, sc)
WORK, MADE = os.path.join(D, "work"), os.path.join(D, "made"); path = os.path.normpath(WORK + "/e.blend")
def recs(b):
    at, out = 0, []
    while at < len(b):
        _m, c, h, p = HEAD.unpack_from(b, at); out.append((at, c, h, p)); at += 21 + h + p
    return out
if mode == "all":
    def git(*a): subprocess.run(["git", "-C", W, *a], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    T = {"new": (W, os.environ["HS_ENG"]), "old": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
    for who, sha in (("beta", BETA),):
        d = tempfile.mkdtemp() + "/t"; git("fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight.git", sha); git("worktree", "add", "--detach", d, "FETCH_HEAD"); e = d + "-eng"; os.makedirs(e)
        for w in glob.glob(d + "/hindsight/wheels/*manylinux*x86_64.whl"): shutil.unpack_archive(w, e, "zip")
        T[who] = (d, e)
    def env(who): return dict(os.environ, HS_W=T[who][0], PYTHONPATH=os.pathsep.join(T[who]), TMPDIR=tempfile.mkdtemp())
    for sc in ("back", "on"):
        by = sys.argv[2]; sc = by + "-" + sc
        p = subprocess.Popen([sys.executable, ME, "make", sc], cwd=T[by][0], env=env(by), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True); last = []
        for l in p.stdout:
            last.append(l)
            if l.startswith("READY"): break
        p.kill(); print("RESULT killed, exit", p.wait(), flush=True)          # the process still stands there with the file open
        if not last or not last[-1].startswith("READY"): print("RESULT no record", "".join(last)[-1500:]); continue
        m = json.loads(last[-1][5:]); D = os.path.join(OUT, sc); shutil.copytree(D + "/work", D + "/made"); shutil.copy(m["rec"], D + "/rec.hsj"); json.dump(m, open(D + "/made.json", "w"))
        b = open(D + "/rec.hsj", "rb").read(); print("RESULT", sc, " ".join(m["log"]), "| steps", m["full"], "at", m["cur"], "| record", len(b), "bytes", len(recs(b)), "records | beside the file", sorted(os.listdir(D + "/made")), flush=True)
        for who in ("old", "new"):
            r = subprocess.run([sys.executable, ME, "open", sc, who], cwd=T[who][0], env=env(who), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
            print(*([x for x in r.stdout.splitlines() if x.startswith("RESULT")] or ["RESULT none, exit %d" % r.returncode, r.stdout[-1200:]]), sep="\n", flush=True)
        subprocess.run([sys.executable, ME, "cmp", sc])
    sys.exit()
if mode == "cmp":
    m = json.load(open(D + "/made.json")); X = {w: json.load(open(D + "/%s.json" % w)) for w in ("old", "new")}; o = X["old"]
    for w, x in X.items():
        r = x["whole"]; print("RESULT", sc, w, "whole:", {(r["names"].get(u) or m["names"].get(u) or [u])[0]: [len(s), len(r["cur"][u])] for u, s in r["full"].items()}, "same steps as made", r["full"] == m["full"], "same place", r["cur"] == m["cur"], "same shapes", r["look"] == m["look"], "failed", r["walk"][1], r["n"])
    for w, x in X.items():
        less = [(k, n) for k in x if (n := sum(len(set(s) - set(x[k]["full"].get(u, ()))) for u, s in o[k]["full"].items()))]
        more = [k for k in x if any(set(s) - set(o[k]["full"].get(u, ())) for u, s in x[k]["full"].items())]
        odd = [(k, n) for k, r in x.items() for n, ds in r["walk"][0].items() if set(ds) - set(m["seen"].get(n, []))]
        look = [k for k, r in x.items() for n, d in r["look"].items() if d not in m["seen"].get(n, [])]
        mute = []
        for k, r in x.items():
            for u, s in m["full"].items():
                if set(s) - set(r["full"].get(u, ())) and not any("'%s'" % a in " ".join(r["n"]) for a in m["names"].get(u, [])): mute.append((k, m["names"].get(u), r["n"]))
        gen = [z for z in mute if z[2]]; none = [z for z in mute if not z[2]]
        print("RESULT", sc, w, "variants", len(x) - 1, "| fewer than base", len(less), less[:6], "| more", len(more), "| places never had", len(odd), odd[:4], "at opening", len(look), "| failed moves", sum(r["walk"][1] for r in x.values()),
              "| lost, said without the name", len(gen), sorted({t[:110] for z in gen for t in z[2]})[:4], "| lost, nothing said", len(none), [z[:2] for z in none[:4]], "| steps", sum(len(s) for r in x.values() for s in r["full"].values()))
    import collections
    U = {ns[0]: u for u, ns in m["names"].items() if ns}
    N = lambda r, n: len(r["full"].get(U[n], [])); S = lambda r, n: set(r["walk"][0].get(n, []))
    for w, x in X.items():
        c = collections.Counter(); ex = []
        for k in o:
            for n in U:
                a, b = N(x[k], n), N(o[k], n); c["fewer" if a < b else "more" if a > b else "same"] += 1
                if a < b: ex.append((k, n, a, b))
                if S(x[k], n) - set(m["seen"][n]): c["shape never had"] += 1; ex.append((k, n, "SHAPE"))
        lose = [k for k in x if any(N(x[k], n) < N(x["whole"], n) for n in U)]
        print("SUM", sc, w, "variants", len(x) - 1, dict(c), ex[:4], "| lose", len(lose), "silent", [k for k in lose if not x[k]["n"]][:6], "| lost steps", sum(max(0, N(x["whole"], n) - N(x[k], n)) for k in x for n in U), "| whole", [N(x["whole"], n) for n in U], "made", [len(m["full"][U[n]]) for n in U], x["whole"]["n"])
    sys.exit()
sys.path.insert(0, W); import bpy, tests.harness as H
from hindsight.bl import persistence as P, runtime, datarec
from hindsight.core import globaltl
from tests import t1_gate_lib as L
def look():
    bpy.context.view_layer.update()
    return {o.name: hashlib.md5(repr(sorted([round(x, 2) + 0.0 for x in o.matrix_world @ v.co] for v in o.data.vertices)).encode()).hexdigest()[:6] for o in bpy.context.scene.objects if o.type == "MESH"}
def tick():
    for _ in range(3): bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
def state(cut=True): return {u: [e.seq for e in (h.entries[:h.cursor] if cut else h.entries)] for u, h in runtime.reg().histories.items()}
def names(): return {u: [o.name for m in h.members if (o := runtime.find_object(m))] for u, h in runtime.reg().histories.items()}
def groups(): return globaltl.global_groups(runtime.reg(), runtime._visible_uids())
def done(s): print(s); sys.stdout.flush()
if mode == "make":
    os.makedirs(WORK); H.fresh(); seen, log = {}, []
    for i, n in enumerate("AB"): H.make_mesh(200, name=n, location=(3 * i, 0, 0))
    def note(what):
        datarec.finish_operation(what); tick(); log.append(what)
        for n, d in look().items(): seen.setdefault(n, []).append(d)
    def pick(*ns):
        if bpy.context.object and bpy.context.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        for n in ns: bpy.data.objects[n].select_set(True)
        bpy.context.view_layer.objects.active = bpy.data.objects[ns[0]]
    def stroke(n, k):
        pick(n); ob = bpy.data.objects[n]; H.enter(ob, "SCULPT"); H.fake_stroke(ob, k, n=80); assert H.commit(ob) is not None; H.enter(ob, "OBJECT"); note("stroke" + n)
    def move(): pick("A", "B"); bpy.ops.transform.translate(value=(0, .5, 0)); note("move")
    def edit():
        pick("A"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); tick(); bpy.ops.transform.translate(value=(0, 0, .3)); tick(); bpy.ops.object.mode_set(mode="OBJECT"); note("editA")
    L.track_all(); L.tick_like("baseline"); tick(); note("start"); stroke("A", 1); stroke("B", 2); move()
    bpy.ops.wm.save_as_mainfile(filepath=path); tick(); log.append("SAVE")
    stroke("A", 3); stroke("B", 4); move(); edit(); stroke("B", 5)
    runtime.global_goto(bpy.context, len(groups()) - 2); tick(); log.append("back2")
    if sc.endswith("on"): stroke("A", 6); stroke("B", 7)
    done("READY" + json.dumps({"log": log, "seen": seen, "full": state(False), "cur": state(), "names": names(), "look": look(), "rec": P.journal_path(path), "mode": getattr(P, "_mode", str)()})); time.sleep(600)
who = sys.argv[3]
from hindsight.bl import prefs
from tests import test_bl_recovery as R
H.fresh(); R.setup(); prefs.FORCE["record_scope"] = "EVERYTHING"; jd = P.journal_dir(); m = json.load(open(D + "/made.json")); b0 = open(D + "/rec.hsj", "rb").read(); out = {}
def opened(b):
    bpy.ops.wm.read_homefile(use_empty=True); shutil.rmtree(WORK); shutil.copytree(MADE, WORK); shutil.rmtree(jd, ignore_errors=True); os.makedirs(jd)
    open(os.path.join(jd, os.path.basename(m["rec"])), "wb").write(b); bpy.ops.wm.open_mainfile(filepath=path); tick()
    r = {"full": state(False), "cur": state(), "look": look(), "n": R.notes(), "names": names()}; seen, bad = {}, set()
    for g in [*range(len(groups()) + 1)]:
        try: runtime.global_goto(bpy.context, g, failed=bad)
        except Exception as e: bad.add(repr(e)[:80])
        for n, d in look().items():
            if d not in seen.setdefault(n, []): seen[n].append(d)
    r["walk"] = seen, len(bad); return r
out["whole"] = opened(b0); rnd = random.Random(658)
for k, (at, c, h, p) in enumerate(recs(b0)):
    for how in ("pay", "head", "len"):
        b = bytearray(b0)
        if how == "pay": b[(at + 17 + h + p // 2) if p else at + 17 + h // 2] ^= 0x41
        elif how == "head": b[at + 17 + h // 3] ^= 0x03
        else: b[at + 9] ^= 0x11
        out["%s %d %d" % (how, k, c)] = opened(bytes(b))
for i in range(80):
    b = bytearray(b0); at = rnd.randrange(len(b0)); b[at] ^= 1 << rnd.randrange(8); out["byte %d" % at] = opened(bytes(b))
json.dump(out, open(D + "/%s.json" % who, "w")); done("RESULT %s %s opened %d, the record's name is the one it looks for: %s" % (sc, who, len(out), os.path.basename(P.journal_path(path)) == os.path.basename(m["rec"]))); os._exit(0)
