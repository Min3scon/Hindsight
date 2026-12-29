"""jh_drive.py TREES SEEDS [names of tests of test_bl_script_scenes] : ours, noline (ours without reach()'s line), wed, base; the tests of ours in each"""
import io, os, re, shutil, subprocess, sys, tarfile
W = os.environ.get("HS_W"); ENG = os.environ.get("HS_ENG")
R = os.path.dirname(os.path.abspath(__file__)); SHA = dict(wed="e9539f81222c1fc6dd7e3229bab4e45ba172fdfa", base="bd63d2a904b12e1a22dbe6c9263dc3b62904e39d", bytes="459a598a17f524f05254ff676f44879f839348e3")
LOOSE = dict(brush='bpy.data.brushes.new("Mine", mode="SCULPT").use_fake_user = True', material='bpy.data.materials.new("Mine").use_fake_user = True')
def put(t):
    d = f"{R}/t/{t}"; t, _, loose = t.partition("+"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(W + "/tests", d + "/tests", ignore=shutil.ignore_patterns("__pycache__"))
    if t in SHA:
        os.environ.get("HS_W") and subprocess.run(["git", "-C", W, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", SHA[t]], check=True)
        tarfile.open(fileobj=io.BytesIO(subprocess.run(["git", "-C", W, "archive", SHA[t], "hindsight"], capture_output=True, check=True).stdout)).extractall(d)
    else: shutil.copytree(W + "/hindsight", d + "/hindsight", ignore=shutil.ignore_patterns("__pycache__"))
    f = d + "/hindsight/bl/datarec.py"; s = open(f, encoding="utf8").read(); a = " and not any(map(_rt()._scene_history, moved))"
    if t == "noline": assert s.count(a) == 1; open(f, "w", encoding="utf8").write(s.replace(a, ""))
    print("RESULT tree", t, "line in:", a in open(f, encoding="utf8").read())
    if loose:
        f = d + "/tests/test_bl_script_scenes.py"; s = open(f, encoding="utf8").read(); a = 'def start(wide=True):\n    H.fresh()\n'; assert s.count(a) == 1; open(f, "w", encoding="utf8").write(s.replace(a, a + "    " + LOOSE[loose] + "\n"))
    if len(sys.argv) > 3:
        f = d + "/tests/test_bl_script_scenes.py"; s = open(f, encoding="utf8").read(); i = s.index("    for t in (test_every_kind"); j = s.index("        H.run(t)", i)
        s = s[:i] + "    import hindsight; print('PRODUCT', hindsight.__file__)\n    for t in (" + ", ".join(sys.argv[3:]) + ",):\n" + s[j:]; open(f, "w", encoding="utf8").write(s)
for t in sys.argv[1].split(","):
    put(t)
    for h in sys.argv[2].split(","):
        env = {**os.environ, "PYTHONPATH": f"{R}/t/{t}" + os.pathsep + ENG, "PYTHONHASHSEED": h, "BROWSER": "true" if os.environ.get("HS_W") else "cmd /c rem %s", "HS_PREVIEWS": "1"}
        try: p = subprocess.run([sys.executable, f"{R}/t/{t}/tests/test_bl_script_scenes.py"], env=env, capture_output=True, text=True, errors="replace", timeout=900); o, rc = p.stdout + p.stderr, p.returncode
        except subprocess.TimeoutExpired as x: o, rc = str(x.stdout)[-900:], "TIMEOUT"
        open((os.environ.get("HS_OUT") or R) + f"/{t}_{h}.txt", "w", encoding="utf8").write(o)
        l = [x[:900] for x in o.splitlines() if re.search(r"^PRODUCT|FAIL|AssertionError|Error:|passed|failed|^ok|^OK|TIMEOUT", x)]
        print(f"RESULT {t} seed {h} rc {rc}", *l[:14], sep="\n ", flush=True)
