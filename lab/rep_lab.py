"""rep.py [VER]: a copy made before the save, sculpted after it, then a crash. Every way to make the copy, "Everything" on and off.
On this PC with VER, in lab.py with HS_W and HS_BASE. Lines: RESULT build way | steps to reach, shape right"""
import os, sys, subprocess, tempfile
ME = os.path.abspath(__file__); HERE = os.path.dirname(ME)
WAYS = ["duplicate", "single", "separate", "copydata", "plain", "duplicate_sculpted_before", "duplicate_open", "new"]
if len(sys.argv) < 4:
    exe = sys.executable; trees = (("tip", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]))
    for way in WAYS[int(os.environ.get('LO', 0)):int(os.environ.get('HI', 9))]:
        for m in ("gx", "ox", "ge"):
            for name, w, eng in trees:
                d = tempfile.mkdtemp(); e = dict(os.environ, PYTHONPATH=os.pathsep.join((eng, w)), TMPDIR=d, TEMP=d, TMP=d, HS_D=d, HS_TEST_TMP_OWNER="1", PYTHONDONTWRITEBYTECODE="1")
                for part in "12":
                    r = subprocess.run([exe, ME, way, m, part], cwd=w, env=e, capture_output=True, text=True, errors="replace", timeout=60)
                o = r.stdout + r.stderr; l = [x for x in o.splitlines() if x.startswith("RESULT")]
                print(l[-1].replace("RESULT", f"RESULT {name}")[:300] if l else f"RESULT {name} {way} {m} DIED " + " ".join(o.split())[-200:], flush=True)
    sys.exit()
how, m, part = sys.argv[1:4]
src = open(os.path.join(HERE, "b1.py"), encoding="utf-8").read(); sys.argv = [ME, "1", m, part]
exec(compile(src.split("\ndef pos()")[0] + "\n" + next(l for l in src.splitlines() if l.startswith("def setup()")), "b1_head", "exec"), globals())
from hindsight.bl import idmap
def stroke(n, s):
    ob = pick(n); mode("SCULPT"); H.fake_stroke(ob, s, n=12); tick("Stroke"); mode("OBJECT")
def mine(n):
    u = D.objects[n].get(idmap.UID_PROP); h = rt.reg().history_for(u) if u else None
    return h, D.objects[n].data.get(idmap.UID_PROP)
if part == "1":
    H.fresh(); setup(); H.make_mesh(300, name="A")
    if E: datarec.set_file_tracked(True)
    tick("Start"); stroke("A", 1); who = "A"
    if how.startswith("duplicate"): pick("A"); O.object.duplicate(); tick("Duplicate"); who = C.view_layer.objects.active.name
    elif how == "single":
        pick("A"); O.object.duplicate(linked=True); tick("Duplicate Linked"); who = C.view_layer.objects.active.name
        O.object.make_single_user(object=False, obdata=True); tick("Make Single User")
    elif how == "separate":
        ob = pick("A"); [setattr(f, "select", f.center.x < 0) for f in ob.data.polygons]; mode("EDIT"); O.mesh.select_mode(type="FACE"); O.mesh.separate(type="SELECTED"); tick("Separate"); mode("OBJECT")
        who = next(o.name for o in D.objects if o.name != "A")
    elif how == "copydata": ob = pick("A"); ob.data = ob.data.copy(); tick("Mesh")
    elif how == "new": H.make_mesh(200, name="N"); tick("Add"); who = "N"
    if how == "duplicate_sculpted_before": stroke(who, 2)
    O.wm.save_as_mainfile(filepath=BLEND); tick()
    if how == "duplicate_open": O.wm.open_mainfile(filepath=BLEND); setup(); tick()
    saved = mine(who)[1]; stroke(who, 3); stroke(who, 4); persistence.current_journal().flush()
    h, now = mine(who); pickle.dump((who, len(h.entries), crc(D.objects[who].data), saved, now), open(NOTE, "wb")); sys.stdout.flush(); os._exit(9)
from tests import test_bl_crash_objects as T
who, n, shape, saved, on = pickle.load(open(NOTE, "rb")); H.fresh(); setup(); TOLD.clear(); T.opened(BLEND); setup(); tick()
h, now = mine(who); got = crc(D.objects[who].data); lo, hi = h.reach() if h else (0, 0)
pick(who); rt.goto(C, rt.scrub_info(C)["len"] if rt.scrub_info(C) else 0, final=True); tick(); end = crc(D.objects[who].data)
ok = h is not None and hi - lo == n and got == shape
print(f"RESULT {how} {way} | {'right' if ok else 'WRONG'} | steps {n}, to reach {hi - lo}, shape {'right' if got == shape else 'of the save'}, after the slider to the end {'right' if end == shape else 'not'} | mesh id at the save {str(saved)[:4]}, of the strokes {str(on)[:4]}, after the crash {str(now)[:4]} | {[t[:70] for t in TOLD][:1]}", flush=True)
sys.stdout.flush(); os._exit(0)
