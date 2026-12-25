"""twob.py both|new|base: one crashed file, opened in two Blenders (processes) at once, with and without file locks; both are killed, opened again"""
import os, pickle, subprocess, sys, time
who = sys.argv[1]
if who == "both":
    o = os.environ["HS_OUT"]
    ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), w], stdout=open(f"{o}/{w}-twob.txt", "wb"), stderr=subprocess.STDOUT,
          env=dict(os.environ, HS_OUT=(os.makedirs(f"{o}/{w}", exist_ok=True), f"{o}/{w}")[1], PYTHONUNBUFFERED="1")) for w in ("new", "base")]
    [p.wait(1500) for p in ps]; sys.exit()
if who == "base" and not os.environ.get("HS_IS_BASE"):
    env = dict(os.environ, HS_IS_BASE="1", HS_W=os.environ["HS_BASE"], PYTHONPATH=os.pathsep.join((os.environ["HS_BASE_ENG"], os.environ["HS_BASE"])))
    sys.exit(subprocess.run([sys.executable, os.path.abspath(__file__), *sys.argv[1:]], env=env).returncode)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s640b as S
from s640b import H, P, R, F, rt, bpy
import hindsight
def child(path, me, locks):
    R.setup(); known, n = {}, 0
    if locks == "nolocks": P.journal._lock = lambda fd: None
    while True:
        f = f"{path}.{me}.{n}"
        if not os.path.exists(f): time.sleep(.05); continue
        op = open(f).read()
        if op == "open": S.opened(path)
        elif op == "save": S.active("A"); bpy.ops.wm.save_as_mainfile(filepath=path)
        elif op.isdigit(): S.active("A"); rt.goto(bpy.context, int(op))
        else:
            got = {}; R.stroke(S.active(op[1], "SCULPT"), 100 * int(me) + n, got); known.update({k: S.sha(v) for k, v in got.items()})
        P.drain_journal_writer()
        with open(f + ".state", "wb") as fh: pickle.dump((S.state(), known, P.current_journal().path), fh)
        S.say(f + ".done"); n += 1
if sys.argv[2:3] == ["child"]: child(*sys.argv[3:6])
print("Blender", bpy.app.version_string, who, hindsight.__file__)
CASES = {"save1": "1open 2open 1sA 1save 2sA", "save1_two": "1open 2open 1sA 1save 2sA 2sB 2sA", "save1_back": "1open 2open 1sA 1save 2:1 2sA", "save1_goon": "1open 2open 1save 2sA 1sA 2sA",
         "nosave": "1open 2open 2sA 1sA", "save2": "1open 2open 2sA 2save 1sA", "late": "1open 1sA 2open 1save 2sA 2sB"}
for locks in ("locks", "nolocks"):
    for glob in ("", "global "):
        for tag, ops in CASES.items():
            name = f"{locks} {glob}{tag}"; ps = []
            try:
                path = S.crashes(name.replace(" ", "_"), glob + "sA sB sA save sA"); n = {"1": 0, "2": 0}; st = {}
                with open(path + ".state", "rb") as fh: first = pickle.load(fh)[1]
                ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), who, "child", path, m, locks]) for m in "12"]
                for op in ops.split():
                    m, f = op[0], f"{path}.{op[0]}.{n[op[0]]}"
                    with open(f + "w", "w") as fh: fh.write(op[1:].lstrip(":"))
                    os.replace(f + "w", f); S.wait_for(f + ".done", ps[int(m) - 1]); n[m] += 1
                    with open(f + ".state", "rb") as fh: st[m] = pickle.load(fh)
                for p in ps: S.kill(p); p.wait(20)
                S.R.setup()
                if locks == "nolocks": lock, P.journal._lock = P.journal._lock, lambda fd: None
                S.opened(path); now = {k: v[0] for k, v in S.state().items()}
                bads = [S.shapes({**first, **st[m][1]}) for m in "12"]
                v = "WRONG" if all(bads) else "ok"
                print(f"TWOB {name}|{v}|1 {({k: x[0] for k, x in st['1'][0].items()})} 2 {({k: x[0] for k, x in st['2'][0].items()})} now {now} shared {st['1'][2] == st['2'][2]} notes {len(R.notes())} {bads[0][:2] if all(bads) else ''}", flush=True)
            except Exception as e: print(f"TWOB {name}|ENDED|{e!r}"[:300], flush=True)
            finally:
                if locks == "nolocks" and "lock" in globals(): P.journal._lock = lock
                for p in ps:
                    if p.poll() is None: p.kill()
            H.fresh()
