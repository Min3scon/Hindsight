"""The three reds as a person's acts. HS_T: the tree asked."""
import contextlib, importlib.util, os, sys, tempfile, time
sys.path.insert(0, os.environ["HS_T"])
import hindsight, bpy
from hindsight.bl import datarec, idmap, runtime
def load(n):
    s = importlib.util.spec_from_file_location(n, os.environ["HS_W"] + "/tests/" + n + ".py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
m = load("test_bl_keyed_by_hand"); C, D = bpy.context, bpy.data
say = lambda *a: print("RESULT", bpy.app.version_string[:3], *a)
say("TREE", hindsight.__file__.replace(chr(92), "/").split("/hindsight/")[0][-12:])
labels = lambda k: [s[1] for s in m.steps()[k:]]
def wait(sec):
    t = time.time()
    while time.time() - t < sec: runtime._tick_once(); datarec.tick(); time.sleep(0.02)
for keyed in (True, False):
    for typed in (True, False):
        for push in (True, False):
            idb, path, hand = m.ready()
            if not keyed: idb().animation_data_clear(); m.timer()
            col = D.collections.new("Out"); C.scene.collection.children.link(col); ob = idb()
            for c in list(ob.users_collection): c.objects.unlink(ob)
            col.objects.link(ob); m.timer(); m.frame(9); datarec._RECENT.clear()
            if typed: m.put(idb, path, hand)
            wait(0.4); datarec._RECENT.clear(); n = len(m.steps()); lay = C.view_layer.layer_collection.children["Out"]
            lay.exclude = True
            if push: C.view_layer.update(); bpy.ops.ed.undo_push(message="Exclude")
            m.timer(); a = labels(n); m.frame(10); b = labels(n); wait(1.0); c = labels(n)
            lay = C.view_layer.layer_collection.children["Out"]; lay.exclude = False; C.view_layer.update(); wait(0.5)
            say("a keyed", keyed, "typed", typed, "push", push, "| out:", a, "frame:", b, "1 s:", c, "| in:", labels(n)[len(c):])
idb, path, hand = m.ready(index=0); m.frame(1); n0 = len(m.steps())
m.put(idb, path, (idb().location.x, 2.5, 0.0)); n = len(m.steps()); m.frame(21); out = [n - n0, m.at(idb, path)]
for p in (n - 1, n): runtime.goto(C, p); m.timer(); out.append(m.at(idb, path))
say("b partly", out, "steps", len(m.steps()) - n)
idb().location.x = 4.0; C.view_layer.update(); runtime.goto(C, n - 1); m.timer(); k = labels(n)
say("b typed, jump at once: new steps", k, "now", m.at(idb, path), end=" "); runtime.goto(C, len(m.steps())); m.timer(); print("last", m.at(idb, path))
idb, path, hand = m.ready(); act = idb().animation_data.action
from hindsight.bl import adapters
for f in adapters._fcurves(act, getattr(idb().animation_data, "action_slot", None)): f.mute = True
m.timer(); n = len(m.steps()); m.frame(9); x = m.at(idb, path); m.put(idb, path, hand); k = len(m.steps()); r = []
for p in (n, k): runtime.goto(C, p); m.timer(); r.append(m.at(idb, path))
say("b muted", len(m.steps()) - n, "before", x, "places", r)
d = load("test_bl_driver_back"); s = d.Session("modifier", False); d.keyed(s); s.walk(); say("c first", s.wrong); s.wrong.clear(); real = datarec.let_drivers_run
def told():
    w = lambda: round(d.A().modifiers["Bevel"].width, 3); u = idmap.uid_of(d.A()); a = w(); h = {k: v for k, v in getattr(datarec, "_HELD", {}).get(u, {}).items()}
    real(); st = datarec._state(u).values; say("c jump", s.at(), "width", a, "->", w(), "held", h, "after", getattr(datarec, "_HELD", {}).get(u), "recorded", [(k, str(v)[:60]) for k, v in st.items() if "width" in repr(v) or "Bevel" in str(k)][:2])
s.reopen(4); datarec.let_drivers_run = told; s.look(3, "opened, "); s.look(4); s.look(3, "again, "); datarec.let_drivers_run = real; say("c", s.places.get(3), s.wrong)
sys.stdout.flush(); os._exit(0)
