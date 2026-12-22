import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R

"""R120 (#19): a save writes the same bytes as before, byte for byte (a golden comparison). A fixed history whose step
metas hold what a step part's metas JSON has to write exactly (quotes, backslashes, control characters, non-ASCII
and astral characters in the labels; floats of every form, NaN and the infinities; big ints; bools and None; nested
extras; an extra with "_snapshots"; a tuple, a numpy value and a non-str key, which json.dumps hands to its default
or converts), saved twice (the second after two more steps), and the SHA-256 of the index and of every step part
compared with the digests the engine before R120 wrote (the engine of R119, cb6199f). Quick zstd was level 3 then
(R116 made it 9), so the engine writes at level 3 here (`_quick_level`). #175 changed the packaging on purpose (index
format 6, step encoding 5, metas through zstd): the digests are now its engine's alone (fe9359c), before R116 and
R120 joined it. Plain Python plus numpy.
"""
import hashlib
import numpy as np

from hindsight.core import delta as D
from hindsight.core import persist as P
from hindsight.core import native
from hindsight.core.history import History
from hindsight.core.registry import Registry
from hindsight.core.types import DELTA, POSITION_KEY, Entry, Step

OLD = np.arange(300, dtype=np.float32)
LABELS = ["Stroke", 'say "hi"', "back\\slash", "tab\tnew\nline\rcr\b\f", "\x01\x1f\x7f", "café ñ", "日本",
          "emoji \U0001F600 \U0010FFFF", "", "/slash/"]
TIMES = [0.1, 1e16, 1e-7, -0.0, 123456789.125, 1797310983.4455128, float("nan"), float("inf"), float("-inf"), 5.0]
EXTRAS = [None, {}, {"a": 1, "b": [1, 2.5, None, True, False, "x"], "c": {"d": {"e": []}}},
          {"_snapshots": [1, 2], "keep": "k", "n": 2 ** 70}, {"t": (1, 2)}, {"f": np.float32(1.5)}, {"i": np.int64(7)},
          {"k": -(2 ** 63), "m": 2 ** 63}, {"nested": [[{"z": " "}]]}, {1: "int key"}]


def _entry(seq, packed):
    new = OLD.copy()
    new[seq % 300] += 1.0 + seq
    k = seq % len(LABELS)
    e = Entry(step=Step(seq=seq, label=LABELS[k], mode="SCULPT", target=f"ob{k % 2}", time=TIMES[k], kind=DELTA,
                        deltas=[D.diff(POSITION_KEY, OLD, new, (True, True))]))
    if EXTRAS[k] is not None:
        e.meta["extra"] = dict(EXTRAS[k])
    if packed:
        e.pack()
    return e


def _registry():
    reg = Registry()
    a = History("0123456789abcdef", ["objA"])
    a.entries = [_entry(s, s % 3 != 0) for s in range(1, 31)]
    a.cursor = len(a.entries)
    b = History("fedcba9876543210", ["objB"])
    b.entries = [_entry(s, True) for s in range(100, 104)]
    b.cursor = 4
    reg.histories = {a.uid: a, b.uid: b}
    reg.by_object = {"objA": a.uid, "objB": b.uid}
    reg.save_id = "R120"
    return reg


def _digests(index, parts):
    out = [hashlib.sha256(bytes(index)).hexdigest()[:16]]
    for uid in sorted(parts):
        out += [f"{uid[:4]}:" + hashlib.sha256(bytes(p)).hexdigest()[:16] for p in parts[uid]]
    return out


def saves(part_limit):
    """One step per step part (part_limit 1: the plain metas alone in theirs), a few, all of them."""
    limit, writer = P.PART_LIMIT, P.WRITER
    P.PART_LIMIT, P.WRITER = part_limit, "Hindsight"
    native.ENGINE._quick_level(3)
    try:
        reg = _registry()
        first = _digests(*P.registry_to_format5(reg, "auto"))
        a = reg.histories["0123456789abcdef"]
        a.entries += [_entry(31, False), _entry(32, True)]
        a.cursor = len(a.entries)
        return first, _digests(*P.registry_to_format5(reg, "auto"))
    finally:
        P.PART_LIMIT, P.WRITER = limit, writer
        native.ENGINE._quick_level(0)


