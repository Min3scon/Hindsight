# red11.py MODE : tests/test_bl_two_lists.py on the product (ours), or with a part of the cure taken out of a copy of it (must be red)
import glob, os, re, shutil, subprocess, sys
W, mode = os.environ["HS_W"], sys.argv[1]; T = "/tmp/t_" + mode; shutil.copytree(W, T, symlinks=True)
CUT = {"ours": [], "nostamp": [("bl/persistence.py", "            datarec.stamp_copies(reg.all())\n", "")],
       "noguess": [("core/history.py", "if e.stamp and step.kind == DELTA and counts and not e.copy:", "if False:")],
       "nowalk": [("core/framing.py", " or e.copy:", ":"), ("core/morph.py", " or e.copy:", ":")]}[mode]
for f, a, b in CUT:
    p = f"{T}/hindsight/{f}"; s = open(p, encoding="utf-8").read(); assert a in s, (f, a); open(p, "w", encoding="utf-8").write(s.replace(a, b))
if mode == "ours":
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "zstandard"], check=True)
    import zstandard
    for p in sorted(glob.glob(T + "/tests/fixtures/two_lists/*/scene.blend")):
        b = zstandard.ZstdDecompressor().decompressobj(read_across_frames=True).decompress(open(p, "rb").read())
        print("SCAN", p.split("/")[-2], b[:12], len(b), b.count(b"HindsightSceneSettings"), b.count(b"hindsight"), sorted({x.decode("latin1") for x in re.findall(rb"[\w.\-]*/[\w/.\-]{4,}", b)})[:12], flush=True)
e = dict(os.environ, PYTHONPATH=T + os.pathsep + os.environ["HS_ENG"], BROWSER="true", BLENDER_USER_RESOURCES="/tmp/r")
r = subprocess.run([sys.executable, "-u", T + "/tests/test_bl_two_lists.py"], env=e, cwd=T, capture_output=True, text=True, errors="replace", timeout=900)
out = r.stdout + r.stderr; print(out)
for l in out.splitlines():
    if re.search(r"^\s*(\[?PASS|ok\b|\[?FAIL|AssertionError|\w+Error:)|pass=|passed", l): print("T", mode, l.strip()[:230], flush=True)
print("T", mode, "rc", r.returncode)
