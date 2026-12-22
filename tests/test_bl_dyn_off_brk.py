import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Dynamic topology operators of the attack, Hindsight off: the last DYN line in brk.log names the one that crashed."""
import bpy
import tests.harness as H
from tests import brk, brk_cases as B, t1_gate_lib as L

HS = "off" == "on"


def dyn():
    H.fresh(register=HS)
    if not HS:                       # the same operators, nothing of Hindsight called
        H.commit = lambda *a, **k: None
        L.tick_like = lambda *a, **k: None
    setup, ops, _ = B.dyntopo()
    setup()
    if HS:
        L.track_all(); L.tick_like("setup")
    for label, fn in ops:
        brk.say(f"DYN off start {label} v={bpy.app.version_string}")
        try:
            fn()
        except Exception as e:
            brk.say(f"DYN off error {label}: {str(e)[:100]}")
            if bpy.context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        L.tick_like(label)
        brk.say(f"DYN off done {label}")


H.run(dyn)
H.finish()
