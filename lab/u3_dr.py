# u3_dr.py VERSION play,play,... : each play = phases (WAY, ZIP, which profile's zip was set up first)
import os, shutil, subprocess, sys, zipfile
D, U, A2 = "LABDIR", "LABDIR", "LABDIR"
os.environ["BROWSER"] = "cmd /c rem %s"
Z = {"beta2": U + "/beta2.zip", "base": U + "/base.zip", "cure": A2 + "/cure.zip", "none": "none", "base14": D + "/base14.zip", "newer": D + "/newer.zip"}


def remade(out, src, swap):
    if os.path.exists(out):
        return
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
        swap(z, o)


def old_engine(z, o):           # bd63d2a9's code with the engine 0.14.0 and the manifest naming it
    with zipfile.ZipFile("LABDIR/O.zip") as w:
        for i in z.infolist():
            if not i.filename.endswith(".whl") and "manifest" not in i.filename:
                o.writestr(i, z.read(i))
        for i in w.infolist():
            if i.filename.endswith(".whl") or "manifest" in i.filename:
                o.writestr(i, w.read(i))


def newer(z, o):
    for i in z.infolist():
        b = z.read(i)
        if i.filename.endswith("core/persist.py"):
            assert b.count(b"FORMAT5 = 5") == 1
            b = b.replace(b"FORMAT5 = 5", b"FORMAT5 = 6")
        o.writestr(i, b)


0 and remade(Z["base14"], Z["base"], old_engine)
remade(Z["newer"], Z["cure"], newer)
P = {"eng": [("setup", "base14"), ("eng", "cure"), ("look", "none"), ("look", "none")],
     "engbase": [("setup", "base14"), ("eng", "base"), ("look", "none")],
     "byte": [("setup", "base"), ("make", "none"), ("harm", "none", 1), ("open", "cure"), ("look", "none")],
     "byteoff": [("setup", "base"), ("make", "none"), ("harm", "none", 1), ("openoff", "cure"), ("look", "none")],
     "newer": [("setup", "newer"), ("make", "none"), ("setup", "base", 2), ("open", "cure"), ("look", "newer")],
     "neweroff": [("setup", "newer"), ("make", "none"), ("setup", "base", 2), ("openoff", "cure"), ("look", "newer")],
     "append": [("setup", "base"), ("make", "none"), ("append", "cure")],
     "appendbase": [("setup", "base"), ("make", "none"), ("append", "none")],
     "undo": [("setup", "base"), ("undo", "cure")], "undobeta2": [("setup", "beta2"), ("undo", "cure", 0, "beta2")],
     "undotwo": [("setup", "base"), ("undotwo", "cure")], "undotwobase": [("setup", "base"), ("undotwo", "base")],
     "edit": [("setup", "base"), ("edit", "cure")], "editnone": [("setup", "base"), ("editnone", "none")]}
v = sys.argv[1]
for play in sys.argv[2].split(","):
    prof = f"{D}/prof-{v}-{play}"
    shutil.rmtree(prof, ignore_errors=True)
    os.makedirs(prof + "/f")
    log = open(os.environ["HS_OUT"] + f"/{v}-{play}.log", "w", encoding="utf-8")
    now = prof + "/p0"
    for way, z, *more in P[play]:
        if way == "setup" and more:
            now = prof + "/p1"
        env = {k: w for k, w in os.environ.items() if not k.startswith(("PYTHON", "BLENDER"))}
        env["BLENDER_USER_RESOURCES"] = prof + "/bare" if way == "harm" else now
        os.makedirs(env["BLENDER_USER_RESOURCES"], exist_ok=True)
        r = subprocess.run(["LABEXE", "--background", "--python", D + "/u3_in.py", "--",
                            way, Z[z], prof + "/f/f.blend", *map(str, more[1:])], env=env, capture_output=True, text=True, errors="replace", timeout=240)
        t = r.stdout + r.stderr
        log.write(t)
        for x in t.splitlines():
            if x.startswith("RESULT") and way != "setup":
                print(play, x[7:][:420], flush=True)
        bad = [x for x in t.splitlines() if "Error" in x and "RESULT" not in x]
        if r.returncode or bad:
            print(play, way, "exit", r.returncode, *[b[:200] for b in bad[-2:]], flush=True)
    log.close()
    shutil.rmtree(prof, ignore_errors=True)
