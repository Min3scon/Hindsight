"""For tests that play histories and states made by hand, without a file or Blender: there the mesh of an object is named
after the object, when its steps name none."""
from hindsight.core.history import History
from hindsight.core.types import DATA


def goto(h, pos, states, join_hook=None):
    """h.goto(pos, states), with the Body of each state as the one of the mesh its steps are of; BODIES stays as it is."""
    if type(h) is not History:          # the reference: it knows no meshes
        return h.goto(pos, states, join_hook)
    bodies = {}

    def fill():
        for e in h.entries:
            if e.kind != DATA and e.of is None:
                e.stamp = e.target
            if e.of is not None and e.target in states:
                bodies[e.of] = states[e.target].body

    def hook(*args):
        res = join_hook(*args)
        fill()                          # a join brings objects back, or takes them away
        return res
    fill()
    return h.goto(pos, states, join_hook and hook, bodies=bodies)
