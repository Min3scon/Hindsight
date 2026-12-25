#!/usr/bin/env python3
"""Copy the crash texts Blender left (*.crash.txt) into a folder and print the start of each.

    python tools/ci/crash_texts.py ci-crash

Copied, because upload-artifact leaves out hidden folders such as .tmp. The bpy module has no crash handler of
its own, so there is mostly nothing to find there.
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main(dest):
    found = {p.resolve() for d in ("/tmp", tempfile.gettempdir()) for p in Path(d).glob("*.crash.txt")}
    found |= {p.resolve() for p in (ROOT / ".tmp" / "profiles").glob("**/*.crash.txt")}
    print(len(found), "crash texts")
    for i, p in enumerate(sorted(found)):
        Path(dest).mkdir(parents=True, exist_ok=True)
        shutil.copy(p, Path(dest) / f"{i}-{p.name}")
        print(f"crash text {i}: {p}")
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines()[:80]:
            print("  |", line)      # the bar: no line of it is read as a result or a workflow command


if __name__ == "__main__":
    main(sys.argv[1])
