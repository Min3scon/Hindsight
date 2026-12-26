"""fn2_inner.py: test_bl_every_setting.py's fluid settings inside the program; FN2_PLAIN=1: the same order without Hindsight."""
import os, sys, types
W = os.environ["FN3_TREE"]
NEW_TEST = os.environ["FN3_TREE"] == os.environ["HS_W"]
A1 = "        alone()\n" if NEW_TEST else ""
PATH = os.path.join(W, "tests", "test_bl_every_setting.py")
text = open(PATH, encoding="utf-8").read()


def swap(a, b):
    global text
    assert text.count(a) == 1, (text.count(a), a)
    text = text.replace(a, b)


loud = '    print("phase {}", flush=True)\n'
swap("    b, seen = read(), []\n", loud.format("read after the change") + "    b, seen = read(), []\n")
swap("    for back in (1, 0):\n", loud.format("back and forward") + "    for back in (1, 0):\n")
swap("    for (_name, get, path, i, _k), old, x in zip(todo, olds, a):\n", loud.format("put back") + "    for (_name, get, path, i, _k), old, x in zip(todo, olds, a):\n")
os.environ.update(RT_GROUPS="fluid", RT_LOUD="1")
if os.environ.get("FN2_PLAIN"):
    import bpy

    def mod(name, **k):
        m = sys.modules[name] = types.ModuleType(name)
        m.__dict__.update(k)
        return m

    class Runner:
        def run(self, fn):
            if fn.__name__ != "the_list":
                fn()
                print("PASS", fn.__name__, flush=True)

        def finish(self):
            print("FINISHED", "hindsight loaded:", any(getattr(m, "__file__", None) for n, m in sys.modules.items() if n.startswith("hindsight")), flush=True)
            os._exit(0)
    no = lambda *a, **k: None
    reg = types.SimpleNamespace(histories={})
    mod("tests").__path__ = []
    sys.modules["tests"].harness = mod("tests.harness", fresh=lambda register=True: bpy.ops.wm.read_factory_settings(use_empty=True), runner=Runner())
    sys.modules["tests"].t1_gate_lib = mod("tests.t1_gate_lib", track_all=no)
    mod("hindsight").__path__ = []
    b = sys.modules["hindsight"].bl = mod("hindsight.bl")
    b.datarec, b.runtime = mod("hindsight.bl.datarec", finish_operation=no), mod("hindsight.bl.runtime", reg=lambda: reg)
    # what the slider does, by plain writes: back to the old value, on to the new one
    swap("            runtime._goto_history(h, n - back, True)\n", "            pass\n")
    swap("        seen.append(read())\n", """        for (_name, get, path, i, k), old, x in zip(todo, olds, a):
            put(get(path), i, (old() if callable(old) else x) if back else NEW[get, path, i])
            ALONE()
        settle()
        seen.append(read())
""")
    swap("        put(get(path), i, others(get(path), i)[k])\n" + A1 + "    settle()\n    ",
         "        NEW[get, path, i] = others(get(path), i)[k]\n        put(get(path), i, NEW[get, path, i])\n" + A1 + "    settle()\n    ")
    swap("    assert len(steps) >= ok <=", "    assert True or len(steps) >= ok <=")
text = text.replace("ALONE()", "alone()" if NEW_TEST else "pass")
print("RESULT test has alone():", "def alone" in text, flush=True)
g = {"__name__": "__main__", "__file__": PATH, "NEW": {}}
exec(compile(text, PATH, "exec"), g)
