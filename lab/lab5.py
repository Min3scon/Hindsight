"""lab5.py: lab4's modes, and: random SEED N | open MB"""
import os, random, runpy, shutil, statistics, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
E = os.environ
mode = sys.argv[1]
if mode == "random":
    sys.path.append(os.path.join(E["HS_W"], "tests"))
    import test_core_journal_faults as F
    seed, n = int(sys.argv[2]), int(sys.argv[3])
    rng = random.Random(seed)
    for name, (s, data, _o, _m) in F.damage_cases(tempfile.mkdtemp()).items():
        places = [[(i, bytes([data[i] ^ rng.randrange(1, 256)])) for i in rng.sample(range(len(data)), rng.randrange(2, 9))]
                  for _ in range(n)]
        bad = F._damaged_all(s, data, places, False)
        print("RESULT random", name, "places", n, "wrong", len({e.split(":")[0] for e in bad}), flush=True)
        for e in bad[:4]:
            print("   ", e[:200], flush=True)
elif mode == "open":
    mb, times = int(sys.argv[2]), {}
    trees = {"before": (E["HS_BASE"], E["HS_BASE_ENG"]), "after": (E["HS_W"], E["HS_ENG"])}
    def go(who, *a):
        w, eng = trees[who]
        d = os.path.join(tempfile.gettempdir(), "o_" + who)
        os.makedirs(d, exist_ok=True)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), *a, d], cwd=w, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, env=dict(E, PYTHONPATH=os.pathsep.join((eng, w)), TMPDIR=d))
        x = [l for l in r.stdout.splitlines() if l.startswith("GOT")]
        assert r.returncode == 0 and x, r.stdout[-1500:]
        return x[-1]
    for kind in ("saved", "crash"):
        for who in trees:
            print("RESULT made", kind, who, go(who, "make", kind, str(mb)), flush=True)
        for n in range(12):
            for who in (("before", "after"), ("after", "before"))[n % 2]:
                got = go(who, "time", kind)
                times.setdefault((kind, who), []).append(float(got.split()[1]))
        b, a = times[kind, "before"], times[kind, "after"]
        print("RESULT open", kind, "last", got, "median before %.3f after %.3f = %+.1f %%; fastest %.3f %.3f = %+.1f %%" % (
            statistics.median(b), statistics.median(a), 100 * (statistics.median(a) / statistics.median(b) - 1),
            min(b), min(a), 100 * (min(a) / min(b) - 1)), flush=True)
elif mode in ("make", "time"):
    kind, d, mb = sys.argv[2], sys.argv[-1], int(sys.argv[3]) if mode == "make" else 0
    tempfile.tempdir = d
    import bpy
    import tests.harness as H
    from tests import test_bl_recovery as R
    from hindsight.bl import persistence, runtime
    path, keep = os.path.join(d, kind + ".blend"), os.path.join(d, "keep_" + kind)
    jd = persistence.journal_dir()
    assert jd.startswith(d), jd
    if mode == "make":
        R.setup()
        ob = H.make_mesh(100000, name=R.NAME)
        H.enter(ob, "SCULPT")
        def some(seed):
            H.fake_stroke(ob, seed, n=60000)
            assert H.commit(ob) is not None
        some(1)
        if kind == "crash":
            bpy.ops.wm.save_as_mainfile(filepath=path)
        size = 0
        for i in range(2, 2000):
            some(i)
            h = runtime.history_of(ob)
            if i == 6:
                persistence.drain_journal_writer(); persistence.current_journal().flush()
                size = os.path.getsize(persistence.current_journal().path) / 5
            if size and size * i > mb * 2 ** 20:
                break
        if kind == "saved":
            bpy.ops.wm.save_as_mainfile(filepath=path)
        persistence.drain_journal_writer(); persistence.current_journal().flush()
        os.makedirs(keep)
        shutil.copytree(jd, os.path.join(keep, "j")); shutil.copy(path, keep)
        print("GOT steps", i, "blend MB", os.path.getsize(path) >> 20, "record MB", sum(os.path.getsize(os.path.join(jd, f)) for f in os.listdir(jd)) >> 20, flush=True)
        os._exit(0)
    shutil.rmtree(jd); shutil.copytree(os.path.join(keep, "j"), jd); shutil.copy(os.path.join(keep, kind + ".blend"), path)
    R.setup()
    t = time.perf_counter()
    bpy.ops.wm.open_mainfile(filepath=path)
    t = time.perf_counter() - t
    print("GOT %.4f" % t, "steps", len(runtime.history_of(bpy.data.objects[R.NAME]).entries), flush=True)
    os._exit(0)
else:
    runpy.run_path(os.path.join(HERE, "lab4.py"), run_name="__main__")
