"""Distribution checks (#202): the Blender extension repository index and the Unity .unitypackage file list.

Run: python tests/test_distribution.py (or pytest). The two build checks need a Blender (BLENDER_EXE) or a
Unity (UNITY_EXE) and skip without one; the rest run anywhere.
"""
import json, os, pathlib, sys, tarfile, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_blender_repo as bbr
import build_unitypackage as bup
import unity_import

GOOD = {"version": "v1", "blocklist": [], "data": [{
    "schema_version": "1.0.0", "id": "hindsight", "name": "Hindsight", "version": "1.0.0", "type": "add-on",
    "blender_version_min": "4.2.0", "maintainer": "x", "license": ["SPDX:GPL-3.0-or-later"], "tagline": "t",
    "website": "https://example.com", "platforms": ["linux-x64"], "archive_url": "./h.zip",
    "archive_size": 3, "archive_hash": "sha256:" + "0" * 64}]}


NATIVE = {"Plugins/x86_64/hindsight.dll": ("Windows", "x86_64"),
          "Plugins/Linux/x86_64/libhindsight.so": ("Linux", "x86_64"),
          "Plugins/macOS/x86_64/libhindsight.dylib": ("OSX", "x86_64"),
          "Plugins/macOS/arm64/libhindsight.dylib": ("OSX", "ARM64")}


def by_path(pkg):
    """{path under the package folder: (guid, asset bytes or None for a folder, .meta bytes)}"""
    return {e["pathname"].decode().splitlines()[0][len(bup.DEST) + 1:]: (g, e.get("asset"), e["asset.meta"])
            for g, e in unity_import.read_entries(pkg).items() if e["pathname"].startswith(bup.DEST.encode() + b"/")}


class IndexSchema(unittest.TestCase):
    def test_good_index_passes(self):
        self.assertEqual(bbr.check_index(GOOD), [])

    def test_bad_indexes_are_named(self):
        def bad(**kw):
            e = dict(GOOD["data"][0]); e.update(kw)
            return bbr.check_index({**GOOD, "data": [e]})
        self.assertTrue(bad(archive_hash="md5:1"))
        self.assertTrue(bad(platforms=["amiga"]))
        self.assertTrue(bad(archive_url="x.zip"))
        self.assertTrue(bad(archive_size=0))
        self.assertTrue(bbr.check_index({"version": "v1", "data": []}))
        self.assertTrue(bbr.check_index({**GOOD, "version": "v2"}))

    def test_two_entries_for_one_platform_fail(self):
        self.assertTrue(bbr.check_index({**GOOD, "data": GOOD["data"] * 2}))

    def test_real_build(self):
        exe = os.environ.get("BLENDER_EXE")
        if not exe:
            self.skipTest("BLENDER_EXE not set")
        with tempfile.TemporaryDirectory() as out:
            bbr.build(exe, out)
            idx = json.load(open(os.path.join(out, "index.json")))
            self.assertEqual(bbr.check_index(idx, out), [])
            self.assertEqual(len(idx["data"]), 6)


class PackageList(unittest.TestCase):
    def test_inputs_are_the_package_without_tests(self):
        rel = bup.package_files()
        self.assertIn("package.json", rel)
        self.assertTrue(any(r.startswith("Editor/") for r in rel))
        self.assertTrue(any(r.startswith("Plugins/") for r in rel))
        self.assertFalse([r for r in rel if r.startswith(("Tests", ".TestProject"))])

    def test_check_flags_a_leak(self):
        ok = ["Assets/Plugins/Hindsight/package.json", "Assets/Plugins/Hindsight/Editor/A.cs",
              "Assets/Plugins/Hindsight/Plugins/x86_64/hindsight.dll"]
        self.assertEqual(bup.check_paths(ok), [])
        self.assertTrue(bup.check_paths(ok + ["Assets/Plugins/Hindsight/Tests/Editor/T.cs"]))
        self.assertTrue(bup.check_paths(ok[1:]))  # package.json missing

    def test_export_without_unity(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "Hindsight.unitypackage")
            bup.build(None, out)  # CI has no Unity licence
            paths = bup.package_paths(out)
            self.assertEqual(bup.check_paths(paths), [])
            self.assertEqual(sorted(paths), sorted(bup.DEST + "/" + r[:-5]
                                                   for r in bup.package_files() if r.endswith(".meta")))
            got = by_path(out)
            for rel, (guid, asset, meta) in got.items():
                src = os.path.join(bup.UNITY, rel)
                self.assertEqual(asset, None if os.path.isdir(src) else pathlib.Path(src).read_bytes(), rel)
                self.assertEqual(meta, pathlib.Path(src + ".meta").read_bytes(), rel)
                self.assertIn(b"guid: " + guid.encode(), meta, rel)
            self.assertEqual({r for r in got if r.endswith((".dll", ".so", ".dylib"))}, set(NATIVE))
            for rel, (system, cpu) in NATIVE.items():
                on = [p for p in got[rel][2].decode().split("  - first:")[1:] if "enabled: 1" in p]
                self.assertEqual(len(on), 1, rel)  # the editor only, never in a build of the user's game
                for want in ("Editor: Editor", f"OS: {system}\n", f"CPU: {cpu}\n"):
                    self.assertIn(want, on[0], rel)
            with tarfile.open(out) as t:  # Unity's exporter writes an entry for each folder, and real dates
                members = t.getmembers()
            self.assertEqual({m.name for m in members if m.isdir()}, {g for g, _, _ in got.values()})
            self.assertFalse([m.name for m in members if m.mtime == 0])

    def test_real_export(self):
        exe = os.environ.get("UNITY_EXE")
        if not exe:
            self.skipTest("UNITY_EXE not set")
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "Hindsight.unitypackage")
            bup.build(exe, out)
            self.assertEqual(bup.check_paths(bup.package_paths(out)), [])
            ours = os.path.join(d, "ours.unitypackage")
            bup.build(None, ours)
            unity, direct = by_path(out), by_path(ours)
            self.assertEqual({p: e[:2] for p, e in direct.items()}, {p: e[:2] for p, e in unity.items()})
            self.assertEqual({p: direct[p][2] for p in NATIVE}, {p: unity[p][2] for p in NATIVE})


if __name__ == "__main__":
    unittest.main()
