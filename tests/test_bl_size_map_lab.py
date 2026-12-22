"""Lab (#17, size map): records real small steps through real operators and measures them with bench/lab/size_map.py."""
import os, sys; ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."); sys.path.insert(0, ROOT)
import pickle, random, traceback
import bpy
import tests.harness as H
from tests import t1_gate_lib as L, t1_ops as T
from hindsight.bl import datarec, prefs, runtime
from hindsight.core import journal, step as S

OUT = os.path.join(ROOT, "ci-out"); os.makedirs(OUT, exist_ok=True)
sizes = []
_append = journal.Journal.append
def append(self, rtype, header, payload=b""):
    n = _append(self, rtype, header, payload); sizes.append((rtype, n)); return n
journal.Journal.append = append


def test_size_map():
    H.fresh(); T.build_scene(); C = bpy.context; rnd = random.Random(7); f = lambda s: rnd.gauss(0, s)
    for n in ("A", "B", "C"): bpy.data.objects[n].modifiers.new("Bevel", "BEVEL")
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for o in list(C.scene.objects): datarec.set_tracked(o, True)
    datarec.set_tracked(C.scene, True); L.tick_like("baseline")
    steps = []; made = []; seen = L.max_seq(); pick = lambda: rnd.choice(("A", "B", "C", "Pivot"))
    def prop(): bpy.data.objects[rnd.choice("ABC")].modifiers["Bevel"].width = abs(f(0.1)); C.view_layer.update()
    def dup(): T.duplicate("A").run(); made.append(C.active_object.name)
    ops = {"move": lambda: T.translate(pick(), (f(1), f(1), f(1))).run(), "move1axis": lambda: T.translate(pick(), (f(1), 0, 0)).run(),
           "rotate": lambda: T.rotate(pick(), f(1)).run(), "scale": lambda: T.resize(pick(), 1 + abs(f(0.1))).run(), "prop": prop,
           "add": lambda: T.add_primitive("cube", (f(1), f(1), 0)).run(), "duplicate": dup, "delete": lambda: made and T.delete([made.pop()]).run()}
    for name, op in ops.items():
        for i in range(20 if name in ("add", "duplicate", "delete") else 300):
            try: op()
            except Exception:
                if i == 0: traceback.print_exc()
                break
            del sizes[:]; L.tick_like(name)
            for uid, h in runtime.reg().histories.items():
                for e in h.entries:
                    if e.seq > seen:
                        st = e.load(); steps.append(dict(k=name, uid=uid, quick=bytes(S.step_to_bytes(st, "auto", 0)), strong=bytes(S.step_to_bytes(st, "auto", 1, True)), meta=dict(e.meta), journal=sum(n or 0 for _, n in sizes)))
            seen = max(seen, L.max_seq())
    print("captured", len(steps)); pickle.dump({"steps": steps}, open(os.path.join(OUT, "size_map.pkl"), "wb"))
    from bench.lab import size_map
    size_map.main(os.path.join(OUT, "size_map.pkl"), os.path.join(OUT, "size_map.txt"), [1000, 100000, 1000000])


H.run(test_size_map); H.finish()
