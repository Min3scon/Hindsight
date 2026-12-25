"""person.py [TREE ENG] | person.py CASE WAY PART: the person's list of block.md, one process a case, both trees of lab.py.
Line: RES case way | verdict | steps: before, after; the place; the shapes"""
import os, sys, subprocess, tempfile
ME = os.path.abspath(__file__); HERE = os.path.dirname(ME)
HOW = ("single", "mesh", "altd", "altd_back"); THEN = ("slider", "save", "stroke", "every", "all")
CASES = [f"{h}-{t}" for h in HOW for t in THEN] + ["separate-crash"]
if len(sys.argv) < 4:
    trees = [("own", *sys.argv[1:3])] if len(sys.argv) == 3 else [("tip", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])]
    for c in CASES:
        for way in "og":
            for name, w, eng in trees:
                d = tempfile.mkdtemp(); env = dict(os.environ, PYTHONPATH=os.pathsep.join((eng, w)), TMPDIR=d, TEMP=d, HOME=d, HS_D=d, HS_TEST_TMP_OWNER="1")
                for part in ("1", "2") if c == "separate-crash" else ("1",):
                    r = subprocess.run([sys.executable, ME, c, way, part], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=200); o = r.stdout + r.stderr
                if os.environ.get("HS_OUT"): open(os.path.join(os.environ["HS_OUT"], f"{name}-{c}-{way}.txt"), "w").write(o[-40000:])
                l = [l for l in o.splitlines() if l.startswith("RES")]
                print(name, l[-1] if l else f"RES {c} {way} | DIED {r.returncode} | {o[-300:]!r}", flush=True)
    sys.exit()
case, way, part = sys.argv[1:4]
sys.argv = [ME, "1", way + "x", "1"]
src = open(os.path.join(HERE, "b1.py"), encoding="utf-8").read()
exec(compile(src.split("\ndef pos()")[0] + "\n" + next(l for l in src.splitlines() if l.startswith("def setup()")), "b1_head", "exec"), globals())
PIC = {}                                                    # (object, seq of the step) -> its shape when the step was made
hist = lambda n: rt.history_of(D.objects[n])
labels = lambda n: [e.meta.get("label") for e in hist(n).entries] if hist(n) else []
def note(n):
    h = hist(n)
    if h and h.cursor: PIC.setdefault((n, h.entries[h.cursor - 1].seq), crc(D.objects[n].data))
def brush(n, seed): ob = pick(n); mode("SCULPT"); H.fake_stroke(ob, seed, n=12); tick("Stroke"); mode("OBJECT"); note(n)
def go(to): tick(); rt.goto(C, to, final=True); tick("Select")
def place(): i = rt.scrub_info(C) or {"pos": 0, "len": 0}; return i["pos"], i["len"]
def verdict(n, end, was, extra=""):
    """from the end to the start and back: the end is `end`, every step shows the shape it was made with"""
    pick(n); at = place(); wrong, seen = [], []
    for to in [place()[1], *range(place()[1], -1, -1), *range(place()[1] + 1)]:
        go(to); pick(n); h = hist(n)
        if place()[0] != to: wrong.append(("place", to, place()[0]))
        if h and h.cursor and PIC.get((n, h.entries[h.cursor - 1].seq), crc(D.objects[n].data)) != crc(D.objects[n].data): wrong.append(("shape", to, h.entries[h.cursor - 1].meta.get("label")))
    now = labels(n); gone = [k for k in was if k[1] not in [e.seq for e in hist(n).entries]]
    last = crc(D.objects[n].data) == end
    print("STEPS", n, now, "WRONG", wrong)
    print(f"RES {case} {way} | {'OK' if last and not wrong and not gone else ('END ' if not last else '') + (f'WRONG{len(wrong)} ' if wrong else '') + (f'GONE{len(gone)}' if gone else '')} | steps {len(was)}->{len(now)} place {at} last {now[-2:]} {wrong[:2]} {TOLD[-1:]} {extra}", flush=True)
if case == "separate-crash":
    names2 = ("A", "A.001")
    if part == "1":
        H.fresh(); setup(); H.make_mesh(80, name="A"); tick("Start"); brush("A", 1); brush("A", 2)
        ob = pick("A"); co = sorted(v.co.x for v in ob.data.vertices); mid = co[len(co) // 2]
        for f in ob.data.polygons: f.select = all(ob.data.vertices[v].co.x < mid for v in f.vertices)
        mode("EDIT"); O.mesh.select_mode(type="FACE"); O.mesh.separate(type="SELECTED"); tick("Separate"); mode("OBJECT")
        O.wm.save_as_mainfile(filepath=BLEND); tick(); brush("A.001", 3); brush("A.001", 4)
        tick(); persistence.current_journal().flush()
        pickle.dump(({n: crc(D.objects[n].data) for n in names2}, {n: [(n, e.seq) for e in hist(n).entries] if hist(n) else [] for n in names2}, PIC), open(NOTE, "wb"))
        sys.stdout.flush(); os.kill(os.getpid(), 9) if os.name != "nt" else os._exit(9)
    from tests import test_bl_crash_objects as T
    ends, wases, PIC = pickle.load(open(NOTE, "rb")); H.fresh(); setup(); T.opened(BLEND); setup(); tick()
    same = [crc(D.objects[n].data) == ends[n] for n in names2]
    verdict("A.001", ends["A.001"], wases["A.001"], f"after the crash both as before: {same}, strokes on A.001 {len(labels('A.001'))}")
    sys.stdout.flush(); os._exit(0)
how, then = case.split("-")
H.fresh(); setup(); H.make_mesh(80, name="A"); H.make_mesh(80, name="B", location=(4, 0, 0)); B2 = D.objects["B"].data.copy(); B2.vertices[0].co.z += 2; B2.use_fake_user = True
datarec.set_file_tracked(True); tick("Start")
if how in ("altd", "single"): pick("A"); O.object.duplicate(linked=True); tick("Duplicate Linked")
for i in range(4): brush("A", 10 + i)
if how == "single": D.objects.remove(D.objects["A.001"]); D.objects["A"].data.use_fake_user = True; tick("Delete")
datarec.set_file_tracked(False); tick()
pick("A"); go(place()[1] - 2)
n = "A"
if how == "altd_back": O.object.duplicate(linked=True); tick("Duplicate Linked"); pick("A")
if how == "mesh": D.objects["A"].data = B2; tick("Mesh")
else: pick("A"); O.object.make_single_user(object=False, obdata=True); tick("Make Single User")

was = [(n, e.seq) for e in hist(n).entries]; first = crc(D.objects[n].data)
def do(k):
    global first
    if k == "slider": go(max(0, place()[0] - 1)); go(place()[1])
    elif k == "save": O.wm.save_as_mainfile(filepath=BLEND); O.wm.open_mainfile(filepath=BLEND); setup(); tick()
    elif k == "stroke": brush(n, 99); first = crc(D.objects[n].data)
    elif k == "every": datarec.set_file_tracked(True); tick()
for k in (THEN[:4] if then == "all" else (then,)): do(k)
mid = crc(D.objects[n].data) == first
verdict(n, first, was, f"as left before the walk: {mid}")
sys.stdout.flush(); os._exit(0)
