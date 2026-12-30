# make11.py : makes the three fixture files with the older trees (run on 4.2), copies them to HS_OUT, says what paths their bytes hold
import os, re, shutil, subprocess, sys
W, OUT = os.environ["HS_W"], os.environ["HS_OUT"]; tb = os.path.join(os.path.dirname(W), "t_beta2")
c = "e6a8248079c736a24017e444e4302c1b051ae57d"
for a in (("fetch", "-q", "--depth", "1", "origin", c), ("worktree", "add", "-q", "--detach", tb, c)): subprocess.run(["git", "-C", W, *a], check=True)
trees = {"strokes": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]), "deleted": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]), "guessed": (tb, "")}
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "zstandard"], check=True)
import zstandard
for case, (t, eng) in trees.items():
    d = "/tmp/two_lists/" + case; shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, HOME="/tmp", BLENDER_USER_RESOURCES="/tmp/res", BROWSER="true")
    r = subprocess.run([sys.executable, W + "/tests/fixtures/two_lists/make_two_lists_files.py", t, case, d], env=e, capture_output=True, text=True, cwd="/tmp")
    print("MADE?", case, r.returncode, [l for l in r.stdout.splitlines() if l.startswith("MADE")], r.stderr[-300:] if r.returncode else "", flush=True)
    for root, _d, fs in os.walk(d):
        for f in fs:
            p = os.path.join(root, f); b = open(p, "rb").read(); n = len(b)
            if b[:4] == b"\x28\xb5\x2f\xfd": b = zstandard.ZstdDecompressor().decompressobj(read_across_frames=True).decompress(b)
            print("BYTES", case, f, n, len(b), sorted({x.decode("latin1") for x in re.findall(rb"/(?:home|tmp|Users|runner|opt|usr)[\w/.\-]{2,60}|runner\w*|fv-az[\w-]*|[A-Z]:\\[\w\\]+", b)})[:8], flush=True)
    shutil.copytree(d, OUT + "/two_lists/" + case)
