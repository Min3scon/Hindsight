# Inside Blender: "--" setup ZIP | WAY ZIP|none BLEND : one line RESULT {json}
import addon_utils
import bpy
bpy.app.handlers.undo_pre.clear() if 0 else None
exec(open("LABDIR/upd2_inb.py", encoding="utf-8").read().split("\nk = a[0]")[0])
way, B = a[0], a[1]


def steps():
    return {(u, e.seq): e.kind for u, h in mod("runtime").reg().histories.items() for e in h.entries}


TURN = [0]


def move(name="S", push=True):
    """One move by hand: how many steps came."""
    ob = bpy.data.objects[name]
    n = count()
    TURN[0] += 1            # the same property twice in a row is one step
    v = ob.location if TURN[0] % 2 else ob.scale
    v.x += 1
    play()
    play()
    mod("runtime").commit_waiting()
    play()
    if push:
        bpy.ops.ed.undo_push(message="Move")
    return count() - n


def track(name="S"):
    """The place of the object at every step."""
    ob, rt = bpy.data.objects[name], mod("runtime")
    bpy.context.view_layer.objects.active = ob
    h = next((h for h in rt.reg().histories.values() if rt.object_of(h) == ob), None) if hasattr(rt, "object_of") else None
    n = len(h.entries) if h else count()
    r = []
    for pos in [*range(n + 1)]:
        rt.goto(bpy.context, pos)
        play()
        ob = bpy.data.objects.get(name)
        r.append(ob and (round(ob.location.x, 3), round(ob.scale.x, 3)))
    return r


def said():
    return [t[:90] for _s, t in mod("runtime").load_notes] + [mod("runtime").missing_message[0]] * bool(mod("runtime").missing_message[0])


def aside():
    t = bpy.data.texts.get(mod("persistence").TEXT_NAME)
    return [k for k in t.keys() if "unreadable" in k] if t else "no text"


def new(p, n=10):
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=False)
    for nm in "ST":
        bpy.ops.mesh.primitive_uv_sphere_add()
        bpy.context.object.name = nm
    play()
    bpy.ops.ed.undo_push(message="Start")
    got = [move() for _ in range(n)]
    save(p)
    return got


def switch(on):
    f = bpy.ops.preferences.addon_enable if on else bpy.ops.preferences.addon_disable
    f(module=MOD)
    if on:
        play()


def update():
    r = install(B) if B != "none" else "no update"
    return r


def two(tag):
    out[tag] = [move(), move()]


def undo(n):
    for _ in range(n):
        bpy.ops.ed.undo()
        play()


def keep(tag, p, old=()):
    """Save, open again: the same steps, and the ones of before."""
    now = steps()
    save(p)
    out[tag + " said"], out[tag + " aside"] = said(), aside()
    bpy.ops.wm.open_mainfile(filepath=p)
    play()
    there = steps()
    out[tag + " n"], out[tag + " lost"] = len(there), sorted(map(str, now.keys() - there.keys()))[:4]
    out[tag + " old lost"] = len(set(old) - there.keys())
    out[tag + " said2"], out[tag + " aside2"] = said(), aside()


out = {}
if way == "setup":
    out["op"] = install(B)
    bpy.ops.wm.save_userpref()
elif way[:4] == "undo" and way[4:].isdigit():                # undo1 undo3 undo8
    out["made"] = new(a[2])
    out["op"] = update()
    two("after")
    save(a[2])
    old = steps()
    undo(int(way[4:]))
    two("undone")
    keep("end", a[2], old)
    two("reopened")
    out["track"] = track()
elif way.startswith("offundo"):             # Ctrl+Z to a moment in which Hindsight was off
    out["made"] = new(a[2])
    out["op"] = update()
    two("after")
    switch(False)
    bpy.data.objects["T"].location.x += 1
    bpy.context.view_layer.update()
    bpy.ops.ed.undo_push(message="while off")
    switch(True)
    two("on")
    save(a[2])
    old = steps()
    undo(int(way[7:]))
    out["parts"] = mod("persistence").PARTS_PROP in bpy.data.texts[mod("persistence").TEXT_NAME]
    out["loc"] = [bpy.data.objects[n].location.x for n in "ST"]
    two("undone")
    keep("end", a[2], old)
    two("reopened")
    out["track"] = track()
