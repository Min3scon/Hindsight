"""rows: scenario own(0/1); the tree HS_TREE, helpers from HS_NEW. Prints what every place shows, from the end and from the start."""
import os, sys
tree = os.environ["HS_TREE"]; sys.path.insert(0, tree)
src = open(os.path.join(os.environ["HS_NEW"], "tests/test_bl_keyed_number.py"), encoding="utf-8").read()
src = src[:src.index("@both\n")].replace("from hindsight.bl.adapters import keyed\n", "")
g = {"__file__": os.path.join(tree, "tests", "x.py"), "__name__": "x"}
exec(compile(src, "helpers", "exec"), g)
import bpy, hindsight
from hindsight.bl import datarec, runtime
keyed = sys.modules.get("hindsight.bl.adapters.keyed")
C, D, PATH, done, steps, start, go, curve = bpy.context, bpy.data, g["PATH"], g["done"], g["steps"], g["start"], g["go"], g["curve"]
print("LOADED", hindsight.__file__, bpy.app.version_string)
TR = []
if keyed:
    real = keyed.own_numbers
    def own_numbers(vals, changes):
        before = {k[1][:14]: (keyed._number(a, "Value"), keyed._number(b, "Value")) if isinstance(a, dict) and isinstance(b, dict) and "tree" in b else "x" for k, (a, b) in changes.items()}
        real(vals, changes)
        after = {k[1][:14]: (keyed._number(a, "Value"), keyed._number(b, "Value")) for k, (a, b) in changes.items() if isinstance(a, dict) and isinstance(b, dict) and "tree" in b}
        if before: TR.append((before, after))
    keyed.own_numbers = own_numbers
def nt(): return D.materials["Paint"].node_tree
def val(): return round(nt().nodes["Value"].outputs[0].default_value, 3)
def put(v): nt().nodes["Value"].outputs[0].default_value = v
def both(v):
    def f(): put(v); nt().keyframe_insert(PATH, frame=C.scene.frame_current)
    return f
def move(): D.objects["Box"].location.x += 1
def rough(): next(n for n in nt().nodes if n.bl_idname == "ShaderNodeBsdfPrincipled").inputs["Roughness"].default_value += .1
def edit(): curve().keyframe_points[1].co.y = 0.2; curve().update()
def key(): nt().keyframe_insert(PATH, frame=C.scene.frame_current)
def undo_key(): nt().keyframe_delete(PATH, frame=C.scene.frame_current)
def reopen():
    import tempfile
    p = os.path.join(tempfile.mkdtemp(), "x.blend"); bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p)
    bpy.context.view_layer.update(); done(); print("REOPENED at", bpy.context.scene.frame_current, val(), len(steps()), flush=True)
def cv(F): return [abs(curve().evaluate(C.scene.frame_current) - val()) < .002, round(curve().evaluate(1), 3), round(curve().evaluate(F), 3)]
S = {
 "1key": [(10, both(.9)), (10, move)], "2typed1_key10": [(1, lambda: put(.7)), (10, both(.9)), (10, move)],
 "3typed10_key10": [(10, lambda: put(.7)), (10, both(.9)), (10, move)], "4rough": [(10, rough), (10, move)],
 "5typed1_key1": [(1, lambda: put(.7)), (1, both(.9)), (1, move)], "6key1": [(1, both(.9)), (1, move)],
 "7edit": [(10, edit), (10, move)], "8typed10_edit": [(10, lambda: put(.7)), (10, edit), (10, move)],
 "9rough1_key10": [(1, rough), (10, both(.9)), (10, move)], "10move_key10": [(1, move), (10, both(.9)), (10, move)],
 "11move10_key10": [(10, move), (10, both(.9)), (10, move)], "12twice": [(10, both(.9)), (10, both(.8)), (10, move)],
 "13two_frames": [(10, both(.9)), (5, both(.3)), (5, move)], "14typed10": [(10, lambda: put(.7)), (10, move)],
 "15typed_then_key": [(10, lambda: put(.7)), (10, key), (10, move)], "17typed10_save_key10": [(10, lambda: put(.7)), (10, lambda: (reopen(), both(.9)())), (10, move)],
 "16key_same": [(10, both(.461)), (10, move)],
}
for name, acts in S.items():
    for own in (False, True):
        try:
            start(own); TR.clear(); was = [val()]; made = []; F = acts[-1][0]; cs = [cv(F)]
            for f, a in acts:
                if f != C.scene.frame_current: C.scene.frame_set(f); done()
                last = val(); cs.append(cv(F)); b = steps(); a(); done("Value"); done(); made.append((len(steps() - b), len(b - steps())))
                was += [last, val()]; cs.append(cv(F))
            trace = list(TR); n = len(acts); all_ = steps(); r = []
            for back in (None, 1):
                if back: C.scene.frame_set(back); done()
                down, up = [], []
                for at in [-i for i in range(1, n + 1)]: go(at); done(); down.append(val())
                go(None); done(); end = val()
                go(-n); done()
                for at in [-i for i in range(n - 1, 0, -1)]: go(at); done(); up.append(val())
                r.append(("end", end, "down", down, "up", up, "kept" if steps() == all_ else "STEPS made %d cut %d" % (len(steps() - all_), len(all_ - steps()))))
            print("ROW", name, "own" if own else "glob", "@@" + repr((was, cs, made, r)), flush=True)
            if keyed and not own: print("TRACE", name, trace, flush=True)
        except Exception as e: print("ROW", name, own, "ERROR", repr(e)[:200], flush=True)
print("END acts", flush=True); sys.stdout.flush(); os._exit(0)
