"""The slider's layout and shapes of bl/scrubber.py (24.12b, #140), the oracle of native/src/scrubber.rs: layout,
pos_from_x, x_from_pos, hit_test, the shapes (arcs, rects, discs, capsules, rings), geometry and the layout cache as
they were. No gpu or blf."""
import math
from types import SimpleNamespace

from hindsight.bl.prefs import SCRUB_DEFAULTS

HIT_PAD = 10.0             # bar hit area extends this many px (x ui_scale) above/below the bar
FONT_SIZE = 11.0           # counter font size in px (x ui_scale)
DEFAULTS = SimpleNamespace(**SCRUB_DEFAULTS)


def _pref(p, name):
    v = getattr(p, name, None) if p is not None else None
    return getattr(DEFAULTS, name) if v is None else v


WIDE_PANEL = 96.0          # px (x ui_scale): a side panel wider than this moves the slider's centre
MIN_DIGITS = 3             # counter room is kept for at least "999 / 999", so the bar rarely shifts

def layout(region_w, region_h, ui_scale, prefs_like, insets=(0.0, 0.0, 0.0), digits=MIN_DIGITS):
    """Pixel layout of the scrubber in region space (origin bottom-left).

    insets = (left, right, bottom) pixels covered by overlapping regions (toolbar, sidebar,
    asset shelf). The whole slider (dot, bar and counter) is centred on the viewport and sits above
    the bottom inset. A wide panel on a side (the sidebar, a toolbar that shows names) moves the
    centre to the middle of the space it leaves; the narrow icon toolbar doesn't, so the slider
    doesn't hang to one side. It never goes under a panel.
    """
    s = float(ui_scale) if ui_scale and ui_scale > 0 else 1.0
    left, right, bottom = (max(0.0, float(v)) for v in insets)
    region_w = float(region_w)
    h = max(1.0, float(_pref(prefs_like, "scrub_height"))) * s
    m = max(0.0, float(_pref(prefs_like, "scrub_margin"))) * s + bottom
    pct = min(100.0, max(1.0, float(_pref(prefs_like, "scrub_width_pct"))))
    cap = h / 2.0                       # rounded caps extend past x0 / x1
    r = max(5.0, float(_pref(prefs_like, "scrub_height")) / 2.0 + 3.0) * s
    gap = 8.0 * s
    font = FONT_SIZE * s
    left_extra = cap + gap + 2.0 * r    # the dot
    right_extra = cap                   # the counter: "pos / length", digits about 0.6 em wide
    if _pref(prefs_like, "scrub_show_counter"):
        right_extra += gap + font * (1.2 * max(1, int(digits)) + 1.0)
    avail = max(40.0 * s, region_w - left - right)
    w = min(avail * pct / 100.0, max(20.0 * s, avail - left_extra - right_extra))
    wide = WIDE_PANEL * s
    lo = left if left > wide else 0.0
    hi = region_w - right if right > wide else region_w
    group = left_extra + w + right_extra
    gx0 = (lo + hi) / 2.0 - group / 2.0
    gx0 = max(left, min(gx0, region_w - right - group))
    x0 = gx0 + left_extra
    x1 = x0 + w
    y0 = float(round(m))
    y1 = y0 + float(round(h))
    cy = (y0 + y1) / 2.0
    dot_cx = x0 - cap - gap - r
    return {
        "bar": (x0, y0, x1, y1),
        "dot": (dot_cx, cy, r),
        "counter": (x1 + cap + gap, cy - font * 0.35),
        "extent": (gx0, gx0 + group),
        "hint": ((x0 + x1) / 2.0, y1 + 7.0 * s),
        "global": (dot_cx - r * 0.45, cy + r + 4.0 * s),
        "font_size": font,
        "scale": s,
        "hit_pad": HIT_PAD * s,
        "hit_pad_x": cap + 2.0 * s,
        "dot_pad": 3.0 * s,
        "handle_r": cap + 3.0 * s,
        "region": (int(region_w), int(region_h)),
    }


