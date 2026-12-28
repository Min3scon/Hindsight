"""pf4_play.py [KIND]: what nobody has played (#1067). RESULT lines; a new process for each kind."""
import os, sys, subprocess, types, importlib.util, shutil, tempfile, glob
W = os.environ["HS_W"]; TT = os.environ.get("HS_TT") or W; sys.path[:0] = [W]
KIND = ("image", "clip", "sound", "volume", "library", "font", "net", "udim", "half", "kill", "auto")
if len(sys.argv) < 2:
    ok = 0
    for k in KIND:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), k], capture_output=True, text=True, errors="replace", timeout=300)
        ls = [l for l in r.stdout.splitlines() if l.startswith("RESULT")]; ok += bool(ls) and ls[-1].startswith("RESULT ok")
        print("\n".join(ls) if ls and "ok" in ls[-1] or "BAD" in r.stdout else f"RESULT BAD {k} rc {r.returncode} {(r.stdout + r.stderr)[-330:]!r}", flush=True)
    print("RESULT play", ok, "of", len(KIND)); sys.exit(ok != len(KIND))
import bpy, hindsight.bl as B
try: from hindsight.bl import paths
except ImportError: OLD = True; sys.modules["hindsight.bl.paths"] = B.paths = types.ModuleType("paths")
def mod(n):
    s = importlib.util.spec_from_file_location("tests." + n, os.path.join(TT, "tests", n + ".py")); m = importlib.util.module_from_spec(s); sys.modules["tests." + n] = m; s.loader.exec_module(m); return m
mod("test_bl_open_path"); T = mod("test_bl_no_paths")
from hindsight.bl import persistence as P, runtime
OLD = "OLD" in globals(); D = bpy.data; k = sys.argv[1]; bad = []
def eq(what, a, b):
    if a != b: bad.append(f"{what}: {a} not {b}")
def ids(): return [getattr(e, "id", None) or id(e) for h in runtime.reg().histories.values() for e in h.entries]
def same(what, g):
    n = T.length(); g(); T.look(); T.look(); eq(what + " steps", T.length(), n)
def reopen(f): bpy.ops.wm.open_mainfile(filepath=f)
t = T.start(); f = t + "/a.blend"; sub = t + "/Bücher Ω 日本"; os.mkdir(sub)
src = {"clip": "clip", "sound": "sound", "volume": "volume"}.get(k, "image")
kk = "image" if k in ("net", "udim", "half", "kill", "auto") else k
def ids_of(): return {"font": D.fonts, "library": D.libraries}.get(k) or getattr(D, T.COLL.get(kk, "images"))
def item(): return next(d for d in ids_of() if d.filepath and d.filepath != "<builtin>")
ext = {"clip": "png", "image": "png", "library": "png", "sound": "wav", "volume": "vdb"}.get(kk, "png")
p = sub + "/ä." + ext; q = next(iter(glob.glob(t + "/*." + ext) + glob.glob(t + "/*/*." + ext)), None)
if q: shutil.copy(q, p)
if k == "font":
    p = sub + "/ä.ttf"; shutil.copy(next(iter(glob.glob(bpy.utils.system_resource("DATAFILES") + "/fonts/*") + glob.glob(os.environ.get("WINDIR", "") + "/Fonts/arial.ttf"))), p)
if k == "net": p = "\\\\hindsight_person_srv\\share\\ä.png" if os.name == "nt" else "/hindsight_person_srv/share/ä.png"
if k == "udim":
    p = sub + "/u.<UDIM>.png"; [shutil.copy(q, sub + f"/u.{n}.png") for n in (1001, 1002)]
def put():
    if k == "font":
        c = D.curves.new("Txt", "FONT"); c.font = D.fonts.load(p); bpy.context.scene.collection.objects.link(D.objects.new("Txt", c))
    elif k in ("net", "udim"):
        i = D.images.new("n", 4, 4); i.source = "TILED" if k == "udim" else "FILE"; i.filepath = p; i.use_fake_user = True
    else: T.add(kk, p)
n = T.length(); T.act(put); eq("added", T.length() > n, True); n = T.length()
same("first save", lambda: bpy.ops.wm.save_as_mainfile(filepath=f))
if k in ("half", "kill"):       # an error half way through a save; a file whose save never reached its second half
    T.act(lambda: setattr(D.objects["O"], "location", (3, 0, 0))); n = T.length()
    if k == "half":
        o = P.persist.registry_to_format5; P.persist.registry_to_format5 = lambda *a, **b: 1 / 0
        with __import__("contextlib").suppress(Exception): bpy.ops.wm.save_mainfile()
        P.persist.registry_to_format5 = o; same("after the error", bpy.ops.wm.save_mainfile)
    else:
        post = P.on_save_post; hs = bpy.app.handlers.save_post; had = list(hs); hs.clear(); bpy.ops.wm.save_mainfile(); hs.extend(had)
