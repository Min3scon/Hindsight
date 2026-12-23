# SPDX-License-Identifier: GPL-3.0-or-later
"""Throwaway (#499): the ten scenes one by one, ids and hash seed fixed, with what is held at every position.
ZZ_WAYS: the ways to run them ("base", "one"); red when "one" has a wrong scene (or "base", when it is alone)."""
import os, sys, subprocess, time
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(here), here]
import bpy

SCENES = ["deleted", "joined_into_another", "changed_through_the_copy_too", "made_single_user", "given_another_mesh",
          "taken_out_of_its_collection", "moved_to_another_scene", "its_making_undone", "deleted_with_global_history_off",
          "its_history_cut_by_a_change"]


def child():
    import random
    way, name, change, seed = os.environ["ZZ_JOB"].split()
    rnd = random.Random(int(seed[0]))
    import hindsight
    from hindsight.core import registry
    from hindsight.bl import idmap, dupsep, runtime as rt, datarec
    for m in (registry, idmap, dupsep, rt):
        m.new_uid = lambda: "%016x" % rnd.getrandbits(64)
    import tests.harness as H
    H.run = H.finish = lambda *a: None
    S = {"__file__": os.path.join(here, "x.py"), "__name__": "x"}
    exec(compile(open(os.path.join(here, "zz_scenes.py"), encoding="utf-8").read(), "zz_scenes.py", "exec"), S)
    names = {}

    def nm(u):
        i = rt.find_object(u) if u else None
        if i is not None:
            names[u] = i.name
        return names.get(u, str(u)[:4])

    def w(st):
        L = st.light
        return ["%g" % round(float(x), 2) for k in sorted(L) if k.startswith(rt.meshio.VG_PREFIX) for x in L[k].ravel()[:1]] + \
            [k.split("|")[0][-8:] + "%g" % round(float(L[k].ravel()[2]), 2) for k in sorted(L) if "Up" in k and L[k].size > 2 and L[k].dtype.kind == "f"]

    def seen(o):
        k, g = S["shape"](o)
        return (g[0][0][1] if g[0] else None, k[1][0] if k else None)
    g0, shown = rt.global_goto, [None]

    def goto(C, n, *a, **k):
        r = g0(C, n, *a, **k)
        steps = [(e.seq, nm(e.target), e.meta.get("kind"), e.meta.get("label"), (e.meta.get("extra") or {}).get("mesh"),
                  (e.meta.get("extra") or {}).get("op")) for h in rt.reg().histories.values() for e in h.entries]
        if steps != shown[0]:
            shown[0] = steps
            print("ZZ   STEPS", sorted(steps, key=lambda s: s[0]))
        print("ZZ  @%s/%s" % (n, S["length"]()), "sees", [(o.name, seen(o), idmap.uid_of(o.data) and idmap.uid_of(o.data)[:3]) for o in bpy.data.objects if o.name[0] == "A" and o.type == "MESH"],
              "holds", [(nm(u), w(s)) for u, s in rt._STATES.items() if s.counts and nm(u)[0] == "A"],
              "owner", [nm(u) for u in datarec._MESH_OWNER.values() if nm(u)[0] == "A"], "cur", [h.cursor for h in rt.reg().histories.values()])
        return r
    rt.global_goto = goto
    c = S["CHANGES"][change]
    if name != "its_history_cut_by_a_change":
        S["CHANGES"].clear()
    if way == "one":
        import zz_one
        zz_one.on()
    try:
        fn = S["test_" + name]
        if name == "its_history_cut_by_a_change":        # it uses both changes itself
            class Only(dict):
                def __iter__(self):
                    return iter([change])
            fn.__globals__["CHANGES"] = Only(S["CHANGES"])
        else:
            S["CHANGES"][change] = c
        fn()
        print("ZZRESULT ok")
    except Exception as e:
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        print("ZZRESULT WRONG", type(e).__name__, str(e)[:150].replace("\n", " "), "at %s:%s" % (os.path.basename(at.filename), at.lineno))
    print("ZZROOT", os.path.dirname(hindsight.__file__))
    sys.stdout.flush()
    os._exit(0)


def run(job):
    seed = job.split()[3][0]
    try:
        r = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python-use-system-env", "--python", os.path.abspath(__file__)],
                           env=dict(os.environ, ZZ_JOB=job, PYTHONHASHSEED=seed), capture_output=True, text=True, errors="replace", timeout=120)
        out = r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return job, "TIMEOUT", ""
    res = [x[9:] for x in out.splitlines() if x.startswith("ZZRESULT")]
    return job, res[-1] if res else "NO RESULT " + out[-300:].replace("\n", " / "), "\n".join(x for x in out.splitlines() if x.startswith("ZZ") or "Warning" in x or "Error" in x)


if "ZZ_JOB" in os.environ:
    child()
from zz_ways import WAYS, SEEDS, SHOW
jobs = ["%s %s %s %s" % (way, n, c, s) for way in WAYS for n in SCENES for c in ("weights", "key") for s in SEEDS]
t = time.time()
with ThreadPoolExecutor(4) as pool:
    got = list(pool.map(run, jobs))
for job, res, log in got:
    if SHOW:
        print("=== ", job, "\n" + log)
bad = 0
for way in WAYS:
    for n in SCENES:
        for c in ("weights", "key"):
            rs = [r for j, r, _l in got if j.split()[:3] == [way, n, c]]
            print("OUTCOME", bpy.app.version_string, way, n, c, "|", " | ".join(rs))
            bad += way == WAYS[-1] and any(r != "ok" for r in rs)
print("OUTCOMES", bpy.app.version_string, "wrong with", WAYS[-1] + ":", bad, "of", len(SCENES) * 2, "in %.0f s" % (time.time() - t))
sys.stdout.flush()
os._exit(1 if bad else 0)
