#!/usr/bin/env python3
"""List the error branches of the engine that no test reaches: file, line, what goes wrong there (TSV).

    cargo llvm-cov report --json --output-path cov.json
    python tools/ci/unreached_rs.py cov.json native/core/src/journal.rs ... > unreached.tsv

An error branch: a `?` that never passed an error on, or code that builds or handles one (Err, None, map_err).
"""
import json
import os
import re
import sys

ERROR = re.compile(r"\bErr\(|\bErr\b|\bNone\b|\berr\(|map_err|ok_or|panic!|unwrap_or_else")


def unreached(regions, lines):
    """regions: (line, column, end line, end column, count), 1-based, one per compiled copy; lines: the source."""
    best = {}
    for l1, c1, l2, c2, n in regions:
        best[l1, c1, l2, c2] = max(n, best.get((l1, c1, l2, c2), 0))
    end = next((i for i, s in enumerate(lines, 1) if s.startswith("#[cfg(test)]")), len(lines) + 1)
    out = {}
    for (l1, c1, l2, c2), n in sorted(best.items()):
        if n or l1 >= end or l1 in out:
            continue
        line = lines[l1 - 1]
        text = line[c1 - 1:c2 - 1] if l1 == l2 else line[c1 - 1:] + " ".join(lines[l1:min(l2, l1 + 3)])
        fn = next((m.group(1) for s in reversed(lines[:l1]) if (m := re.search(r"\bfn (\w+)", s))), "?")
        code = " ".join(line.split())[:160]
        if text == "?":
            out[l1] = f"{fn}: a failure of this is passed on: {code}"
        elif ERROR.search(text) or ERROR.search(line[:c1 - 1]):
            out[l1] = f"{fn}: {code}"
    return sorted(out.items())


def self_check():
    src = ["fn cut() {", "    f.set_len(n)?;", "    let a = 1;", "    return Err(1);", "}", "#[cfg(test)]", "    x()?;"]
    q = (2, 17, 2, 18)
    regions = [(*q, 0), (3, 5, 3, 14, 0), (4, 5, 4, 18, 0), (7, 8, 7, 9, 0)]
    assert [n for n, _ in unreached(regions, src)] == [2, 4]
    assert [n for n, _ in unreached(regions + [(*q, 3)], src)] == [4]      # one compiled copy reached it


def main(cov, *files):
    self_check()
    regions = {os.path.realpath(f): [] for f in files}
    with open(cov, encoding="utf-8") as fh:
        for fn in json.load(fh)["data"][0]["functions"]:
            for l1, c1, l2, c2, n, fid, _, kind in fn["regions"]:
                f = os.path.realpath(fn["filenames"][fid])
                if kind == 0 and f in regions:
                    regions[f].append((l1, c1, l2, c2, n))
    for f in files:
        if not regions[os.path.realpath(f)]:
            raise SystemExit(f"{f}: nothing measured")
        with open(f, encoding="utf-8") as fh:
            for n, what in unreached(regions[os.path.realpath(f)], fh.read().splitlines()):
                print(f, n, what.replace("\t", " "), sep="\t")


if __name__ == "__main__":
    main(*sys.argv[1:])