def pos_from_x(x, lay, length):
    """Region x -> history position, clamped to 0..length, rounded to the nearest step."""
    length = int(length)
    x0, _, x1, _ = lay["bar"]
    if length <= 0 or x1 <= x0:
        return 0
    t = min(1.0, max(0.0, (float(x) - x0) / (x1 - x0)))
    return int(math.floor(t * length + 0.5))


def x_from_pos(pos, lay, length):
    x0, _, x1, _ = lay["bar"]
    if int(length) <= 0:
        return x0
    t = min(1.0, max(0.0, float(pos) / float(length)))
    return x0 + (x1 - x0) * t


def hit_test(x, y, lay):
    """"dot", "bar" or None for a region-space point."""
    cx, cy, r = lay["dot"]
    rr = r + lay.get("dot_pad", 0.0)
    if (x - cx) ** 2 + (y - cy) ** 2 <= rr * rr:
        return "dot"
    x0, y0, x1, y1 = lay["bar"]
    pad = lay.get("hit_pad", HIT_PAD)
    padx = lay.get("hit_pad_x", 0.0)
    if x0 - padx <= x <= x1 + padx and y0 - pad <= y <= y1 + pad:
        return "bar"
    return None


# ---------------------------------------------------------------------------------------------
# Pure geometry (triangle lists)
#
# The slider's parts are kept as GPU batches by what each one depends on (see _plan): a redraw
# that changes nothing builds nothing, and moving the handle rebuilds only the fill and the
# handle. The cosines and sines of each arc are kept too; the points are the same floats as
# before (same expressions, same order).

_ARCS = {}


def _arc(seg, a0, a1):
    """[(cos t0, sin t0, cos t1, sin t1)] for the seg pieces of the arc a0..a1."""
    key = (seg, a0, a1)
    tab = _ARCS.get(key)
    if tab is None:
        tab = []
        for i in range(seg):
            t0 = a0 + (a1 - a0) * i / seg
            t1 = a0 + (a1 - a0) * (i + 1) / seg
            tab.append((math.cos(t0), math.sin(t0), math.cos(t1), math.sin(t1)))
        if len(_ARCS) > 32:
            _ARCS.clear()
        _ARCS[key] = tab
    return tab


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]


def _disc(cx, cy, r, seg=24, a0=0.0, a1=2.0 * math.pi):
    pts = []
    for c0, s0, c1, s1 in _arc(seg, a0, a1):
        pts += [(cx, cy), (cx + r * c0, cy + r * s0), (cx + r * c1, cy + r * s1)]
    return pts


def _capsule(x0, y0, x1, y1):
    """Rect x0..x1 with non-overlapping half-disc caps outside it (safe for alpha blending)."""
    r = (y1 - y0) / 2.0
    cy = (y0 + y1) / 2.0
    pts = _rect(x0, y0, x1, y1) if x1 > x0 else []
    pts += _disc(x0, cy, r, 10, 0.5 * math.pi, 1.5 * math.pi)
    pts += _disc(max(x0, x1), cy, r, 10, -0.5 * math.pi, 0.5 * math.pi)
    return pts


def _annulus(cx, cy, r0, r1, seg=32, a0=0.0, a1=2.0 * math.pi):
    """Ring between radius r0 and r1 (also used as a soft edge, Blender's flat shader has no AA)."""
    pts = []
    for c0, s0, c1, s1 in _arc(seg, a0, a1):
        p0, p1 = (cx + r0 * c0, cy + r0 * s0), (cx + r1 * c0, cy + r1 * s0)
        p2, p3 = (cx + r1 * c1, cy + r1 * s1), (cx + r0 * c1, cy + r0 * s1)
        pts += [p0, p1, p2, p0, p2, p3]
    return pts


