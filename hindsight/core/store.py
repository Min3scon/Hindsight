"""Storage tiering. Pure Python + numpy, no bpy. The tiers and the history's size (24.5a, #154) and the packer
(24.5b, #155) are the engine's; their Python is tests/reference/store.py. Nothing is ever dropped (decision 3,
#283): past the memory limit `enforce` only reports it (stats["over_limit"]) and the caller warns.

Histories are duck-typed: h.entries (list[Entry]), h.cursor (int).
Recent entries stay raw (fast undo); older ones are packed (compressed) by a background
thread. When the thread has nothing else to do it recompresses
packed steps with a stronger setting, checked byte for byte, a few at a time.
"""
from __future__ import annotations

import sys

from . import step as _step
from .native import ENGINE as _N

QUIET_S = 0.3         # pack only once no new step has arrived for this long (the main thread is
                      # busy right after a commit; packing then would compete with it for Python)
QUIET_MAX_STEPS = 64  # #19 (R118): but pack the oldest right away while more than this many wait (strokes or a replay
                      # coming back to back would otherwise hold every raw step: 400 MB per 10,000 on 1M vertices).
                      # (native/src/packer.rs reads it when a Packer is made, like the times above)
IDLE_S = 1.0          # recompress only after the packer has been idle this long
USER_IDLE_S = 5.0     # and nothing was recorded or jumped to for this long (note_activity): the
                      # strong setting costs 3 to 50 ms of one core per step, which belongs to the
                      # user while they sculpt or scrub (Blender's own sculpting uses every core)
DUTY = 0.25           # and then use at most this share of one core (sleep in between)
STRONG_MAX_BYTES = 8 << 20   # larger steps are left at the normal setting (too slow to redo)

# The packer: a Rust thread that packs entries off the main thread and recompresses them when idle
# (native/src/packer.rs). It gets bytes only; its results are taken in on the main thread at the next call into it
# (submit, queue_recompress, pending, drain, stop, take_in, its counters). A Packer reads the times above when made.
_N.packer_setup(sys.modules[__name__], _step)
Packer = _N.Packer


_can_gain = _N.store_can_gain
enforce_tiers = _N.enforce_tiers
total_bytes = _N.total_bytes
_sig = _N.caps_sig            # bl/runtime.py's memory_stats keeps each history's size by it
_packer_key = _N.packer_key
enforce = _N.enforce
