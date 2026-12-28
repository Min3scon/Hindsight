# in Blender: setup ZIP | WAY ZIP BLEND [more]
import hashlib
exec(open("LABDIR/uatk_in.py", encoding="utf-8").read().split('\nif way == "setup"')[0])
import addon_utils
F, A3 = a[2] if len(a) > 2 else "", "LABDIR/"


def R(tag, **kw):
    print("RESULT", way, tag, json.dumps({k: v for k, v in kw.items() if v not in ([], None, "")}, default=str), flush=True)


def text():
    return next((t for t in bpy.data.texts if any("hindsight" in k for k in t.keys())), None)


def idx(t=None):
    """What histories the Text holds: key and a print of its index bytes."""
    t, r = t or text(), {}
    for k in (t.keys() if t else ()):
        if "hindsight" in k:
            v = t[k]
            if hasattr(v, "keys"):
                v = bytes(v.get("index") or b"")
            r[k[10:]] = hashlib.md5(v if isinstance(v, bytes) else str(v).encode()).hexdigest()[:5]
    r.pop("saved_in", None)
    return r


def flags(tag):
    R(tag, on=MOD in bpy.context.preferences.addons, pre=[f"{f.__module__[-14:]}" for f in bpy.app.handlers.save_pre], text=idx(), first=str(getattr(mod("runtime"), "read_first", None))[:40],
      ev=str(getattr(mod("runtime").reg(), "everything", None))[:60], same=sys.modules.get(MOD) is not None, loaded=len(getattr(sys.modules.get(MOD), "_loaded", ())))


def watch():
    """Counts how often on_save_pre's set-aside block runs (the only caller of _warn_once with this sentence)."""
    P = mod("persistence")
    if not hasattr(P, "UNREADABLE_EMBED_TEXT") or getattr(P, "_w", 0):
        return
    P._w, real = 1, P._warn_once
    out["block"] = 0

    def w(t, sev="WARNING"):
        out["block"] += t == P.UNREADABLE_EMBED_TEXT
        return real(t, sev)
    P._warn_once = w


def sv(tag, old=(), p=None):
    s = save(p or F)
    R(tag, save="" if "FINISHED" in s else s, n=len(steps()), lost=len(set(old) - set(steps())), block=out.get("block"), said=said(), text=idx())


def reopen(tag, old=(), p=None):
    now = set(steps())
    bpy.ops.wm.open_mainfile(filepath=p or F)
    play()
    R(tag, n=len(steps()), lost=len((set(old) | now) - set(steps())), extra=len(set(steps()) - now), said=said(), text=idx())


def work(tag, old=(), p=None):
    """Two moves, a save, a reopen, two moves, a save."""
    R(tag, moves=[move(), move()])
    old = set(old) | set(steps())
    sv(tag + " save", old, p)
    reopen(tag + " reopen", old, p)
    R(tag, moves2=[move(), move()])
    old |= set(steps())
    sv(tag + " save2", old, p)
    reopen(tag + " reopen2", old, p)
    open(F + ".steps", "w").write(repr(old))


def eng():
    n = sys.modules.get("hindsight_native")
    import importlib.metadata as im
    sp = glob.glob(EXT + "/.local/lib/*/site-packages")
    return dict(dist=[d.version for d in im.distributions(name="hindsight_native")], loaded=getattr(n, "__file__", None) and "yes",
                disk=[x for s in sp for x in os.listdir(s) if "hindsight" in x or "~" in x], cache=os.path.exists(EXT + "/.cache/compat.dat"),
                errors=[e[1][:160] for e in getattr(sys.modules.get(MOD), "_errors", [])], panel=str(mod("ui_panel").engine_error())[:200] if sys.modules.get(MOD) else "")


calls, ref = [], addon_utils.extensions_refresh
addon_utils.extensions_refresh = lambda *x, **k: (calls.append(sys._getframe(1).f_code.co_name), ref(*x, **k))[1]

if way == "setup":
    print("RESULT setup", install(B))
    bpy.ops.wm.save_userpref()
elif way == "make":                 # F with 4 steps
    R("made", moves=new(F, 4), text=idx())
    open(F + ".steps", "w").write(repr(set(steps())))
elif way == "harm":                 # no add-on: the stored index gets another byte
    bpy.ops.wm.open_mainfile(filepath=F)
    g = text()["hindsight_parts"]
    for k in ("index", "index_copy"):
        b = bytearray(g[k])
        for i in range(8, len(b), 40):
            b[i] ^= 0x55
        del g[k]
        g[k] = bytes(b)
    R("harmed", save=save(F), text=idx())
elif way == "look":
    if B != "none":
        R("install", op=install(B))
    old = eval(open(F + ".steps").read())
    try:
        R("engine", calls=calls, **eng())
    except Exception as e:
        R("engine", e=repr(e))
    bpy.ops.wm.open_mainfile(filepath=F)
    play()
    R("open", n=len(steps()), lost=len(old - set(steps())), said=said(), text=idx())
    work("on", old & set(steps()))
