"""#144 review, problem 1: the journal's hot write path as _on_journal runs it (read `closed` and `writer_pending`, then
append and flush without fsync, or hand the record to the writer), with no mesh work around it. Prints one `AB {...}`
line: the best of 5 repeats of the time per record, for small records written by the main thread (`small_us`), 100 KB
records handed to the writer while it is busy (`later_us`, the drain included) and a bare read of `closed`
(`closed_ns`). Put each side's engine first with PYTHONPATH and alternate the two:
`PYTHONPATH=<engine folder> <bpy python> bench/scenarios/oneoff/journal_write_ab.py CODE_ROOT`."""
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, sys.argv[1])
from hindsight.core import journal as J  # noqa: E402


def on_journal(j, payload, later):
    if j.closed:
        raise RuntimeError("closed")
    if J.writer_pending() or later:
        j.append_later("STEP", {"hist": "h", "s": "x"}, payload)
        return
    j.append("CURSOR", {"hist": "h", "cursor": 1, "s": "x"}, payload)
    j.flush(fsync=False)


def per_record(j, n, payload, later):
    t = time.perf_counter()
    for _ in range(n):
        on_journal(j, payload, later)
    J.writer_drain()
    return (time.perf_counter() - t) / n


d = tempfile.mkdtemp(prefix="hs_jab_")
try:
    j = J.Journal(os.path.join(d, "j.hsj"))
    big = os.urandom(100 << 10)
    small = min(per_record(j, 5000, b"", False) for _ in range(5))
    later = min(per_record(j, 500, big, True) for _ in range(5))
    t = []
    for _ in range(5):
        t0 = time.perf_counter()
        for _ in range(200000):
            j.closed  # noqa: B018
        t.append((time.perf_counter() - t0) / 200000)
    j.close()
finally:
    shutil.rmtree(d, ignore_errors=True)
import hindsight_native as N  # noqa: E402
print("AB " + json.dumps({"engine": os.path.dirname(os.path.dirname(N.__file__)), "small_us": round(small * 1e6, 3),
                          "later_us": round(later * 1e6, 2), "closed_ns": round(min(t) * 1e9, 1)}))
