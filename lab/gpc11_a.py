"""gpc10_a.py CASE MODE [trace]: MODE own | glob | both, fresh start, tree GPC_T"""
import os, sys, traceback, uuid, itertools
T = os.environ["GPC_T"]; sys.path.insert(0, T); case, mode = sys.argv[1:3]; TRACE = "trace" in sys.argv
def out(*a): print("RESULT", *a, flush=True)
import bpy
import tests.harness as H, hindsight
from hindsight.core import globaltl, history
from hindsight.bl import datarec, runtime, idmap
from tests import t1_gate_lib as L
C, D, O = bpy.context, bpy.data, bpy.ops
_n = itertools.count(1)
class _U:
    def __init__(s): s.hex = "%016x" % next(_n) + "0" * 16
if "fixed" in sys.argv: uuid.uuid4 = _U
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def steps():
    hs = runtime.reg().histories
    return [(x[1][:6], hs[x[1]].entries[x[2]].meta.get("label"), hs[x[1]].entries[x[2]].meta.get("t")) for g in runtime._groups(runtime._visible_uids()) for x in g]
def ln(): return globaltl.global_length(runtime.reg(), runtime._visible_uids())
def sel(*n):
    if C.object and C.object.mode != "OBJECT": O.object.mode_set(mode="OBJECT")
    for o in C.scene.objects: o.select_set(o.name in n)
    C.view_layer.objects.active = D.objects[n[0]]
def conv(target): sel("Thing"); O.object.convert(target=target)
def add(fn): fn(); C.object.name = "Thing"
def vert(): sel("Thing"); D.objects["Thing"].data.vertices[0].co.x = 3.0; D.objects["Thing"].data.update()
def keys(): t = D.objects["Thing"]; t.shape_key_add(name="Basis"); k = t.shape_key_add(name="K"); k.data[0].co.x = 9; k.value = 0.7
def mods():
    t = D.objects["Thing"]; t.modifiers.new("Sub", "SUBSURF"); t.modifiers.new("Arr", "ARRAY").count = 3; g = t.vertex_groups.new(name="G"); g.add([0, 1], 0.5, "REPLACE"); m = t.modifiers.new("Arm", "ARMATURE"); m.vertex_group = "G"
circ = ("Add", lambda: add(O.curve.primitive_bezier_circle_add)); plane = ("Add", lambda: add(O.mesh.primitive_plane_add)); M = ("Convert", lambda: conv("MESH")); E = ("Edit", vert); B = ("Back", lambda: conv("CURVE"))
CASES = {"mcm": [plane, E, B, ("Again", lambda: conv("MESH"))], "round": [circ, M, E, B], "noedit": [circ, M, B], "keyed_mesh": [plane, ("Keys", keys), ("Mods", mods), M, E, B], "mesh_curve": [plane, E, B],
         "move": [circ, M, E, B, ("Move", lambda: setattr(D.objects["Thing"].location, "x", 2.0))]}
def shape():
    o = D.objects.get("Thing"); d = o and o.data
    if d is None: return None
    if d.id_type == "MESH": s = (len(d.vertices), len(d.edges), round(sum(abs(c) for v in d.vertices for c in v.co), 2))
    else: s = [(s.type, len(s.points), len(s.bezier_points), round(sum(abs(c) for x in s.bezier_points for c in x.co) + sum(abs(c) for x in s.points for c in x.co), 2)) for s in d.splines]
    return (d.bl_rna.identifier, d.name, s, idmap.uid_of(d)[:6], round(o.location.x, 2))
