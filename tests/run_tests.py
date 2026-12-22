"""Run every tests/test_*.py in its own subprocess.

    python tests/run_tests.py [substring]                       # $HINDSIGHT_PY or this interpreter (needs bpy)
    python tests/run_tests.py --blender PATH [substring]        # inside real Blender: blender -b --python
    python tests/run_tests.py --blender all [substring]         # every Blender 4.2+ found on this machine
    python tests/run_tests.py --blender all --skip t1_prop      # leave out files whose name has "t1_prop"
                                                                # (quick loops only; gate runs run everything)
    python tests/run_tests.py --jobs 4                          # four files at a time, the timed ones (ALONE) after them

With --blender the user's Blender settings are never read or written: BLENDER_USER_* point at a
throwaway folder under .tmp/ and --factory-startup is passed.
"""
import glob
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# Files whose result depends on the clock (a time limit, a comparison of two times) or on a second thread getting
# its turn: a busy machine makes them fail, so with --jobs they run after the others, one at a time.
# A new test of that kind belongs in this list.
ALONE = {"test_bl_adapters.py", "test_bl_create_time_lapse_1m.py", "test_bl_draw_filtering.py",
         "test_bl_journal_writer.py", "test_bl_record_file.py", "test_bl_t1_perf.py", "test_bl_tier1.py",
         "test_core_codec.py", "test_core_diff_threads.py", "test_core_global_position.py", "test_core_hash.py",
         "test_core_history.py", "test_core_reference.py", "test_core_saveload_storage.py", "test_core_store.py"}
# The longest file starts first, or it would run on by itself at the end.
FIRST = "test_bl_t1_prop.py"
# Seconds one file may take, then it is stopped and reported as rc=TIMEOUT. The longest ever seen on CI is 829 s.
LIMIT = float(os.environ.get("HINDSIGHT_TEST_LIMIT", 3600))


def test_files(pat="", skip=()):
    return sorted(f for f in glob.glob(os.path.join(HERE, "test_*.py"))
                  if pat in os.path.basename(f) and not any(s in os.path.basename(f) for s in skip))


def _sandbox_env(tag):
    env = dict(os.environ)
    base = os.path.join(ROOT, ".tmp", "profiles", "headless-" + tag)
    for key, sub in (("BLENDER_USER_RESOURCES", "resources"), ("BLENDER_USER_CONFIG", "config"),
                     ("BLENDER_USER_SCRIPTS", "scripts"), ("BLENDER_USER_EXTENSIONS", "extensions"),
                     ("BLENDER_USER_DATAFILES", "datafiles"), ("TEMP", "temp"), ("TMP", "temp")):
        p = os.path.join(base, sub)
        os.makedirs(p, exist_ok=True)
        env[key] = p
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["HINDSIGHT_VERIFY"] = "1"          # every written step is read back and compared
    return env


def _run(cmd, env):
    """(exit code or "TIMEOUT", output)"""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                         encoding="utf-8", errors="replace", start_new_session=True)
    try:
        out, err = p.communicate(timeout=LIMIT)
        return p.returncode, out + err
    except subprocess.TimeoutExpired:
        # With everything it started: a program left over keeps the pipes open, and reading them would never end.
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        else:
            os.killpg(p.pid, signal.SIGKILL)
        try:
            out, err = p.communicate(timeout=10)
        except subprocess.TimeoutExpired:           # the file had ended, what it left running is out of reach
            out, err = "", "a program it started is still running"
        return "TIMEOUT", f"{out}{err}\nstopped at the time limit of {LIMIT:g} s"


def run_suite(cmd_for, env, files, label, jobs=1):
    failed = []
    t0 = time.time()

    def one(f):
        t = time.time()
        # Files that run at the same time must not see each other's journals and settings.
        e = env if jobs == 1 else dict(env, **_sandbox_env(f"{label}-{os.path.basename(f)[:-3]}"))
        rc, out = _run(cmd_for(f), e)
        npass = out.count("PASS ")
        nfail = out.count("FAIL ")
        ok = rc == 0 and nfail == 0 and npass > 0
        line = (f"{'ok  ' if ok else 'FAIL'} [{label}] {os.path.basename(f):32s} pass={npass} fail={nfail} "
                f"rc={rc} {time.time() - t:.1f}s")
        if not ok:
            failed.append(f)
            line += "\n" + "\n".join("    " + s for s in out.strip().splitlines()[-30:])
        print(line + "\n", end="", flush=True)

    alone = [f for f in files if jobs > 1 and os.path.basename(f) in ALONE]
    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(one, sorted((f for f in files if f not in alone), key=lambda f: os.path.basename(f) != FIRST)
                      if jobs > 1 else files))
    for f in alone:
        one(f)
    print(f"[{label}] {len(files) - len(failed)}/{len(files)} files passed in {time.time() - t0:.1f}s")
    return failed


def main():
    # A failed file's output may hold any character; Windows' own encoding would end the whole run at one it lacks.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    blender = None
    if "--blender" in args:
        i = args.index("--blender")
        blender = args[i + 1]
        del args[i:i + 2]
    jobs = 1
    if "--jobs" in args:
        i = args.index("--jobs")
        jobs = int(args[i + 1])
        del args[i:i + 2]
    skip = []
    while "--skip" in args:
        i = args.index("--skip")
        skip.append(args[i + 1])
        del args[i:i + 2]
    pat = args[0] if args else ""
    files = test_files(pat, skip) or sys.exit(f"no test file matches {pat!r}")

    failed = []
    if blender is None:
        py = os.environ.get("HINDSIGHT_PY") or sys.executable
        failed = run_suite(lambda f: [py, f], dict(os.environ, HINDSIGHT_VERIFY="1"), files, os.path.basename(py), jobs)
    else:
        if blender == "all":
            sys.path.insert(0, os.path.join(ROOT, "tests_ui"))
            import hs_ui
            targets = [(tag, str(exe)) for tag, exe in hs_ui.select(hs_ui.find_blenders(), "all")]
        else:
            targets = [(os.path.basename(os.path.dirname(blender)) or "blender", blender)]
        for tag, exe in targets:
            env = _sandbox_env(tag)
            failed += run_suite(lambda f: [exe, "-b", "--factory-startup", "--python-exit-code", "1",
                                           "--python", f], env, files, tag, jobs)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
