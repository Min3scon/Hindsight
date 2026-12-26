"""MODE(plain|ours) GROUPS(comma): 20 runs of test_bl_reads_alone's work, each a process of its own; then which settings end it.
plain = the same functions out of the test files, with no line of Hindsight imported."""
import ast, faulthandler, json, os, subprocess, sys, tempfile, time
W = os.environ["HS_W"]; TESTS = os.path.join(W, "tests")


def child(mode, groups, keep, out):
    faulthandler.enable()
    os.environ["RT_GROUPS"] = groups.replace(",", " ")
    import bpy
    if mode == "plain":
        def load(name, ns):      # the file's own code without its imports of Hindsight and of the harness
            tree = ast.parse(open(os.path.join(TESTS, name), encoding="utf-8").read())
            tree.body = [n for n in tree.body if not (isinstance(n, ast.ImportFrom) and n.module.split(".")[0] in ("tests", "hindsight"))
                         and not (isinstance(n, ast.Import) and n.names[0].name.startswith("tests")) and not isinstance(n, ast.If)]
            exec(compile(tree, name, "exec"), ns)
            return ns
        class O(dict):
            __getattr__ = dict.__getitem__
        E = O(load("test_bl_every_setting.py", {"__file__": os.path.join(TESTS, "x.py"), "__name__": "e"}))
        t = {"__file__": os.path.join(TESTS, "y.py"), "__name__": "t", "E": E}
        class No:
            fresh = staticmethod(lambda: bpy.ops.wm.read_factory_settings(use_empty=True))
            for_datablock = staticmethod(lambda x: [])
            track_all = finish_operation = forget_materials = staticmethod(lambda *a: None)
        t.update(H=No, A=No, L=No, datarec=No)
        load("test_bl_reads_alone.py", t)
        def read(*b):      # every setting read, and each one's own value written again
            for get in t["made"]:
                try:
                    for n, path, i in list(E.walk(get)):
                        v = E.val(get(path), i)
                        if isinstance(v, (int, float, str)): E.put(get(path), i, v)
                except (StopIteration, IndexError, KeyError, AttributeError): pass
            return {}
        t["read"], t["same"] = read, lambda *a: None
        assert not [m for m in sys.modules if m.split(".")[0] == "hindsight"]
    else:
        sys.path.insert(0, W)
        import hindsight
        from tests import test_bl_reads_alone as T, test_bl_every_setting as E
        t = T.__dict__
        print("TREE", hindsight.__file__, flush=True)
    names = []
    def other():
        n = 0
        for b, get in enumerate(t["made"]):
            for name, path, i in list(E.walk(get)):
                n += 1; names.append(f"{b}:{name}")
                if keep is not None and n - 1 not in keep: continue
                try: E.put(get(path), i, E.others(get(path), i)[0])
                except (IndexError, KeyError, AttributeError, StopIteration): pass
        json.dump(names, open(out, "w"))
    t["other_values"] = other
    t["blocks"](False); print("HALF", flush=True)
    t["blocks"](True); print("THROUGH", flush=True)
    os._exit(0)


def go(mode, groups, keep=None):
    d = tempfile.mkdtemp(); out = os.path.join(d, "names.json"); k = os.path.join(d, "keep.json")
    json.dump(keep, open(k, "w"))
    try: p = subprocess.run([sys.executable, __file__, "child", mode, groups, k, out], capture_output=True, timeout=240)
    except subprocess.TimeoutExpired: return "TIMEOUT", [], ""
    t = (p.stdout + p.stderr).decode("utf-8", "replace")
    names = json.load(open(out)) if os.path.exists(out) else []
    return ("through" if "THROUGH" in t else f"rc {p.returncode} after {'half' if 'HALF' in t else 'start'}"), names, t


if sys.argv[1] == "child":
    child(sys.argv[2], sys.argv[3], json.load(open(sys.argv[4])), sys.argv[5])
mode, groups = sys.argv[1:3]; t0 = time.time(); seen = {}; last = ""
for n in range(20):
    r, names, t = go(mode, groups); seen[r] = seen.get(r, 0) + 1
    if r != "through": last = t
print("RESULT", mode, groups, "20 runs:", seen, "settings", len(names), "s", round(time.time() - t0), flush=True)
print("RESULT tail", [x[:160] for x in last.splitlines() if not x.startswith(("WARN", "Error:", "Info"))][-22:], flush=True)
died = 20 - seen.get("through", 0)
if died and any("after half" in k for k in seen):
    tries = 1 if died > 17 else 4
    bad = lambda keep: any(go(mode, groups, keep)[0].startswith("rc") for _ in range(tries))
    print("RESULT none of them changed: ends =", bad([]), flush=True)
    keep, k = list(range(len(names))), 2
    while len(keep) > 1 and time.time() - t0 < 1500:      # ddmin
        size = max(1, len(keep) // k); parts = [keep[i:i + size] for i in range(0, len(keep), size)]
        for part in parts:
            rest = [x for x in keep if x not in part]
            if bad(part): keep, k = part, 2; break
            if len(parts) > 2 and bad(rest): keep, k = rest, max(k - 1, 2); break
            if time.time() - t0 > 1500: break
        else:
            if size == 1: break
            k = min(len(keep), k * 2)
    print("RESULT needs", len(keep), [names[i] for i in keep][:30], flush=True)
    left = [i for i in range(len(names)) if i not in keep]
    rs = [go(mode, groups, left)[0] for _ in range(5)]
    print("RESULT all but these, 5 runs:", rs, flush=True)
