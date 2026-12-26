"""gpc4_trace.py: the pointer test's three walks, each in turn, printing WHICH steps differ and when; python gpc4_trace.py [0,1,2]"""
import os, sys
W = os.environ["HS_W"]; sys.path[:0] = [W, os.environ["HS_ENG"]]
import bpy, hindsight
print("RESULT product", hindsight.__file__, bpy.app.version_string, flush=True)
from tests import test_bl_convert_kinds as T
from hindsight.bl import runtime, datarec
from hindsight.core import globaltl
C, D = bpy.context, bpy.data


def full():
    hs = runtime.reg().histories; out = []
    for g in runtime._groups(runtime._visible_uids()):
        for x in g:
            e = hs[x[1]].entries[x[2]]
            ob = runtime.idmap.find(x[1]) if hasattr(runtime, "idmap") else None
            out.append((str(x[1])[:8], x[2], str(e.meta.get("label")), str(e.meta.get("t"))))
    return out


def changes(q):
    h = runtime.reg().histories
    for uid in h:
        if str(uid)[:8] == q[0]:
            e = h[uid].entries[q[1]]
            return {k: str(getattr(e, k))[:260] for k in ("data", "changes", "delta", "payload") if getattr(e, k, None) is not None} or str({k: str(v)[:200] for k, v in vars(e).items()} if hasattr(e, "__dict__") else dir(e))[:500]


def sel(w):
    t = D.objects.get("Thing"); a = C.view_layer.objects.active
    if ON[0]: print("RESULT    sel", w, t and (t.type, t.select_get(), len(t.users_collection)), "active", a and a.name, "| Twin", (x := D.objects.get("Twin")) and (x.type, x.data.name, x.data.users), flush=True)


ON = [False]
from hindsight.bl import adapters
def wrap(m, n):
    f = getattr(m, n)
    def g(*a, **k):
        w = f"{n} {[getattr(x, 'name', x if isinstance(x, (str, bool)) else type(x).__name__) for x in a]}"[:150]; sel("before " + w); r = f(*a, **k); sel("after " + w); return r
    setattr(m, n, g)
wrap(datarec, "write"); wrap(adapters, "with_data") if hasattr(adapters, "with_data") else None; wrap(datarec, "let_drivers_run"); wrap(datarec, "push_undo"); wrap(runtime, "_after_mesh_write")


def walk(add, target, more=None):
    T.H.fresh(); T.L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True)
    T.tick(); T.L.tick_like("Start"); T.tick(); seen = {}
    def act(label, run):
        run(); T.tick(); T.L.tick_like(label); T.tick()
        seen[globaltl.global_length(runtime.reg(), runtime._visible_uids())] = T.look()
    def named(): add(); C.object.name = "Thing"
    def child(): bpy.ops.object.empty_add(); C.object.name = "Child"; C.object.parent = D.objects["Thing"]
    def convert():
        for o in C.scene.objects: o.select_set(o.name == "Thing")
        C.view_layer.objects.active = D.objects["Thing"]
        print("RESULT convert", bpy.ops.object.convert(target=target), D.objects["Thing"].type, C.object and C.object.name, flush=True); C.object.name = "Thing"
    act("Add", named); act("Child", child); act("Around", more); act("Convert", convert)
    act("Move", lambda: setattr(D.objects["Thing"].location, "x", 2.0))
    was, top = full(), max(seen)
    print("RESULT places", sorted(seen), "steps", len(was), flush=True)
    for q in was: print("RESULT   ", q, flush=True)
    for place in [*range(top - 1, min(seen) - 1, -1), *range(min(seen) + 1, top + 1), min(seen), top]:
        for when in ("goto", "commit"):
            ON[0] = when == "goto" and place in (3, 4)
            sel(f"PLACE {place} {when}")
            if when == "goto": runtime.global_goto(C, place); sel("jumped"); T.tick(); sel("ticked")
            else: datarec.commit(label="Change", uids=None, mesh=True, settled=True); T.tick()
            now = full(); gone = [q for q in was if q[2:] not in [p[2:] for p in now] or q[0] not in [p[0] for p in now]]; new = [q for q in now if q not in was]
            if now != was:
                print("RESULT", place, when, "GONE", gone, "NEW", [(q, changes(q)) for q in new][:3], "ORDER" if not gone and not new else "", flush=True); was = now
        t = D.objects.get("Thing"); a = C.view_layer.objects.active
        if t is None or not t.select_get() or a != t: print("RESULT", place, "select", t and t.select_get(), "active", a and a.name, "visible", t and t.visible_get(), "in layer", t and C.view_layer.objects.get("Thing") == t, flush=True)
        if place in seen and T.look() != seen[place]:
            l = T.look(); print("RESULT", place, "LOOK", [(k, seen[place].get(k), l.get(k)) for k in {**l, **seen[place]} if seen[place].get(k) != l.get(k)][:2], flush=True)


ALL = [(bpy.ops.curve.primitive_bezier_circle_add, "MESH"), (bpy.ops.object.text_add, "CURVE"), (bpy.ops.mesh.primitive_plane_add, "CURVE")]
for i in (sys.argv[1] if len(sys.argv) > 1 else "0,1,2").split(","):
    print("RESULT == walk", i, flush=True)
    try: walk(*ALL[int(i)], T.around)
    except Exception:
        import traceback; print("RESULT RAISED", traceback.format_exc()[-600:].replace("\n", " / "), flush=True)
print("RESULT ENDED", flush=True); sys.stdout.flush(); os._exit(0)
