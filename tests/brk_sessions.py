"""Random user sessions on the attack scenes: random order, saves and reopens in between, then the shortest list that still breaks."""
import os
import random
import re
import time

import bpy

import tests.harness as H
from hindsight.bl import prefs
from tests import brk
from tests import brk_cases as B

CASES = ("linked", "instances", "shared50", "geonodes", "shapekeys", "negscale", "conloop", "emptynan", "names", "scenes", "hidden", "purge")
REOPEN = "Save and reopen"
say = brk.say


def reopen():
    p = os.path.join(brk.TMP, "session.blend")
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p)
    prefs.FORCE["record_scope"] = "EVERYTHING"


def go(setup, ops, opts):
    """One quiet run. Returns {(phase, path): [count, first at, difference]}."""
    a = brk.Attack("session", **dict(opts, reopen=False))
    brk.say = lambda line: None
    try:
        a.run(setup, ops)
    except AssertionError:
        if not a.faults:
            raise
    finally:
        brk.say = say
    return a.faults


def show(name, faults, n=5):
    for (phase, path), (k, i, d) in list(faults.items())[:n]:
        say(f"  {name} {phase} x{k} at {i} | " + re.sub(r"N{20,}", "N*", d)[:230])


def kinds(faults):
    return {(ph, p.split("/")[-1][:60]) for ph, p in faults if ph != "NOT RECORDED"}


def session(seed, shrink_until):
    case = CASES[seed % len(CASES)]; r = random.Random(seed)
    setup, ops, opts = getattr(B, case)()
    ops = r.sample(ops, min(10, len(ops)))
    for _ in range(2):
        ops.insert(r.randrange(1, len(ops) + 1), (REOPEN, reopen))
    say(f"SESSION {seed} {case} start {[o[0][:24] for o in ops]}")
    dropped = []
    while True:                                 # a change Hindsight takes no step for is out of this test
        faults = go(setup, ops, opts)
        bad = {i for (ph, _), (_, i, _) in faults.items() if ph == "NOT RECORDED" and i != REOPEN}
        if not bad:
            break
        dropped += bad; ops = [o for o in ops if o[0] not in bad]
    if not faults:
        say(f"SESSION {seed} {case} HELD steps={len(ops)} not recorded={dropped}")
        return True
    want = kinds(faults)
    if want and time.time() < shrink_until:
        first = next((ph, p.split("/")[-1][:60]) for ph, p in faults if ph != "NOT RECORDED")
        for o in list(ops):
            less = [x for x in ops if x is not o]
            f = go(setup, less, opts)
            if first in kinds(f):
                ops, faults = less, f
    say(f"SESSION {seed} {case} BROKE smallest={[o[0][:40] for o in ops]} not recorded={dropped}")
    show(f"SESSION {seed}", faults)
    return False


def main(seeds):
    def sessions():
        end = time.time() + 420                 # after 7 minutes a broken session is reported unshrunk
        broke = [s for s in seeds if not session(s, end)]
        say(f"SESSIONS {seeds[0]}-{seeds[-1]} broke={broke} v={bpy.app.version_string}")
        assert not broke, f"sessions that broke: {broke}"
    H.run(sessions)
    H.finish()
