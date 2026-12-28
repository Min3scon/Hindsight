"""p5_lab.py ev A B | play: evenings A to B with previews, or the mended play; ours and base in turn."""
import os, sys, subprocess
H = os.path.dirname(os.path.abspath(__file__)); W, B, O = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
for who, tree, eng in (("ours", W, "HS_ENG"), ("base", B, "HS_BASE_ENG")):
    e = {**os.environ, "HS_W": tree, "HS_T": W, "HS_TT": W, "HS_PREVIEWS": "1", "BROWSER": "true", "PYTHONPATH": tree + os.pathsep + os.environ[eng]}
    a = ["pf5_play.py"] if sys.argv[1] == "play" else ["hk4_ev.py", tree, "all", "-".join(sys.argv[2:4])]
    try: r = subprocess.run([sys.executable, os.path.join(H, a[0]), *a[1:]], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=840); rc, o = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as x: rc, o = "TIMEOUT", (x.stdout or b"").decode(errors="replace")
    open(os.path.join(O, who + ".txt"), "w").write(o); ls = [l for l in o.splitlines() if l.startswith("RESULT")]
    print("RESULT", who, *sys.argv[1:], "rc", rc, "lines", len(ls), "evenings", sum(l.startswith("RESULT evening {") for l in ls), flush=True)
    print("\n".join(who + " " + l[:300] for l in ls if not l.startswith("RESULT evening {")) or who + " " + o[-300:], flush=True)
