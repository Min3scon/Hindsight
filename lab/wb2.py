"""wb2.py acts | old | tests FILES...   (lab): acts = every act of test_bl_world_back in its own process, product beside base, two seeds;
old = a file made by the base with such steps, opened and played by the product; tests = whole test files on both trees"""
import os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.abspath(os.path.dirname(__file__))
ME = os.path.abspath(__file__)
P, B = (os.environ.get("HS_W"), os.environ.get("HS_ENG")), (os.environ.get("HS_BASE"), os.environ.get("HS_BASE_ENG"))


def child(a):
    sys.path[:0] = [os.getcwd(), HERE]
    import bpy
    import test_bl_world_back as T
    from hindsight.bl import runtime
    D, C, name, seed = bpy.data, bpy.context, a[1], int(a[2])
    if a[0] == "act":
        b = T.play(name, seed)
        lost = [x for x in b if len(x) == 7 and x[3][1] != x[6][0][1]]
    elif a[0] == "make":         # the base makes the file: its steps, saved at the end before any jump
        keep, T.goto = T.goto, None
        try:
            T.play(name, seed)
        except TypeError:
            pass
        bpy.ops.wm.save_as_mainfile(filepath=a[3])
        return
    else:                         # the product opens it: what each place shows, from the walk back through the steps, is compared with the acts
        T.H.fresh()
        T.prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=a[3])
        T.look()
        end = len(runtime._groups(runtime._visible_uids()))
        full, b = T.shown(), []
        first = 2 + (T.ACTS[name][0] is None)
        for p in (0, end, 0, first, end, *range(end, -1, -1), *range(end + 1), 1, end):
            T.goto("global", p)
            s = T.shown()
            if p == end and s != full or p >= 2 and name in ("later", "at once", "a picture", "swapped", "changed later") and not s[1]:
                b.append(("place", p, s, "end was", full))
            if name.startswith(("had", "taken")) and p < 2 and (not s[1] or s[1][0] != "Before"):
                b.append(("place", p, s, "without Before"))
        if len(runtime._groups(runtime._visible_uids())) != end:
            b.append(("steps", end))
        lost = [x for x in b if x[0] == "place"]
    print("ACT", a[0], name, "seed", seed, "LOST" if lost else "", "RED" if b else "green", len(b), str((lost or b)[:2])[:420], flush=True)
    sys.stdout.flush()
    os._exit(0)


def run(tree, args, seed):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((*tree, HERE)), PYTHONHASHSEED=str(seed), HINDSIGHT_VERIFY="1", BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    q = subprocess.run([sys.executable, "-u", *args], cwd=tree[0], env=env, capture_output=True, text=True, errors="replace", timeout=900)
    return q.returncode, q.stdout + q.stderr


def main(a):
    import bpy
    v = bpy.app.version_string.split()[0]
    sys.path[:0] = [P[0], HERE]
    jobs = []
    if a[0] == "tests":
        jobs = [(who, t, ["tests/" + f], s, f) for who, t in (("PRODUCT", P), ("BASE", B)) for f in a[1:] for s in (1, 8) if os.path.exists(os.path.join(t[0], "tests", f))]
    else:
        import test_bl_world_back as T
        for n in T.ACTS:
            for s in (1, 8):
                if a[0] == "acts":
                    jobs += [(who, t, [ME, "child", "act", n, str(s)], s, n) for who, t in (("PRODUCT", P), ("BASE", B))]
                else:
                    f = os.path.join(tempfile.mkdtemp(), "o.blend")
                    run(B, [ME, "child", "make", n, str(s), f], s)
                    jobs += [(who, t, [ME, "child", "old", n, str(s), f], s, n) for who, t in (("PRODUCT", P), ("BASE", B))]

    def one(j):
        who, t, args, s, n = j
        rc, out = run(t, args, s)
        ls = [x for x in out.splitlines() if x.startswith("ACT ")]
        tail = "" if a[0] == "tests" and not rc else repr(out[-700:])
        return f"{v} {who} " + (ls[0] if ls else f"FILE {n} seed {s} rc {rc} {tail}")
    with ThreadPoolExecutor(4) as ex:
        for x in ex.map(one, jobs):
            print(x, flush=True)


if __name__ == "__main__":
    child(sys.argv[2:]) if sys.argv[1] == "child" else main(sys.argv[1:])