LIMITS = (1, 300, 1 << 20)
GOLDEN = [(['2c9e9d1fd6040dc1', '0123:7e5cac5af8cb8432', '0123:03364c12d37356c1', '0123:5ae75bcc2eda13f9',
            '0123:096616a6cac00007', '0123:756a18f3bd176e4e', '0123:6b0776882a6c4470', '0123:9ca42f0dfcc0a67c',
            '0123:c8e811e63ce04f37', '0123:e5d716a072c78741', '0123:a4969c51cfb629f4', '0123:ca0922ee3287e115',
            '0123:a951c4e0c1e9835b', '0123:db011b9c88a85838', '0123:d29d2ac87adc32ae', '0123:905d24115161e26e',
            '0123:0d4f68b13aafcfdc', '0123:c1bcee7cdc3562f6', '0123:fbab40a23100af09', '0123:1f0bd5bbab757a55',
            '0123:6100efec1ffa25f3', '0123:53fa93f0040f2d0a', '0123:cd1b3187f3563f58', '0123:63c06f52f27cba0d',
            '0123:517f37c5131eda5c', '0123:bfe96ca060beda6d', '0123:fc3adf217ca6763f', '0123:eb25a176ac5e3d42',
            '0123:97a728a1e06bd311', '0123:102052eef7f99e6a', '0123:e668e981538d2d87', 'fedc:232484787674bc58',
            'fedc:1c04dd6d21e100c7', 'fedc:873a8b134574c7cd', 'fedc:2b87176dbce1f6d2'],
           ['d03f9336766144c2', '0123:7e5cac5af8cb8432', '0123:03364c12d37356c1', '0123:5ae75bcc2eda13f9',
            '0123:096616a6cac00007', '0123:756a18f3bd176e4e', '0123:6b0776882a6c4470', '0123:9ca42f0dfcc0a67c',
            '0123:c8e811e63ce04f37', '0123:e5d716a072c78741', '0123:a4969c51cfb629f4', '0123:ca0922ee3287e115',
            '0123:a951c4e0c1e9835b', '0123:db011b9c88a85838', '0123:d29d2ac87adc32ae', '0123:905d24115161e26e',
            '0123:0d4f68b13aafcfdc', '0123:c1bcee7cdc3562f6', '0123:fbab40a23100af09', '0123:1f0bd5bbab757a55',
            '0123:6100efec1ffa25f3', '0123:53fa93f0040f2d0a', '0123:cd1b3187f3563f58', '0123:63c06f52f27cba0d',
            '0123:517f37c5131eda5c', '0123:bfe96ca060beda6d', '0123:fc3adf217ca6763f', '0123:eb25a176ac5e3d42',
            '0123:97a728a1e06bd311', '0123:102052eef7f99e6a', '0123:e668e981538d2d87', '0123:ab01d58009eeb7a1',
            '0123:b2e0c9cf09d9b32f', 'fedc:232484787674bc58', 'fedc:1c04dd6d21e100c7', 'fedc:873a8b134574c7cd',
            'fedc:2b87176dbce1f6d2']),
          (['140947c477396252', '0123:b372ecca90eeb074', '0123:3363cd50d11ff822', '0123:5258cd23de54f559',
            '0123:814e6b9412c8c630', '0123:7b036034c6480fb4', '0123:d5cea9118078a399', '0123:0e0e271ab673e67f',
            '0123:bd7f2cfe7e8ed6c6', '0123:684abc34631111ee', '0123:d723e4b4e7472646', '0123:dd5a879fe9fb00b3',
            '0123:19880561ead5009d', '0123:9bac2860fdcd24fb', '0123:db0e50eb1d7f378f', '0123:db43457aa4ac1ec1',
            'fedc:befac444d917f389', 'fedc:1002783b6d71ab94'],
           ['f830990b42c224ef', '0123:b372ecca90eeb074', '0123:3363cd50d11ff822', '0123:5258cd23de54f559',
            '0123:814e6b9412c8c630', '0123:7b036034c6480fb4', '0123:d5cea9118078a399', '0123:0e0e271ab673e67f',
            '0123:bd7f2cfe7e8ed6c6', '0123:684abc34631111ee', '0123:d723e4b4e7472646', '0123:dd5a879fe9fb00b3',
            '0123:19880561ead5009d', '0123:9bac2860fdcd24fb', '0123:db0e50eb1d7f378f', '0123:db43457aa4ac1ec1',
            '0123:29521a6bee2087f8', 'fedc:befac444d917f389', 'fedc:1002783b6d71ab94']),
          (['f324e6893e7627fa', '0123:cd63a82adaf6be86', 'fedc:3c90e0f28cdf621f'],
           ['97cfa689b478fda9', '0123:dfdac0ea0fb125f4', 'fedc:3c90e0f28cdf621f'])]   # #175's engine alone (fe9359c)


def test_saves_write_the_same_bytes():
    got = [saves(n) for n in LIMITS]
    assert got == GOLDEN, f"the save's bytes changed:\n{got}\nexpected\n{GOLDEN}"


if __name__ == "__main__":
    if "--print" in sys.argv:
        print(repr([saves(n) for n in LIMITS]))
    else:
        R.run(test_saves_write_the_same_bytes)
