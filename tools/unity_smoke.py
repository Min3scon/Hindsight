"""Smoke-test the Unity package on one editor version: get the editor, test, note the result, remove the editor.

    python tools/unity_smoke.py 6000.4.0f1               # adds a row to .tmp/results/unity/smoke.tsv
    python tools/unity_smoke.py 6000.7.1f1 --from 6000.0.56f1    # only reopen what that version's run saved
    python tools/unity_smoke.py 6000.4.0f1 --keep        # leave the editor installed

Checks, in a new project that has only this package: it installs and compiles (errors and our own warnings),
records, walks back and forward, saves, exports a video, reopens, and is removed without breaking the scene.
An editor already in the Unity Hub folder is used and never removed. Windows only: any other version comes from
Unity's release API and server, signature checked, and is installed silently, so run it from an elevated shell.
It needs graphics (the video renders). Exit code 0 when every check passed.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from unity_tests import RESULTS, ROOT, UNITY_DIR, editor_exe, hub_editor_dirs, installed_editors  # noqa: E402

API = "https://services.api.unity.com/unity/editor/release/v1/releases?platform=WINDOWS&architecture=X86_64&version="
DRIVERS = os.path.join(ROOT, "tools", "unity_smoke")
WORK = os.path.join(ROOT, ".tmp", "unity", "smoke")
CHECKS = ["compile", "record", "walk", "save", "video", "reopen", "remove"]
GB = 1e9
# Unity's installer needs about 15.5 GB while it unpacks 9 GB (measured on 6000.7.1f1).
INSTALL_PEAK, KEEP_FREE = 16 * GB, {"c": 12 * GB, "d": 10 * GB}


def spare(path):
    """Free bytes on the path's drive beyond what must stay free there."""
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    return shutil.disk_usage(drive + os.sep).free - KEEP_FREE.get(drive[:1].lower(), 5 * GB)


def release(version):
    with urllib.request.urlopen(API + version, timeout=60) as r:
        for item in json.load(r)["results"]:
            if item["version"] == version:
                return item["downloads"][0]
    raise SystemExit(f"FAIL {version} is not in Unity's release list")


def install(version):
    folder = os.path.join(hub_editor_dirs()[0], version)
    if os.path.exists(folder):                       # not ours: uninstall() would delete it
        raise SystemExit(f"FAIL {folder} already exists without an editor; look at it first")
    download = release(version)
    setup = os.path.join(WORK, f"UnitySetup64-{version}.exe")
    os.makedirs(WORK, exist_ok=True)
    if not download["url"].startswith("https://download.unity3d.com/"):
        raise SystemExit(f"FAIL not Unity's download server: {download['url']}")
    if spare(setup) < download["downloadSize"]["value"] or spare(folder) < INSTALL_PEAK:
        raise SystemExit(f"FAIL not enough disk space to install {version}")
    try:
        urllib.request.urlretrieve(download["url"], setup)
        signer = subprocess.run(["powershell", "-NoProfile", "-Command",
                                 f"$s = Get-AuthenticodeSignature '{setup}'; \"$($s.Status) $($s.SignerCertificate.Subject)\""],
                                capture_output=True, text=True).stdout
        if not signer.startswith("Valid CN=Unity Technologies"):
            raise SystemExit(f"FAIL the installer is not signed by Unity: {signer.strip()}")
        # NSIS takes /D last and unquoted, spaces and all.
        p = subprocess.Popen(f'"{setup}" /S /D={folder}')
        while p.poll() is None:
            if spare(folder) < 0:
                p.kill()
                raise SystemExit(f"FAIL stopped installing {version}: the disk was about to run full; remove {folder}")
            time.sleep(1)
    finally:
        if os.path.exists(setup):
            os.remove(setup)
    if not os.path.isfile(editor_exe(folder)):
        raise SystemExit(f"FAIL the installer left no editor (exit code {p.returncode})")
    return editor_exe(folder)


def uninstall(version):
    folder = os.path.join(hub_editor_dirs()[0], version)
    subprocess.run(f'"{os.path.join(folder, "Editor", "Uninstall.exe")}" /S')
    for _ in range(300):                             # the uninstaller works on in a copy of itself
        if not os.path.exists(editor_exe(folder)):
            break
        time.sleep(1)
    shutil.rmtree(folder, ignore_errors=True)
    if os.path.exists(folder):
        print(f"WARN {folder} is not fully removed")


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
            "*.log", "Library", "Temp", "Logs", "Packages", "ProjectSettings", "UserSettings"))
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
    ap.add_argument("--keep", action="store_true", help="leave an editor this run installed in place")
    a = ap.parse_args()
    t0, exe = time.time(), installed_editors().get(a.version)
    installed = exe is None
    exe = exe or install(a.version)
    try:
        row = smoke(exe, a.version, a.source)
    finally:
        if installed and not a.keep:
            uninstall(a.version)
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
