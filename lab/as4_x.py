"""h965_x.py make | open: files written here (5.3) with the slider at every place, ended by a kill with an unsaved change; opened on another version, walked in Global, the own history and by the bar."""
import json, os, sys, tempfile
MODE = "make" if "make" in sys.argv else "open"
sys.argv = [sys.argv[0], "nothing"]
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(HERE + "/h965_att2.py", encoding="utf-8").read().split("\nH.fresh()\nD.node_groups.new")[0]
__file__ = HERE + "/h965_att2.py"
exec(compile(src, __file__, "exec"))
from tests.test_bl_evening_rest import bar
X = os.environ["AS_X"] + "/x_%s_%d"
os.makedirs(os.environ["AS_X"], exist_ok=True)
WHAT = ("remove", "altd", "samepack2", "override")
if V5:
    def over():
        with D.libraries.load(LIB, link=True) as (s, d):
            d.objects = ["LO"]
        C.scene.collection.objects.link(d.objects[0])
        o = d.objects[0].override_create(remap_local_usages=True)
    CASES["samepack2"] = [link(LIB, "A", link=True, pack=True), link(LIB2, "B", link=True, pack=True), mv("A"), off("A"), off("B"), mv("B")]
    CASES["override"] = [over, auto("A"), mv("A"), off("A"), mv("A")]
    if MODE == "make":          # (in the library: an object to override)
        H.fresh()
        D.node_groups.new("G", "GeometryNodeTree").use_fake_user = True
        D.objects.new("LO", D.meshes.new("LO")).use_fake_user = True
        O.wm.save_as_mainfile(filepath=LIB); O.wm.save_as_mainfile(filepath=LIB2)
seen_h = lambda w, st: {n: [bool(m[1]) for m in v[2]] for n, v in st.items() if n[:2] != "LO"}
if MODE == "make":
    for w in WHAT:
        for i in range(7):
            begin()
            seen = {count(): state()}
            for f in CASES[w]:
                act(f); seen[count()] = state()
            P = sorted(seen)
            if i >= len(P):
                break
            goto("global", P[i])
            O.wm.save_as_mainfile(filepath=X % (w, i) + ".blend")
            json.dump([sorted(map(list, which()), key=str), [[k, seen_h(w, seen[k])] for k in P]], open(X % (w, i) + ".json", "w"))
    act(mv("B"))
    print("RESULT made", len(os.listdir(os.environ["AS_X"])), flush=True)
    os._exit(9)
H.fresh()
for w in WHAT:
    for i in range(7):
        if not os.path.exists(X % (w, i) + ".json"):
            continue
        was, P = json.load(open(X % (w, i) + ".json"))
        r = []
        try:
            O.wm.open_mainfile(filepath=X % (w, i) + ".blend")
            prefs.FORCE["record_scope"] = "EVERYTHING"
            look()
            same = lambda: sorted(map(list, which()), key=str) == was
            r.append(("open", same()))
            for k, st in P[::-1] + P:
                goto("global", k)
                r.append((k, same(), seen_h(w, state()) == st))
            n = P[-1][0]
            bar([n, 0, n // 2, n]); look(); r.append(("bar", same()))
            C.scene.hindsight.use_global = False
            sel("A"); look()
            for k in (0, 1, 99):
                goto("own", k); r.append(("own", k, same()))
        except Exception as e:
            r.append(("ERROR", False, repr(e)[:200]))
        print("RESULT", w, "saved at", i, "OK" if all(x is not False for t in r for x in t) else [t for t in r if False in t][:4], flush=True)
os._exit(0)
