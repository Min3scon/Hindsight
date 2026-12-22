"""Diagnosis only, never merged: can a damaged scene property be seen before it is read? Ends red to show its output."""
import os, struct, subprocess, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import bpy
import tests.test_bl_damaged_file as T
import tests.harness as H

OFF = '''
import bpy, sys, os
arm, path, out = sys.argv[-3:]
step = open(out, "w")
def at(s):
    step.write(str(s) + " "); step.flush()
try:
    bpy.ops.wm.open_mainfile(filepath=path)
except RuntimeError:
    at("refused"); os._exit(0)
sc = bpy.context.scene
if arm != "add":
    five = hasattr(sc, "bl_system_properties_get")
    g = sc.bl_system_properties_get() if five else sc.id_properties_ensure()
    at("none" if g is None else f"len={len(g)}")
    at("keys=" + str([] if g is None else list(g.keys())))
    at("" if g is None else f"len after={len(g)}")
if arm != "look":
    class Other(bpy.types.PropertyGroup):
        x: bpy.props.IntProperty()
    bpy.utils.register_class(Other)
    bpy.types.Scene.other_addon = bpy.props.PointerProperty(type=Other)
    at("registered"); at(bpy.context.scene.other_addon.x)
at("end")
os._exit(0)
'''


def off(arm, path):
    d = tempfile.mkdtemp(dir=T.TMP)
    script, out = os.path.join(d, "off.py"), os.path.join(d, "out.txt")
    open(script, "w").write(OFF)
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python"] if exe else [sys.executable]
    rc = subprocess.run(cmd + [script, "--", arm, path, out], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120).returncode
    got = open(out).read() if os.path.exists(out) else ""
    return got if rc == 0 else f"CRASH rc {rc} after: {got}"


def scene_props(raw):
    """(offset of the block head, name) of every ID property among the scene's blocks."""
    new = raw[7:9] == b"17"
    pos, size, owner, got = (17, 32, b"", []) if new else (12, 24, b"", [])
    while pos + size <= len(raw):
        n = struct.unpack_from("<q" if new else "<i", raw, pos + (16 if new else 4))[0]
        if raw[pos:pos + 4] != b"DATA":
            owner = raw[pos:pos + 4]
        elif owner[:2] == b"SC" and n in (136, 144):
            got.append((pos, raw[pos + size + 20:pos + size + 84].split(b"\0")[0].decode("ascii", "replace")))
        pos += size + n
    return got


def test_look_before_reading():
    T.make_good()
    raw = open(T.GOOD, "rb").read()
    lines = []
    for i, (pos, name) in enumerate([(None, "undamaged")] + scene_props(raw)[:8]):
        for what, a in (("address", 8), ("length", 16 if raw[7:9] == b"17" else 4), ("next", None)):
            data = bytearray(raw)
            if pos is None:
                if what != "address":
                    continue
            elif a is None:
                data[pos + (32 if raw[7:9] == b"17" else 24)] ^= 0x40       # the block's `next` pointer
            else:
                data[pos + a] ^= 0x40
            path = os.path.join(T.TMP, f"p{i}{what}.blend")
            open(path, "wb").write(data)
            lines.append(f"P {i} {name!r} {what}: " + " | ".join(f"{arm}: {off(arm, path)}"[:110] for arm in ("look", "add", "lookadd")))
    raise AssertionError("diagnosis\n" + "\n".join(lines))


if __name__ == "__main__":
    H.run(test_look_before_reading)
    H.finish()
