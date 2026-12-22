#!/usr/bin/env python3
"""The one list of Blender versions Hindsight works on. Everything else reads it.

    python tools/ci/blender_versions.py                  # print the lists as key=json lines
    python tools/ci/blender_versions.py --github-output  # also to $GITHUB_OUTPUT (the workflow's matrices)
    python tools/ci/blender_versions.py --write          # put them in the manifest and the README

To add a version, add it to FULL or SMOKE and run --write (tests/test_tools_blender_versions.py says when that is
forgotten). "5.2" means the newest 5.2.x, "5.3.0" exactly that one.
"""
import json
import os
import re
import sys

FULL = ["4.2", "4.5", "5.2", "5.3"]                 # the whole suite and the window probes
SMOKE = ["4.3", "4.4", "5.0", "5.1", "5.3.0"]       # tests_ui/scenarios/s_smoke.py only
NEXT = "5.4"                                        # the daily build: an early warning, never a failed run

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "hindsight", "blender_manifest.toml")
README = os.path.join(ROOT, "README.md")


def key(version):
    return tuple(int(x) for x in version.split("."))


SERIES = sorted({".".join(v.split(".")[:2]) for v in FULL + SMOKE}, key=key)
MIN = key(SERIES[0])


def synced(manifest, readme):
    """(manifest, README) with this list's versions in them."""
    names = ", ".join(SERIES[:-1]) + " and " + SERIES[-1]
    manifest, a = re.subn(r'(?m)^(# Tested on Blender ).*\n(blender_version_min = ).*$',
                          rf'\g<1>{names}\n\g<2>"{SERIES[0]}.0"', manifest)
    readme, b = re.subn(r"(?m)^(Tested on Blender )[\d., and]+(?=\. )", rf"\g<1>{names}", readme)
    if (a, b) != (1, 1):
        raise SystemExit(f"the version lines were not found (manifest {a}, README {b})")
    return manifest, readme


def main(argv):
    lines = [f"{k}={json.dumps(v)}" for k, v in (("full", FULL), ("smoke", SMOKE), ("newest", SERIES[-1]),
                                                 ("next", NEXT))]
    print("\n".join(lines))
    if "--github-output" in argv:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    if "--write" in argv:
        old = [open(p, encoding="utf-8").read() for p in (MANIFEST, README)]
        for path, text in zip((MANIFEST, README), synced(*old)):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)


if __name__ == "__main__":
    main(sys.argv[1:])
