"""Export unity/ (Editor, Plugins, Prefs, package.json, README; no tests, no test project) as a .unitypackage.

    python tools/build_unitypackage.py [--unity PATH_TO_Unity.exe] [--out dist/Hindsight.unitypackage]

Copies those files, with their .meta files (so GUIDs survive), into a scratch Unity project under
Assets/Plugins/Hindsight (the path the original package used) and runs the editor's batchmode
-exportPackage on it. Without --unity (release CI has no Unity licence) the same archive is written
directly from the .meta GUIDs. Nothing is uploaded.
"""
import argparse, io, os, pathlib, re, shutil, subprocess, tarfile, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITY = os.path.join(ROOT, "unity")
DEST = "Assets/Plugins/Hindsight"
TOP = ("Editor", "Plugins", "Prefs")  # folders, each with its .meta; plus the two files below
TOP_FILES = ("package.json", "README.md")


def package_files():
    """Paths (relative to unity/) that go into the package."""
    out = []
    for t in TOP:
        out.append(t + ".meta")
        for d, _, fs in os.walk(os.path.join(UNITY, t)):
            out += [os.path.relpath(os.path.join(d, f), UNITY).replace(os.sep, "/") for f in fs]
    for f in TOP_FILES:
        out += [f, f + ".meta"]
    return sorted(out)


def check_paths(paths):
    """Problems in an exported package's asset paths."""
    p = [f"{x} must not be in the package" for x in paths if "/Tests" in x or ".TestProject" in x]
    for need in ("package.json", "Editor/", "Plugins/"):
        if not any(x.startswith(DEST + "/" + need) for x in paths):
            p.append(f"{need} is missing")
    return p


def package_paths(pkg):
    """Asset paths inside a .unitypackage (a tar.gz of <guid>/pathname, asset, asset.meta)."""
    with tarfile.open(pkg) as t:
        return [t.extractfile(m).read().decode().splitlines()[0] for m in t.getmembers()
                if m.name.endswith("/pathname")]


def write_package(out):
    """The same archive without Unity: one <guid>/ folder per .meta file, the GUID read from it."""
    files = package_files()
    orphans = [r for r in files if not r.endswith(".meta") and r + ".meta" not in files]
    if orphans:
        raise SystemExit("no .meta file for:\n  " + "\n  ".join(orphans))
    with tarfile.open(out, "w:gz") as t:
        def add(name, data=None):
            info = tarfile.TarInfo(name)
            info.mode, info.mtime = 0o777, int(time.time())  # as Unity's exporter writes them
            if data is None:
                info.type = tarfile.DIRTYPE
            else:
                info.size = len(data)
            t.addfile(info, io.BytesIO(data or b""))

        for r in files:
            if not r.endswith(".meta"):
                continue
            meta = pathlib.Path(UNITY, r).read_bytes()
            guid = re.search(rb"^guid: ([0-9a-f]{32})\s*$", meta, re.M).group(1).decode()
            asset = os.path.join(UNITY, r[:-5])
            add(guid)
            if os.path.isfile(asset):
                add(guid + "/asset", pathlib.Path(asset).read_bytes())
            add(guid + "/asset.meta", meta)
            add(guid + "/pathname", f"{DEST}/{r[:-5]}".encode())


def export_with_unity(unity, out):
    with tempfile.TemporaryDirectory() as proj:
        for r in package_files():
            dst = os.path.join(proj, DEST, r)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(UNITY, r), dst)
        os.makedirs(os.path.join(proj, "Packages"))
        open(os.path.join(proj, "Packages", "manifest.json"), "w").write('{"dependencies": {}}')
        os.makedirs(os.path.join(proj, "ProjectSettings"))
        shutil.copyfile(os.path.join(UNITY, ".TestProject/ProjectSettings/ProjectVersion.txt"),
                        os.path.join(proj, "ProjectSettings", "ProjectVersion.txt"))
        log = os.path.join(proj, "export.log")
        r = subprocess.run([unity, "-batchmode", "-nographics", "-quit", "-projectPath", proj, "-logFile", log,
                            "-exportPackage", DEST, out])
        if r.returncode or not os.path.isfile(out):
            tail = "".join(open(log, errors="replace").readlines()[-30:]) if os.path.isfile(log) else ""
            raise SystemExit(f"Unity export failed (rc={r.returncode}); log tail:\n{tail}")


def build(unity, out):
    """Exports with the Unity editor at `unity`; without one, writes the archive directly."""
    out = os.path.abspath(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if unity:
        export_with_unity(unity, out)
    else:
        write_package(out)
    bad = check_paths(package_paths(out))
    if bad:
        raise SystemExit("package problems:\n  " + "\n  ".join(bad))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--unity", default=os.environ.get("UNITY_EXE"))
    a.add_argument("--out", default=os.path.join(ROOT, "dist", "Hindsight.unitypackage"))
    a = a.parse_args()
    build(a.unity, a.out)
    print("built", a.out)
