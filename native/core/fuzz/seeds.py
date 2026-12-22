"""Writes the fuzz targets' first inputs, from real steps.

    python -P tests/reference/make_step_corpus.py ROOT STEPS.zip     (-P: its folder has a types.py)
    python native/core/fuzz/seeds.py STEPS.zip OUT

OUT/<target>/ gets the files. Each step is there as written and with its body stored as it is: a changed byte inside
compressed data only ever breaks the compression, never reaches what reads the records behind it.
"""
import json
import struct
import sys
import zipfile
from pathlib import Path
from zlib import crc32

import zstandard

MAX = 1 << 16       # native.yml's -max_len: libFuzzer would cut a longer one
OUT = Path(sys.argv[2])
counts = {}


def put(target, data):
    if len(data) <= MAX:
        n = counts[target] = counts.get(target, 0) + 1
        (OUT / target).mkdir(parents=True, exist_ok=True)
        (OUT / target / f"seed_{n:03d}").write_bytes(data)


def crc(b):
    return struct.pack("<I", crc32(b))


def plain(b):
    """The step with its body stored as it is, or None when it isn't an HSS3 step packed with zstd."""
    if b[:4] != b"HSS3":
        return None
    start = 10 + struct.unpack_from("<H", b, 8)[0]
    if b[start] not in (3, 4):
        return None
    raw = struct.unpack_from("<I", b, 30)[0]
    body = zstandard.ZstdDecompressor().decompress(b[start + 1:], max_output_size=raw)
    rest = b[8:start] + b"\0" + body
    return b"HSS3" + crc(rest) + rest


def part(first, steps, metas):
    table = b"HSP5" + struct.pack("<QII", first, len(steps), len(metas))
    table += b"".join(struct.pack("<Q", len(s)) + crc(s) for s in steps)
    head = table + crc(table) + metas + crc(metas)
    return head + b"".join(steps), len(head)


def record(code, header, payload=b""):
    h = json.dumps(header).encode()
    b = b"HSJ1" + struct.pack("<BIQ", code, len(h), len(payload)) + h + payload
    return b + crc(b)


with zipfile.ZipFile(sys.argv[1]) as z:
    steps = [z.read(n) for n in z.namelist() if n.endswith(".hss")]
steps += [p for p in map(plain, steps) if p]
for s in steps:
    put("step_decode", s)

small = sorted((s for s in steps if s[:4] == b"HSS3"), key=len)[:6]
for some in ([], small[:1], small[:3], small):
    metas = json.dumps([{"label": "Draw", "seq": i, "kind": "DELTA"} for i in range(len(some))]).encode()
    packed = b"\x03" + zstandard.ZstdCompressor(3).compress(metas)
    put("index_read", packed)
    for m in (metas, packed):
        b, begin = part(7, some, m)
        told = struct.pack("<QQ", len(some), begin)
        put("part_read", told + bytes([15]) + b)
        bad = bytearray(b)
        bad[16 + 4 + 12 * len(some)] ^= 1       # the table's checksum: salvage has to search
        put("part_read", told + bytes([7]) + bytes(bad))

for doc in ({"format": 5, "histories": []},
            {"format": 5, "app": "4.2", "histories": [{"name": "Cube", "cursor": 1, "parts": [
                {"name": "HS5_1", "n": 3, "begin": 90, "crc": 123456789, "size": 4096}], "labels": ["Draw", "Größe"]}]}):
    d = json.dumps(doc).encode()
    b = b"HSI5" + struct.pack("<I", len(d)) + d
    put("index_read", b + crc(b))

one = [record(1, {"uid": "a", "seq": i}, s) for i, s in enumerate(small[:3])]
ops = [record(2, {"uid": "a", "cursor": 1}), record(3, {"uid": "a", "n": 1}), record(4, {"uid": "a", "n": 1}),
       record(5, {"uid": "a"}), record(6, {"uid": "a", "label": "x"}), record(7, {"path": "a.blend"}), record(8, {})]
for recs in (one[:1], ops, one + ops, ops[:3] + one[:1] + ops[3:]):
    put("journal_scan", b"".join(recs))
put("journal_scan", b"".join(one + ops)[:-9])       # cut short, as after a crash

print(counts)
assert counts["step_decode"] >= 10 and set(counts) == {"step_decode", "part_read", "index_read", "journal_scan"}
