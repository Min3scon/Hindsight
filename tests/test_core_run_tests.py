"""tests/run_tests.py and tools/ci/run_suite.py: every file runs once and has a result, a failure of any kind is named
and makes the run red, a timed file never shares the machine."""
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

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


OK = "print('PASS x')\n"
SLEEPER = "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(40)'], cwd=sys.prefix)\n"
TIMED = "test_core_hash.py"             # in ALONE: runs last with --jobs
FILES = {
    "test_crash.py": "import os\nprint('PASS x', flush=True)\nos.abort()\n",
    "test_fail.py": "import os, sys\nsys.stdout.reconfigure(encoding='utf-8')\n"
                    "print('PASS x\\nFAIL y \\u2192', os.environ.get('TEMP'))\n",
    "test_good.py": OK,
    "test_hang.py": "import subprocess, sys, time\nprint('PASS x', flush=True)\n" + SLEEPER + "time.sleep(600)\n",
    "test_known.py": "raise SystemExit(3)\n",
    "test_left.py": "import subprocess, sys\nprint('PASS x', flush=True)\n" + SLEEPER,
    "test_mute.py": "pass\n",
    TIMED: OK}


@contextlib.contextmanager
def _copy(files, runner=lambda text: text):
    """The two real scripts beside the given test files; yields run(script, *args) -> (exit code, output, summary)."""
    root = os.path.dirname(run_tests.HERE)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        os.makedirs(os.path.join(d, "tests"))
        os.makedirs(os.path.join(d, "tools", "ci"))
        shutil.copy(os.path.join(root, "tools", "ci", "run_suite.py"), os.path.join(d, "tools", "ci"))
        with open(os.path.join(root, "tests", "run_tests.py"), encoding="utf-8") as fh:
            files = dict(files, **{"run_tests.py": runner(fh.read())})
        for name, body in files.items():
            with open(os.path.join(d, "tests", name), "w", encoding="utf-8") as fh:
                fh.write(body)

        def run(script, *args):
            fd, summary = tempfile.mkstemp(dir=d)
            os.close(fd)
            env = dict(os.environ, HINDSIGHT_TEST_LIMIT="6", HINDSIGHT_PY=sys.executable, GITHUB_STEP_SUMMARY=summary)
            env.pop("PYTHONIOENCODING", None)
            env.pop("PYTHONUTF8", None)
            r = subprocess.run([sys.executable, os.path.join(d, *script.split("/")), *args], capture_output=True,
                               encoding="utf-8", errors="replace", env=env)
            with open(summary, encoding="utf-8") as fh:
                return r.returncode, r.stdout + r.stderr, fh.read()
        yield run


def _suite(run, *args):
    return run("tools/ci/run_suite.py", "--python", sys.executable, *args)


def _rows(out):
    return {f: (kind.strip(), rc) for kind, f, rc in re.findall(r"^(ok  |FAIL) \[[^\]]*\] (\S+) .* rc=(\S+) ", out, re.M)}


def test_every_kind_of_failure_is_named():
    with _copy(FILES) as run, ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda jobs: _suite(run, "--known-fail", "test_known.py", "--jobs", jobs), "14"))
    for jobs, (code, out, summary) in zip("14", results):
        rows = _rows(out)
        assert code == 1 and sorted(rows) == sorted(FILES), (jobs, code, out)
        assert {f for f, (kind, _rc) in rows.items() if kind == "ok"} == {"test_good.py", TIMED}, (jobs, rows)
        assert sorted(f for f, (_k, rc) in rows.items() if rc == "TIMEOUT") == ["test_hang.py", "test_left.py"], (jobs, rows)
        assert "] 2/8 files passed in" in out and re.search("\n2/8 files ok, [56] PASS lines", summary), (jobs, out, summary)
        failed, known = summary.split("Known failures")
        assert sorted(re.findall(r"- `(\S+)`", failed)) == ["test_crash.py", "test_fail.py", "test_hang.py",
                                                            "test_left.py", "test_mute.py"], (jobs, summary)
        assert "test_known.py" in known and "test_known.py" not in failed, (jobs, summary)
        assert "    FAIL y \u2192" in out and "stopped at the time limit of 6 s" in out, (jobs, out)
        assert ("-test_fail" in out) == (jobs == "4"), (jobs, "--jobs did not reach the runner")


def test_green_red_and_nothing():
    with _copy({"test_good.py": OK, "test_known.py": "raise SystemExit(3)\n", TIMED: OK}) as run:
        code, out, summary = _suite(run, "--known-fail", "test_known.py")
        assert code == 0 and "\n2/3 files ok" in summary, (code, out)
        code, out, summary = _suite(run, "--skip", "known")
        assert code == 0 and "\n2/2 files ok" in summary, (code, out)
        assert _suite(run, "known")[0] == 1
        assert _suite(run, "nosuch")[0] == 2
        code, out, _s = run("tests/run_tests.py", "good")
        assert code == 0 and "1/1 files passed" in out, (code, out)
        assert run("tests/run_tests.py", "known")[0] == 1
        code, out, _s = run("tests/run_tests.py", "nosuch")
        assert code == 1 and "no test file matches 'nosuch'" in out, (code, out)


def test_runner_that_stops_early_is_red():
    def stop(before, code):
        def change(text):
            assert text.count(before) == 1
            return text.replace(before, f"    sys.exit({code})\n" + before)
        return change
    with _copy({"test_good.py": OK}, stop("    sys.exit(1 if failed else 0)\n", 1)) as run:
        assert _suite(run)[0] == 1, "the runner failed after the last file"
    with _copy({"test_good.py": OK, TIMED: OK}, stop("    for f in alone:\n", 0)) as run:
        code, out, summary = _suite(run, "--jobs", "2")
    assert code == 1 and "\n1/2 files ok" in summary, (code, out)
    assert f"without a result (the runner stopped early, see the log):\n- `{TIMED}`" in summary, summary


R.run(test_jobs)
R.run(test_every_kind_of_failure_is_named)
R.run(test_green_red_and_nothing)
R.run(test_runner_that_stops_early_is_red)
R.finish()
