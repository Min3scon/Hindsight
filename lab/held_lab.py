"""in the lab: held_lab.py VERSION TREE COUNT MODE[,MODE] [PLAY]: COUNT fresh real Blenders per mode, 4 beside each other"""
import os, random, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
ver, tree, count, modes = sys.argv[1:5]
play = sys.argv[5] if len(sys.argv) > 5 else "held_play.py"
here, W, OUT = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_W"], os.environ["HS_OUT"]
if tree != "W":
    t = os.path.join(os.path.dirname(W), "third")
    subprocess.run(["git", "init", "-q", t], check=True)
    subprocess.run(["git", "-C", t, "fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight", tree], check=True)
    subprocess.run(["git", "-C", t, "checkout", "-q", "FETCH_HEAD"], check=True)
    W = t
home = os.path.expanduser("~")
gho = os.path.join(home, "gho.txt")
env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH",)}
subprocess.run([sys.executable, W + "/tools/ci/install_blender.py", ver, "--dest", home + "/blender", "--cache", home + "/blender-dl",
                "--github-output"], check=True, env=dict(env, GITHUB_OUTPUT=gho))
exe = re.search(r"^exe=(.*)$", open(gho).read(), re.M)[1]
subprocess.run([sys.executable, W + "/tools/ci/install_deps.py", "--blender-exe", exe], check=True, env=env, stdout=subprocess.DEVNULL)


def one(job):
    mode, i = job
    seed = str(random.randrange(1, 4000000000))
    r = subprocess.run([exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", os.path.join(here, play), "--", W, mode],
                       capture_output=True, text=True, errors="replace", timeout=300, env=dict(env, PYTHONHASHSEED=seed), cwd=W)
    txt = r.stdout + r.stderr
    red = r.returncode != 0 or "FAIL " in txt or not re.search(r"^PASS ", txt, re.M)
    if red or i == 0:
        open(f"{OUT}/{mode}-{i}-{'red' if red else 'green'}.txt", "w").write(txt)
    return mode, red, seed, r.returncode, txt


for mode in modes.split(","):
    if mode == "old":        # the same tree without the cure
        f = W + "/hindsight/bl/persistence.py"
        s = open(f, encoding="utf-8").read()
        assert s.count(" and not d.name.startswith(idmap.HELD)") == 1
        open(f, "w", encoding="utf-8").write(s.replace(" and not d.name.startswith(idmap.HELD)", ""))
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(one, [(mode, i) for i in range(int(count))]))
    bad = [g for g in got if g[1]]
    print("RESULT", ver, tree[:8], mode, "red", len(bad), "of", len(got), "exit codes", sorted({g[3] for g in got}))
    odd = sorted({l for g in got for l in re.findall(r"^HELD .*$", g[4], re.M) if " users 0 " not in l})
    for l in odd[:8]:
        print("RESULT odd", l[:300])
    for l in re.findall(r"^(?:TREE|RESULT odd|AssertionError:) ?.*$", got[0][4], re.M)[:10]:
        print("RESULT sample", l[:300])
