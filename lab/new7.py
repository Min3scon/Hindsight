"""new7.py ROOT NAME: eight more sessions; a line per object: which seen state every place shows ("?" = nobody saw it)."""
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, "cases.py")).read().split("\nALL = ")[0]
exec(compile(src, "cases.py", "exec"))
from hindsight.bl import idmap
def z(k): P.ctrl(k); print("   after", k, ob().mode, SEEN.index(look()) if look() in SEEN else "?", "steps", len(runtime.history_of(ob()).entries), "cursor", runtime.history_of(ob()).cursor)
def ed(d):
    bm = bmesh.from_edit_mesh(ob().data); bm.verts.ensure_lookup_table(); bm.verts[7].co.x += d; bmesh.update_edit_mesh(ob().data); P.push("edit")
def e_undo():
    start(); off(); swap(); mode("EDIT"); ed(1); ed(2); z("z"); ed(5); mode("OBJECT"); see(); mode("SCULPT"); stroke(80); mode("OBJECT"); on()
def e_undo_all():
    start(); off(); swap(); mode("EDIT"); ed(1); z("z"); ed(5); mode("OBJECT"); see(); on()
def redo_across():
    start(); off(); swap(); mode("SCULPT"); stroke(80); z("zzz"); z("yyy")
    if ob().mode != "SCULPT": mode("SCULPT")
    stroke(82); mode("OBJECT"); on()
def old_by_hand():
    start(); off(); old = ob().data; old.use_fake_user = True; swap(); mode("SCULPT"); stroke(80); mode("OBJECT")
    ob().data = old; C.view_layer.update(); P.push("mesh back"); see(); mode("SCULPT"); stroke(82); mode("OBJECT"); on()
def two_global():
    start(); o = H.make_mesh(300, name="B", location=(3, 0, 0)); datarec.set_tracked(o, True); P.push("B")
    C.view_layer.objects.active = ob(); C.scene.hindsight.use_global = True
    off(); swap(); mode("SCULPT"); stroke(80); mode("OBJECT")
    C.view_layer.objects.active = o; H.enter(o, "SCULPT"); P.push("mode"); runtime._tick_once()
    H.fake_stroke(o, 5, n=60); o.data.update(); P.push("strokeB"); runtime.commit(o); H.enter(o, "OBJECT"); P.push("mode"); runtime._tick_once()
    z("zzzzzzz"); C.view_layer.objects.active = ob()
    if ob().mode != "SCULPT": mode("SCULPT")
    stroke(82); mode("OBJECT"); on(); C.scene.hindsight.use_global = False
    print("   B steps", [e.meta.get("label") for e in runtime.history_of(bpy.data.objects["B"]).entries])
def undo_save_slide():
    start(); off(); swap(); mode("SCULPT"); stroke(80); z("zzz"); P.save(); runtime._tick_once()
    n = len(runtime.history_of(ob()).entries); runtime.goto(C, 2); runtime._tick_once(); runtime.goto(C, n); runtime._tick_once()
    if ob().mode != "SCULPT": mode("SCULPT")
    see(); stroke(82); mode("OBJECT"); on()
def save_open():
    start(); off(); swap(); P.save(); P.reopen() ; C.view_layer.objects.active = ob(); P.push("open"); mode("SCULPT"); stroke(80); z("z"); stroke(82); mode("OBJECT"); on()
