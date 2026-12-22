"""tools/ci/blender_versions.py is the only list of Blender versions: the manifest, the README, the workflow and
hs_ui.py follow it. Also the daily builds resolve_blender.py picks for the early warning. No bpy."""
import json
import os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "ci"))
sys.path.insert(0, os.path.join(ROOT, "tests_ui"))
import re

import tests.runner as R

import blender_versions as V
import resolve_blender


def _read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


def test_manifest_and_readme_follow_the_list():
    now = _read("hindsight/blender_manifest.toml"), _read("README.md")
    assert V.synced(*now) == now, "run python tools/ci/blender_versions.py --write"


def test_every_minor_version_from_the_oldest_is_in_the_list():
    majors = {}
    for s in V.SERIES:
        major, minor = V.key(s)
        majors.setdefault(major, []).append(minor)
    for major, minors in majors.items():
        assert minors == list(range(minors[0], minors[-1] + 1)), (major, minors)
    assert V.NEXT not in V.SERIES, "a released version is tested as one: change NEXT"


def test_workflow_names_no_version_itself():
    text = re.sub(r"(?m)^\s*#.*$", "", _read(".github/workflows/blender.yml"))
    assert "fromJSON(needs.versions.outputs.smoke)" in text
    text = re.sub(r"python-version: .*|MESA_\w+: .*|MESA_\w+=.*", "", text)
    assert not re.findall(r"\b[45]\.\d\b", text), re.findall(r".*\b[45]\.\d\b.*", text)


def test_select_all_starts_at_the_oldest():
    import hs_ui
    found = [(v, None) for v in ("3.6.23", "4.1.1", "4.2.23", "4.5.18-2", "5.4.0")]
    assert [v for v, _ in hs_ui.select(found, "all")] == ["4.2.23", "4.5.18-2", "5.4.0"]


def test_daily_build_is_the_newest_linux_x64_tarball():
    def build(version, name, mtime, platform="linux", arch="x86_64", ext="xz"):
        return {"version": version, "url": "https://x.org/daily/" + name, "file_mtime": mtime, "platform": platform,
                "architecture": arch, "file_extension": ext}
    listing = json.dumps([build("5.3.1", "a.tar.xz", 9), build("5.4.0", "old.tar.xz", 1),
                          build("5.4.0", "new.tar.xz", 2), build("5.4.0", "new.tar.xz.sha256", 3, ext="sha256"),
                          build("5.4.0", "mac.tar.xz", 4, platform="darwin")])
    got = resolve_blender.resolve("5.4-daily", listing=listing)
    assert (got["filename"], got["version"], got["sha256_url"]) == (
        "new.tar.xz", "5.4.0", "https://x.org/daily/new.tar.xz.sha256"), got


def main():
    for t in (test_manifest_and_readme_follow_the_list,
              test_every_minor_version_from_the_oldest_is_in_the_list,
              test_workflow_names_no_version_itself,
              test_select_all_starts_at_the_oldest,
              test_daily_build_is_the_newest_linux_x64_tarball):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
