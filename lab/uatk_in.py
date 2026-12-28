# in Blender: setup ZIP | WAY ZIP BLEND | look ZIP BLEND
exec(open("LABDIR/upd4_inb.py", encoding="utf-8").read().split('\nout = {}\nif way == "setup"')[0])
import time
out = {}


def ev():               # what the window does at the next event
    rt = mod("runtime")
    f = getattr(rt, "read_first", None)
    if f:
        f()
        mod("movie")._on_load_post()
    play()


def new(p, n=10):
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=False)
    for nm in "TS":
        bpy.ops.mesh.primitive_uv_sphere_add()
        bpy.context.object.name = nm
    play()
    if not hasattr(mod("runtime"), "commit_waiting"):       # beta 2
        q = bpy.context.preferences.addons[MOD].preferences
        if hasattr(q, "record_scope"):
            q.record_scope = "EVERYTHING"
        bpy.ops.hindsight.record_everything(on=True)
        mod("runtime").commit_waiting = lambda: (time.sleep(.35), play())
    bpy.ops.ed.undo_push(message="Start")
    got = [move() for _ in range(n)]
    save(p)
    return got


def end(old, p=None):
    p = p or a[2]
    now = steps()
    keep("end", p, old)
    out["end lost ids"] = len(set(now) - set(steps()))
    two("re")
    keep("fin", p, old)
    out["track"] = track()


if way == "setup":
    out["op"] = install(B)
    bpy.ops.wm.save_userpref()
elif way == "look":
    bpy.ops.wm.open_mainfile(filepath=a[2])
    play()
    old = eval(open(a[2] + ".steps").read())
    here = steps()
    out["old"], out["here"], out["lost"] = len(old), len(here), sorted(map(str, old - set(here)))[:4]
    out["said"], out["x"] = said(), bpy.data.objects["S"].location.x
    out["track0"] = track()
    two("work")
    end(set(here))
else:
    if way.startswith("two"):
        new(a[2] + "2.blend", 3)
        old2 = set(steps())
    out["made"] = new(a[2], 4)
    if way.startswith("kill"):
        out["unsaved"] = [move(), move(), move()]
    if way == "sculpt":
        out["str"] = [stroke(1), stroke(2)]
        save(a[2])
        stroke(3)
    if way == "edit":
        bpy.context.view_layer.objects.active = bpy.data.objects["S"]
        bpy.ops.object.mode_set(mode="EDIT")
        play()
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.transform.translate(value=(0, 0, 1))
        play()
    if way == "past":
        mod("runtime").goto(bpy.context, 2)
        play()
    if way == "movie":
        bpy.context.scene.hindsight.use_global = True
        play()
        bpy.context.scene.hindsight.movie_mode = True
        play()
    if way in ("off", "offT"):
        bpy.context.view_layer.objects.active = bpy.data.objects["T" if way == "offT" else "S"]
        bpy.ops.hindsight.record_everything(on=False)
        play()
        save(a[2])
    if way == "newer":
        t = bpy.data.texts[mod("persistence").TEXT_NAME]
        t["hindsight_data"] = "NEWER"
    if way == "ro":
        os.chmod(a[2], 0o444)
    time.sleep(1.2)
    old = set(steps())
    fl = lambda: [str(getattr(mod("runtime").reg(), k, None))[:40] for k in ("everything", "everything_chosen", "file_default", "disabled")]
    if way in ("off", "offT"):
        out["f0"] = fl()
    if way == "render":
        def pre(*_):
            bpy.app.handlers.render_pre.remove(pre)
            out["op"] = update()
            ev()
        bpy.app.handlers.render_pre.append(pre)
        bpy.context.scene.render.engine = "CYCLES" if 0 else bpy.context.scene.render.engine
        bpy.context.scene.collection.objects.link(bpy.data.objects.new("C", bpy.data.cameras.new("C")))
        bpy.context.scene.camera = bpy.data.objects["C"]
        play()
        old = set(steps())
        bpy.context.scene.render.resolution_x = bpy.context.scene.render.resolution_y = 16
        out["render"] = str(bpy.ops.render.render())
    else:
        out["op"] = update()
    if way == "down" or way == "twice":
        ev() if way == "twice" else None
        out["op2"] = install("LABDIR/cure.zip" if way == "twice" else "LABDIR/base.zip")
    if way == "kill0":
        open(a[2] + ".steps", "w").write(repr(old))
        print("RESULT " + json.dumps(out), flush=True)
        os._exit(0)
    if way.startswith("two"):
        bpy.ops.wm.open_mainfile(filepath=a[2] + "2.blend")
        ev()
        out["b"] = [len(steps()), len(old2 - set(steps()))]
        two("bwork")
        save(a[2] + "2.blend")
        bpy.ops.wm.open_mainfile(filepath=a[2])
    if way == "off" and getattr(mod("runtime"), "read_first", None):
        out["f1"] = fl()
        mod("runtime").read_first()
        out["f2"] = fl(); mod("movie")._on_load_post()
    ev()
    out["f3"] = fl() if way == "off" else 0
    out["read"] = [len(old), len(steps()), len(old - set(steps()))]
    out["cursor"] = [h.cursor for h in mod("runtime").reg().histories.values()]
    if way == "past":
        mod("runtime").goto(bpy.context, 4)
        play()
        out["x4"], out["kept"] = bpy.data.objects["S"].location.x, len(old - set(steps()))
    if way == "movie":
        out["mm"] = bpy.context.scene.hindsight.movie_mode
        bpy.context.scene.hindsight.movie_mode = False
        play()
    if way in ("kill2", "kill3"):
        if way == "kill3":
            save(a[2])
        out["moves"] = [move(), move()]
    if way.startswith("kill"):
        time.sleep(1.5)
        open(a[2] + ".steps", "w").write(repr(set(steps()) | old))
        print("RESULT " + json.dumps(out), flush=True)
        os._exit(0)
    if way == "sculpt":
        out["w"] = [stroke(4), stroke(5)]
        bpy.ops.object.mode_set(mode="OBJECT")
        play()
    if way == "edit":
        out["mode"] = bpy.context.mode
        bpy.ops.transform.translate(value=(0, 0, 1))
        play()
        bpy.ops.object.mode_set(mode="OBJECT")
        play()
    two("work")
    if way == "newer":
        out["said0"] = said()
        save(a[2])
        out["text"] = str(bpy.data.texts[mod("persistence").TEXT_NAME].get("hindsight_data"))[:9]
        out["aside0"] = aside()
        print("RESULT " + json.dumps(out), flush=True)
        os._exit(0)
    if way == "ro":
        out["ro save"] = save(a[2])[:120]
        out["ro said"] = said()
        os.chmod(a[2], 0o666)
    end(old)
print("RESULT " + json.dumps(out), flush=True)
sys.stdout.flush()
os._exit(0)
