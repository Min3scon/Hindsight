"""Two names for one value: a setting is changed, which others of the same blocks change, and the other way round."""
import os
T = os.environ["HS_W"] + "/tests/test_bl_every_setting.py"
src = open(T).read().split("\nfor g in os.environ")[0]
g = {"__file__": T, "__name__": "probe"}
exec(compile(src, T, "exec"), g)
val, others, put, settle, H, D = (g[k] for k in "val others put settle H D".split())
seen = set()
def ptr(get, path):
    try: return get(path).as_pointer()
    except Exception: return None
for group, makers in g["GROUPS"].items():
    if group == "fluid": continue
    H.fresh(register=False)
    for make in makers:
        made = [g["way"](*x) for x in make()]
        settle()
        al = [(n, get, p, i) for get in made for n, p, i in g["walk"](get)]
        same = {}
        for n, get, p, i in al: same.setdefault((ptr(get, p), i), set()).add(n)
        for k, v in same.items():
            if len(v) > 1 and str(sorted(v)) not in seen:
                seen.add(str(sorted(v))); print("RESULT place", *sorted(v))
        def read():
            out = []
            for n, get, p, i in al:
                try: out.append(val(get(p), i))
                except Exception: out.append("gone")
            return out
        hit = {}
        for j, (n, get, p, i) in enumerate(al):
            a, old = val(get(p), i), getattr(get(p), i)
            old = old if isinstance(old, g["T"].ID) else a
            b = read()
            for w in others(get(p), i)[:4]:
                if put(get(p), i, w):
                    settle()
                    c = read()
                    if c[j] != b[j]:
                        hit.setdefault(n, set()).update(al[x][0] for x in range(len(al)) if c[x] != b[x] and al[x][0] != n)
                    try: put(get(p), i, old)
                    except Exception: pass
                    settle()
        for n in hit:
            for m in hit[n]:
                if n < m and n in hit.get(m, ()) and (n, m) not in seen:
                    seen.add((n, m)); print("RESULT twice", n, m)
print("RESULT end"); import sys; sys.stdout.flush(); os._exit(0)
