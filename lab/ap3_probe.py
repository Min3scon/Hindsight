"""anim-plan3 probe: the numbers in the steps on 02ffcfd8, and design X as a patch over it, on the repo's own tests"""
import os, subprocess, sys, traceback
if "HS_TREE" not in os.environ:
    W, E = (os.path.abspath(os.environ[k]) for k in ("HS_W", "HS_ENG"))
    for mode in ("today", "X"):
        r = subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True, errors="replace", timeout=900, cwd=W,
                           env=dict(os.environ, HS_TREE=W, HS_MODE=mode, PYTHONPATH=os.pathsep.join((W, E))))
        print("TWO", mode, "tree ok" if "FILE " + W in r.stdout else "TREE? " + r.stderr[-400:])
        print(*["TWO " + mode + " " + x[4:] for x in r.stdout.splitlines() if x.startswith("TWO ")], sep="\n")
    sys.exit()
T = os.environ["HS_TREE"]
sys.path[:0] = [T, os.path.join(T, "tests")]
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_bl_keyed_number.py"), encoding="utf-8").read()
g = {"__file__": os.path.join(T, "tests", "x.py"), "__name__": "x"}
exec(compile(src[:src.index('if __name__ == "__main__"')], "x", "exec"), g)
import bpy, hindsight
from hindsight.bl import idmap, runtime
from hindsight.bl.adapters import keyed as K
print("FILE", hindsight.__file__)
SEEN, PLAYED, ENDS, AGAIN = {}, {}, {}, set()


class On(dict):
    def __bool__(self): return True
    def clear(self):
        for d in (SEEN, PLAYED, ENDS): d.clear()


def at_end(): return all(h.cursor == len(h.entries) for h in runtime.reg().histories.values())
def mark(nt, c): return (nt.animation_data.action.session_uid, getattr(nt.animation_data, "action_slot_handle", 0), bpy.context.scene.frame_current_final, c)


def take(idb, vals, new):
    took = False
    AGAIN.clear()
    for k, b in list(new.items()):
        a = vals.get(k)
        if not isinstance(a, dict) or not isinstance(b, dict) or (nt := K.tree_of(k[1])) is None: continue
        c, u = K._curves(nt), nt.session_uid
        if any(v != K._number(b, n) for n, v in K._live_numbers(nt, c).items()): continue
        same, was = SEEN.get(u) == mark(nt, c), PLAYED.get(u, set())
        names = {n for n in c if K._number(b, n) == c[n] != K._number(a, n) is not None and (not same or n in was)}
        if same and any(n in was and K._number(b, n) == K._number(a, n) != c[n] for n in c): AGAIN.add(k)
        if names or not isinstance(idb, bpy.types.Object) or idb.visible_get(): SEEN[u] = mark(nt, c); PLAYED[u] = names
        if at_end(): ENDS[u] = (names, idmap.uid_of(idb), k)
        if names and K._with_numbers(b, {n: K._number(a, n) for n in names}) == a: new[k] = a; took = True
    return took


def own(vals, changes):
    for k in AGAIN: changes.setdefault(k, (vals[k], dict(vals[k])))
    if changes and not at_end(): ENDS.clear()
    for k in changes:
        nt = K.tree_of(k[1])
        if nt is not None: PLAYED.pop(nt.session_uid, None); ENDS.pop(nt.session_uid, None)


def arrive():
    for names, uid, k in ENDS.values():
        st = runtime._STATES.get(uid)
        if names and st is not None: K._TOUCHED.setdefault((uid, k), st)


def settle(vals, k, nt, h):
    c, u = K._curves(nt), nt.session_uid
    e = ENDS.get(u, (set(),))[0] if at_end() else set()
    for n in c:
        want, s = c[n] if n in e else K._number(vals[k], n), nt.nodes[n].outputs[0]
        if want is not None and K._socket_value(s) != want: K._set_socket(s, want)
    SEEN[u], PLAYED[u] = mark(nt, c), set(e)


if os.environ["HS_MODE"] == "X":
    K._NOTED, K.take_curves, K.own_numbers, K.arrive, K.settle_curves = On(), take, own, arrive, settle
start, done, typed, go, out, rough, tab, C = (g[k] for k in ("start", "done", "typed", "go", "out", "rough", "there_and_back", "C"))
start(True)
typed(.7); C.scene.frame_set(10); done(); tab(); rough(); done("Roughness"); done()
for h in runtime.reg().histories.values():
    for i in range(len(h.entries)):
        for r in h.step(i).records:
            for p, (a, b) in (getattr(r, "changes", None) or {}).items():
                x, y = (K._number(v, "Value") if isinstance(v, dict) else None for v in (a, b))
                if x is not None or y is not None: print("TWO CHAIN step", i, "old", x, "new", y)
print("TWO CHAIN held", [K._number(v, "Value") for st in runtime._STATES.values() for v in st.values.values() if isinstance(v, dict) and isinstance(v.get("tree"), dict)], "shown", out().default_value)
go(-1); done(); print("TWO CHAIN one back", round(out().default_value, 3))
good = 0
for name, f in [(n, f) for n, f in g.items() if n.startswith("test_") and callable(f)]:
    try: f(); good += 1
    except Exception as x: print("TWO RED", name, type(x).__name__, traceback.extract_tb(x.__traceback__)[-1].lineno, str(x)[:230].replace("\n", " "))
print("TWO GREEN", good)
sys.stdout.flush()
os._exit(0)
