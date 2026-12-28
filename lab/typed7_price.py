"""typed4_price.py TREE N_OBJECTS N_MATERIALS: first update, longest tick, when the active one's and the last one's change is a step"""
import importlib.util as u, os, sys, time
W, NO, NM = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); sys.argv = ["x"]
s = u.spec_from_file_location("gc", W + "/tests/test_bl_group_copied.py"); t = u.module_from_spec(s); s.loader.exec_module(t)
import hindsight; from hindsight.bl import datarec, runtime
D, C, O = t.D, t.C, t.O; pc = time.perf_counter
t.start(41); hid = D.collections.new("Hid"); C.scene.collection.children.link(hid); mesh = D.meshes.new("M"); mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)]); mats = []
for i in range(NM): m = D.materials.new("m%04d" % i); m.use_nodes = True; mats.append(m)
me = []
for i in range(NM): x = mesh.copy(); x.materials.append(mats[i]); me.append(x)
for i in range(NO): hid.objects.link(D.objects.new("h%05d" % i, me[i % NM]))
hid.hide_viewport = True; C.view_layer.update(); O.ed.undo_push(message="built"); t.look(); t.look()
print("RESULT", hindsight.__file__, NO, NM, flush=True)
def act(name, put, back=None):
    before = t.which(); put(); b = pc(); C.view_layer.update(); first = (pc() - b) * 1000; start = pc(); ticks = []; at = []; seen = before
    while pc() - start < 9:
        b = pc(); wait = runtime._timer() if hasattr(runtime, "_timer") else (runtime._tick_once(), datarec.tick(), .005)[2]; ticks.append((pc() - b) * 1000)
        if ticks[-1] > 1 or len(ticks) % 20 == 0:
            now = t.which()
            if now != seen: at.append((round(pc() - start, 2), len(now - seen), round(ticks[-1], 1))); seen = now
        if pc() - start > 1 and not getattr(datarec, "_ROUND", ()) and not datarec._DIRTY: break
        time.sleep(.005)
    top = sorted(ticks)[-4:]
    print("RESULT %s: first update %.1f ms; longest ticks %s of %d; steps (after s, how many, that tick ms) %s; gone %d; through after %.2f s" % (name, first, [round(x, 1) for x in top], len(ticks), at, len(before - seen), pc() - start), flush=True)
last = D.objects["h%05d" % (NO - 1)]
act("last object", lambda: last.location.__setitem__(0, 1.5))
act("last material", lambda: mats[-1].node_tree.nodes[0].inputs["Roughness"].__setattr__("default_value", .33))
act("300 at once", lambda: [setattr(D.objects["h%05d" % i].location, "y", 2.5) for i in range(min(NO, 300))])
def active(): D.objects["O"].hide_viewport = True
act("active hidden", active); act("the active one", lambda: D.objects["O"].location.__setitem__(2, 3.5))
import tempfile
idmap = datarec.idmap; C.preferences.edit.use_global_undo = True
def ms(name, f):
    b = pc(); r = f(); print("RESULT %s: %.0f ms" % (name, (pc() - b) * 1000), r, flush=True)
ms("jump back", lambda: runtime.goto(C, 0)); t.look(); ms("jump on", lambda: runtime.goto(C, 99)); t.look()
O.ed.undo_push(message="a")
for i in range(NO): D.objects["h%05d" % i].location.z = 7
C.view_layer.update(); O.ed.undo_push(message="typed"); D.objects["O"].location.y = 8; C.view_layer.update(); O.ed.undo_push(message="O")
print("RESULT marked before the undo", len(getattr(datarec, "_MARKED", ())), flush=True)
ms("Ctrl+Z", O.ed.undo); C.view_layer.update()
def lost():
    has = {m for h in runtime.reg().histories.values() if h.entries for m in h.members}; u = [idmap.uid_of(D.objects["h%05d" % i]) for i in range(NO)]
    print("RESULT of", NO, "typed: 7 now", sum(D.objects["h%05d" % i].location.z == 7 for i in range(NO)), "steps", sum(x in has for x in u), "still marked", sum(x in getattr(datarec, "_MARKED", ()) and x not in has for x in u), flush=True)
lost(); ms("save", lambda: O.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "a.blend"))); t.look(); lost()
os._exit(0)
