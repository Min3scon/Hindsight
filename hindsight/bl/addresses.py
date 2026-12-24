"""The addresses of objects a jump removes. Blender 4.2's undo knows an object by its address: another one made at the
address of one its last step names passes for that one, what points to it isn't read again and points to freed memory,
and the next evaluation crashes. So no object is made again there until the undo push that ends the jump. Objects only:
of no other kind has Blender been seen to do this."""
from __future__ import annotations

import contextlib

import bpy

_GONE: set = set()       # addresses of objects removed since the last undo push, which its step may name
_BORN: set = set()       # addresses of objects made since a drag began: no undo step names them, they may be used again
_BAD: list | None = None     # objects made at an address in _GONE, while together() holds them


def remove(ob) -> None:
    at = ob.as_pointer()
    bpy.data.objects.remove(ob, do_unlink=True)
    if at in _BORN:
        _BORN.discard(at)
    else:
        _GONE.add(at)


@contextlib.contextmanager
def together():
    """Around a loop that makes several objects: one made at a wrong address keeps it until the loop ends, so Blender
    gives each of them once a loop, not up to once an object. No undo push or undo may come within."""
    global _BAD
    _BAD = bad = []
    try:
        yield
    finally:
        _BAD = None
        if bad:
            bpy.data.batch_remove(bad)


def new(name: str, data):
    """bpy.data.objects.new(), never at the address of an object removed since the last undo push."""
    bad = [] if _BAD is None else _BAD
    while (at := (ob := bpy.data.objects.new(name, data)).as_pointer()) in _GONE:
        ob.name = "Hindsight"            # the next one gets the name
        bad.append(ob)
    if bad and _BAD is None:
        bpy.data.batch_remove(bad)
    _BORN.add(at)
    return ob


def settle() -> None:
    """A drag begins or has ended: from here on others push undo steps too, which name what is there now."""
    _BORN.clear()


def pushed() -> None:
    """A new undo step names what is there now, or there are no undo steps."""
    _BORN.clear()
    _GONE.clear()
