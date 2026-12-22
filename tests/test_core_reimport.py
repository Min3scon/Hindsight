"""Whole-branch review of #144, problem 1: after the add-on's modules are imported again (an extension update, or a
disable, purge and enable), the engine's History and Packer use the new modules, as its registry and format 5
readers do, never the ones from the first import.

The first import's facades lose every name the engine reads from them, so a read of an old module fails.
Run: <bpy python> tests/test_core_reimport.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tests.runner as R  # noqa: E402
from hindsight.core import delta, history, step, store, topopack  # noqa: E402,F401  (the first import)

OLD = {delta: ("apply", "view_bits"), step: ("is_unknown", "step_parts"),
       topopack: ("TOPO_KEYS", "unpack_array", "packed_bytes"),
       store: ("QUIET_S", "QUIET_MAX_STEPS", "IDLE_S", "USER_IDLE_S", "DUTY", "STRONG_MAX_BYTES")}
for k in [k for k in sys.modules if k == "hindsight" or k.startswith("hindsight.")]:
    del sys.modules[k]
from hindsight.core import store as store2  # noqa: E402  (the second: history.py and store.py set the engine up again)
import tests.test_core_history as TH  # noqa: E402
assert store2 is not store and TH.History is history.History
for mod, names in OLD.items():
    for n in names:
        delattr(mod, n)


def test_a_packer_made_after_a_reimport_reads_the_new_store():
    p = store2.Packer()
    p.stop()


def test_history_after_a_reimport_calls_the_new_facades():
    for t in TH.TESTS:
        t()


if __name__ == "__main__":
    for t in (test_a_packer_made_after_a_reimport_reads_the_new_store,
              test_history_after_a_reimport_calls_the_new_facades):
        R.run(t)
    R.finish()
