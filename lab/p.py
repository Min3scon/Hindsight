"""p.py SEED (lab): every new case of test_bl_world_back and what was wrong in it, one process each"""
import json, os, subprocess, sys, tempfile
W = os.environ["HS_W"]
if sys.argv[1] == "one":
    sys.path[:0] = [W]
    import tests.test_bl_world_back as t
    try: b = t.play(sys.argv[2], int(sys.argv[3]), old=sys.argv[4] == "old")
    except Exception as e:
        import traceback; b = [traceback.format_exc()[-500:]]
    print("GOT " + json.dumps([len(b), str(b[:1])[:620]]), flush=True); os._exit(0)
new = ("keyed", "driver", "add-on")
code = "import sys; sys.path[:0] = [%r]; import tests.test_bl_world_back as t; print('CASES', *[('new', n) for n in t.ACTS] + [('old', n) for n in t.OLD if n not in t.OLD_LOST], sep='|')" % W
env = dict(os.environ, PYTHONHASHSEED=sys.argv[1])
q = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
rows = [l for l in q.stdout.splitlines() if l.startswith("CASES")]
if not rows: print("RED", q.stderr[-600:])
good = 0
for c in rows[0].split("|")[1:] if rows else ():
    kind, n = eval(c)
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "one", n, sys.argv[1], kind], env=env, cwd=tempfile.mkdtemp(), capture_output=True, text=True, errors="replace")
    g = [json.loads(l[4:]) for l in p.stdout.splitlines() if l.startswith("GOT ")] or [[-1, (p.stdout + p.stderr)[-300:]]]
    if g[0][0]: print("RED", kind, n, g[0][0], g[0][1].replace("\n", " "), flush=True)
    else: good += 1
print("END good", good)