def pairs(names):
    """every object of names has an id and a history of its own, and its places show only its own shapes"""
    ids = [idmap.uid_of(bpy.data.objects[n]) for n in names]; ms = [idmap.uid_of(bpy.data.objects[n].data) for n in names]
    print("DIAG", sys.argv[2], "| own object ids", len(set(ids)) == len(ids), "| own mesh ids", len(set(ms)) == len(ms))
    for n in names:
        o = bpy.data.objects[n]; h = runtime.history_of(o)
        if h is None: print("DIAG", sys.argv[2], n, "no history"); continue
        C.view_layer.objects.active = o; end = [tuple(v.co) for v in o.data.vertices]; rest = {m: [tuple(v.co) for v in bpy.data.objects[m].data.vertices] for m in names if m != n}
        k, mine = [], SH.get(n, []); theirs = [x for m in names if m != n for x in SH.get(m, [])[1:]]
        for p in range(len(h.entries) + 1):
            runtime.goto(C, p); w = shp(o); k.append(mine.index(w) if w in mine else "OTHER'S" if w in theirs else "-")
        same = [tuple(v.co) for v in o.data.vertices] == end
        print("DIAG", sys.argv[2], n, "| own shapes seen", len(mine), "| shape per place", k, "| last right" if same else "| LAST WRONG", "| others untouched",
              all([tuple(v.co) for v in bpy.data.objects[m].data.vertices] == c for m, c in rest.items()), [e.meta.get("label") for e in h.entries], flush=True)
SH = {}
def shp(o): return hashlib.sha1(repr([tuple(round(c, 4) for c in v.co) for v in o.data.vertices]).encode()).hexdigest()[:8]
def bump(o, d):
    n = o.name; SH.setdefault(n, [shp(o)]); C.view_layer.objects.active = o; H.enter(o, "SCULPT"); P.push("mode"); runtime._tick_once()
    H.fake_stroke(o, d, n=60); o.data.update(); P.push("stroke"); runtime.commit(o); SH[n].append(shp(o)); H.enter(o, "OBJECT"); P.push("mode"); runtime._tick_once()
def dup(keys, off_first):
    start()
    if off_first: off()
    bpy.ops.object.select_all(action="DESELECT"); ob().select_set(True); bpy.ops.object.duplicate(); P.push("Duplicate"); runtime._tick_once()
    c = C.view_layer.objects.active; n = c.name; c.location.x += 4; P.push("move"); runtime._tick_once()
    P.ctrl(keys); runtime._tick_once(); print("   objects", sorted(bpy.data.objects.keys()))
    for i in (20, 30): bump(ob(), i); bump(bpy.data.objects[n], i + 100)
    if off_first: on()
    pairs([P.NAME, n])
def dup_on(): dup("z", False)
def dup_off(): dup("z", True)
def dup_redo(): dup("zzyy", False)
def append(off_first=False):
    start(); f = os.path.join(tempfile.mkdtemp(), "lib.blend"); bpy.data.libraries.write(f, {ob()}); P.push("lib")
    H.fresh(); prefs.FORCE["record_scope"], prefs.FORCE["record_kinds"] = "EVERYTHING", None; datarec.set_file_tracked(True); P.push("new")
    def one(m):
        was = set(bpy.data.objects.keys())
        with bpy.data.libraries.load(f, link=False) as (a, b): b.objects = [P.NAME]
        o = b.objects[0]; C.collection.objects.link(o); o.location.x += m; P.push("Append"); runtime._tick_once(); return (set(bpy.data.objects.keys()) - was).pop()
    x = one(0); C.view_layer.objects.active = bpy.data.objects[x]; y = one(4); P.ctrl("z"); runtime._tick_once(); print("   objects after ctrl+z", sorted(bpy.data.objects.keys()))
    y = one(8); C.view_layer.objects.active = bpy.data.objects[x]
    if off_first: off()
    P.push("a"); P.push("b"); P.ctrl("z"); runtime._tick_once()
    for i in (20, 30): bump(bpy.data.objects[x], i); bump(bpy.data.objects[y], i + 100)
    if off_first: on()
    pairs([x, y])
def append_on(): append()
def append_off(): append(True)
def run():
    f = globals()[sys.argv[2]]
    try:
        f()
        if not f.__name__.startswith(("dup", "append")): report(f.__name__)
    except Exception: print("DIAG", f.__name__, "RAISED", traceback.format_exc()[-500:], flush=True)
H.run(run); sys.stdout.flush(); os._exit(0)