def _capsule_edge(x0, y0, x1, y1, w):
    """Soft edge around the two round caps of a capsule."""
    r = (y1 - y0) / 2.0
    cy = (y0 + y1) / 2.0
    return (_annulus(x0, cy, r, r + w, 10, 0.5 * math.pi, 1.5 * math.pi)
            + _annulus(max(x0, x1), cy, r, r + w, 10, -0.5 * math.pi, 0.5 * math.pi))


# The parts in groups, each with only what it depends on besides the layout.

def _geo_track(lay):
    x0, y0, x1, y1 = lay["bar"]
    s = lay["scale"]
    aa = 0.9 * s
    cx, dcy, r = lay["dot"]
    ring = max(1.5, 1.6 * s)
    return {
        "bg": _capsule(x0, y0, x1, y1),
        "bg_aa": _capsule_edge(x0, y0, x1, y1, aa),
        "dot_bg": _disc(cx, dcy, r),
        "dot": _annulus(cx, dcy, r - ring, r),
        "dot_aa": _annulus(cx, dcy, r, r + aa),
    }


def _geo_core(lay, hover):
    cx, dcy, r = lay["dot"]
    return {"dot_core": _disc(cx, dcy, r * (0.55 if hover == "dot" else 0.32))}


def _geo_fill(lay, xp):
    x0, y0, _x1, y1 = lay["bar"]
    aa = 0.9 * lay["scale"]
    return {"fill": _capsule(x0, y0, xp, y1), "fill_aa": _capsule_edge(x0, y0, xp, y1, aa)}


def _geo_handle(lay, xp, hover):
    _x0, y0, _x1, y1 = lay["bar"]
    s = lay["scale"]
    aa = 0.9 * s
    cy = (y0 + y1) / 2.0
    hr = lay["handle_r"] + (1.5 * s if hover == "bar" else 0.0)
    return {
        "handle_shadow": _disc(xp, cy - 0.8 * s, hr + 1.6 * s),
        "handle": _disc(xp, cy, hr),
        "handle_aa": _annulus(xp, cy, hr, hr + aa),
    }


def _geo_tick(lay, xm):
    _x0, y0, _x1, y1 = lay["bar"]
    s = lay["scale"]
    return {"tick": _rect(xm - 1.0 * s, y0 - 5.0 * s, xm + 1.0 * s, y1 + 5.0 * s)}


def _morph_x(lay, morph_target, length):
    """x of the morph target tick, or None when there is no tick."""
    return x_from_pos(morph_target, lay, length) if morph_target is not None and length > 0 else None


def geometry(lay, pos, length, morph_target=None, hover=None):
    """{name: [(x, y), ...]} triangle lists. Drawn in DRAW_ORDER; *_aa are one-pixel soft edges."""
    xp = x_from_pos(pos, lay, length)
    g = _geo_track(lay)
    g.update(_geo_fill(lay, xp))
    g.update(_geo_handle(lay, xp, hover))
    g.update(_geo_core(lay, hover))
    xm = _morph_x(lay, morph_target, length)
    if xm is not None:
        g.update(_geo_tick(lay, xm))
    return g


_LAYOUTS = {}              # layout() results by everything they depend on
_LAYOUT_PREFS = ("scrub_height", "scrub_margin", "scrub_width_pct", "scrub_show_counter")


def _layout_cached(region_w, region_h, ui_scale, prefs_like, insets, digits):
    """layout(), kept while the region size, UI scale, panels, preferences and digits stay the same.
    The result is shared: callers only read it."""
    key = (region_w, region_h, ui_scale, insets, digits) + tuple(_pref(prefs_like, n) for n in _LAYOUT_PREFS)
    lay = _LAYOUTS.get(key)
    if lay is None:
        lay = layout(region_w, region_h, ui_scale, prefs_like, insets, digits)
        if len(_LAYOUTS) >= 16:
            _LAYOUTS.clear()
        _LAYOUTS[key] = lay
    return lay
