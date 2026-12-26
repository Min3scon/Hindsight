"""e15_strict.py : 12 changes made right after a slider move (click, and a drag with its end): exactly ONE new step each, going back over it gives
the old value and forward the new one. RESULT lines = not so. SUM at the end."""
import collections, json, os
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ev12_silent.py")).read(); exec(src.split("SUM = ")[0])
def flag(get, put):
    def f(v=None):
        if v is None: return float(get())
        put()
    return f
NEW = {"hide object": flag(lambda: O().hide_get(), lambda: O().hide_set(True)), "link to a collection": flag(lambda: "O" in D.collections["Co"].objects, lambda: D.collections["Co"].objects.link(O())),
       "new unused material": flag(lambda: "Nw" in D.materials, lambda: setattr(D.materials.new("Nw"), "use_fake_user", True)), "remove a text": flag(lambda: "Keep" not in D.texts, lambda: D.texts.remove(D.texts["Keep"])),
       "rename a kept material": flag(lambda: "Kx" in D.materials, lambda: setattr(D.materials["Kept"], "name", "Kx"))}
CASES = {k: CH[k] for k in ("collection hidden", "custom property", "kept material", "text datablock", "material colour", "modifier number", "light power")} | {k: (f, 1.0) for k, f in NEW.items()}
assert len(CASES) == 12
import random, types, uuid
from hindsight.core import registry
def seeded(n):
    r = random.Random(n); registry.uuid = types.SimpleNamespace(uuid4=lambda: uuid.UUID(int=r.getrandbits(128), version=4))
def end(): return len(runtime._groups(runtime._visible_uids()))
def go(tl, h, k):
    if tl == "own": runtime._goto_history(h, k, True)
    else: runtime.goto(bpy.context, k)
    look()
SUM = collections.Counter()
for tl in sys.argv[1:]:
  for seed in range(1, 6):
    for where in ("one", "0"):
        for name, (f, v) in CASES.items():
            try:
                seeded(seed); setup(); bpy.context.scene.hindsight.use_global = tl != "own"
                for g in (move, kept, scene, text, unuse, move): act(g)
                if tl == "drag":
                    k = 0 if where == "0" else end() - 1; c = []; runtime.goto(bpy.context, k, final=False, compared=c); runtime.goto(bpy.context, k, final=True, compared=c or True)
                else: jump(tl, where)
                old, was = f(), steps(); f(v); look()
                for _ in range(3): act(nothing)
                new = steps() - was; r = f"{len(new)} steps"
                if len(new) == 1:
                    h = runtime.reg().histories[next(iter(new))[0]]; n = len(h.entries) if tl == "own" else end()
                    go(tl, h, n - 1); a = f(); go(tl, h, n); b = f(); r = "right" if a == old and b == v else f"back {a} forward {b}, not {old} {v}"
            except Exception as e: r = "ERR " + repr(e)[:150]
            SUM[tl, "right" if r == "right" else "not"] += 1
            if r != "right": print("RESULT", json.dumps([tl, where, name, seed, r]), flush=True)
print("SUM", {" ".join(k): v for k, v in sorted(SUM.items())}, flush=True); os._exit(0)
