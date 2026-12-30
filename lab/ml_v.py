# ml_v.py GLOB TRACK [swap|swapd]... : test_a_multires_sculpt_while_back_over_others in one setting, with what each Back was made from; then once more reading each place only once
import os, re, subprocess, sys, tempfile
W = os.environ["HS_W"]; glob, track, *sw = sys.argv[1:]; glob, track = bool(int(glob)), bool(int(track))


def edit(name, *pairs):
    f = W + "/" + name; t = open(f, encoding="utf-8").read()
    for x, y in pairs:
        assert t.count(x) == 1, (x[:80], t.count(x)); t = t.replace(x, y)
    open(f, "w", encoding="utf-8").write(t)


R, T = "hindsight/bl/runtime.py", "tests/test_bl_back_place.py"
if "swap" in sw: edit(R, ("for x, b in ((end, multires._BASE[m]), (snap, bases[m])))", "for x, b in ((snap, bases[m]), (end, multires._BASE[m])))"))
if "swapd" in sw: edit(R, ("            if end.counts != snap.counts or any(k in meshio.TOPO_KEYS", "            if bases[m]: differ = [(k, b, a) for k, a, b in differ]; end, snap = snap, end\n            if end.counts != snap.counts or any(k in meshio.TOPO_KEYS"))
edit(R, ("            if made := _back_steps(h, was, states, kept, bases, held):\n", '''            _mh = lambda a: multires.hash_of(multires.unpack(a)).hex()[:5] if a is not None else None
            _sd = lambda i: (h.entries[i].meta.get("kind"), *(_mh(x.arrays.get(multires.MR_KEY)) for x in (h.step(i).before, h.step(i).after) if x is not None)) if h.entries[i].meta.get("kind") == "TOPO" else h.entries[i].meta.get("kind")
            for m, st in states.items():
                if m in found: print("BK", "was", was, "end", h.cursor, found[m].mode[:3], "place", bases[m] and bases[m][0].hex()[:5], "BASE", m in multires._BASE and multires._BASE[m][0].hex()[:5], "light", _mh(st.light.get(multires.MR_KEY)), "steps", [_sd(i) for i in range(h.cursor)], flush=True)
            _at = len(h.entries)
            made = _back_steps(h, was, states, kept, bases, held)
            print("BK   made", made, [(_sd(i), [d.key for d in h.step(i).deltas or ()][:4]) for i in range(_at, len(h.entries))], flush=True)
            if made:
'''))
edit(T, ("for glob, track in ((False, True), (True, True), (False, False), (True, False)):", "WANT = {}\n    for glob, track, QUIET in ((%s, %s, False), (%s, %s, True)):" % (glob, track, glob, track)),
     ("shown.append(seen(ob))\n", "shown.append(WANT[last][len(shown)] if QUIET else seen(ob))\n"),
     ("                if info()[0] - base != p or seen(ob) != shown[p]:", "                if QUIET: return\n                if info()[0] - base != p or seen(ob) != shown[p]:"),
     ("            n, was = len(shown) - 1, steps()\n", '''            n, was = len(shown) - 1, steps()
            print("ROW", tag, "quiet" if QUIET else "reads", n, "bad so far", len(bad), flush=True)
            if QUIET:
                for p in (*range(n, -1, -1), *range(n + 1)):
                    runtime.goto(C, base + p, final=True); tick(); mode = ob.mode[:3]; x = seen(ob)
                    if x != shown[p]: print("ROW   quiet place", p, mode, "shows", [q for q, y in enumerate(shown) if y == x], flush=True); bad.append(p)
                continue
            WANT[last] = shown
'''))
f = W + "/" + T; t = open(f, encoding="utf-8").read()
open(f, "w", encoding="utf-8").write(re.sub(r"(?m)^H\.run\((?!test_a_multires_sculpt_while_back_over_others\)).*\n", "", t))
e = dict(os.environ, PYTHONPATH=W + os.pathsep + os.environ["HS_ENG"], BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
r = subprocess.run([sys.executable, f], env=e, cwd=W, capture_output=True, text=True, errors="replace", timeout=900)
L = (r.stdout + r.stderr).splitlines()
print("ML V", glob, track, sw, "rc", r.returncode)
for i, l in enumerate(L):
    if l.startswith(("BK", "ROW")): print("ML", l[:420])
    if l.startswith("BAD"): print("\n".join("ML " + x[:230] for x in L[i:i + 13]))
if not any(l.startswith("BAD") for l in L): print("\n".join("ML . " + x[:220] for x in L[-12:]))
sys.exit(r.returncode)
