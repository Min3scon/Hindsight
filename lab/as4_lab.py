"""as3_lab.py VERSION SCRIPT[:NAME=VALUE...] ...: every script in a REAL Blender program (Linux), each its own process. HS_TREE=base for the base tree."""
import glob, os, re, subprocess, sys, tempfile, time, urllib.request
v, *jobs = sys.argv[1:]
here = os.path.dirname(os.path.abspath(__file__))
EXE = {}
vs = v.split(",")
for v in vs:
    d = tempfile.mkdtemp(); f = os.path.join(d, "b.tar.xz")
    for again in range(3):
        try:
            urllib.request.urlretrieve("https://download.blender.org/release/Blender%s/blender-%s-linux-x64.tar.xz" % (".".join(v.split(".")[:2]), v), f)
            break
        except Exception as e:
            print("DOWNLOAD", v, e, flush=True); time.sleep(240)
    subprocess.run(["tar", "-xf", f, "-C", d], check=True)
    EXE[v] = glob.glob(d + "/blender-*/blender")[0]
for j in jobs:
    v = vs[0]
    s, *env = j.split(":")
    base = "HS_TREE=base" in env
    v = next((x[2:] for x in env if x[:2] == "V="), v); exe = EXE.get(v)
    more = [x[2:] for x in env if x[:2] == "A="]
    tree, eng = (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]) if base else (os.environ["HS_W"], os.environ["HS_ENG"])
    e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, HS_W=tree, BLENDER_USER_RESOURCES=tempfile.mkdtemp(), TMPDIR=tempfile.mkdtemp())
    e.update(x.split("=", 1) for x in env)
    p = os.path.join(here, s) if os.path.exists(os.path.join(here, s)) else os.path.join(tree, "tests", s)
    try:
        r = subprocess.run([sys.executable, p, *more] if v == "bpy" else [exe, "-b", "--python-use-system-env", "--factory-startup", "--python-exit-code", "1", "--python", p, *(["--"] + more if more else [])], env=e, capture_output=True, text=True, errors="replace", timeout=900)
        out, rc = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        out, rc = "", "TIMEOUT"
    print("== %s %s exit %s" % (v, j, rc), flush=True)
    print("\n".join(l[:420] for l in out.splitlines() if l.startswith(("RESULT", "AssertionError", "Fatal")) or " passed" in l or " failed" in l or "Error:" in l and "Not freed" not in l), flush=True)
    for c in glob.glob(e["TMPDIR"] + "/*.crash.txt") + glob.glob("/tmp/*.crash.txt"):
        t = open(c, errors="replace").read(); os.remove(c)
        fr = [re.sub(r"^.*?blender\(|\+0x.*$", "", l) for l in t.splitlines() if "blender(" in l]
        print("CRASHLOG", " < ".join(fr[3:16])[:700], flush=True)
        print("PYTHON", [l.strip()[-110:] for l in t.splitlines() if l.lstrip().startswith("File ")][:6], flush=True)
