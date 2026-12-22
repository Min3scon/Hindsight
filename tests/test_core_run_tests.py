"""tests/run_tests.py --jobs: every file runs once, a failure is reported, a timed file never shares the machine."""
import contextlib
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
from tests import run_tests

BODY = """import os, sys, time
print("PASS x" if {ok} else "FAIL x")
t = time.time(); time.sleep(0.4)
open(os.path.join({d!r}, os.path.basename(__file__) + ".t"), "w").write(f"{{t}} {{time.time()}} " + os.environ["TEMP"])
"""


def test_jobs():
    timed = sorted(run_tests.ALONE)[0]
    with tempfile.TemporaryDirectory() as d:
        files = []
        for name in ("test_a.py", "test_b.py", timed, "test_c.py"):
            files.append(os.path.join(d, name))
            with open(files[-1], "w", encoding="utf-8") as fh:
                fh.write(BODY.format(ok=name != "test_b.py", d=d))
        with contextlib.redirect_stdout(io.StringIO()):         # its "FAIL" line would count as this file's
            failed = run_tests.run_suite(lambda f: [sys.executable, f], dict(os.environ), files, "jobs", 3)
        assert [os.path.basename(f) for f in failed] == ["test_b.py"], failed
        ran = {}
        for f in files:
            with open(f + ".t", encoding="utf-8") as fh:
                a, b, tmp = fh.read().split(" ", 2)
            ran[os.path.basename(f)] = float(a), float(b), tmp
        t0 = ran.pop(timed)[0]
        assert all(b <= t0 for _a, b, _t in ran.values()), "the timed file ran beside another"
        assert len({t for _a, _b, t in ran.values()}) == 3, "two files shared a temp folder"


R.run(test_jobs)
R.finish()
