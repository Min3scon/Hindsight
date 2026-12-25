"""Who empties the light's kept record between the removal of its node driver and the value set by hand (no node tree in kept())."""
import sys, traceback
import tests.test_bl_driver_walk as W
from hindsight.bl import adapters
from hindsight.bl.adapters import settings, materials, drivers
import bpy
class T(dict):
    on = False
    def note(self, what):
        if T.on:
            print("RESULT", T.on, what, " < ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_stack()[-6:-2])))
    def pop(self, k, *a):
        l = bpy.data.lights.get("Lamp")
        if l is not None and k == l.session_uid and k in self: self.note("pop")
        return dict.pop(self, k, *a)
    def clear(self):
        if self: self.note("clear")
        dict.clear(self)
c = T()
for m in (adapters, settings, materials): m._VAL_CACHE = c
settings.kept = lambda cache, k, *i: drivers.kept(cache, k, i[0])
for quiet in (False, True):
    W.scene(False)
    light = bpy.data.lights.new("Lamp", "POINT"); light.use_nodes = True
    nt, path = light.node_tree, 'nodes["Emission"].inputs[1].default_value'
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("Lamp", light))
    W.do("Light", lambda: None)
    def add():
        nt.driver_add(path).driver.expression = "0.375"; nt.update_tag()
    W.do("Add", add)
    T.on = "remove"; W.do("Remove", lambda: nt.driver_remove(path))
    T.on = "set"; n = W.total()
    W.do("By hand", lambda: exec(f"x.{path} = 0.5", {"x": nt}))
    T.on = False; print("RESULT steps for the value", W.total() - n)
    break
