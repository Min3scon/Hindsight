#!/usr/bin/env python3
"""Extract the baseline Hindsight .unitypackage into unity/ as a UPM package, keeping every .meta GUID.

    python -I tools/unity_import.py path/to/Hindsight.unitypackage

A .unitypackage is a gzipped tar of <guid>/ folders, each holding `pathname` (the project path),
`asset.meta` and, for files, `asset`. Everything under Assets/Plugins/Hindsight/ lands at the same
relative path under unity/ (the package root, which has no .meta of its own). Files are written
byte for byte, so rerunning it on a clean tree leaves `git status` empty.
"""
import argparse
import re
import sys
import tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "Assets/Plugins/Hindsight"


def read_entries(package):
    entries = {}
    with tarfile.open(package, "r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            parts = PurePosixPath(member.name.lstrip("./")).parts
            if len(parts) != 2:
                continue
            guid, name = parts
            entries.setdefault(guid, {})[name] = tar.extractfile(member).read()
    return entries


def target_path(pathname):
    """Package-relative path for a project path, or None for the folders above the package root."""
    if pathname == PREFIX or not pathname.startswith(PREFIX + "/"):
        return None
    rel = PurePosixPath(pathname[len(PREFIX) + 1:])
    # trust boundary: the archive must not write outside unity/
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or ":" in pathname:
        raise ValueError(f"unsafe path in package: {pathname!r}")
    return rel


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("package", type=Path)
    ap.add_argument("--dest", type=Path, default=ROOT / "unity")
    args = ap.parse_args()

    written = 0
    for guid, files in sorted(read_entries(args.package).items()):
        pathname = files["pathname"].decode("utf-8").splitlines()[0].strip()
        rel = target_path(pathname)
        if rel is None:
            continue
        meta = files["asset.meta"]
        found = re.search(rb"^guid: ([0-9a-f]{32})\s*$", meta, re.M)
        if not found or found.group(1).decode() != guid:
            raise ValueError(f"{pathname}: .meta GUID does not match its package folder {guid}")
        out = args.dest.joinpath(*rel.parts)
        out.parent.mkdir(parents=True, exist_ok=True)
        if "asset" in files:
            out.write_bytes(files["asset"])
        else:
            out.mkdir(exist_ok=True)
        out.with_name(out.name + ".meta").write_bytes(meta)
        written += 1
    if written == 0:
        sys.exit(f"nothing under {PREFIX}/ in {args.package}")
    print(f"{written} assets with their .meta files written to {args.dest}")


if __name__ == "__main__":
    main()
