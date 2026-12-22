"""#329, 9, 10 and 15: Ctrl+Z in three modes, the question before later steps go, and a slider drag given up halfway."""
import common as C
import hands as H
from s_hands4 import move, slider_grab


def at(d):
    i = C.info(d)
    return i["pos"], i["len"]


def keys(d):
    n = C.info(d)["len"]
    H.goto(d, n - 1)
    yield 0.3
    before = H.h()
    H.goto(d, n)
    yield 0.3
    end = H.h()
    for mode in ("OBJECT", "EDIT", "SCULPT"):
        for name, mods, pos, mesh in (("Ctrl+Z", {}, n - 1, before), ("Ctrl+Shift+Z", {"shift": True}, n, end)):
            C.set_mode(d, mode)
            yield 0.6
            yield from H.press(d, "Z", ctrl=True, **mods)
            yield 0.8
            now = at(d)
            C.set_mode(d, "OBJECT")          # Edit Mode hands its mesh over on the way out
            yield 0.4
            d.check(f"{name} in {mode}: counter and mesh move together", now == (pos, n) and H.h() == mesh,
                    (now, (pos, n), H.h() == mesh))
    C.set_mode(d, "SCULPT")
    yield 0.4


def drag_given_up(d):
    n = C.info(d)["len"]
    for key in ("ESC", "RIGHTMOUSE", "ESC"):
        H.goto(d, n - 1)
        yield 0.3
        start = H.h()
        yield from slider_grab(d)
        for p in (1, n // 2, 0):
            move(d, p)
            yield 0.1
        moved = at(d)[0]
        d.key(key)
        yield 0.5
        d.check(f"{key} in a slider drag: back where it began", moved == 0 and at(d) == (n - 1, n) and H.h() == start,
                (moved, at(d), H.h() == start))
        d.ev("LEFTMOUSE", "RELEASE")
        yield 0.2
    H.goto(d, n)
    yield 0.3


def question(d):
    many = C.mod("runtime").SETTINGS.truncation_threshold
    k = 0
    while C.info(d)["len"] < many + 1 and k < 2 * many:
        yield from C.real_stroke(d, k)
        k += 1
    n = C.info(d)["len"]
    H.goto(d, n - many)
    yield 0.5
    here = H.h()
    for answer in ("ESC", "ESC", "RET"):
        yield from C.real_stroke(d, 2)
        yield 0.8
        d.check(f"the stroke waits for the answer ({answer})", at(d) == (n - many, n) and H.h() == here, at(d))
        d.shot(f"new_branch_{answer}")
        d.key(answer)
        yield 0.8
        left = n if answer == "ESC" else n - many
        d.check(f"{answer}: {left} steps are left", at(d) == (n - many, left) and H.h() == here, at(d))
    yield from C.real_stroke(d, 3)
    yield 0.8
    d.check("the repeated stroke is the next step", at(d) == (n - many + 1,) * 2 and H.h() != here, at(d))


def run(d):
    yield from H.start(d)
    for name, fn in (("undo keys", keys), ("drag given up", drag_given_up), ("new branch", question)):
        yield from H.part(d, name, fn(d))
