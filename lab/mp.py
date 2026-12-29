"""mp.py SEEDS acts|old NAME|NAME...   (lab): plays of test_bl_world_back, each in its own process, product beside base (the product's test file on both);
every wrong place in short: part, way, place, what the material's places show, what they showed. NAME '*' = all, '*word' = all with that word"""
import os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
ME = os.path.abspath(__file__)
P, B = (os.environ.get("HS_W"), os.environ.get("HS_ENG")), (os.environ.get("HS_BASE"), os.environ.get("HS_BASE_ENG"))


def short(s):
    s = s[0] if isinstance(s[0], tuple) else s
    return (s[0], s[1] and (s[1][0], s[1][1][0]), [m and (m[0], m[1][0]) for m in s[2]]) if s and len(s) == 3 else s


def child(a):
    sys.path[:0] = [os.getcwd()]
    import importlib.util, bpy, tests.harness, tests.t1_gate_lib, tests.test_bl_evening_rest, hindsight.bl.runtime    # (the tree of this side: the test file puts its own first)
    spec = importlib.util.spec_from_file_location("test_bl_world_back", os.environ["HS_W"] + "/tests/test_bl_world_back.py")
    T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)
    from hindsight.bl import runtime
    how, name, seed = a[0], a[1], int(a[2])
    out = []
    if how == "act":
        for x in T.play(name, seed):
            out.append((*x[:3], short(x[3]), x[3][1], "WAS", short(x[6]), x[6][1]) if len(x) == 7 else x)
    elif how == "make":
        T.goto = None
        try:
            T.play(name, seed)
        except TypeError:
            pass
        T.bpy.ops.wm.save_as_mainfile(filepath=a[3])
        return
    else:
        T.H.fresh()
        T.prefs.FORCE["record_scope"] = "EVERYTHING"
        T.bpy.ops.wm.open_mainfile(filepath=a[3])
        T.look()
        count = lambda: len(runtime._groups(runtime._visible_uids()))
        end, full = count(), T.shown()
        print("OLD opened", end, short(full), T.kept())
        for p in (0, end, 0, *range(end, -1, -1), *range(end + 1), 1, end):
            T.goto("global", p)
            out.append((p, short(T.shown()), T.kept(), "WRONG" if p == end and T.shown() != full else ""))
        out = out if any(x[-1] for x in out) or count() != end else []
    print("ACT", how, name, "seed", seed, "RED" if out else "green", len(out), flush=True)
    for x in out[:int(os.environ.get("SHOW", 8))]:
        print("   ", str(x)[:420], flush=True)
    sys.stdout.flush()
    os._exit(0)


def run(tree, args, seed):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(tree), PYTHONHASHSEED=str(seed), HINDSIGHT_VERIFY="1", BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    q = subprocess.run([sys.executable, "-u", ME, "child", *args], cwd=tree[0], env=env, capture_output=True, text=True, errors="replace", timeout=900)
    ls, i = (q.stdout + q.stderr).splitlines(), None
    ls = [l for l in ls if l.startswith(("ACT ", "    (", "OLD ", "TRACE")) or "Error" in l and "Deprec" not in l]
    return "\n".join(ls) if q.returncode == 0 else f"rc {q.returncode} " + repr((q.stdout + q.stderr)[-900:])


def main(seeds, how, names):
    import importlib.util, bpy
    sys.path[:0] = [P[0]]
    spec = importlib.util.spec_from_file_location("test_bl_world_back", P[0] + "/tests/test_bl_world_back.py")
    T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)
    v = bpy.app.version_string.split()[0]
    names = [n for n in T.ACTS if any(x == n or x[0] == "*" and x[1:] in n for x in names.replace("_", " ").replace("ALL", "*").split("|"))]
    jobs = []
    for n in names:
        for s in seeds.split(","):
            for who, t in (("PRODUCT", P), ("BASE", B)):
                if how == "old":
                    f = os.path.join(tempfile.mkdtemp(), "o.blend")
                    run(B, ["make", n, s, f], s)
                    jobs.append((who, t, ["old", n, s, f], s))
                else:
                    jobs.append((who, t, ["act", n, s], s))
    with ThreadPoolExecutor(4) as ex:
        for j, x in zip(jobs, ex.map(lambda j: run(*j[1:]), jobs)):
            print(v, j[0], x, flush=True)


if __name__ == "__main__":
    child(sys.argv[2:]) if sys.argv[1] == "child" else main(*sys.argv[1:4])
