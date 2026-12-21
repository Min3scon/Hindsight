"""#15: a downloaded extension (.zip with blender_manifest.toml) is loaded through Blender's extension install API
(bpy.ops.extensions.package_install_files into the user repository), not by putting its folder on sys.path: the
module is bl_ext.user_default.<id>, its file lives in that repository, and no scratch folder is left on sys.path."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile, zipfile

import bpy

import tests.harness as H
from tests import addon_harness as AH

ID = "hs_ext_fake"
MANIFEST = f'''schema_version = "1.0.0"
id = "{ID}"
version = "1.0.0"
name = "HS extension fake"
tagline = "Stand-in for a downloaded extension"
maintainer = "tests"
type = "add-on"
blender_version_min = "4.2.0"
license = ["SPDX:GPL-3.0-or-later"]
'''


def _dir():
    d = tempfile.mkdtemp(prefix="hs_ext_dir_")
    with zipfile.ZipFile(os.path.join(d, ID + "-1.0.0.zip"), "w") as z:
        z.writestr("blender_manifest.toml", MANIFEST)
        z.writestr("__init__.py", "from tests.addons.hs_fake_addon import register, unregister\n")
    return d


def test_extension_zip_loads_through_the_install_api():
    found = AH.find_addons(_dir())
    assert [m for m, _ in found] == ["bl_ext.user_default." + ID], found
    mod, src = found[0]
    res = AH.run_addon(mod, src, max_props=6,
                       ops=[("set strength", lambda: setattr(bpy.data.objects["A"].hsfake, "strength", 0.6))])
    assert res["status"] == "pass", res
    assert res["steps"] >= 1, res
    assert not [x for x in sys.path if "hs_ext_dir" in x or "hs_addon_zip" in x], sys.path
    m = sys.modules[mod]
    repo = next(r for r in bpy.context.preferences.extensions.repos if r.module == "user_default")
    assert os.path.realpath(m.__file__).startswith(os.path.realpath(bpy.utils.user_resource("EXTENSIONS"))) or \
        os.path.realpath(repo.directory) in os.path.realpath(m.__file__), (m.__file__, repo.directory)


if __name__ == "__main__":
    H.run(test_extension_zip_loads_through_the_install_api)
    H.finish()