same("save again", bpy.ops.wm.save_mainfile) if k != "kill" else None
same("save copy", lambda: bpy.ops.wm.save_as_mainfile(filepath=t + "/copy.blend", copy=True)) if k != "kill" else None
reopen(f); T.look(); T.look(); eq("reopened steps", T.length(), n)
if k == "udim":
    os.rename(sub, sub + "2"); same("folder renamed", bpy.ops.wm.save_mainfile); sub += "2"
last = n; info = []
if k == "auto":     # Blender's autosave: a copy in the temporary folder, no path made anew; the real one calls no handler
    tmp = tempfile.mkdtemp(); hs = [bpy.app.handlers.save_pre, bpy.app.handlers.save_post]
    for quiet in (0, 1):
        T.act(lambda: setattr(D.objects["O"], "location", (5, quiet, 0))); last += 1; a = f"{tmp}/a_{quiet}_autosave.blend"; had = [list(h) for h in hs]
        if quiet: [h.clear() for h in hs]
        same(f"autosave {quiet}", lambda: bpy.ops.wm.save_as_mainfile(filepath=a, copy=True, relative_remap=False)); [h.__setitem__(slice(None), b) for h, b in zip(hs, had)]
        try: info.append(T.stored(a, OLD))
        except KeyError as e: [D.texts.remove(x) for x in list(D.texts) if x.name.startswith(".hindsight_history.0")]; info.append("no history in it" if quiet and "hindsight_parts" in str(e) else repr(e))      # (between two saves our Text is empty)
    eq("autosave hits", [x for x in info if x and x != "no history in it"], []); same("save after it", bpy.ops.wm.save_mainfile)
    reopen(f"{tmp}/a_0_autosave.blend"); T.look(); T.look(); eq("autosave opened", T.length(), last - 1)
    T.act(lambda: setattr(D.objects["O"], "location", (6, 6, 0))); eq("goes on in it", T.length(), last)
    reopen(f); T.look(); T.look(); eq("own file again", T.length(), last)
for j in (1, 2):                # the path changed twice more: two steps, and the slider brings each back
    if k != "library":
        T.act(lambda: setattr(item(), "filepath", f"{sub}/new{j}.{p.rpartition('.')[2]}")); eq(f"change {j}", T.length(), last + 1); last += 1
    else:       # the library's own path: to a file that is there; no step, or one: the same on both trees, then the object
        x = f"{sub}/new{j}.blend"; shutil.copy(bpy.path.abspath(item().filepath), x); a = T.length(); T.act(lambda: setattr(item(), "filepath", x)); c = T.length()
        item().reload(); T.look(); T.look(); info += [c - a, T.length() - c]; same("library saved", bpy.ops.wm.save_mainfile)
        a = T.length(); reopen(f); T.look(); T.look(); eq("library reopened", (T.length(), os.path.basename(item().filepath)), (a, f"new{j}.blend"))
        runtime.global_goto(bpy.context, a - 1); T.look(); runtime.global_goto(bpy.context, a); T.look(); eq("library slider", (T.length(), os.path.basename(item().filepath)), (a, f"new{j}.blend"))
        T.act(lambda: setattr(D.objects["O"], "location", (j, j, 0))); eq(f"after library {j}", T.length(), a + 1); last = a + 1
if k != "library":
    n = T.length(); runtime.global_goto(bpy.context, n - 1); T.look(); eq("slider", os.path.basename(item().filepath).startswith("new1"), True)
    runtime.global_goto(bpy.context, n); T.look(); eq("and back", (os.path.basename(item().filepath)[:4], T.length()), ("new2", n))
T.act(lambda: setattr(D.objects["O"], "location", (9, 0, 0))); eq("goes on", T.length(), last + 1)
j = b"".join(open(x, "rb").read() for x in glob.glob(glob.escape(P.journal_dir()) + "/*.hsj")); eq("journal hits", __import__("re").sub(rb'"blend":"[^"]*"', b"", j).lower().count(T.WHO), 0)     # (its head names the .blend it belongs to)
bpy.ops.wm.save_mainfile(); hits = [T.held(), T.stored(f, OLD)]
eq("hits memory, file", [h for h in hits if h], [])
print("RESULT", "BAD" if bad else "ok", k, bad, "info", info, "hits", hits, "in", os.path.basename(W), flush=True); os._exit(bool(bad))
