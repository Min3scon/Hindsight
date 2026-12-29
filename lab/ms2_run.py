"""ms2_run.py ours|base test|spy [HASH SEED]: in the lab. test: every test function of the test file, one process each. spy: one case, who takes what away."""
import os, subprocess, sys, traceback
ME, HERE = os.path.abspath(__file__), os.path.dirname(os.path.abspath(__file__))


def child(what, arg):
    import hindsight, bpy
    import test_bl_mid_save_texture as M
    import tests.harness as H
    print("TREE", hindsight.__file__, bpy.app.version_string, "hash seed", os.environ["PYTHONHASHSEED"], flush=True)
    if what == "test":
        try:
            getattr(M, arg)(); print("RESULT ok  ", arg)
        except AssertionError as e:
            bad = e.args[0] if e.args else traceback.format_exc()
            print("RESULT RED ", arg, len(bad) if isinstance(bad, list) else "")
            for c, f in bad[:5] if isinstance(bad, list) else [("", [bad])]:
                print("   ", c, len(f), *[str(x)[:420] for x in f[:3]], sep="\n      ")
        except Exception:
            print("RESULT ERROR", arg, traceback.format_exc()[-1500:])
        H.finish()
    from hindsight.bl import adapters
    from hindsight.bl.adapters import loose
    on = [False]

    def say(*a):
        if on[0]:
            tr = [f"{f.name}:{f.lineno}" for f in traceback.extract_stack()[:-2] if "hindsight" in f.filename]
            print("SPY", *a, "<-", " ".join(tr[-7:]))

    class Gone(dict):
        def __setitem__(self, k, v): say("GONE+", k[:8], v); dict.__setitem__(self, k, v)
        def pop(self, k, *d):
            if k in self: say("GONE-", k[:8])
            return dict.pop(self, k, *d)
    loose._LOOSE_GONE = adapters._LOOSE_GONE = Gone()
    rm, load, back = loose._remove, loose._load_snapshot, loose._snapshots_back
    loose._remove = lambda c, i, *a: (say("REMOVE", c, i.name, i.get("hindsight_uid", "")[:8], i.users), rm(c, i, *a))[1]
    loose._load_snapshot = lambda u, r, *a: (say("LOAD", u[:8], r[3]), load(u, r, *a))[1]
    ro = M.reopened
    def reopened():
        on[0] = False; print("SPY ---- open"); on[0] = True; ro(); print("SPY ---- opened", M.place(), dict(loose._LOOSE_GONE))
    M.reopened = reopened
    walk = M.walk
    def w(was, order, faults, name):
        on[0] = name == "first move"; walk(was, order, faults, name)
        print("SPY ----", name, [str(x)[:300] for x in faults[-2:]]); on[0] = False
    M.walk = w
    for kw in (dict(at=2, real=M.REAL), dict(at=2, packed=False, use="displace", real=M.REAL)):
        print("SPY ==== case", kw)
        try:
            for x in M.case(**kw)[:4]: print("RESULT", str(x)[:400])
        except Exception:
            print("RESULT ERROR", traceback.format_exc()[-1500:])
    H.finish()


def main():
    tree, what = sys.argv[1:3]
    k = "HS_BASE" if tree == "base" else "HS_W"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.environ[k], os.environ["HS_BASE_ENG" if tree == "base" else "HS_ENG"], HERE]))
    if len(sys.argv) > 3: env["PYTHONHASHSEED"] = sys.argv[3]
    src = open(os.path.join(HERE, "test_bl_mid_save_texture.py"), encoding="utf-8").read()
    names = [x.split("(")[0][4:] for x in src.splitlines() if x.startswith("def test_")] if what == "test" else ["-"]
    for n in names:
        try:
            q = subprocess.run([sys.executable, ME, "child", what, n], env=env, capture_output=True, text=True, errors="replace", timeout=800)
            out = q.stdout + q.stderr
        except subprocess.TimeoutExpired:
            out, q = "RESULT TIMEOUT " + n, None
        open(f"{os.environ['HS_OUT']}/{tree}-{n}.txt", "w").write(out)
        keep = [x[:1300] for x in out.splitlines() if x.startswith(("TREE", "RESULT", "SPY", "    "))]
        print("\n".join(keep[:150]) if any("RESULT" in x or "SPY" in x for x in keep) else f"RESULT DIED {n} {q and q.returncode} {out[-800:]}", flush=True)


if __name__ == "__main__":
    child(*sys.argv[2:4]) if sys.argv[1] == "child" else main()
