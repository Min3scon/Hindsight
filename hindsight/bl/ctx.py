"""Small context helpers shared by the UI and the runtime."""
import bpy


def view_objects():
    """The view layer's objects. Blender still lists one that was just removed, as None, until its next update."""
    return (o for o in bpy.context.view_layer.objects if o is not None)


def active_object(context=None):
    """The active object, also when it is hidden in the viewport (Blender's `context.active_object`
    is None then, which would leave a hidden object's history out of reach)."""
    ctx = context if context is not None else bpy.context
    ob = getattr(ctx, "active_object", None)
    if ob is None:
        vl = getattr(ctx, "view_layer", None)
        try:
            ob = vl.objects.active if vl is not None else None
        except Exception:
            ob = None
    return ob
