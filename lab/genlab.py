"""gen6.py new FIRST COUNT: swap-off4/gen.py, but place 0 is learned before the first step (it was learned from whatever
mesh was on screen the first time the slider stood at 0). Extra lines: LK a wrong look, RF a refusal and what was told"""
import os, sys
s = open(os.path.dirname(os.path.abspath(__file__)) + "/gen.py", encoding="utf-8").read()
s = s.replace("os.path.dirname(os.path.abspath(__file__))", repr(os.path.dirname(os.path.abspath(__file__))))
def put(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)
put("    on, n = True, 60\n", '''    on, n = True, 60
    d.truth[(NAME, 0)] = d.look(NAME)
    since[:] = []
''')
put("        done.append(op)\n", "        done.append(op)\n        since.append(op)\n")
put("OPS = [", '''told, since = [], []
tell_ = runtime.tell
def tell(t, *a, **k):
    told.append(t)
    return tell_(t, *a, **k)
runtime.tell = tell
OPS = [''')
put("    runtime.goto(C, p, True)\n", "    told[:] = []\n    runtime.goto(C, p, True)\n")
put("""    elif h.cursor != p:
""", '''    elif h.cursor != p:
        ob = bpy.data.objects[NAME]
        u = idmap.uid_of(ob)
        k = max((j for j, o in enumerate(since) if o in ("mesh", "copy", "undo")), default=-1)
        print("RF", seed_[0], i, end, "to", p, "stays", h.cursor, "unrecorded", datarec.mesh_unrecorded(u), "off", u not in runtime.reg().everything,
              "last", since[k] if k >= 0 else "-", "stroke since", "stroke" in since[k + 1:], "|", (told or ["NOTHING TOLD"])[-1][:150], flush=True)
''')
put("    if seen is not None and d.look(NAME) != seen:\n", '''    if seen is not None and d.look(NAME) != seen:
        print("LK", seed_[0], i, end, "to", p, "at", h.cursor, "of", len(h.entries), bpy.data.objects[NAME].data.name, "waiting", waiting, "refused", h.cursor != p, flush=True)
''')
put("    r = random.Random(seed)\n", "    r = random.Random(seed)\n    seed_[:] = [seed]\n")
put("def seqs(d):", "seed_ = [0]\nfrom hindsight.bl import idmap\ndef seqs(d):")
exec(compile(s, "gen", "exec"))