def hist(): o = D.objects["Thing"]; return runtime.reg().history_for(idmap.uid_of(o))
def hl(): h = hist(); return len(h.entries) if h is not None else 0
WALK = []
def sh(v): return repr(v)[:70]
if TRACE:
    orig = history.History.push
    def push(self, step):
        drop = self.entries[self.cursor:]
        r = [(x.adapter, p, sh(v[0]), sh(v[1])) for x in (step.records or ()) for p, v in x.changes.items()]
        st = [f.name for f in traceback.extract_stack()[-14:-1]]
        out("PUSH", self.uid[:6], getattr(step, "label", "?"), "kind", step.kind, "extra", sh({k: v for k, v in (step.extra or {}).items() if k != "_snapshots"}), "drops", [e.meta.get("label") for e in drop], "stack", ">".join(st))
        for x in r[:12]: out("   REC", *x)
        if not r: out("   MESHSTEP", [a for a in dir(step) if not a.startswith("_")][:25])
        return orig(self, step)
    history.History.push = push
    G = ("object", "data.geom")
    def geo(v): return "none" if not isinstance(v, dict) else f"{len(repr(v))}:{hash(repr(v)) % 9973}"
    ow, orm = datarec.write, datarec.remake_mesh
    def write(idb, st, data_keys, shape=False):
        if not WALK: return ow(idb, st, data_keys, shape)
        ks = {a: sorted(p) for a, p in data_keys.items()}; b = shape_()
        r = ow(idb, st, data_keys, shape)
        out("WRITE", str(ks)[:300], "| data", idmap.find(st.values.get(("rna", "data")) or "?"), "| state geom", geo(st.values.get(G)), "| real geom", geo(datarec.capture(r).get(G)), "|", b, "->", shape_())
        return r
    def shape_():
        try: return shape()
        except Exception as e: return str(e)[:40]
    def remake(h, v, *a): r = orm(h, v, *a); out("REMAKE", v[:6], idmap.find(v)); return r
    datarec.write, datarec.remake_mesh = write, remake
def main():
    out("FILE", hindsight.__file__, bpy.app.version_string)
    H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick(); O.ed.undo_push(message="Start"); low = ln(); seen = {}; own = {}
    for label, run in CASES[case]:
        run(); tick(); L.tick_like(label); tick(); O.ed.undo_push(message=label); seen[ln()] = shape(); own[hl()] = shape()
        if TRACE: out("DID", label, shape(), "own", hl(), "global", ln())
    was, top = steps(), ln(); bad = 0
    def chk(w, want):
        nonlocal bad, was
        now = steps(); g = [x[1] for x in was if x not in now]; m = [x[1] for x in now if x not in was]; s = shape()
        if g or m: out("BAD", w, "gone", g, "made", m); bad += 1; was = now
        if want is not None and (s is None) + (want is None) == 0 and s != want: out("BAD", w, "shape", s, "want", want); bad += 1
        if TRACE: out("AT", w, s)
    if mode in ("glob", "both", "globc"):
        for p in [*range(top - 1, low - 1, -1), *range(low + 1, top + 1), low, top, low + 1, top]:
            try: runtime.global_goto(C, p); tick()
            except Exception as e: out("BAD glob", p, type(e).__name__, str(e)[:100]); bad += 1
            if mode == "globc" or "force" in sys.argv: datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()
            chk(f"glob@{p}", seen.get(p))
    if mode in ("own", "both", "globc"):
        runtime.set_global(C, False); C.view_layer.objects.active = D.objects["Thing"]; n = len(hist().entries); out("OWN", n, [e.meta.get("label") for e in hist().entries], sorted(own))
        WALK.append(1)
        for p in [0, 1] if TRACE else [0, 1, 2, n - 1, 0, n, *range(n - 1, -1, -1), *range(1, n + 1)]:
            if p > len(hist().entries): continue
            try: runtime.goto(C, p); tick()
            except Exception as e:
                out("BAD own", p, type(e).__name__, str(e)[:100], [f.name for f in traceback.extract_tb(e.__traceback__)][-3:]); bad += 1
            chk(f"own@{p}", own.get(p))
    out("SUM", case, mode, "bad", bad)
try: main()
except Exception: out("ENDED BADLY", traceback.format_exc().strip().splitlines()[-1], traceback.extract_tb(sys.exc_info()[2])[-1].lineno)
out("ENDED"); sys.stdout.flush(); os._exit(0)
