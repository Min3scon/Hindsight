# Inside Blender, after "--": PHASE args. One line "STATE {json}" per moment.
import glob, importlib, json, os, sys, time, zlib
import bpy, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
MOD = "bl_ext.user_default.hindsight"
EXT = bpy.utils.user_resource("EXTENSIONS")


def mod(n):
    return importlib.import_module(MOD + ".bl." + n)


def crc(ob):
    c = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", c)
    return zlib.crc32(c.tobytes())


def state(tag, **kw):
    p = sys.modules.get(MOD)
    n = sys.modules.get("hindsight_native")
    sp = glob.glob(EXT + "/.local/lib/*/site-packages")
    disk = []
    for s in sp:
        disk += sorted(x for x in os.listdir(s) if "hindsight" in x or x.startswith((".~", "~")))
        disk += sorted("native/" + x for x in (os.listdir(s + "/hindsight_native") if os.path.isdir(s + "/hindsight_native") else []) if x != "__pycache__")
    disk += ["LOCAL:" + x for x in (os.listdir(EXT + "/.local") if os.path.isdir(EXT + "/.local") else []) if x != "lib"]
    rd = EXT + "/user_default"
    disk += ["REPO:" + x for x in (os.listdir(rd) if os.path.isdir(rd) else []) if x not in ("hindsight", ".blender_ext")]
    out = dict(tag=tag, enabled=MOD in bpy.context.preferences.addons, engine=getattr(n, "API", None),
               errors=len(getattr(p, "_errors", [])), first=[e[1][:200] for e in getattr(p, "_errors", [])][:1], disk=disk, **kw)
    try:
        out["panel"] = mod("ui_panel").engine_error()[:260]
    except Exception as e:
        out["panel"] = "NO PANEL FN " + str(e)[:100]
    print("STATE " + json.dumps(out), flush=True)


def install(z):
    try:
        return str(bpy.ops.extensions.package_install_files(filepath=z, repo="user_default", enable_on_install=True))
    except Exception as e:
        return "RAISED " + str(e)[:300]


def play():
    bpy.context.view_layer.update()
    for n, f in (("runtime", "_tick_once"), ("datarec", "tick")):
        try:
            getattr(mod(n), f)()
        except Exception as e:
            return f"{n}.{f} RAISED {type(e).__name__}: {str(e)[:120]}"


def count():
    try:
        return sum(len(h.entries) for h in mod("runtime").reg().histories.values())
    except Exception as e:
        return "RAISED " + str(e)[:80]


def stroke(seed):
    """One sculpt stroke; returns how many steps came."""
    try:
        ob = bpy.data.objects["S"]
        bpy.context.view_layer.objects.active = ob
        if ob.mode != "SCULPT":
            bpy.ops.object.mode_set(mode="SCULPT")
        play()
        n = count()
        r = np.random.default_rng(seed)
        d = ob.data.attributes["position"].data
        co = np.empty(len(d) * 3, np.float32)
        d.foreach_get("vector", co)
        i = r.choice(len(d), 40, replace=False)
        co.reshape(-1, 3)[i] += r.normal(0, .02, (40, 3)).astype(np.float32)
        d.foreach_set("vector", co)
        ob.data.update()
        e = play()
        if count() == n:
            mod("runtime").commit(ob)
            play()
        return e or count() - n
    except Exception as e:
        return f"RAISED {type(e).__name__}: {str(e)[:160]}"


def save(p):
    try:
        return str(bpy.ops.wm.save_as_mainfile(filepath=p))
    except Exception as e:
        return "RAISED " + str(e)[:200]


def twelve(p):
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=False)
    bpy.ops.mesh.primitive_uv_sphere_add()
    bpy.context.object.name = "S"
    zero = crc(bpy.data.objects["S"])
    got = [stroke(i) for i in range(12)]
    twelfth = crc(bpy.data.objects["S"])
    s = save(p)
    json.dump([zero, twelfth], open(p + ".json", "w"))
    state("12 made", got=got, steps=count(), save=s)


k = a[0]
if k == "setup":
    state("setup", op=install(a[1]), prefs=str(bpy.ops.wm.save_userpref()))
elif k in ("same", "kill"):                 # B BLEND
    twelve(a[2])
    op = install(a[1])
    play()
    state("updated", op=op, steps=count())
    if k == "kill":
        sys.stdout.flush()
        os.kill(os.getpid(), 9)
    got = [stroke(20), stroke(21)]
    state("two more, same session", got=got, steps=count(), save=save(a[2]))
    bpy.ops.wm.save_userpref()              # as Blender does when it quits
elif k == "hold":                           # STOP BLEND
    twelve(a[2])
    open(a[1] + ".up", "w").close()
    for _ in range(400):
        if os.path.exists(a[1]):
            break
        time.sleep(.5)
    got = [stroke(20), stroke(21)]
    state("two more, first Blender", got=got, steps=count(), save=save(a[2]))
elif k == "update":                         # B
    state("second Blender", op=install(a[1]))
    bpy.ops.wm.save_userpref()
elif k == "restart":                        # NAME BLEND
    state(a[1] + " start")
    try:
        bpy.ops.wm.open_mainfile(filepath=a[2])
        play()
        n = count()
        ob = bpy.data.objects["S"]
        zero, twelfth = json.load(open(a[2] + ".json"))
        rt = mod("runtime")
        end = crc(ob)
        last = a[2] + '.last'
        if a[1] == 'second' and os.path.exists(last):
            end = int(open(last).read())      # the 3 unsaved steps come back ahead of the opened mesh
        bpy.context.view_layer.objects.active = ob
        if ob.mode != "SCULPT":
            bpy.ops.object.mode_set(mode="SCULPT")
        play()
        ok = []
        for pos, want in ((0, zero), (12, twelfth), (n, end)):
            try:
                rt.goto(bpy.context, pos)
                play()
                ok.append(crc(ob) == want)
            except Exception as e:
                ok.append(f"{type(e).__name__}: {str(e)[:80]}")
        got = [stroke(30), stroke(31), stroke(32)]
        open(last, "w").write(str(crc(ob)))
        state(a[1] + " work", found=n, plays=ok, got=got, steps=count())
    except Exception as e:
        state(a[1] + " work", RAISED=f"{type(e).__name__}: {str(e)[:200]}")
sys.stdout.flush()
