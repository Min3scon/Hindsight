"""cmp.py VER SC,SC [v]: branch against base: fewer steps, places the session never had (world / against the parent), steps lost and not said"""
import glob, json, os, struct, sys
for sc in sys.argv[2].split(","):
    D = os.environ["HS_OUT"] + "/%s_%s/" % (sc, sys.argv[1]); m = json.load(open(D + "made.json")); X = {}
    for w in ("new", "old"):
        X[w] = {}
        for f in glob.glob(D + w + "*.json"): X[w].update(json.load(open(f)))
    n, o = X["new"], X["old"]; both = [k for k in n if k in o]
    less = [(k, x) for k in both if (x := sum(len(set(s) - set(n[k]["full"].get(u, ()))) for u, s in o[k]["full"].items()))]
    ok = {}
    for src in (m["seen"], m["walk"][0], n["whole"]["walk"][0]):
        for ob, ds in src.items(): ok.setdefault(ob, []).extend(ds)
    def odd(x, i): return [(k, ob) for k, r in x.items() for ob in r["walk"][0] if any(d[i] not in [z[i] for z in ok.get(ob, [])] for d in r["walk"][0][ob])]
    def unsaid(x):
        out = []
        for k, r in x.items():
            for u, s in x["whole"]["full"].items():
                if set(s) - set(r["full"].get(u, ())):
                    ns = m["names"].get(u) or x["whole"]["names"].get(u) or []
                    t = " ".join(r["n"])
                    if not (any("'%s'" % a in t for a in ns) or "some unsaved steps may be missing" in t or "can't be read" in t): out.append((k, ns, r["n"][:1]))
        return out
    tot = [sum(len(s) for k in both for s in x[k]["full"].values()) for x in (o, n)]
    print("RESULT", sc, "variants", len(n) - 1, len(o) - 1, "| fewer in", len(less), less[:4], "| odd world n/o", len(odd(n, 0)), len(odd(o, 0)), "local", len(odd(n, 1)), len(odd(o, 1)), odd(n, 1)[:3],
          "| failed moves n/o", sum(r["walk"][1] for r in n.values()), sum(r["walk"][1] for r in o.values()), "| unsaid n/o", len(unsaid(n)), len(unsaid(o)), unsaid(n)[:2], "| steps o/n", tot)

    raw, at, rec = open(D + "rec.hsj", "rb").read(), 0, []
    while at < len(raw):
        _m, _c, h, p = struct.unpack_from("<4sBIQ", raw, at); rec.append(json.loads(raw[at + 17:at + 17 + h] or b"{}")); at += 21 + h + p
    W0, G = n["whole"], {"parent": "AB", "reparent": "AB", "join": "AB", "separate": "AB", "shared": "CD"}.get(sc, "")
    who = lambda u: m["names"].get(u) or W0["names"].get(u) or []
    grp = lambda u: "tied" if (sc in ("join", "separate", "delete") and not who(u)) or any(x[0] in G for x in who(u)) else u
    lose, known = [], 0
    for k, r in n.items():
        if k == "whole" or not (u := rec[int(k.split()[1])].get("hist")): continue
        known += 1
        lose += [(k, who(v)) for v, s in W0["full"].items() if grp(v) != grp(u) and set(s) - set(r["full"].get(v, ()))]
    print("RESULT", sc, "untied objects that lose:", len(lose), "in", known, "variants of a known object", lose[:4])
