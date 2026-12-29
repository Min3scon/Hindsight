"""prof N: where the opening of N keyed objects spends its time. hide: what Blender tells when something is hidden, five ways."""
import os, sys
here = os.path.dirname(os.path.abspath(__file__)); __file__ = os.path.join(here, "kb2_open.py")
if sys.argv[1] == "prof":
    sys.argv[1:] = sys.argv[2:]; exec(open(__file__, encoding="utf8").read().split("def ticks():")[0])
    import cProfile, io, pstats
    bpy.ops.wm.open_mainfile(filepath=p)
    for _ in range(3): runtime._tick_once(); datarec.tick()
    pr = cProfile.Profile(); pr.enable(); bpy.ops.wm.open_mainfile(filepath=p); pr.disable()
    st = pstats.Stats(pr); rows = sorted(((v[3], v[2], v[0], k) for k, v in st.stats.items() if "hindsight" in k[0]), reverse=True)
    for ct, tt, n, k in [r for r in rows if "hand.py" in r[3][0] or r[0] > 0.25][:45]:
        print("RESULT PROF %s %s %s:%s %s total %.0f own %.0f calls %d" % (os.path.basename(os.environ["HS_T"]), bpy.app.version_string[:3], os.path.basename(k[0]), k[1], k[2], ct * 1000, tt * 1000, n))
else:
    exec(open(__file__, encoding="utf8").read().split("N = int(")[0])
    c = D.objects["Cube"]; col = D.collections.new("Out"); C.scene.collection.children.link(col); [x.objects.unlink(c) for x in list(c.users_collection)]; col.objects.link(c); m.timer(); told = []
    lc = lambda: C.view_layer.layer_collection.children["Out"]
    def hear(_s, dg): told.append(["%s:%s" % (type(u.id).__name__, u.id.name) for u in dg.updates])
    bpy.app.handlers.depsgraph_update_post.append(hear)
    for n, f in (("select", lambda v: c.select_set(v)), ("hide_viewport", lambda v: setattr(c, "hide_viewport", v)), ("eye", lambda v: c.hide_set(v)), ("exclude", lambda v: setattr(lc(), "exclude", v)), ("collection eye", lambda v: setattr(lc(), "hide_viewport", v)), ("collection off", lambda v: setattr(col, "hide_viewport", v)), ("frame", lambda v: C.scene.frame_set(8 + v))):
        for v in (True, False):
            told.clear(); f(v); C.view_layer.update(); e = c.evaluated_get(C.view_layer.depsgraph)
            print("RESULT HIDE", bpy.app.version_string[:3], n, v, told[:3], "visible", c.visible_get(), "evaluated", e.is_evaluated, "at", [round(x, 2) for x in c.location], flush=True)
            if n != "frame" and v: C.scene.frame_set(C.scene.frame_current + 1)
sys.stdout.flush(); os._exit(0)
