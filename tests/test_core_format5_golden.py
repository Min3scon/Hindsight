import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R

"""R120 (#19): a save writes the same bytes as before, byte for byte (a golden comparison). A fixed history whose step
metas hold what a step part's metas JSON has to write exactly (quotes, backslashes, control characters, non-ASCII
and astral characters in the labels; floats of every form, NaN and the infinities; big ints; bools and None; nested
extras; an extra with "_snapshots"; a tuple, a numpy value and a non-str key, which json.dumps hands to its default
or converts), saved twice (the second after two more steps), and the SHA-256 of the index and of every step part
compared with the digests the engine before R120 wrote (the engine of R119, cb6199f). Quick zstd was level 3 then
(R116 made it 9), so the engine writes at level 3 here (`_quick_level`). Plain Python plus numpy.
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
GOLDEN = [(['413b84d3501b42a3', '0123:7e5cac5af8cb8432', '0123:76101cdca0b1b5e3', '0123:c923bb8c3a6bfd1f',
            '0123:6e794eea729db1ae', '0123:78a97e102a5ecf5a', '0123:385239914353c09e', '0123:fd70c88457596687',
            '0123:21baff410beacbc2', '0123:52790dd587a6d90f', '0123:a4969c51cfb629f4', '0123:ca0922ee3287e115',
            '0123:a2bc079ccb18862e', '0123:d3b2f044377433bc', '0123:970e73da679db1cb', '0123:d07b149b61da29c2',
            '0123:0d4f68b13aafcfdc', '0123:bac46d5bca5bdf97', '0123:577788df77ad04c2', '0123:1f0bd5bbab757a55',
            '0123:6100efec1ffa25f3', '0123:91c3a33e73e936d7', '0123:3c25ea5b3697ab82', '0123:d212621d90d3b13d',
            '0123:f31d0336e3c8e275', '0123:bfe96ca060beda6d', '0123:fc3adf217ca6763f', '0123:ca7d760914b08d81',
            '0123:dd17168b4bd5b438', '0123:102052eef7f99e6a', '0123:8dad2bd4aa372407', 'fedc:232484787674bc58',
            'fedc:1c04dd6d21e100c7', 'fedc:bad63b61bca026f7', 'fedc:5b9fd13cdd8821c3'],
           ['3d452e0d408adcce', '0123:7e5cac5af8cb8432', '0123:76101cdca0b1b5e3', '0123:c923bb8c3a6bfd1f',
            '0123:6e794eea729db1ae', '0123:78a97e102a5ecf5a', '0123:385239914353c09e', '0123:fd70c88457596687',
            '0123:21baff410beacbc2', '0123:52790dd587a6d90f', '0123:a4969c51cfb629f4', '0123:ca0922ee3287e115',
            '0123:a2bc079ccb18862e', '0123:d3b2f044377433bc', '0123:970e73da679db1cb', '0123:d07b149b61da29c2',
            '0123:0d4f68b13aafcfdc', '0123:bac46d5bca5bdf97', '0123:577788df77ad04c2', '0123:1f0bd5bbab757a55',
            '0123:6100efec1ffa25f3', '0123:91c3a33e73e936d7', '0123:3c25ea5b3697ab82', '0123:d212621d90d3b13d',
            '0123:f31d0336e3c8e275', '0123:bfe96ca060beda6d', '0123:fc3adf217ca6763f', '0123:ca7d760914b08d81',
            '0123:dd17168b4bd5b438', '0123:102052eef7f99e6a', '0123:8dad2bd4aa372407', '0123:c1c05da5a413dd20',
            '0123:d37ba628c6b8ef6d', 'fedc:232484787674bc58', 'fedc:1c04dd6d21e100c7', 'fedc:bad63b61bca026f7',
            'fedc:5b9fd13cdd8821c3']),
          (['2b045d584c1b6b03', '0123:5cee77e9bc73db66', '0123:935603f002e99f20', '0123:0c5400a8621222c8',
            '0123:2d0dd2031df8bc93', '0123:33c041e95eb2083b', '0123:99a1fd6d5cfe87a4', '0123:7cec8ad11cffbc86',
            '0123:c628290ef163cba3', '0123:20d0e956d5d3dde6', '0123:ef82f56e7af70f0a', '0123:2ebc5cc1bd2bb497',
            '0123:b7ba83bbe895b46a', '0123:904b61a2d392c380', '0123:c527edcc249a78e8', '0123:a30d9b5020388580',
            'fedc:06f7718dbdca3755', 'fedc:e241ad60aeb99d6b'],
           ['10570c1d13343543', '0123:5cee77e9bc73db66', '0123:935603f002e99f20', '0123:0c5400a8621222c8',
            '0123:2d0dd2031df8bc93', '0123:33c041e95eb2083b', '0123:99a1fd6d5cfe87a4', '0123:7cec8ad11cffbc86',
            '0123:c628290ef163cba3', '0123:20d0e956d5d3dde6', '0123:ef82f56e7af70f0a', '0123:2ebc5cc1bd2bb497',
            '0123:b7ba83bbe895b46a', '0123:904b61a2d392c380', '0123:c527edcc249a78e8', '0123:a30d9b5020388580',
            '0123:9c20a3a7654677db', 'fedc:06f7718dbdca3755', 'fedc:e241ad60aeb99d6b']),
          (['6a1f1dbc04767b36', '0123:55d7f64a8854d103', 'fedc:e971400b879bbc27'],
           ['508d2719aded91fc', '0123:0584e8546b473d81', 'fedc:e971400b879bbc27'])]   # the engine of R119 (cb6199f)


def test_saves_write_the_same_bytes():
    got = [saves(n) for n in LIMITS]
    assert got == GOLDEN, f"the save's bytes changed:\n{got}\nexpected\n{GOLDEN}"


if __name__ == "__main__":
    if "--print" in sys.argv:
        print(repr([saves(n) for n in LIMITS]))
    else:
        R.run(test_saves_write_the_same_bytes)
