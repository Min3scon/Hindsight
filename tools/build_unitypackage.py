"""Export unity/ (Editor, Plugins, Prefs, package.json, README; no tests, no test project) as a .unitypackage.

    python tools/build_unitypackage.py --unity PATH_TO_Unity.exe [--out dist/Hindsight.unitypackage]

Copies those files, with their .meta files (so GUIDs survive), into a scratch Unity project under
Assets/Plugins/Hindsight (the path the original package used) and runs the editor's batchmode
-exportPackage on it. Nothing is uploaded.
"""
import argparse, os, shutil, subprocess, sys, tarfile, tempfile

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


def build(unity, out):
    out = os.path.abspath(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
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
    bad = check_paths(package_paths(out))
    if bad:
        raise SystemExit("package problems:\n  " + "\n  ".join(bad))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--unity", default=os.environ.get("UNITY_EXE"))
    a.add_argument("--out", default=os.path.join(ROOT, "dist", "Hindsight.unitypackage"))
    a = a.parse_args()
    if not a.unity:
        sys.exit("give --unity or set UNITY_EXE")
    build(a.unity, a.out)
    print("built", a.out)
