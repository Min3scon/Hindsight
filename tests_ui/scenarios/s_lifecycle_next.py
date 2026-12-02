"""Round A, the next start after lifecycle, on the profile it left (D225, B4).

On Windows Blender's uninstall in lifecycle couldn't delete the engine it had loaded: it moved it aside to delete
at this start. Nothing of it may be left, and Hindsight, which lifecycle installed again, loads its engine from
the wheel and records.
"""
import os
import sys

import common as C
from s_lifecycle import noisy


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    site = next(p for p in sys.path if p.endswith("site-packages") and ".local" in p)
    aside = [n for n in os.listdir(site) if n.startswith(".~stale~")]
    pending = os.path.join(os.environ["BLENDER_USER_CONFIG"], "stale-pending")
    d.check("what Blender set aside at the uninstall is gone", not aside and not os.path.exists(pending),
            (aside, os.path.exists(pending)))
    eng = sys.modules.get("hindsight_native")
    d.check("enabled, its engine loaded from the reinstalled wheel",
            C.enabled() and eng is not None and os.path.samefile(os.path.dirname(os.path.dirname(eng.__file__)), site),
            getattr(eng, "__file__", None))
    C.fresh_sphere(d)
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.5
    yield from C.real_stroke(d, 0)
    d.check("records", (C.info(d) or {}).get("len") == 1, C.info(d))
    C.set_mode(d, "OBJECT")
    d.check("console clean", not noisy(d.console()), noisy(d.console())[:12])
