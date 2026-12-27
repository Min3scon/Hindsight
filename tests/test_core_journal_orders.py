import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
"""Recovery after a crash when records are missing or saved steps can't be read (pure Python, no bpy).

A fixed set of sessions that each end in a crash. Every step says on which steps it was made, so for any history that comes
back the model knows whether each step stands on the shape it was made on. One letter an action: s a step, b slider one back,
B slider back to the start, d delete earlier steps, S save."""
import itertools
from types import SimpleNamespace

from hindsight.core import persist
from hindsight.core.history import History
from hindsight.core.registry import Registry
from tests.test_core_journal import _step_rec

PAYLOAD = {}


def _payload(seq):
    if seq not in PAYLOAD:
        PAYLOAD[seq] = _step_rec(seq, 0)[2]
    return PAYLOAD[seq]


class Wrong(Exception):
    """A step stands on a shape it was not made on."""


class Model:
    def __init__(self, objects):
        self.recs, self.owner, self.session, self.no, self.frm = [("SAVE", {"s": "s0"}, b"")], "s0", 0, 0, None
        self.next = self.next_saved = 3 * objects + 1
        self.made, self.dropped = {}, set()         # step -> the steps that lead to the shape it was made on
        self.objects = []
        for k in range(objects):
            seqs = (3 * k + 1, 3 * k + 2, 3 * k + 3)
            self.made.update((q, seqs[:i]) for i, q in enumerate(seqs))
            self.objects.append(SimpleNamespace(uid=f"H{k + 1}", saved=list(seqs), cursor=3, shape=seqs, bad=set()))

    def shapes(self, seqs, cursor, shape):
        """The shape at every place of `seqs`, played both ways from `shape` at the cursor."""
        out = {cursor: shape}
        for i in range(cursor, len(seqs)):
            if self.made[seqs[i]] != out[i]:
                raise Wrong(f"step {seqs[i]} on {out[i]}")
            out[i + 1] = out[i] + (seqs[i],)
        for i in range(cursor, 0, -1):
            if self.made[seqs[i - 1]] + (seqs[i - 1],) != out[i]:
                raise Wrong(f"back over step {seqs[i - 1]} from {out[i]}")
            out[i - 1] = self.made[seqs[i - 1]]
        return out

    def load(self):
        """Open the file after a crash."""
        reg = self.reg = Registry()
        reg.load_report = {"damaged": []}
        for o in self.objects:
            h = History(o.uid, ["ob" + o.uid])
            reg.by_object["ob" + o.uid] = o.uid
            slots = [None if q in o.bad else persist._journal_entry(_payload(q), {}, None) for q in o.saved]
            persist._put_history(reg, h, {"cursor": o.cursor}, slots, {"damaged": []})
        reg.next_seq = self.next_saved
        persist.replay(reg, list(self.recs))
        stopped = reg.replay_report["stopped"]
        for o in self.objects:
            h = o.h = reg.histories[o.uid]
            seqs = [e.seq for e in h.entries]
            shapes, o.branch, o.seen = self.shapes(seqs, h.cursor, o.shape), h.branch, set(seqs)
            if h.branch:
                at, seqs = h.branch[0], [e.seq for e in h.branch[1]]
                self.shapes(seqs, at, shapes[at])
                o.seen |= set(seqs)
                o.start = shapes[at]
            o.told = any(stopped.values())

    def write(self, o, rtype, header, payload=b""):
        header = {**header, "hist": o.uid, "s": self.owner, "under": o.h.gone, **({"from": self.frm} if self.frm else {})}
        if rtype in ("STEP", "DROP"):
            self.no += 1
            header["no"] = self.no
        if rtype in ("STEP", "TRUNC"):
            at = header["at" if rtype == "STEP" else "keep"]
            header["after"] = o.h.entries[at - 1].seq if at else o.h.below
        self.recs.append((rtype, header, payload))

    def start(self):
        """The next session: it goes on with what came back, played to the end."""
        self.load()
        first = not self.session and len(self.recs) == 1
        self.session += 1
        self.owner, self.no, self.frm = f"s{self.session}", 0, None if first else [self.reg.journal_owner, None]
        if first:
            self.recs[0] = ("SAVE", {"s": self.owner}, b"")
        else:
            self.recs.append(("META", {"resync": True, "s": self.owner, "had": self.reg.journal_no}, b""))
        for o in self.objects:
            h = o.h
            if o.branch:
                h.cursor = o.branch[0]
                h.take_branch()
                self.write(o, "META", {"branch": True})
            o.empty = o.start if o.branch else o.shape
            if h.cursor != len(h.entries):
                h.cursor = len(h.entries)
                self.write(o, "CURSOR", {"cursor": h.cursor})

    def now(self, o):
        h = o.h
        if h.cursor:
            q = h.entries[h.cursor - 1].seq
            return self.made[q] + (q,)
        return self.made[h.entries[0].seq] if h.entries else o.empty

    def act(self, o, action):
        h, o.empty = o.h, self.now(o)
        if action == "s":
            q, self.next = self.next, self.next + 1
            if h.cursor < len(h.entries):
                del h.entries[h.cursor:]
                self.write(o, "TRUNC", {"keep": h.cursor})
            self.made[q] = o.empty
            h.entries.append(persist._journal_entry(_payload(q), {}, None))
            h.cursor += 1
            self.write(o, "STEP", {"at": h.cursor - 1}, _payload(q))
        elif action in "bB":
            h.cursor = max(0, h.cursor - 1) if action == "b" else 0
            o.empty = self.now(o)
            self.write(o, "CURSOR", {"cursor": h.cursor})
        elif action == "d":
            self.dropped |= {e.seq for e in h.entries[:h.cursor]}
            n = h.delete_past()
            if n:
                self.write(o, "DROP", {"n": n})
        elif action == "S":
            for p in self.objects:
                p.shape, p.saved, p.cursor, p.bad = self.now(p), [e.seq for e in p.h.entries], p.h.cursor, set()
                p.h.gone = p.h.below = 0
            self.next_saved, self.recs, self.no, self.frm = self.next, [("SAVE", {"s": self.owner}, b"")], 0, None

    def spoil(self, damage):
        """One letter an object: its first, middle or last saved step can't be read any more."""
        for o, how in zip(self.objects, damage):
            i = {"1": 0, "m": len(o.saved) // 2, "l": o.cursor - 1}.get(how, -1)
            o.bad |= set(o.saved[i:i + 1]) if i >= 0 else set()


def play(objects, sessions, damage, turns="0", when=None, gone=()):
    """Sessions one after another, each ended by a crash. damage: before each session and after the last crash, a letter an
    object. The records numbered `gone` leave the record before session `when`.
    -> what is wrong with the end, how many unsaved steps came back, the records there were each time (number, is a mark)"""
    m, lists, unknowable = Model(objects), [], False
    for k in range(len(sessions) + 1):
        if k == len(sessions):
            had = {o.uid: [e.seq for e in o.h.entries] for o in m.objects}
        lists.append([(i, "resync" in r[1]) for i, r in enumerate(m.recs) if i])
        m.spoil(damage[k])
        if k == when:
            for i in gone:      # the last step a session wrote: nothing in the record shows that there was one
                rtype, hd, _p = m.recs[i]
                unknowable |= rtype == "STEP" and not any(
                    r[1]["s"] == hd["s"] and r[1].get("no", 0) > hd["no"] for j, r in enumerate(m.recs) if j not in gone)
            m.recs = [r for i, r in enumerate(m.recs) if i not in gone]
        try:
            m.load() if k == len(sessions) else m.start()
        except Wrong as e:
            return [str(e)], 0, lists
        for i, action in enumerate(sessions[k] if k < len(sessions) else ""):
            m.act(m.objects[int(turns[i % len(turns)])], action)
    faults, back = [], 0
    for o in m.objects:
        below = max((i + 1 for i in range(o.cursor) if o.saved[i] in o.bad), default=0)      # the file itself ends there
        above = min((i for i in range(o.cursor, len(o.saved)) if o.saved[i] in o.bad), default=len(o.saved))
        lost = [q for q in o.saved[below:above] if q in had[o.uid] and q not in m.dropped | o.seen]
        if lost:
            faults.append(f"saved steps {lost} are gone")
        unsaved = [q for q in had[o.uid] if q not in o.saved]
        back += sum(q in o.seen for q in unsaved)
        if any(q not in o.seen for q in unsaved) and not o.told and not unknowable:
            faults.append("a step did not come back and nothing says so")
    return faults, back, lists


def _all(cases, marks=False):
    """Each case whole, then with each one of its records missing; marks: with each session's opening mark missing, alone and
    together with each other record. -> cases played, unsaved steps that came back"""
    n = total = 0
    for case in cases:
        lists = play(*case)[2]
        gaps = [(None, ())]
        for when, recs in enumerate(lists):
            if marks:
                gaps += sorted({(when, tuple(sorted({x, y}))) for x, mark in recs if mark for y, _m in recs})
            else:
                gaps += [(when, (x,)) for x, _mark in recs]
        for when, gone in gaps:
            faults, back, _l = play(*case, when=when, gone=gone)
            assert not faults, f"{case}, records {gone} missing before session {when}: {faults}"
            n, total = n + 1, total + back
    return n, total


ONE = ("ss", "bs", "Bs", "bds", "sbds", "dss", "ssSs", "sbSs", "Sbs", "sbs", "sBsbs")
WHOLE = ("-",) * 4


def test_one_object():
    cases = [(1, (a, b), WHOLE) for a, b in itertools.product(ONE, ONE)][::3]
    cases += [(1, (a,), d) for a in ONE for d in ("-l", "l-", "-1", "1-")]
    print("  %d cases, %d steps back" % (got := _all(cases)))
    assert got[1] >= 687, "fewer steps come back than before"


def test_two_objects():
    cases = [(2, (a, b), d, turns) for a, b in itertools.product(("ssss", "ssbbss", "sdsbsds", "ssSSbs"), ("bbss", "sbsdss"))
             for d, turns in ((("--",) * 3, "01"), (("--", "--", "l-"), "001"), (("--", "-1", "--"), "01"))]
    print("  %d cases, %d steps back" % (got := _all(cases)))
    assert got[1] >= 1739, "fewer steps come back than before"


def test_a_mark_and_another_record_missing():
    cases = [(1, (a, b, c), d) for a, b, c in itertools.product(("bs", "bds", "dss"), ("ss", "sbSs"), ("sbs", "dss"))
             for d in (WHOLE, ("-", "-", "1", "-"))]
    print("  %d cases, %d steps back" % (got := _all(cases, marks=True)))
    assert got[1] >= 1226, "fewer steps come back than before"


if __name__ == "__main__":
    for t in (test_one_object, test_two_objects, test_a_mark_and_another_record_missing):
        R.run(t)
    R.finish()
