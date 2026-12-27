"""p22_play.py: one play in one Blender; helpers of p21_new.py"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(HERE + "/p21_new.py").read().replace("range(300)", "range(1000)")
exec(src[:src.index('{"new": new')])
import shutil, p20_lib
from hindsight.bl import persistence
p20_lib.WORDS = ("p22secret", "hindsight_mr_")
notes = lambda: sum(len(m.get("values") or ()) for m in runtime.reg().saved.values() if isinstance(m, dict))
tmp = lambda: os.path.realpath(tempfile.mkdtemp(prefix="p22secret_")).replace("\\", "/")
move = lambda z: act(lambda: setattr(D.objects["O"], "location", (0, 0, z)))


def picture(t, name):
    p = f"{t}/up/{name}.png"; shutil.copy(f"{t}/up/a.png", p)
    act(lambda: setattr(D.images.load(p), "use_fake_user", True)); act(lambda: D.images.remove(D.images[os.path.basename(p)]))


def save(what, f):
    was = ents(); r = bpy.ops.wm.save_as_mainfile(filepath=f, compress=False); look()
    say(what, r, "steps", len(was), "same", ents() == was, "notes", notes(), "beyond, utf16", *beyond(open(f, "rb").read()))
    return was


def opened(what, f, want):
    bpy.ops.wm.open_mainfile(filepath=f); look(); now = ents()
    say(what, "opened: gone", len(set(want) - set(now)), "made", len(set(now) - set(want)), "notes", notes()); walk(what)
    got = set()
    for k in range(length() + 1): runtime.global_goto(C, k); look(); got |= {(x[1], x[2]) for x in seen()}
    say(what, "pictures met on the way", sorted(got))


def lines(what):
    f = persistence.journal_dir() + "/files.txt"
    ls = [x.split("\t") for x in open(f, encoding="utf-8").read().split("\n") if x] if os.path.exists(f) else []
    say(what, "files.txt lines", len(ls), "not whole", [x for x in ls if len(x) != 2 or os.path.basename(x[1]) != x[0].rpartition("/")[2]], "names", sorted({os.path.basename(x[-1]) for x in ls if "p22secret" in x[-1]}))


def first(d): begin(); files(d); picture(d, "one"); save("first", d + "/p/f.blend"); lines("first")


def one(d, me):
    """A and B open the file at once; A saves, B saves over it, A saves again: each time what is in the file is opened"""
    def tell(x): open(f"{d}/{x}", "w").close()
    def wait(x):
        for _ in range(3000):
            if os.path.exists(f"{d}/{x}"): return
            time.sleep(.1)
        say("WAITED TOO LONG", x); os._exit(3)
    f = d + "/p/f.blend"; begin(); bpy.ops.wm.open_mainfile(filepath=f); look()
    tell("open" + me); wait("open" + "AB".replace(me, ""))
    picture(d, "pic" + me); move(1 if me == "A" else 2)
    tell("did" + me); wait("did" + "AB".replace(me, ""))
    if me == "A":
        save("A saves", f); tell("A1"); wait("B1"); move(3); w = save("A saves over B", f); shutil.copy(f, d + "/p/g.blend"); tell("A2"); opened("A's", d + "/p/g.blend", w); lines("A")
    else:
        wait("A1"); w = save("B saves over A", f); shutil.copy(f, d + "/p/h.blend"); tell("B1"); wait("A2"); opened("B's", d + "/p/h.blend", w); lines("B")


def readonly():
    begin(); t = tmp(); files(t); f = t + "/p/f.blend"; picture(t, "before"); save("before", f)
    d = persistence.journal_dir(); mode = []
    for r, _ds, fs in os.walk(d):
        for x in (r, *(os.path.join(r, y) for y in fs)): mode.append((x, os.stat(x).st_mode)); os.chmod(x, 0o555 if x == r else 0o444)
    try: open(d + "/p22", "w").close(); say("NOT READ-ONLY, proves nothing")
    except OSError as e: say("read-only", type(e).__name__)
    try:
        picture(t, "during"); move(2); walk("in the session"); w = save("save, read-only", f); walk("after the save"); opened("read-only", f, w)
    finally:
        for x, m in mode: os.chmod(x, m)


def clock():
    begin(); t = tmp(); files(t); f = t + "/p/f.blend"; picture(t, "two"); save("first", f)
    real = time.time; time.time = lambda: real() - 86400
    picture(t, "three"); move(3); w = save("clock back", f); time.time = real; os.utime(f, (real() - 86400,) * 2); opened("clock back", f, w)


{"make": make, "open": opening, "first": first, "one": one, "readonly": readonly, "clock": clock}[sys.argv[1]](*sys.argv[2:])
say("END"); sys.stdout.flush(); os._exit(0)
