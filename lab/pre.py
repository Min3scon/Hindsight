"""pre.py: the front half of att2.py (scenario made, record read), run in the caller's globals. extra = {name: function} for own scenarios.
TL = the evening, moment by moment: (what was done, {object: (place, parent, shape)})."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
A = os.path.join(HERE, "att2.py")
SRC = open(A, encoding="utf-8").read()
MORE = '''
TL = []; REC = [1]
def parts():
    bpy.context.view_layer.update(); dg = bpy.context.evaluated_depsgraph_get(); out = {}
    for o in bpy.context.scene.objects:
        m = o.evaluated_get(dg).matrix_world
        sh = hashlib.md5(repr([[round(x, 3) + 0.0 for x in v.co] for v in o.data.vertices]).encode()).hexdigest()[:4] if o.type == "MESH" else "-"
        out[o.name] = (tuple(round(x, 2) + 0.0 for r in m for x in r[:4])[3:12:4] if m.to_3x3().is_orthogonal else tuple(round(x, 2) + 0.0 for r in m for x in r), o.parent.name if o.parent else "-", sh)
    return out
def mark():
    if REC[0]: TL.append((log[-1] if log else "", parts()))
'''
def load(g, sc, who, extra=None, end="C = {k: []"):
    sys.argv = [A, "one", sc, who]; s = SRC[:SRC.index(end)]
    s = s.replace("def mark():\n", MORE.lstrip()).replace("make(); jd =", "make(); REC[0] = 0; jd =")
    g["EXTRA"] = extra or {}
    s = s.replace('def make():\n    if sc == "ties"', 'def make():\n    if sc in EXTRA: EXTRA[sc](globals())\n    elif sc == "ties"')
    g["__file__"] = A; exec(compile(s, A, "exec"), g)
    s = SRC; exec(s[s.index("def var():"):s.index("V = list(var())")], g); g["V"] = dict(g["var"]())
def bad(b0, V, k):
    b = bytearray(b0)
    if k != "whole": b[V[k]] ^= 0x03 if k[0] != "p" else 0x41
    return bytes(b)

