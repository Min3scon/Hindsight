"""h965_miss.py PLACE...: a linked group, saved with the slider at PLACE, its library gone at the opening. Each place in its own process; says how far it came."""
import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if "one" not in sys.argv and "bpy" not in sys.modules and not os.environ.get("ONE"):
    for p in sys.argv[1:]:
        o = subprocess.run([sys.executable, __file__], env=dict(os.environ, ONE=p), capture_output=True, text=True, errors="replace")
        t = o.stdout + o.stderr
        print("\n".join(l[:300] for l in t.splitlines() if l.startswith(("RESULT", "Fatal", "  File")))[:1500])
        print("RESULT place", p, "exit", o.returncode, flush=True)
    sys.exit(0)
import faulthandler
faulthandler.enable()
place = int(os.environ["ONE"])
sys.argv = [sys.argv[0], "nothing"]
f = os.path.join(HERE, "h965_att2.py")
src = open(f, encoding="utf-8").read().split("\nfor i in range(1000):")[0].split("\nwant = ")[0]
__file__ = f
exec(compile(src, f, "exec"))
begin()
for a in CASES["linked"]:
    act(a)
was, n = which(), count()
goto("global", place)
O.wm.save_as_mainfile(filepath=FILE)
os.rename(LIB, Q)
say = lambda *a: print("RESULT  ", *a, flush=True)
O.wm.open_mainfile(filepath=FILE); say("opened", [(g.name, g.is_missing, g.users) for g in D.node_groups])
look(); say("looked", which() == was)
for k in (n, 0, 1, n):
    goto("global", k); say("at", k, which() == was)
O.wm.save_as_mainfile(filepath=FILE); say("saved")
os._exit(0)
