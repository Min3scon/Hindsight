"""B4 of #919: believable faults put in one by one, HINDSIGHT_VERIFY unset. argv = numbers, or "rust".
"missed" = every test file below is green with the fault in."""
import os, re, subprocess, sys, time
W = os.environ["HS_W"]
ST, PE, CP, RT, LA = "hindsight/core/store.py", "hindsight/bl/persistence.py", "hindsight/core/persist.py", "hindsight/bl/runtime.py", "native/src/later.rs"
FAULTS = {
    1: ("_put drops the blob", ST, "            entry.blob = blob\n            entry.step = None\n", "            entry.step = None\n"),
    2: ("_put ignores the step check", ST, "        if entry.step is step:      #", "        if True:      #"),
    3: ("Packer.drain returns at once", ST, "            return self.pack_ready(time.monotonic() + (1e9 if timeout is None else timeout))", "            return None"),
    4: ("write_ready pops the wrong end", PE, "job, fn = jobs.popleft()", "job, fn = jobs.pop()"),
    5: ("the fallback fn() left out", PE, "            except Exception:\n                payload = fn()\n", "            except ZeroDivisionError:\n                payload = fn()\n"),
    6: ("drain without write_ready (quit)", PE, "    write_ready(wait=True)\n", "    write_ready()\n"),
    7: ("a save without the drain", PE, "        drain_journal_writer()             # R079: a crash while the save", "        pass             # R079: a crash while the save"),
    8: ("small records overtake", PE, "runtime.NO_THREADS and (_JW[\"jobs\"] or getattr(payload_fn, \"size\", 0) >= BIG_RECORD[0])", "runtime.NO_THREADS and getattr(payload_fn, \"size\", 0) >= BIG_RECORD[0]"),
    9: ("_encode_raw gives a step another one's bytes", CP, "((k, job.result()) for k, job in reversed(jobs))", "((k, job.result()) for (k, _), (_, job) in zip(jobs, reversed(jobs)))"),
    10: ("NO_THREADS False on 4.2", RT, "NO_THREADS = bpy.app.version < (5, 1, 0)", "NO_THREADS = False"),
    11: ("a dropped running job's input is freed by the worker", LA, "            lock(&self.left).push(p);", "            drop(p.free());"),
    12: ("a panic isn't caught", LA, "catch_unwind(AssertUnwindSafe(|| (self.work)(&p.0))).ok();", "Some((self.work)(&p.0));"),
}
TESTS = ["test_bl_no_helper_thread", "test_core_native_steps", "test_core_saveload_storage", "test_bl_persistence", "test_bl_journal_writer"]
env = {k: v for k, v in os.environ.items() if k != "HINDSIGHT_VERIFY"}


def one(cmd, cwd, limit=700):
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=limit)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired as e:
        return "TIMEOUT", (e.stdout or b"").decode(errors="replace")


def red(rust):
    """The first red test, or None."""
    for t in (["later"] if rust else TESTS):
        t0 = time.time()
        rc, o = one(["cargo", "test", "--test", "later"], W + "/native", 1200) if rust else one([sys.executable, f"tests/{t}.py"], W)
        n = len(re.findall(r"^\s*PASS\b|^test .* ok$", o, re.M))
        bad = re.findall(r"^\s*FAIL\s+(\S+)|^test (\S+) \.\.\. FAILED", o, re.M)
        print(f"   {t} exit {rc} passed {n} in {time.time() - t0:.0f} s", flush=True)
        if rc or bad:
            if not bad:
                print("   no FAIL line:", "\n".join(o.splitlines()[-12:])[-1500:], flush=True)
            return t, [a or b for a, b in bad][:4], rc
    return None


rust = sys.argv[1] == "rust"
print("RESULT tree", W, "commit", one(["git", "rev-parse", "HEAD"], W)[1].strip()[:8], "VERIFY", env.get("HINDSIGHT_VERIFY"), flush=True)
print("RESULT 0 no fault:", red(rust) or "GREEN", flush=True)
for n in ([11, 12] if rust else map(int, sys.argv[1:])):
    name, path, a, b = FAULTS[n]
    with open(f"{W}/{path}", encoding="utf-8", newline="") as f:
        s = f.read().replace("\r\n", "\n")
    assert s.count(a) == 1, (n, s.count(a))
    try:
        with open(f"{W}/{path}", "w", encoding="utf-8", newline="") as f:
            f.write(s.replace(a, b))
        r = red(rust)
    finally:
        with open(f"{W}/{path}", "w", encoding="utf-8", newline="") as f:
            f.write(s)
    print(f"RESULT {n} {name}: {'NOTICED ' + repr(r) if r else 'MISSED'}", flush=True)
print("RESULT end", flush=True)