elif way in ("open", "openoff"):     # F can't be read (harmed, or newer): opened in the old version (or with it off), then the update
    if way == "openoff":
        bpy.ops.preferences.addon_disable(module=MOD)
    bpy.ops.wm.open_mainfile(filepath=F)
    if way == "open":
        play()
        R("old version", n=len(steps()), said=said(), moves=[move(), move()])
    R("before", text=idx())
    old = set(steps()) if way == "open" else set()
    R("update", op=update(), text=idx())
    flags("flags")
    watch()
    sv("save at once", old)
    flags("flags2")
    work("on", old)
elif way == "append":                # a new file with two steps gets another file's Text
    if B != "none":
        update()
    watch()
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=False)
    bpy.ops.mesh.primitive_uv_sphere_add()
    bpy.context.object.name = "S"
    play()
    R("new", moves=[move(), move()], text=idx())
    bpy.ops.wm.append(filename=".hindsight_history", directory=F + "/Text/")
    R("appended", texts=[t.name for t in bpy.data.texts], text=idx())
    old, G = set(steps()), F + "2.blend"
    sv("save", old, G)
    work("on", old, G)
elif way == "eng":
    R("before", moves=new(F, 4), **eng())
    old = set(steps())
    R("update", op=update(), calls=calls)
    R("after", **eng())
    try:
        ev()
        R("read", n=len(steps()), lost=len(old - set(steps())), stroke=[stroke(1), stroke(2)])
        bpy.ops.object.mode_set(mode="OBJECT")
        play()
        work("on", old)
    except Exception as e:
        R("raised", e=repr(e)[:300])
        open(F + ".steps", "w").write(repr(old))
elif way in ("undo", "undotwo"):     # Hindsight off, moves, on, moves, the update (undotwo: off and on, then a second one), Ctrl+Z x 3
    old = set()
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=False)
    if way == "undo":
        bpy.ops.preferences.addon_disable(module=MOD)
    for nm in "TS":
        bpy.ops.mesh.primitive_uv_sphere_add()
        bpy.context.object.name = nm
        bpy.ops.ed.undo_push(message=nm)
    if way == "undo":
        bpy.ops.preferences.addon_enable(module=MOD)
    play()
    if "beta2" in " ".join(a):
        bpy.context.preferences.addons[MOD].preferences.record_scope = "EVERYTHING"
        bpy.ops.hindsight.record_everything(on=True)
        mod("runtime").commit_waiting = lambda: (time.sleep(.35), play())
    R("old", moves=[move(), move()])
    save(F)
    R("old", moves=[move()], op=update())
    ev()
    if way == "undotwo":
        R("one", moves=[move()])
        switch(False)
        bpy.data.objects["T"].location.x += 1
        bpy.context.view_layer.update()
        bpy.ops.ed.undo_push(message="off")
        switch(True)
        R("one", moves=[move()], op=update())
        save(F)
        ev()
    watch()
    R("new", moves=[move(), move()])
    old = set(steps())
    sv("save", old)
    for k in ((3, 4, 5) if way == "undotwo" else (4, 5, 5)):
        for _ in range(k):
            try:
                bpy.ops.ed.undo()
            except RuntimeError:
                R("no more undo")
                break
            play()
        R("Ctrl+Z x%d" % k, n=len(steps()), lost=len(old - set(steps())), text=idx(), x=[o.location.x for o in bpy.data.objects])
        if "S" in bpy.data.objects:
            R("go on", moves=[move(), move()])
        old |= set(steps())
        sv("save", old)
    reopen("reopen", old)
    if "S" in bpy.data.objects:
        work("on", old)
elif way in ("edit", "editnone"):
    def show(tag):
        ob = bpy.data.objects["S"]
        R(tag, steps=[(e.seq, e.kind, str(getattr(e, "label", ""))[:30]) for h in mod("runtime").reg().histories.values() for e in h.entries][4:],
          z=round(sum(v.co.z for v in ob.data.vertices) / len(ob.data.vertices), 3), loc=list(ob.location), scale=list(ob.scale))
    new(F, 4)
    bpy.context.view_layer.objects.active = bpy.data.objects["S"]
    bpy.ops.object.mode_set(mode="EDIT")
    play()
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.transform.translate(value=(0, 0, 1))
    play()
    show("in Edit Mode")
    if way == "edit":
        update()
        ev()
        show("updated")
    bpy.ops.transform.translate(value=(0, 0, 1))
    play()
    show("second drag")
    bpy.ops.object.mode_set(mode="OBJECT")
    play()
    show("out")
    for i in (1, 2):
        move()
        show("move %d" % i)
sys.stdout.flush()
os._exit(0)