elif way == "undooff":                      # Ctrl+Z while Hindsight is off, then on
    out["made"] = new(a[2])
    out["op"] = update()
    two("after")
    old = steps()
    switch(False)
    for _ in range(2):
        bpy.ops.ed.undo()
    switch(True)
    out["on n"] = count()
    two("undone")
    keep("end", a[2], old)
    out["track"] = track()
elif way == "offon":
    out["made"] = new(a[2])
    out["op"] = update()
    two("after")
    switch(False)
    switch(True)
    two("on")
    old = steps()
    keep("end", a[2], old)
    two("reopened")
    out["track"] = track()
elif way == "second":
    p2 = a[2] + "2.blend"
    out["made2"], old2 = new(p2, 4), steps()
    out["made"], old = new(a[2]), steps()
    out["op"] = update()
    two("first")
    old = steps()
    save(a[2])
    bpy.ops.wm.open_mainfile(filepath=p2)
    play()
    out["second n"] = count()
    two("second")
    keep("p2", p2, old2)
    bpy.ops.wm.open_mainfile(filepath=a[2])
    play()
    two("first again")
    keep("end", a[2], old)
    two("reopened")
    out["track"] = track()
elif way == "copied":                       # a beta 2 file copied away from its history folder, under another name
    import shutil
    twelve(a[2])
    d = os.path.dirname(a[2]) + "/elsewhere"
    os.makedirs(d)
    shutil.copy(a[2], d + "/g.blend")
    out["beside"] = [x for x in os.listdir(os.path.dirname(a[2])) if "hindsight" in x]
    out["op"] = update()
    for tag, q in (("own", a[2]), ("copy", d + "/g.blend")):
        bpy.ops.wm.open_mainfile(filepath=q)
        play()
        out[tag + " n"], out[tag + " says"] = count(), [str(t)[:260] for t in [mod("runtime").missing_message[0], *(t for _s, t in mod("runtime").load_notes)]]
    shutil.copytree(a[2][:-6] + "_hindsight", d + "/f_hindsight")     # what a person does who reads it: the folder as it is called
    bpy.ops.wm.open_mainfile(filepath=d + "/g.blend")
    play()
    out["with f_hindsight"] = count()
    os.rename(d + "/f_hindsight", d + "/g_hindsight")
    bpy.ops.wm.open_mainfile(filepath=d + "/g.blend")
    play()
    out["with g_hindsight"] = count()
elif way == "movie":
    out["made"] = new(a[2])
    def film():
        r, sc = [], bpy.context.scene
        for f in (sc.frame_start, (sc.frame_start + sc.frame_end) // 2, sc.frame_end):
            sc.frame_set(f)
            play()
            ob = bpy.data.objects.get("S")
            r.append(ob and (round(ob.location.x, 2), round(ob.scale.x, 2)))
        return r
    sc = bpy.context.scene
    sc.hindsight.use_global = True
    play()
    try:
        out["lapse"] = str(bpy.ops.hindsight.create_time_lapse())
    except Exception as e:
        out["lapse"] = str(e)[:200]
    play()
    out["film0"] = film()
    save(a[2])
    old = steps()
    out["mode"] = sc.hindsight.movie_mode
    out["op"] = update()

    if len(a) > 3:          # what the window's timers do at the next event
        way = "movie late"
        if mod("runtime").read_first:
            mod("runtime").read_first()
        mod("movie")._on_load_post()
        play()
    out["film"], out["mode after"] = film(), bpy.context.scene.hindsight.movie_mode
    out["n"] = count()
    two("after")
    keep("end", a[2], old)
    out["film2"] = film()
    bpy.context.scene.hindsight.movie_mode = False
    play()
    two("reopened")
    out["track"] = track()
print("RESULT " + json.dumps(dict(way=way, upd=B[-6:], v=bpy.app.version_string[:3], **out)), flush=True)
sys.stdout.flush()
