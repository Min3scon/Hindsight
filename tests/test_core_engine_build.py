"""The engine and the add-on must belong together (#396): an update while Blender runs leaves the old engine loaded, and
on Windows a half-removed one on disk. The rules, with a pretend extension in a temporary folder; no bpy."""
import glob, os, platform, shutil, subprocess, sys, tempfile, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import tests.runner as R                   # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SENTENCE = "Restart Blender to finish updating Hindsight."


def _wheel():
    """The committed wheel for this platform."""
    ext = {"win32": "win_", "darwin": "macosx_"}.get(sys.platform, "manylinux")
    arm = platform.machine().lower() in ("arm64", "aarch64")
    return next(w for w in glob.glob(os.path.join(ROOT, "hindsight", "wheels", "*.whl"))
                if ext in os.path.basename(w) and any(a in os.path.basename(w) for a in (("arm64", "aarch64") if arm else ("amd64", "x86_64"))))


def _run(change="", before=""):
    """Import the engine as the extension does, from a site folder `change` was done to."""
    tmp = tempfile.mkdtemp(prefix="hs_build_")
    try:
        pkg = os.path.join(tmp, "ext", "bl_ext", "user_default", "hindsight")
        for sub in ("core", "wheels"):
            shutil.copytree(os.path.join(ROOT, "hindsight", sub), os.path.join(pkg, sub))
        for d in (pkg, os.path.dirname(pkg), os.path.dirname(os.path.dirname(pkg))):
            open(os.path.join(d, "__init__.py"), "w").close()
        site = os.path.join(tmp, "site")
        with zipfile.ZipFile(_wheel()) as z:
            z.extractall(site)
        code = (f"import os, sys, glob\nSITE = {site!r}\n"
                # an engine installed for this Python (CI does that) would be found instead
                "sys.path[:] = [p for p in sys.path if not os.path.isdir(os.path.join(p, 'hindsight_native'))]\n"
                f"sys.path[:0] = [SITE, {os.path.dirname(os.path.dirname(os.path.dirname(pkg)))!r}]\n"
                f"ENGINE = os.path.join(SITE, 'hindsight_native')\n{change}\n{before}\n"
                "try:\n    from bl_ext.user_default.hindsight.core import native\n    print('LOADED')\n"
                "except ImportError as err:\n    print(type(err).__name__, err, 'IMPORTED', 'hindsight_native' in sys.modules)\n")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}      # a second engine there would be found
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stderr[-1500:]
        return r.stdout.strip()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_own_engine_loads():
    assert _run() == "LOADED"


def test_same_engine_switched_off_and_on_loads():
    again = ("from bl_ext.user_default.hindsight.core import native\n"
             "for n in [n for n in sys.modules if n.startswith('bl_ext')]: del sys.modules[n]")
    assert _run(before=again) == "LOADED"


def test_old_engine_still_loaded_asks_for_a_restart():
    """Same API number, loaded by the version before the update: never used with the new add-on."""
    out = _run(before="import hindsight_native")
    assert out.startswith("EngineMissing " + SENTENCE), out


def test_other_build_on_disk_is_not_loaded():
    """Same version and API number, other bytes: refused before it is loaded, or it couldn't be replaced."""
    out = _run("open(os.path.join(ENGINE, '__init__.py'), 'a').write('# other build')")
    assert out.startswith("EngineMissing ") and out.endswith("IMPORTED False"), out


def test_half_removed_engine_is_not_loaded():
    """What Windows leaves: the locked file alone."""
    out = _run("os.remove(os.path.join(ENGINE, '__init__.py'))")
    assert out.startswith("EngineMissing ") and out.endswith("IMPORTED False"), out


def main():
    for t in (test_own_engine_loads, test_same_engine_switched_off_and_on_loads,
              test_old_engine_still_loaded_asks_for_a_restart, test_other_build_on_disk_is_not_loaded,
              test_half_removed_engine_is_not_loaded):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
