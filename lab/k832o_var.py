"""ours TREE KEEP(all|two|rest) N | plain VARIANT N | gdb TREE | grind TREE : who ends Blender 5.0 at a file load."""
import ast, faulthandler, json, os, subprocess, sys, tempfile, time
FULL = {"merged": "a1eb94526ef441df8c8700c7f24f2649997455e8", "user": "92fe2f295706099fe37bd8d53226122cd02b91cb",
        "cur": "ac0859a5d02c2829201434cfb975209b69dfdf10"}
TESTS = os.environ.get("HS_BASE", ""); G = "data,modifiers"
TWO = ("0:Object.data", "1:Mesh.use_fake_user")


def tree(name):
    sha = FULL.get(name, name); d = os.path.abspath("tree-" + sha[:8])
    if not os.path.isdir(d):
        g = lambda *a: subprocess.run(("git", "-C", d) + a, check=True, capture_output=True)
        os.makedirs(d); g("init", "-q"); g("fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", sha); g("checkout", "-q", "FETCH_HEAD")
        import glob, zipfile
        for w in glob.glob(d + "/hindsight/wheels/*manylinux*x86_64.whl"): zipfile.ZipFile(w).extractall(d + "/eng")
    return d


def child(d, keep):
    faulthandler.enable(); os.environ["RT_GROUPS"] = G.replace(",", " ")
    sys.path[:0] = [d, d + "/eng"]
    import bpy, hindsight
    from hindsight.bl.adapters import loose
    sys.path.insert(0, TESTS)
    from tests import test_bl_reads_alone as T, test_bl_every_setting as E
    print("TREE", loose.__file__, "TESTS", T.__file__, flush=True)
    if os.environ.get("K_COUNT"):
        was = loose._same_as_recorded
        def count(u, c, rec, r):
            v = was(u, c, rec, r); print("SAME", rec[0], rec[3], v, flush=True); return v
        loose._same_as_recorded = count
    def other():
        for b, get in enumerate(T.made):
            for name, path, i in list(E.walk(get)):
                two = f"{b}:{name}" in TWO
                if keep == "two" and not two or keep == "rest" and two or name == T.NO_FONT: continue
                try: E.put(get(path), i, E.others(get(path), i)[0])
                except (IndexError, KeyError, AttributeError, StopIteration): pass
    T.other_values = other
    T.blocks(False); print("HALF", flush=True)
    T.blocks(True); print("THROUGH", flush=True)
    os._exit(0)


def plain(variant):
    """What _same_as_recorded does, in a Blender without Hindsight: a mesh nothing uses, written, the file opened, its bytes read."""
    faulthandler.enable()
    import bpy
    D = bpy.data; d = tempfile.mkdtemp(); f = lambda n: os.path.join(d, n)
    def raw(x, path, data=None):
        (data or D).libraries.write(path, {x}, fake_user=False)
        return open(path, "rb").read()
    for r in range(40):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        for k in range(12):
            me = D.meshes.new(f"m{k}"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, k)], [], [(0, 1, 2)])
            variant == "nomat" or me.materials.append(D.materials.new(f"M{k}")); me["uid"] = f"id{k}"; me.use_fake_user = True
            o = D.objects.new(f"o{k}", D.meshes.new(f"n{k}")); bpy.context.scene.collection.objects.link(o)
        for k in range(12): raw(D.meshes[f"m{k}"], f(f"s{k}.blend"))
        bpy.ops.wm.save_as_mainfile(filepath=f("a.blend")); bpy.ops.wm.open_mainfile(filepath=f("a.blend"))
        for k in range(12):
            raw(D.meshes[f"m{k}"], f("now.blend"))
            if variant == "write": continue
            with D.temp_data() as td:
                if variant == "empty": continue
                with td.libraries.load(f(f"s{k}.blend"), link=False) as (src, dst): dst.meshes = list(src.meshes)
                x = next((i for i in td.meshes if i.get("uid") == f"id{k}"), None)
                if variant in ("full", "clear"): raw(x, f("again.blend"), td)
                kinds = [getattr(td, p.identifier) for p in D.bl_rna.properties if p.type == "COLLECTION"]
                if variant == "clear": td.batch_remove([i for c in kinds for i in c])
                if variant == "noids": td.batch_remove([i for c in kinds for i in c if not isinstance(i, bpy.types.Library)])
                if variant == "nolib": td.batch_remove(list(td.libraries))
        if r % 10 == 9: print("ROUND", r + 1, flush=True)
    print("THROUGH", flush=True); os._exit(0)


def go(*a, pre=(), t=280, env=None):
    try: p = subprocess.run([*pre, sys.executable, __file__, "child", *a], capture_output=True, timeout=t, env={**os.environ, **(env or {})})
    except subprocess.TimeoutExpired as e: return "TIMEOUT", ((e.stdout or b"") + (e.stderr or b"")).decode("utf-8", "replace")
    x = (p.stdout + p.stderr).decode("utf-8", "replace")
    return ("through" if "THROUGH" in x else f"rc {p.returncode} after " + ("half" if "HALF" in x else [l for l in ["start"] + x.splitlines() if l.startswith(("start", "ROUND"))][-1])), x


def stack(x):
    ls = x.splitlines(); i = next((n for n, l in enumerate(ls) if l.startswith(("Fatal Python", "Current thread"))), 0)
    return [l.strip().split("/")[-1][:90] for l in ls[max(0, i - 6):i + 14]]


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "child":
        plain(a[2]) if a[1] == "plain" else child(a[1], a[2])
    t0 = time.time(); import bpy; v = bpy.app.version_string
    if a[0] in ("ours", "plain"):
        d, keep, n = ("plain", a[1], int(a[2])) if a[0] == "plain" else (tree(a[1]), a[2], int(a[3])); seen, last, where = {}, "", set()
        for _ in range(n):
            r, x = go(d, keep); seen[r] = seen.get(r, 0) + 1
            where |= {l for l in x.splitlines() if l.startswith("TREE")}
            if r != "through": last = x
        print("RESULT", v, *a, seen, "s", round(time.time() - t0), *where, flush=True)
        if last: print("RESULT stack", stack(last), "\nRESULT last", last[-300:].replace("\n", " | ") if "Fatal" not in last else "", flush=True)
    else:
        subprocess.run("sudo apt-get install -y -q gdb valgrind >/dev/null 2>&1", shell=True)
        d = tree(a[1])
        for k in range(12 if a[0] == "gdb" else 1):
            pre = ["gdb", "-q", "-batch", "-ex", "run", "-ex", "bt 45", "--args"] if a[0] == "gdb" else \
                ["valgrind", "--undef-value-errors=no", "--num-callers=30", "--error-limit=no", "--smc-check=all-non-file"]
            r, x = go(d, "two", pre=pre, t=280 if a[0] == "gdb" else 1500, env={"K_COUNT": "1"})
            open(os.path.join(os.environ["HS_OUT"], f"{a[0]}{k}.txt"), "w").write(x)
            print("RESULT", v, *a, k, r, "s", round(time.time() - t0), flush=True)
            if r != "through": break
