"""lab4.py file|red NAME... | bytes PART PARTS | speed | ways: the product's tests on the product or the base; both ways."""
import os
import pickle
import shutil
import subprocess
import sys
import time

W, BASE = os.environ["HS_W"], os.environ["HS_BASE"]
ENG, BASE_ENG = os.environ["HS_ENG"], os.environ["HS_BASE_ENG"]
OUT = os.environ["HS_OUT"]


def run(root, eng, *cmd):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((eng, root, os.path.join(W, "tests"))))
    r = subprocess.run([sys.executable, *cmd], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1500)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def helpers():
    sys.path.append(os.path.join(W, "tests"))
    import hindsight
    print("FROM", hindsight.__file__, flush=True)
    from hindsight.core import persist
    if not hasattr(persist, "damage_seen"):
        persist.damage_seen = lambda recs: 0
    import test_core_journal_faults as F
    return F, persist


mode, args = sys.argv[1], sys.argv[2:]
if mode in ("file", "red"):
    root, eng = (W, ENG) if mode == "file" else (BASE, BASE_ENG)
    if mode == "red":
        shutil.copytree(os.path.join(W, "tests"), os.path.join(BASE, "tests"), dirs_exist_ok=True)
    for name in args:
        code, text = run(root, eng, os.path.join(root, "tests", name + ".py"))
        with open(os.path.join(OUT, f"{mode}-{name}.log"), "w", encoding="utf-8") as fh:
            fh.write(text)
        lines = text.splitlines()
        print("RESULT", mode, name, "exit", code, "PASS", sum(x.startswith("PASS") for x in lines), flush=True)
        for x in [x for x in lines if x.startswith(("FAIL", "AssertionError"))][:12]:
            print("   ", x[:170], flush=True)
elif mode == "speed":
    for n in range(3):
        for who, root, eng in (("before", BASE, BASE_ENG), ("after", W, ENG)):
            print("RESULT", who, run(root, eng, os.path.abspath(__file__), "speed1")[1].strip().splitlines()[-1], flush=True)
elif mode == "speed1":
    import tempfile
    from hindsight.core import journal
    path = os.path.join(tempfile.mkdtemp(), "j.hsj")
    body = b"HSS3" + os.urandom(200 * 1024 - 4)
    t = time.perf_counter()
    j = journal.Journal(path)
    j.append("SAVE", {"s": "a"})
    for i in range(1000):
        j.append("STEP", {"hist": "h", "at": i}, body)
    j.flush()
    j.close()
    w = time.perf_counter()
    j = journal.Journal(path, keep=True)
    assert len(j.read()) == 1001
    j.close()
    print(f"write {w - t:.2f} s, open and read {time.perf_counter() - w:.2f} s, {os.path.getsize(path) >> 20} MB")
elif mode == "ways":
    d = os.path.join(OUT, "ways")
    for a, b, ab, bb in ((BASE, W, BASE_ENG, ENG), (W, BASE, ENG, BASE_ENG)):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        print(run(a, ab, os.path.abspath(__file__), "write", d)[1][-700:], flush=True)
        print(run(b, bb, os.path.abspath(__file__), "read", d)[1][-900:], flush=True)
elif mode == "write":
    F, persist = helpers()
    out = {}
    for name, (s, data, _o, _m) in F.damage_cases(args[0]).items():
        reg = persist.registry_from_bytes(s.file[0])
        n = persist.replay(reg, F.Journal(s.jpath).read())
        out[name] = (s.file, data, {u: ([e.seq for e in h.entries], h.cursor) for u, h in reg.histories.items()})
        print("WROTE", name, "records applied", n)
    with open(os.path.join(args[0], "all.pickle"), "wb") as fh:
        pickle.dump(out, fh)
elif mode == "read":
    F, persist = helpers()
    with open(os.path.join(args[0], "all.pickle"), "rb") as fh:
        cases = pickle.load(fh)
    for name, (file, data, want) in cases.items():
        path = os.path.join(args[0], "r.hsj")
        with open(path, "wb") as fh:
            fh.write(data)
        bad, reg = F.check_replay(file[0], file[1], F.Journal(path).read(), name)
        got = {u: ([e.seq for e in h.entries], h.cursor) for u, h in reg.histories.items()}
        print("RESULT ways", name, "same" if got == want and not bad else f"DIFFERENT {bad[:2]}")
elif mode == "bytes":
    F, _p = helpers()
    import tempfile
    k, n = map(int, args)
    for name, (s, data, one, rest) in F.damage_cases(tempfile.mkdtemp()).items():
        for what, places, single in (("one", one, True), ("more", rest, False)):
            errors = F._damaged_all(s, data, places[k::n], single)
            print("RESULT bytes", name, what, "places", len(places[k::n]), "wrong", len({e.split(":")[0] for e in errors}), flush=True)
            for e in errors[:4]:
                print("   ", e[:200], flush=True)
