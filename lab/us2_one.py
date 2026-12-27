"""us2_one.py even SEED | time: one process, one tree (HS_T); fixed ids"""
import os, random, sys, tempfile, time, uuid
T, what, seed = os.environ["HS_T"], sys.argv[1], int(sys.argv[2])
G = random.Random(seed)
os.urandom = lambda n: G.randbytes(n)
uuid.uuid4 = lambda: uuid.UUID(bytes=G.randbytes(16), version=4)
sys.path.insert(0, T)
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, "fam_src.py"), encoding="utf-8").read().split("\norig = datarec.push_undo")[0]
__file__ = os.path.join(T, "tests", "x.py")
exec(compile(SRC, "fam", "exec"))
print("PRODUCT", hindsight.__file__, bpy.app.version_string, flush=True)


def finish():
    sys.stdout.flush(); os._exit(0)


if what == "time":
    L.fresh_scene()
    O.mesh.primitive_grid_add(x_subdivisions=999, y_subdivisions=999)
    C.object.name = "G"
    O.object.duplicate(linked=True); C.object.name = "G.001"; C.object.location.y += 3
    L.track_all(); L.tick_like("start"); look()
    import resource
    me, ts = ob("G").data, []
    pick("G.001"); O.object.mode_set(mode="SCULPT"); L.tick_like("sculpt mode"); look()
    SPENT, DEEP, real = [0.0], [0], runtime.commit
    def timed(*a, **k):
        t0 = time.perf_counter(); DEEP[0] += 1
        try: return real(*a, **k)
        finally:
            DEEP[0] -= 1
            if not DEEP[0]: SPENT[0] += time.perf_counter() - t0
    runtime.commit = timed
    for i in range(4):
        for v in list(me.vertices)[:2000]: v.co.z += 0.01
        me.update(); ob("G.001").update_tag(); C.view_layer.update()
        n = len(ids()); SPENT[0] = 0.0
        L.tick_like("stroke"); look()
        ts.append(round(SPENT[0], 4))
        print("RESULT made", len(ids()) - n, flush=True)
    print("RESULT TIME points", len(me.vertices), "users", me.users, "strokes", ts, "middle", sorted(ts[1:])[1], "peak MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
    finish()

BORN, SEEN, real_look, real_check = {}, [], look, Play.check
def born():
    now = ids()
    for k in BORN.keys() - now.keys(): del BORN[k]
    new = sorted(now.keys() - BORN.keys(), key=lambda k: (k[1], k[0]))
    for i, k in enumerate(new): BORN[k] = f"{len(p.log)}.{i} {now[k][:12]}"
def look():
    real_look()
    if "p" in globals(): born()
def name(key): return " + ".join(sorted(BORN.get(k, str(k)) for k in key)) or "start"
def check(self, act, before, may_make=()):
    born()
    n, key = len(self.bad), place()
    real_check(self, act, before, may_make)
    bad = [b[3] for b in self.bad[n:] if "another" in str(b[2])]
    SEEN.append((len(self.log), act, name(key), "WRONG " + str(bad[0]) if bad else "right" if key in self.at else "new"))
Play.check = check
random.seed(seed)
p = Play(seed % 2 == 0)
born()
raised, f = [], os.path.join(tempfile.mkdtemp(), "e.blend")
two = lambda: [o.name for o in C.scene.objects if o.name in ("A", "A.001")]


def reopen(tag, save=True):
    was, key, see = ids(), place(), shown()
    if save:
        O.wm.save_as_mainfile(filepath=f)
    else:
        was, key, see = KEPT
    O.wm.open_mainfile(filepath=f)
    C.view_layer.update(); look()
    p.log.append(tag)
    gone, new = was.keys() - ids().keys(), ids().keys() - was.keys()
    if gone or new: p.wrong(tag, "lost", list(gone), "made", list(new))
    if differs(see, shown()): p.wrong(tag, "shows another place", 0)
    p.at[place()] = shown()


def mat(n):
    if not ob(n).material_slots: ob(n).data.materials.append(D.materials.new("M"))
    s = ob(n).material_slots[0]
    s.link = "OBJECT"; s.material = D.materials.new("own")


def single(n):
    pick(n); O.object.make_single_user(object=False, obdata=True)


p.do("linked", lambda: linked("A", "A.001"))
ACTS = ["stroke"] * 6 + ["move"] * 3 + ["mat", "single", "delete"] + ["slide"] * 3 + ["undo"] * 3 + ["redo", "save", "kill"]
for i in range(16):
    a, have = random.choice(ACTS), two()
    if len(have) < 2 and "A" in have and a in ("single", "delete", "mat"): a = "link"
    n = random.choice(have) if have else None
    try:
        if a == "undo": p.native("undo", random.randint(1, 3))
        elif a == "redo": p.native("redo", random.randint(1, 2))
        elif a == "slide": p.slide(random.randint(0, 8))
        elif a == "save": reopen("save")
        elif a == "kill":
            O.wm.save_as_mainfile(filepath=f); KEPT = ids(), place(), shown()
            if n: p.do("stroke before the kill", lambda: sculpt(n))
            reopen("kill", False)
        elif n is None: p.native("undo", 1)
        elif a == "stroke": p.do("stroke " + n, lambda: sculpt(n, 1 + random.random() / 5))
        elif a == "move": p.do("move " + n, lambda: move(n, random.random() + 0.5))
        elif a == "mat": p.do("mat " + n, lambda: mat(n))
        elif a == "single": p.do("single " + n, lambda: single(n), step=ob(n).data.users > 1)
        elif a == "delete": p.do("delete " + n, lambda: delete(n))
        elif a == "link": p.do("linked", lambda: linked("A", "A.001"))
    except Exception as e:
        raised.append(f"{i} {a}: {e!r}"[:120])
END = len(p.log)
try: p.slide(*range(glen() + 1 if p.glob else 14), "end")
except Exception as e: raised.append("walk: " + repr(e)[:120])
cut = sum(len(b[3]) for b in p.bad if b[2] == "lost"); made = sum(len(b[5]) for b in p.bad if b[2] == "lost")
other, none = sum("another" in str(b[2]) for b in p.bad), sum(b[2] == "no step" for b in p.bad)
import json
print("DATA", json.dumps(dict(seed=seed, version=bpy.app.version_string[:3], end=END, steps=sorted(BORN.values()), seen=SEEN, log=p.log,
      cut=[(b[0], b[1], b[3], b[5]) for b in p.bad if b[2] == "lost"]), default=str), flush=True)
print("RESULT EVENING", seed, "cut", cut, "made", made, "wrong", other, "nostep", none, "raised", len(raised), raised[:2], "FIRST", str(p.bad[:1])[:160], "LOG", ",".join(p.log)[:330])
finish()
