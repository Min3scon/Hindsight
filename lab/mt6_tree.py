# mt6_tree.py: the tree a part plays in: ours | base | p5854 | pfb (ours with that patch of this folder)
import os, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
def tree(name):
    t, eng = (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]) if name == "base" else (os.environ["HS_W"], os.environ["HS_ENG"])
    if name not in ("ours", "base"):
        r = subprocess.run(["git", "-C", t, "apply", os.path.join(HERE, name + ".patch")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    d = subprocess.run(["git", "-C", t, "diff", "--shortstat"], capture_output=True, text=True).stdout.strip()
    h = subprocess.run(["git", "-C", t, "rev-parse", "--short=8", "HEAD"], capture_output=True, text=True).stdout.strip()
    print("VARIANT", name, h, "|", d, flush=True)
    return t, eng
