"""se11_redo.py both | TREE TESTFILE : Blender's undo and redo of a slider move that took a linked copy away (HS_W, then HS_BASE)"""
import os, subprocess, sys
if sys.argv[1] == "both":
    W, B = os.environ["HS_W"], os.environ["HS_BASE"]; got = []
    for t, e in ((W, "HS_ENG"), (B, "HS_BASE_ENG")):
        r = subprocess.run([sys.executable, os.path.abspath(__file__), t, W + "/tests/test_bl_deleted_while_back.py"], cwd=t, capture_output=True, text=True, errors="replace",
                           env=dict(os.environ, PYTHONPATH=os.pathsep.join([t, os.environ[e]])))
        got.append([l for l in r.stdout.splitlines() if l.startswith("R ")]); print("RESULT", [l for l in r.stdout.splitlines() if l.startswith("loaded")], len(got[-1]), r.stderr[-200:] if not got[-1] else "")
    for a, b in zip(*got): print("RESULT", "SAME" if a == b else "DIFF", a[:260], "" if a == b else "| base " + b[:260])
    print("RESULT rows", len(got[0]), len(got[1])); sys.exit()
tree, f = sys.argv[1:]; sys.path.insert(0, tree)
import hindsight; print("loaded", hindsight.__file__)
s = open(f, encoding="utf-8").read().split('if __name__ == "__main__":')[0]
s = "\n".join(l for l in s.splitlines() if "sys.path.insert" not in l)
s = s.replace('            elif a == "undo":', '''            elif a == "link": by_hand(a, link)
            elif a == "ystroke": by_hand(a, ystroke)
            elif a == "undo":''')
s = s.replace('        by_hand("new", lambda: new("A"))', '''        def link():
            bpy.ops.object.duplicate(linked=True); bpy.context.object.name = "Y"

        def ystroke():
            for v in list(bpy.data.objects["Y"].data.vertices)[12:16]:
                v.co.y = 7
            bpy.data.objects["Y"].data.update(); bpy.data.objects["Y"].update_tag()

        by_hand("new", lambda: new("A"))''')
s = s.replace("seen.append(_ys())", "seen.append((_ys(), (y := bpy.data.objects.get('Y')) and [round(v.co.y, 3) for v in y.data.vertices]))")
s = s.replace("        seen = []\n        for g in", "        steps[:] = sorted((h.target if hasattr(h, 'target') else '') and '' or '%d/%d' % (h.cursor, len(h.entries)) for h in runtime.reg().histories.values())\n        seen = []\n        for g in")
g = {"steps": [], "__name__": "x", "__file__": f}; exec(compile(s, "t", "exec"), g)
import zlib
short = lambda v: "-" if v is None else "%04x" % (zlib.crc32(repr(v).encode()) & 0xffff)
for acts in (["stroke", "link", 1, "undo", "redo"], ["stroke", "link", 3, "undo", "redo"], ["stroke", "link", 2, "undo", "redo", "undo"], ["stroke", "link", "ystroke", 1, "undo", "redo"],
             ["stroke", "link", "ystroke", 3, "undo", "redo"], ["link", "stroke", 1, "undo", "redo", "undo", "redo"], ["stroke", "link", "ystroke", 4, 2, "undo", "undo", "redo", "redo"]):
    try:
        (held, want, at), seen, _, _ = g["_undone"](acts)
        print("R", ",".join(map(str, acts)), "at", at, "held right", held == want, "steps", *g["steps"], "seen", *("/".join(map(short, x)) for x in seen), flush=True)
    except Exception as e: print("R", ",".join(map(str, acts)), "ERROR", type(e).__name__, str(e)[:120], flush=True)
os._exit(0)
