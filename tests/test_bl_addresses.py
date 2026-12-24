"""#500: within one undo step, an object a jump makes again never gets the address of one taken away since the last
undo push (Blender 4.2 crashes at the next Ctrl+Z when it does), and nothing of ours stays: not after the drag or an
error."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, runtime

C, D = bpy.context, bpy.data
N = 6


def ids():
    return sorted((c, d.name) for c in idmap.COLLECTIONS for d in getattr(D, c, ()))


def goto(g, final=False):
    runtime.global_goto(C, g, final)


def scene():
    """N children of one parent, made in one step. Gives the step after it."""
    H.fresh()
    datarec.set_file_tracked(True)
    datarec.finish_operation("Start")
    top = H.make_mesh(20, "Top")
    for i in range(N):
        H.make_mesh(20, f"Ob{i}").parent = top
    C.view_layer.update()
    datarec.finish_operation("Seven")
    vis = runtime._visible_uids()
    end = runtime._gpos(vis, runtime._groups(vis))
    goto(end - 1)
    assert "Top" not in D.objects, "the drag takes them away"
    goto(end, True)
    assert D.objects["Ob0"].parent == D.objects["Top"]
    return end


def test_a_remade_object_never_has_an_address_taken_since_the_last_push():
    end = scene()
    pushed = {o.as_pointer(): o.name for o in D.objects}
    was = ids()
    for _ in range(4):
        goto(end - 1)
        goto(end)
        again = [f"{o.name} at {pushed[o.as_pointer()]}'s" for o in D.objects if o.name[:2] in ("Ob", "To")
                 and o.as_pointer() in pushed]
        assert not again, f"made again at the address of one the last undo step names: {again}"
    goto(end, True)
    assert ids() == was, set(ids()) ^ set(was)
    assert all(D.objects[f"Ob{i}"].parent == D.objects["Top"] for i in range(N))


def test_a_long_drag_makes_each_object_once_or_twice():
    """Only what was there at the last push is avoided, not what the drag made itself, and each such address once a move."""
    from hindsight.bl import addresses
    tries = [0]

    class Counted(set):
        def __contains__(self, at):
            tries[0] += 1
            return super().__contains__(at)
    end = scene()
    for i in range(300):
        D.objects.new(f"Rest{i}", None)     # a bigger file: Blender 4.2 gives the freed addresses again and again
    bpy.ops.ed.undo_push(message="Rest")
    addresses.pushed()
    pushed = {o.as_pointer() for o in D.objects}
    was, made, real = ids(), 0, addresses._GONE
    addresses._GONE = Counted()
    runtime.begin_drag()
    try:
        for _ in range(150):
            goto(end - 1)
            goto(end)
            again = [o.name for o in D.objects if o.name[:2] in ("Ob", "To") and o.as_pointer() in pushed]
            assert not again, f"made again at an address the last undo step names: {again}"
            assert ids() == was, set(ids()) ^ set(was)
            made += N + 1
        avoided = len(addresses._GONE)
        print(f"{tries[0] / made:.2f} tries per object, {avoided} addresses avoided")
        assert avoided == N + 1, f"{avoided} addresses avoided, {N + 1} objects of the last push were taken away"
        assert tries[0] <= 2 * made, f"{tries[0]} tries for {made} objects"
    finally:
        addresses._GONE, runtime._DRAGGED = real, None
        addresses.pushed()


def test_a_loop_meets_each_wrong_address_once():
    """Freed after each object, Blender 4.2 gave the same ones to the next: up to 17 tries per object in a drag."""
    from hindsight.bl import addresses

    class FirstFive(set):
        def __contains__(self, at):
            if len(self) < 5:
                self.add(at)
            return super().__contains__(at)
    H.fresh()
    real, addresses._GONE = addresses._GONE, FirstFive()
    try:
        with addresses.together():
            obs = [addresses.new(n, None) for n in "abc"]
            assert len(D.objects) == 8, f"{len(D.objects)} objects in the loop, not 3 and the 5 at wrong addresses"
        assert sorted(o.name for o in D.objects) == ["a", "b", "c"]
        assert not addresses._GONE & {o.as_pointer() for o in obs}
    finally:
        addresses._GONE = real
        addresses.pushed()


def test_escape_leaves_nothing():
    end = scene()
    was = ids()
    goto(end - 1)
    goto(end, True)
    assert ids() == was, set(ids()) ^ set(was)


def test_an_error_in_the_middle_leaves_nothing():
    end = scene()
    was = ids()
    real = datarec.resolve_missing_refs

    def fails():
        raise RuntimeError("planted")
    datarec.resolve_missing_refs = fails
    try:
        goto(end - 1)
        raise AssertionError("the planted error didn't come: this tests nothing")
    except RuntimeError:
        pass
    finally:
        datarec.resolve_missing_refs = real
    assert "Top" not in D.objects
    runtime.tick()                      # the drag has ended without its last jump
    assert not [n for _c, n in ids() if n.startswith("Hindsight")], ids()
    goto(end, True)
    assert ids() == was, set(ids()) ^ set(was)


def test_what_our_undo_handler_removes_stays_avoided():
    """No undo push follows there."""
    from hindsight.bl import addresses
    H.fresh()
    addresses.pushed()
    ob = D.objects.new("Mine", None)
    at, real = ob.as_pointer(), datarec._on_undo
    datarec._on_undo = lambda _d: addresses.remove(ob)
    try:
        datarec.on_undo("undo")
    finally:
        datarec._on_undo = real
    addresses._GONE.update(o.as_pointer() for o in [D.objects.new("x", None) for _ in range(300)])
    D.batch_remove(list(D.objects))     # 301 free addresses to keep clear of
    ob = addresses.new("Mine", None)
    assert ob.as_pointer() != at and ob.as_pointer() not in addresses._GONE and [o.name for o in D.objects] == ["Mine"]
    addresses.pushed()


def test_what_a_drag_made_is_its_own_only_until_the_drag_ends():
    """Afterwards others push undo steps too, which name it: once taken away, its address stays avoided."""
    from hindsight.bl import addresses
    H.fresh()
    nothing = lambda: runtime._push_jump(runtime._new_acc(), {}, {})     # a jump that wrote nothing: no undo step
    was, datarec.PUSH_IN_BACKGROUND[0] = datarec.PUSH_IN_BACKGROUND[0], True
    try:
        for name, end in (("a new drag", runtime.begin_drag), ("the timer", runtime.tick), ("a jump", nothing),
                          ("Ctrl+Z", datarec.on_undo)):
            addresses.pushed()
            ob = addresses.new("Mine", None)
            at = ob.as_pointer()
            end()
            runtime._DRAGGED = None
            addresses.remove(ob)
            assert at in addresses._GONE, name
            nothing()
            assert at in addresses._GONE, f"{name}, then a jump without an undo step"
    finally:
        runtime._DRAGGED, datarec.PUSH_IN_BACKGROUND[0] = None, was
        addresses.pushed()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
