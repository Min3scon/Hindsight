"""Diagnosis only, never merged: which arm closes Blender, and what a second opening of the same file gives."""
import json, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import bpy
import tests.test_bl_damaged_file as T
import tests.harness as H

OFF = '''
import bpy, sys, os, faulthandler
faulthandler.enable()
arm, path, out = sys.argv[-3:]
step = open(out, "w")
def at(s):
    step.write(s + " "); step.flush()
at("start")
try:
    bpy.ops.wm.open_mainfile(filepath=path)
except RuntimeError:
    at("refused"); os._exit(0)
at("opened")
sc = bpy.context.scene
if arm == "cycles":
    at(str(sc.cycles.samples))
elif arm == "keys":
    at(str(list((sc.bl_system_properties_get() or {}).keys()) if hasattr(sc, "bl_system_properties_get") else list(sc.keys())))
elif arm == "add":
    class Other(bpy.types.PropertyGroup):
        x: bpy.props.IntProperty()
    bpy.utils.register_class(Other)
    bpy.types.Scene.other_addon = bpy.props.PointerProperty(type=Other)
    at("registered"); at(str(bpy.context.scene.other_addon.x))
elif arm == "save":
    bpy.ops.wm.save_as_mainfile(filepath=path + ".copy.blend", copy=True)
at("end")
os._exit(0)
'''


def off(arm, path):
    d = tempfile.mkdtemp(dir=T.TMP)
    script, out, err = (os.path.join(d, n) for n in ("off.py", "out.txt", "err.txt"))
    open(script, "w").write(OFF)
    own = os.path.join(d, "x.blend")
    with open(path, "rb") as a, open(own, "wb") as b:
        b.write(a.read())
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python"] if exe else [sys.executable]
    with open(err, "wb") as fh:
        try:
            rc = subprocess.run(cmd + [script, "--", arm, own, out], stdout=subprocess.DEVNULL, stderr=fh, timeout=120).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    got = open(out).read() if os.path.exists(out) else ""
    return (got if rc == 0 else f"CRASH rc {rc} after: {got}")[:160]


def child2(path, own):
    """look() in a process whose log is kept."""
    d = tempfile.mkdtemp(dir=T.TMP)
    out, log = os.path.join(d, "out.json"), os.path.join(d, "log.txt")
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python"] if exe else [sys.executable]
    with open(log, "wb") as fh:
        subprocess.run(cmd + [T.__file__, "--", "child", T.GOOD, out, "look", path, "on"], stdout=fh, stderr=fh, timeout=120)
    got = json.load(open(out)) if os.path.exists(out) else None
    text = [l for l in open(log, encoding="utf-8", errors="replace").read().splitlines() if "indsight" in l or "Error" in l]
    return got, text


def kind(g):
    return "crash" if g is None else "refused" if not g["opened"] else "wrong" if g["wrong"] else \
        "silent" if g["n"] < T.STEPS and not g["said"] else "said" if g["said"] else "whole"


def damage(k, raw):
    rng = random.Random(k)
    at = int((k + rng.random()) * (len(raw) - 20) / T.N)
    data = bytearray(raw)
    if k % 3 == 0:
        data[at] ^= 1 << rng.randrange(8)
    elif k % 3 == 1:
        data[at:at + 4] = rng.randbytes(4)
    else:
        data[at:at + 16] = bytes(16)
    path = os.path.join(T.TMP, f"z{k}.blend")
    with open(path, "wb") as fh:
        fh.write(data)
    return path, T.where(raw, at)


def test_arms():
    raw = open(T.GOOD, "rb").read()

    def first(k):
        path, wh = damage(k, raw)
        a, la = child2(path, k)
        b, lb = child2(path, k)
        return k, path, wh, a, la, b, lb
    with ThreadPoolExecutor(4) as pool:
        res = list(pool.map(first, range(T.N)))
        shown = 0
        for k, path, wh, a, la, b, lb in res:
            ka, kb = kind(a), kind(b)
            if "crash" in (ka, kb):
                if all("CRASH" in off("open", path) for _ in range(3)):
                    print("  OPEN CRASHES WITHOUT HINDSIGHT 3 of 3:", k, wh)
                    continue
                print("  ARMS", k, ka, kb, wh)
                for arm in ("open", "keys", "cycles", "add", "save"):
                    got = list(pool.map(lambda _i: off(arm, path), range(8)))
                    print("     off", arm, {g: got.count(g) for g in set(got)})
                on = list(pool.map(lambda _i: child2(path, k)[0] is None, range(8)))
                print("     on crashed", sum(on), "of 8")
            elif ka != kb or ka == "silent":
                shown += 1
                if shown <= 3:
                    print("  TWICE", k, ka, "->", kb, wh)
                    print("     first ", json.dumps({x: a[x] for x in ("n", "said", "text", "ids") if x in a})[:500])
                    print("     second", json.dumps({x: b[x] for x in ("n", "said", "text", "ids") if x in b})[:500])
                    for l in lb[:6]:
                        print("       log2", l[:220])
        print("  TWICE all", shown, "of", T.N)
    raise AssertionError("diagnosis: the log is shown only when it fails")


if __name__ == "__main__":
    T.make_good()
    H.run(test_arms)
    H.finish()
