"""Run the Unity package's tests (Unity Test Framework, in batchmode) tier by tier, like tests/run_tests.py.

    python tools/unity_tests.py                       # fast tier: edit-mode tests not in category "Slow"
    python tools/unity_tests.py full                  # every edit-mode and play-mode test, then the corpus replay
    python tools/unity_tests.py editmode|playmode|corpus      # one part on its own
    python tools/unity_tests.py full --unity all      # every installed editor of a supported series
    python tools/unity_tests.py --unity PATH          # this editor (or set UNITY_EXE)
    python tools/unity_tests.py --filter Baseline     # Unity's -testFilter: names or a regex of full test names
    python tools/unity_tests.py --graphics            # without -nographics, for tests that need the GPU (full does this)
    python tools/unity_tests.py versions [--json]     # the supported versions (tools/unity_versions.json)
    python tools/unity_tests.py report a.xml b.xml    # PASS/FAIL lines for NUnit result files (CI uses this)

Tiers. fast: edit mode, leaving out tests marked [Category("Slow")]; for quick loops. full: all edit-mode
tests, all play-mode tests, then the corpus replay; gate runs use this. The corpus replay is a stub until
the engine bridge (#189) lets the Unity binding load tests/corpus/.

Output: one line per test ("PASS Full.Test.Name 0.4s", "FAIL ..." with its message, "SKIP ..."), then one
line per part ("ok   [6000.0.56f1] EditMode  pass=4 fail=0 skip=0 rc=0 41.2s"). A part with test
assemblies that runs no test fails; a part with none (play mode today) says "none" without starting Unity
(Unity in batchmode hangs on it). Exit code 0 when no part failed. Results, Unity's log and a JSON summary
go to .tmp/results/unity/<version>/<part>.*.

The editor is the test project's own version from the Unity Hub folder, unless --unity or UNITY_EXE says
otherwise. Every version gets its own copy of the test project under .tmp/unity/projects/<version>/
(its own Library; the repository's ProjectVersion.txt is never upgraded). Never run two editors on one
project: the runner refuses when Unity's lock file in the project is held.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITY_DIR = os.path.join(ROOT, "unity")
TEST_PROJECT = os.path.join(UNITY_DIR, ".TestProject")
ASMDEF_ROOTS = [UNITY_DIR]
VERSIONS_FILE = os.path.join(ROOT, "tools", "unity_versions.json")
CORPUS_DIR = os.path.join(ROOT, "tests", "corpus")
RESULTS = os.path.join(ROOT, ".tmp", "results", "unity")
COPIES = os.path.join(ROOT, ".tmp", "unity", "projects")
POLL_SECONDS = 1

TIERS = {"fast": ["editmode"], "full": ["editmode", "playmode", "corpus"],
         "editmode": ["editmode"], "playmode": ["playmode"], "corpus": ["corpus"]}
PART_NAMES = {"editmode": "EditMode", "playmode": "PlayMode", "corpus": "corpus"}
SLOW_CATEGORY = "Slow"
# Unity's own test-runner assemblies, by name or by the GUID an asmdef may reference them with.
TEST_RUNNER_REFS = {"UnityEngine.TestRunner", "UnityEditor.TestRunner",
                    "GUID:27619889b8ba8c24980f49ee34dbb44a", "GUID:0acc523941302664db1f4e527237feb3"}
SKIP_DIRS = {"Library", "Temp", "Logs", "UserSettings", "obj"}


# ----- results ----------------------------------------------------------------------------------------

def parse_results(xml_text):
    """The test cases of an NUnit 3 result file (what Unity's -testResults writes), in file order:
    [{"name", "status": "pass" | "fail" | "skip", "seconds", "message"}]. Only "Passed" is a pass and only
    "Skipped" a skip; Failed, Inconclusive, Warning and anything else count as failures."""
    cases = []
    for tc in ET.fromstring(xml_text).iter("test-case"):
        result = tc.get("result", "")
        status = {"Passed": "pass", "Skipped": "skip"}.get(result, "fail")
        parts = []
        for tag in ("failure", "reason"):
            node = tc.find(tag)
            if node is not None:
                parts += [(node.findtext(t) or "").rstrip() for t in ("message", "stack-trace")]
        message = "\n".join(p for p in parts if p.strip())
        if status == "fail" and not message:
            message = "result: " + (result or "missing")
        try:
            seconds = float(tc.get("duration", 0))
        except ValueError:
            seconds = 0.0
        cases.append({"name": tc.get("fullname") or tc.get("name", "?"), "status": status,
                      "seconds": seconds, "message": message})
    return cases


def case_lines(cases, max_message_lines=20):
    lines = []
    for c in cases:
        lines.append(f"{c['status'].upper()} {c['name']} {c['seconds']:.1f}s")
        if c["status"] != "pass" and c["message"]:
            msg = c["message"].splitlines()
            lines += ["    " + m for m in msg[:max_message_lines]]
            if len(msg) > max_message_lines:
                lines.append(f"    ... {len(msg) - max_message_lines} more lines")
    return lines


def outcome(rc, cases, expected, filtered):
    """"ok", "none" or "FAIL" for one part. cases is None when Unity wrote no readable results (compile
    error, crash, timeout). expected is how many test assemblies of that kind exist; filtered is True when
    a --filter narrowed the run, so an empty run is no surprise."""
    if cases is None or rc != 0 or any(c["status"] == "fail" for c in cases):
        return "FAIL"
    if not cases:
        return "none" if expected == 0 or filtered else "FAIL"
    if not any(c["status"] == "pass" for c in cases):
        return "FAIL"
    return "ok"


def counts(cases):
    cases = cases or []
    return {s: sum(1 for c in cases if c["status"] == s) for s in ("pass", "fail", "skip")}


def summary_line(status, version, part, cases, rc, seconds):
    n = counts(cases)
    return (f"{status:4s} [{version}] {PART_NAMES.get(part, part):9s} pass={n['pass']} fail={n['fail']} "
            f"skip={n['skip']} rc={rc} {seconds:.1f}s")


# ----- project, assemblies, editors -------------------------------------------------------------------

def project_version_from_text(text):
    m = re.search(r"^m_EditorVersion:\s*(\S+)", text, re.M)
    return m.group(1) if m else None


def project_version(project):
    with open(os.path.join(project, "ProjectSettings", "ProjectVersion.txt"), encoding="utf-8") as fh:
        return project_version_from_text(fh.read())


def test_assemblies(roots):
    """{"editmode": [...], "playmode": [...]}: the test assemblies (asmdefs that reference Unity's test
    runner) under roots. Editor-only ones hold edit-mode tests; the rest are play-mode tests. Unity's
    generated folders and folders ending in "~" (which Unity skips) are left out."""
    found = {"editmode": [], "playmode": []}
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.endswith("~"))
            for f in sorted(filenames):
                if not f.endswith(".asmdef"):
                    continue
                try:
                    with open(os.path.join(dirpath, f), encoding="utf-8-sig") as fh:
                        data = json.load(fh)
                except (OSError, ValueError):
                    continue
                if not TEST_RUNNER_REFS & set(data.get("references", [])):
                    continue
                kind = "editmode" if data.get("includePlatforms") == ["Editor"] else "playmode"
                found[kind].append(data.get("name", f[:-7]))
    return {k: sorted(v) for k, v in found.items()}


def supported_versions():
    with open(VERSIONS_FILE, encoding="utf-8") as fh:
        return list(json.load(fh)["supported"])


def _version_key(v):
    return [int(x) for x in re.findall(r"\d+", v)]


def _series(v):
    return ".".join(v.split(".")[:2])


def hub_editor_dirs():
    if sys.platform == "win32":
        return [os.path.join(os.environ.get("ProgramFiles", "C:\\Program Files"), "Unity", "Hub", "Editor")]
    if sys.platform == "darwin":
        return ["/Applications/Unity/Hub/Editor"]
    return [os.path.join(os.path.expanduser("~"), "Unity", "Hub", "Editor")]


def editor_exe(version_dir):
    if sys.platform == "win32":
        return os.path.join(version_dir, "Editor", "Unity.exe")
    if sys.platform == "darwin":
        return os.path.join(version_dir, "Unity.app", "Contents", "MacOS", "Unity")
    return os.path.join(version_dir, "Editor", "Unity")


def installed_editors():
    """{version: executable} for the editors in the Unity Hub folder."""
    found = {}
    for base in hub_editor_dirs():
        if os.path.isdir(base):
            for v in os.listdir(base):
                exe = editor_exe(os.path.join(base, v))
                if os.path.isfile(exe):
                    found[v] = exe
    return found


def select_editors(installed, supported):
    """The installed editors whose series (e.g. 6000.0) is one of the supported versions' series."""
    series = {_series(v) for v in supported}
    return sorted(((v, exe) for v, exe in installed.items() if _series(v) in series),
                  key=lambda item: _version_key(item[0]))


def version_of_exe(exe):
    """The version folder the Hub installs an editor in (…/Editor/<version>/Editor/Unity.exe), or None."""
    p = os.path.abspath(exe)
    while True:
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent
        if re.fullmatch(r"\d+\.\d+\.\d+[abfp]\d+", os.path.basename(p)):
            return os.path.basename(p)


def dropped_packages(exe):
    """The packages this editor's own list marks as no longer supported on its version."""
    path = os.path.join(os.path.dirname(exe), "Data", "Resources", "PackageManager", "Editor", "manifest.json")
    if not os.path.isfile(path):
        return set()
    with open(path, encoding="utf-8") as fh:
        return {name for name, info in json.load(fh).get("packages", {}).items() if "deprecated" in info}


def project_for(source, version, copies_root=COPIES, dropped=()):
    """The project folder to run `version` on: a copy (in place, inside unity/, Unity leaves the packages'
    scripts unbound and the package harness fails) under copies_root/<version> (Assets, Packages and ProjectSettings; the lock file is dropped and
    local file: packages point at absolute paths) that keeps its own Library between runs. The copy leaves
    out the `dropped` packages: one that no longer compiles stops every test in the project."""
    dst = os.path.join(copies_root, version)
    for sub in ("Assets", "Packages", "ProjectSettings"):
        shutil.rmtree(os.path.join(dst, sub), ignore_errors=True)
        if os.path.isdir(os.path.join(source, sub)):
            shutil.copytree(os.path.join(source, sub), os.path.join(dst, sub),
                            ignore=shutil.ignore_patterns("packages-lock.json"))
    manifest_path = os.path.join(dst, "Packages", "manifest.json")
    with open(manifest_path, encoding="utf-8") as fh:
        manifest = json.load(fh)
    for name in sorted(set(dropped) & set(manifest.get("dependencies", {}))):
        del manifest["dependencies"][name]
        print(f"note [{version}] {name} is left out: this editor no longer supports it")
    for name, ref in manifest.get("dependencies", {}).items():
        if isinstance(ref, str) and ref.startswith("file:") and not os.path.isabs(ref[5:]):
            path = os.path.normpath(os.path.join(source, "Packages", ref[5:]))
            manifest["dependencies"][name] = "file:" + path.replace("\\", "/")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    return dst


def project_in_use(project):
    """True when another editor holds the project's lock file (Windows locks it while the project is open;
    elsewhere this check can't see it and Unity itself refuses the second instance)."""
    lock = os.path.join(project, "Temp", "UnityLockfile")
    if not os.path.exists(lock):
        return False
    try:
        with open(lock, "a"):
            return False
    except PermissionError:
        return True


# ----- running ------------------------------------------------------------------------------------------

def build_command(exe, project, part, results, log, fast=False, filt=None, graphics=None):
    """graphics None: the full tier renders, so the time-lapse clips run (the review on #173, problem 9); fast doesn't."""
    cmd = [exe, "-batchmode"]
    if not (not fast if graphics is None else graphics):
        cmd.append("-nographics")
    cmd += ["-projectPath", project, "-runTests", "-testPlatform", PART_NAMES[part],
            "-testResults", results, "-logFile", log]
    if fast:
        cmd += ["-testCategory", "!" + SLOW_CATEGORY]
    if filt:
        cmd += ["-testFilter", filt]
    return cmd


def _log_problems(log_path, tail=30):
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return ["(no log at " + log_path + ")"]
    errors = list(dict.fromkeys(line.strip() for line in lines if "error CS" in line))
    return errors[:20] if errors else lines[-tail:]


def _save(version, part, rc, seconds, cases, log_name):
    d = os.path.join(RESULTS, version)
    res = {"source": "unity", "unity": version, "part": PART_NAMES[part], "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "rc": rc, "seconds": round(seconds, 1), "log": log_name,
           "tests": [{"name": c["name"], "ok": c["status"] == "pass", "status": c["status"]} for c in cases or []]}
    with open(os.path.join(d, part + ".json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)


def run_unity(cmd, progress, timeout, test_timeout):
    """Unity's exit code; "hung" when no test started or ended for test_timeout seconds, "timeout" after timeout
    seconds in all. Either way Unity is stopped. The first test may take longer: Unity imports and compiles first."""
    end = time.time() + timeout
    proc = subprocess.Popen(cmd, env={**os.environ, "HINDSIGHT_TEST_PROGRESS": progress})
    try:
        while True:
            try:
                return proc.wait(timeout=POLL_SECONDS)
            except subprocess.TimeoutExpired:
                if os.path.exists(progress) and time.time() - os.path.getmtime(progress) > test_timeout:
                    return "hung"
                if time.time() > end:
                    return "timeout"
    finally:
        if proc.poll() is None:
            if os.name == "nt":   # Unity's children too: they keep the log open
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
            if proc.poll() is None:
                proc.kill()
            proc.wait()


def read_progress(text):
    """(cases, done, running) from the lines TestProgress.cs wrote: the results of a run that was stopped, the names
    of all tests and fixtures that ended, and the test (or fixture) it was stopped in, None between tests."""
    cases, done, running = [], [], []
    for line in text.splitlines():
        f = line.split("\t")
        if f[0] == "started" and len(f) == 2 and f[1] not in running:
            running.append(f[1])
        if f[0] != "finished" or len(f) < 6:
            continue
        name, kind, result, seconds, message = f[1:6]
        if name in running:
            running.remove(name)
        done.append(name)
        # A fixture that failed with no failed test of its own: its set-up did.
        own = result == "Failed" and not name.endswith(".dll") and not any(
            c["status"] == "fail" and c["name"].startswith(name) for c in cases)
        if kind == "case" or own:
            cases.append({"name": name, "status": {"Passed": "pass", "Skipped": "skip"}.get(result, "fail"),
                          "seconds": float(seconds), "message": message})
    return cases, done, running[-1] if running else None


def filter_without(filt, names):
    """The -testFilter value for filt without the named tests and fixtures."""
    top = [n for n in names if not any(n.startswith((o + ".", o + "(")) for o in names)]
    left_out = "!^(" + "|".join(re.escape(n).replace(";", ".") for n in top) + r")($|[.(])"
    return f"{filt};{left_out}" if filt else left_out


def run_part(exe, version, project, part, fast=False, filt=None, graphics=None, timeout=3600, test_timeout=300):
    d = os.path.join(RESULTS, version)
    os.makedirs(d, exist_ok=True)
    results, log = os.path.join(d, part + ".xml"), os.path.join(d, part + ".log")
    progress = os.path.join(d, part + ".progress")
    for stale in (results, log, progress, os.path.join(d, part + ".json")):
        if os.path.exists(stale):
            os.remove(stale)
    expected = len(test_assemblies(ASMDEF_ROOTS)[part])
    if expected == 0:   # Unity in batchmode with no play-mode test assembly hangs instead of exiting
        print(f"none [{version}] {PART_NAMES[part]:9s} no {PART_NAMES[part]} test assemblies in unity/; "
              f"Unity not started", flush=True)
        return "none"
    if project_in_use(project):
        print(f"FAIL [{version}] {PART_NAMES[part]:9s} another Unity editor has {project} open; close it first",
              flush=True)
        return "FAIL"
    t = time.time()
    stopped, left_out = [], []   # results of the runs a hanging test ended, and what the next run leaves out
    while True:
        cmd = build_command(exe, project, part, results, log, fast,
                            filter_without(filt, left_out) if left_out else filt, graphics)
        try:
            rc = run_unity(cmd, progress, timeout - (time.time() - t), test_timeout)
        except OSError as e:
            rc = f"not started ({e})"
        if rc not in ("hung", "timeout") or os.path.exists(results) or not os.path.exists(progress):
            break
        with open(progress, encoding="utf-8", errors="replace") as fh:
            ran, done, running = read_progress(fh.read())
        os.remove(progress)
        stopped += ran + [{"name": running or "(between two tests)", "status": "fail", "seconds": 0.0,
                           "message": f"stopped here ({rc}): no result after {test_timeout if rc == 'hung' else timeout} s"}]
        left_out += done + [running]
        if rc == "timeout" or running is None:
            break
        print(f"note [{version}] {running} hung; going on without it", flush=True)
        # A new name, no rename: a child of the stopped Unity can hold the log a moment longer.
        log = os.path.join(d, f"{part}-after-hung{len([c for c in stopped if 'stopped here' in c['message']])}.log")
    seconds = time.time() - t
    cases = None
    if os.path.exists(results):
        try:
            with open(results, encoding="utf-8-sig") as fh:
                cases = parse_results(fh.read())
        except (OSError, ET.ParseError):
            cases = None
    if stopped:
        cases = stopped + (cases or [])
    status = outcome(0 if rc == 0 else 1, cases, expected, bool(filt))
    if cases is not None:
        _save(version, part, rc, seconds, cases, os.path.basename(log))
        print("\n".join(case_lines(cases)))
    print(summary_line(status, version, part, cases, rc, seconds), flush=True)
    if cases is None:
        print(f"    no results from Unity (exit code {rc}); from {log}:")
        print("\n".join("    " + line for line in _log_problems(log)))
    elif status == "FAIL" and not cases:
        print(f"    no test ran, but these test assemblies exist: {', '.join(test_assemblies(ASMDEF_ROOTS)[part])}")
    return status


def run_corpus(version):
    """The corpus replay: every tests/corpus/ case replayed on the Unity binding and compared with what
    the Blender add-on recorded. A stub until the engine bridge (#189) exists; it never fails."""
    n = sum(len(fs) for _, _, fs in os.walk(CORPUS_DIR)) if os.path.isdir(CORPUS_DIR) else 0
    print(f"skip [{version}] {'corpus':9s} the corpus replay waits for the engine bridge (#189); "
          f"{n} corpus files in tests/corpus/ are ready for it", flush=True)
    return "skip"


def report(files, label="ci"):
    """CI: per-test lines and a part line for each NUnit result file, plus a table in the job summary.
    The part (EditMode or PlayMode) comes from the file name, as GameCI names them."""
    assemblies = test_assemblies(ASMDEF_ROOTS)
    rows, failed = [], False
    for path in files:
        name = os.path.basename(path).lower()
        part = "playmode" if "playmode" in name else "editmode" if "editmode" in name else None
        cases = None
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8-sig") as fh:
                    cases = parse_results(fh.read())
            except (OSError, ET.ParseError):
                cases = None
        status = outcome(0, cases, len(assemblies[part]) if part else 0, False)
        if cases is not None:
            print("\n".join(case_lines(cases)))
        print(summary_line(status, label, part or os.path.basename(path), cases, 0 if cases is not None else "-", 0)
              + ("" if cases is not None else f"  no readable results in {path}"), flush=True)
        failed |= status == "FAIL"
        n = counts(cases)
        rows.append(f"| {PART_NAMES.get(part, os.path.basename(path))} | {status} | {n['pass']} | {n['fail']} | {n['skip']} |")
        rows += [f"| &nbsp;&nbsp;{c['name']} | {c['status'].upper()} | | | |" for c in cases or [] if c["status"] != "pass"]
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"### Unity {label}\n\n| Part | Result | Pass | Fail | Skip |\n|---|---|---|---|---|\n")
            fh.write("\n".join(rows) + "\n\n")
    return 1 if failed else 0


def editors(choice):
    """[(version, exe)] for --unity: None (the test project's version), "all", or a path."""
    if choice == "all":
        return select_editors(installed_editors(), supported_versions())
    if choice:
        return [(version_of_exe(choice) or project_version(TEST_PROJECT), choice)]
    want = project_version(TEST_PROJECT)
    exe = installed_editors().get(want)
    return [(want, exe)] if exe else []


def main(argv=None):
    ap = argparse.ArgumentParser(prog="unity_tests.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("what", nargs="?", default="fast", choices=sorted(TIERS) + ["report", "versions"])
    ap.add_argument("files", nargs="*", help="report: NUnit result files")
    ap.add_argument("--unity", default=os.environ.get("UNITY_EXE"), help='editor executable, or "all"')
    ap.add_argument("--filter", dest="filt", help="Unity -testFilter")
    ap.add_argument("--graphics", action="store_true", help="run without -nographics")
    ap.add_argument("--timeout", type=int, default=3600, help="seconds per part")
    ap.add_argument("--test-timeout", type=int, default=300,
                    help="seconds one test may take before Unity is stopped and the rest runs without it")
    ap.add_argument("--label", help="report and corpus: the version to name in the part lines")
    ap.add_argument("--json", action="store_true", help="versions: print a JSON list")
    a = ap.parse_args(argv)

    if a.what == "versions":
        versions = supported_versions()
        if a.json:
            print(json.dumps(versions))
        else:
            installed = installed_editors()
            for v in versions:
                print(f"{v}  {'installed' if v in installed else 'not installed'}")
        return 0
    if a.what == "report":
        return report(a.files, a.label or "ci")

    if TIERS[a.what] == ["corpus"]:                 # needs no editor yet, so CI runs it on the bare host
        targets = [(a.label or project_version(TEST_PROJECT), None)]
    else:
        targets = editors(a.unity)
    if not targets:
        print(f"FAIL no Unity editor found for {a.unity or project_version(TEST_PROJECT)}; installed: "
              f"{', '.join(sorted(installed_editors(), key=_version_key)) or 'none'}. Use --unity PATH or UNITY_EXE.")
        return 1
    failed, t0 = [], time.time()
    for version, exe in targets:
        project = project_for(TEST_PROJECT, version, dropped=dropped_packages(exe) if exe else ())
        for part in TIERS[a.what]:
            if part == "corpus":
                run_corpus(version)
                continue
            status = run_part(exe, version, project, part, fast=a.what == "fast", filt=a.filt,
                              graphics=a.graphics or None, timeout=a.timeout, test_timeout=a.test_timeout)
            if status == "FAIL":
                failed.append(f"{version} {PART_NAMES[part]}")
    print(f"{a.what}: {'failed: ' + ', '.join(failed) if failed else 'no failures'} "
          f"({len(targets)} editor{'s' if len(targets) != 1 else ''}, {time.time() - t0:.1f}s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
