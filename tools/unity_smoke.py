"""Smoke-test the Unity package on one installed editor version, from a user's project.

    python tools/unity_smoke.py 6000.4.0f1               # adds a row to .tmp/results/unity/smoke.tsv
    python tools/unity_smoke.py 6000.7.1f1 --from 6000.0.56f1    # a second project gets only the scene and history that run saved

Checks, in a new project that has only this package: it installs and compiles (errors and our own warnings),
records, walks back and forward, saves, exports a video, reopens, and is removed without breaking the scene.
Only an editor that is already in the Unity Hub folder is used; none is fetched. It needs graphics (the video renders). Exit code 0 when every check passed.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from unity_tests import RESULTS, ROOT, UNITY_DIR, installed_editors  # noqa: E402

DRIVERS = os.path.join(ROOT, "tools", "unity_smoke")
WORK = os.path.join(ROOT, ".tmp", "unity", "smoke")
CHECKS = ["compile", "record", "walk", "save", "video", "reopen", "remove"]


def unity(exe, project, name, method, timeout=1200):
    """One batchmode run: (exit code, log text). Kills an editor that hangs."""
    log = os.path.join(project, name + ".log")
    p = subprocess.Popen([exe, "-batchmode", "-projectPath", project, "-logFile", log, "-executeMethod", method])
    try:
        rc = p.wait(timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = "timeout"
    with open(log, encoding="utf-8", errors="replace") as fh:
        return rc, fh.read()


def problems(log):
    """Compiler errors, and compiler warnings from our own files, once each."""
    found = re.findall(r"^.*?: (?:error CS|warning CS).*$", log, re.M)
    ours = ("com.hindsight", UNITY_DIR.replace("\\", "/").lower())
    return sorted({m.strip() for m in found
                   if "error CS" in m or any(o in m.replace("\\", "/").lower() for o in ours)})


def write_project(project, driver, package):
    os.makedirs(os.path.join(project, "Assets", "Editor"), exist_ok=True)
    os.makedirs(os.path.join(project, "Packages"), exist_ok=True)
    editor = os.path.join(project, "Assets", "Editor")
    for old in os.listdir(editor):
        os.remove(os.path.join(editor, old))
    shutil.copy(os.path.join(DRIVERS, driver), editor)
    modules = ["animation", "audio", "imageconversion", "imgui", "jsonserialize", "physics", "uielements"]
    deps = {f"com.unity.modules.{m}": "1.0.0" for m in modules}
    if package:
        deps["com.hindsight"] = "file:" + UNITY_DIR.replace("\\", "/")
    with open(os.path.join(project, "Packages", "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"dependencies": deps}, fh, indent=2)


def smoke(exe, version, source=None):
    """{check: "ok" or why it failed}; a check that never ran is missing."""
    project = os.path.join(WORK, version if not source else f"{version}-from-{source}")
    shutil.rmtree(project, ignore_errors=True)
    if source:
        shutil.copytree(os.path.join(WORK, source), project, ignore=shutil.ignore_patterns(
            "*.log", ".hindsight", "Library", "Temp", "Logs", "Packages", "ProjectSettings", "UserSettings"))
    write_project(project, "HindsightSmoke.cs", package=True)
    row = {}

    def run(name, method, last):
        rc, log = unity(exe, project, name, method)
        bad = problems(log)
        if bad or "compile" not in row:
            row["compile"] = bad[0] if bad else "ok"
        row.update({m: "ok" for m in re.findall(r"^SMOKE ok (\w+)", log, re.M)})
        fail = re.search(r"^SMOKE FAIL (.*)$", log, re.M)
        if fail or rc != 0:
            missing = last if source else next((c for c in CHECKS if c not in row), last)
            row[missing] = fail.group(1) if fail else f"Unity ended with {rc}"
            return False
        return row["compile"] == "ok"

    if source:
        run("reopen", "HindsightSmoke.Reopen", "reopen")
    elif run("record", "HindsightSmoke.Record", "video") and run("reopen", "HindsightSmoke.Reopen", "reopen"):
        write_project(project, "HindsightSmokeRemoved.cs", package=False)
        run("remove", "HindsightSmokeRemoved.Check", "remove")
    shutil.rmtree(os.path.join(project, "Library"), ignore_errors=True)
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("version")
    ap.add_argument("--from", dest="source", help="reopen the scene and history this version's run saved")
    a = ap.parse_args()
    t0, exe = time.time(), installed_editors().get(a.version)
    if exe is None:
        raise SystemExit(f"FAIL Unity {a.version} is not installed")
    row = smoke(exe, a.version, a.source)
    wanted = ["compile", "reopen"] if a.source else CHECKS
    table = os.path.join(RESULTS, "smoke.tsv")
    os.makedirs(RESULTS, exist_ok=True)
    new = not os.path.exists(table)
    with open(table, "a", encoding="utf-8") as fh:
        if new:
            fh.write("\t".join(["version", *CHECKS, "seconds"]) + "\n")
        name = a.version + (f" from {a.source}" if a.source else "")
        fh.write("\t".join([name, *(row.get(c, "-") for c in CHECKS), f"{time.time() - t0:.0f}"]) + "\n")
    for c in wanted:
        print(f"{'PASS' if row.get(c) == 'ok' else 'FAIL'} [{a.version}] {c}: {row.get(c, 'did not run')}")
    return 0 if all(row.get(c) == "ok" for c in wanted) else 1


if __name__ == "__main__":
    sys.exit(main())
