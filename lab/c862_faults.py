"""each planted fault alone in a copy of the tree; which of the branch's own tests turn red"""
import os, sys, shutil, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
W = os.environ["HS_W"]; B = "hindsight/bl/"
TESTS = ["all_kinds_back", "beta2_pencil", "pencil_purged", "kinds_saved"]
F = {
 "clean": None,
 "1 loose: pencils out of the condition": (B + "adapters/loose.py", 'kind in (*_OFF_SCENE, "grease_pencils") and', "kind in _OFF_SCENE and"),
 "2 loose: fake user turned round": (B + "adapters/loose.py", '"grease_pencils") and not idb.use_fake_user', '"grease_pencils") and idb.use_fake_user'),
 "3 loose: wrong name": (B + "adapters/loose.py", '(*_OFF_SCENE, "grease_pencils")', '(*_OFF_SCENE, "grease_pencil")'),
 "4 idmap: no v3": (B + "idmap.py", '"grease_pencils_v3")', ")"),
 "5 field: never switched on": (B + "adapters/particles.py", "if f and ob.field is None:", "if False:"),
 "6 field: condition turned round": (B + "adapters/particles.py", "if f and ob.field is None:", "if f and ob.field is not None:"),
 "7 objects: no annotation guard": (B + "adapters/objects.py", 'data.id_type == "GREASEPENCIL" and bpy.app.version >= (4, 3)', "False"),
 "8 objects: guard on the wrong side": (B + "adapters/objects.py", 'data.id_type == "GREASEPENCIL" and bpy.app.version >= (4, 3)', 'data.id_type.startswith("GREASEPENCIL")'),
 "10 digest: the key forgets the bytes": (B + "adapters/snapdigest.py", "hashlib.blake2b(memoryview(raw)[own[0][0]:own[-1][0] + own[-1][2]]).digest()", "len(own)"),
 "11 pencil: no guard for too many points": (B + "adapters/geometry.py", 'if sum(fr.get("sizes") or ()) * 3 != len(pos[2]) or any(', "if False and any("),
 "12 curve: no guard for too many points": (B + "adapters/geometry.py", 'if any(w["n"] != len(w.get("radius") or ()) for w in want):', "if False:"),
 "9 objects: guard on 4.2 only": (B + "adapters/objects.py", "bpy.app.version >= (4, 3)", "bpy.app.version < (4, 3)"),
}
def one(name):
    root = os.path.join(tempfile.mkdtemp(prefix="h862f_"), "t"); shutil.copytree(W, root, ignore=shutil.ignore_patterns(".git"))
    if F[name]:
        p, a, b = F[name]; p = os.path.join(root, p); s = open(p, encoding="utf-8").read()
        if s.count(a) != 1: return f"RESULT fault {name}: NOT PLANTED ({s.count(a)})"
        open(p, "w", encoding="utf-8").write(s.replace(a, b))
    red = []
    for t in TESTS:
        try:
            r = subprocess.run([sys.executable, f"tests/test_bl_{t}.py"], cwd=root, capture_output=True, text=True, timeout=420,
                               env={**os.environ, "PYTHONPATH": root + os.pathsep + os.environ["HS_ENG"]})
            out = r.stdout + r.stderr
            if r.returncode or "FAIL" in out: red.append(t + ("" if r.returncode in (0, 1) else f"({r.returncode})"))
        except subprocess.TimeoutExpired: red.append(t + "(time)")
    return f"RESULT fault {name}: {'NOTICED by ' + ', '.join(red) if red else 'green'}"
with ThreadPoolExecutor(4) as ex:
    for l in ex.map(one, list(F)[int(sys.argv[1])::2]): print(l, flush=True)
