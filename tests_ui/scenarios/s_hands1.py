"""Hurried sculptor 1: strokes while others settle, wild slider, editing from the past, mashed undo and redo."""
import common as C
import hands as H


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    C.fresh_sphere(d)
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 1.0
    yield from C.real_stroke(d, 0)
    m = d.console_mark()
    for k in range(1, 7):
        yield from H.quick_stroke(d, k)
    yield 1.0
    d.check("seven quick strokes are seven steps", C.info(d)["len"] == 7, C.info(d))
    yield from H.quick_stroke(d, 2)
    yield from C.drag_slider_to(d, 2)            # the stroke before is still settling
    yield 1.0
    d.note("scrub while settling", str(C.info(d)))
    d.check("a scrub right after a stroke keeps that stroke", C.info(d)["len"] == 8, C.info(d))
    yield from H.walk(d, "after the settling scrub")
    d.shot("walked")
    for p in (0, 7, 1, 6, 3):
        yield from C.drag_slider_to(d, p)
    d.note("before the edit from the past", str(C.info(d)))
    yield from C.real_stroke(d, 3)
    yield 1.0
    d.note("after the edit from the past", str(C.info(d)))
    d.shot("edited_from_past")
    yield from H.walk(d, "after an edit from the past")
    end, n = H.h(), C.info(d)["len"]
    yield from H.press(d, "Z", 3, ctrl=True)
    yield from H.press(d, "Z", 9, ctrl=True, shift=True)
    yield 1.5
    d.note("after undo 3, redo 9", (str(C.info(d)), H.h() == end, n))
    yield from H.press(d, "Z", 5, wait=0.0, ctrl=True)
    yield from H.quick_stroke(d, 4)
    yield from H.press(d, "Z", 2, wait=0.0, ctrl=True)
    yield from H.press(d, "Z", 2, wait=0.0, ctrl=True, shift=True)
    yield from H.quick_stroke(d, 1, 1.0)
    yield from H.walk(d, "after mashed undo and redo")
    d.shot("end")
    H.clean(d, "session 1", m)
