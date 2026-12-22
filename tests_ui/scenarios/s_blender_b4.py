"""B4 (D225), reproduced without Hindsight: a Blender bug, not a Hindsight test.

    python tests_ui/hs_ui.py run blender_b4 --fresh --no-install --profile b4

An extension whose wheel holds a compiled module (a copy of this Blender's own winsound.pyd) is installed, enabled
and uninstalled through Blender's own operators. On Windows Blender can't delete the loaded module, prints
`Failed to remove: ... PermissionError` and moves it aside to delete at the next start. Passes while Blender does so.
"""
import os
import shutil
import sys
import tempfile
import zipfile

import bpy

MANIFEST = '''schema_version = "1.0.0"
id = "lockdemo"
version = "1.0.0"
name = "Lock demo"
tagline = "A compiled module in a wheel"
maintainer = "nobody"
type = "add-on"
blender_version_min = "4.2.0"
license = ["SPDX:GPL-3.0-or-later"]
wheels = ["./wheels/lockdemo_native-1.0-py3-none-win_amd64.whl"]
'''
INIT = '''def register():
    import lockdemo_native.winsound  # the compiled module: Windows locks its file while it is loaded


def unregister():
    pass
'''


def run(d):
    yield 1.0
    d.key("ESC")
    tmp = tempfile.mkdtemp(prefix="lockdemo_")
    whl = os.path.join(tmp, "lockdemo_native-1.0-py3-none-win_amd64.whl")
    with zipfile.ZipFile(whl, "w") as z:
        z.writestr("lockdemo_native/__init__.py", "")
        z.write(os.path.join(sys.prefix, "DLLs", "winsound.pyd"), "lockdemo_native/winsound.pyd")
        z.writestr("lockdemo_native-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: lockdemo_native\nVersion: 1.0\n")
        z.writestr("lockdemo_native-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: py3-none-win_amd64\n")
        z.writestr("lockdemo_native-1.0.dist-info/RECORD",
                   "lockdemo_native/__init__.py,,\nlockdemo_native/winsound.pyd,,\n"
                   "lockdemo_native-1.0.dist-info/METADATA,,\nlockdemo_native-1.0.dist-info/WHEEL,,\n"
                   "lockdemo_native-1.0.dist-info/RECORD,,\n")
    ext = os.path.join(tmp, "lockdemo-1.0.0.zip")
    with zipfile.ZipFile(ext, "w") as z:
        z.writestr("blender_manifest.toml", MANIFEST)
        z.writestr("__init__.py", INIT)
        z.write(whl, "wheels/lockdemo_native-1.0-py3-none-win_amd64.whl")
    d.check("Hindsight is not installed", not any("hindsight" in m for m in sys.modules), [m for m in sys.modules if "hindsight" in m])
    with d.override():
        r = bpy.ops.extensions.package_install_files(filepath=ext, repo="user_default", enable_on_install=True)
    yield 1.0
    mod = sys.modules.get("lockdemo_native.winsound")
    d.check("installed, enabled, the compiled module loaded", r == {"FINISHED"} and mod is not None, (r, mod))
    d.note("pyd", getattr(mod, "__file__", None))
    mark = d.console_mark()
    idx = next(i for i, rp in enumerate(bpy.context.preferences.extensions.repos) if rp.module == "user_default")
    with d.override():
        r = bpy.ops.extensions.package_uninstall(repo_index=idx, pkg_id="lockdemo")
    yield 1.5
    log = d.console_since(mark)
    lines = [ln for ln in log.splitlines() if "Failed to remove" in ln]
    d.note("uninstall_console", lines)
    d.check("uninstall finished", r == {"FINISHED"}, r)
    d.check("Blender prints 'Failed to remove: ... PermissionError' for the wheel's loaded module",
            any("winsound.pyd" in ln and "PermissionError" in ln for ln in lines), lines)
    local = os.path.join(os.environ["BLENDER_USER_EXTENSIONS"], ".local")
    site = os.path.dirname(os.path.dirname(mod.__file__))
    d.check("Blender moves it aside and lists it for removal at the next start",
            not os.path.isdir(os.path.join(site, "lockdemo_native")) and os.path.isfile(os.path.join(local, ".~stale~")),
            os.listdir(site))
    shutil.rmtree(tmp, ignore_errors=True)
