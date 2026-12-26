"""Walk every struct one or more levels below an owner. Paths are expressions, resolved anew each time."""
from h8_lib import *
NO = set("""animation_data animation_visualization collision cursor depsgraph edit_curve edit_format enum_definition grid importer layer_collection
library_weak_reference motion_path next_node override_library packed_file paired_output parent parent_group point_cache pose preview prev_node properties rna_type safe_areas
selected_studio_light sequence_editor soft_body solver_result textbox_state tool_settings sampler interface asset_data""".split())
UI = set("""rna_type show_expanded is_override_data_editable is_valid active error_location error_rotation is_override_data show_in_editmode show_on_cage
show_viewport_toggle is_active set_inverse_pending name execution_time frame_current persistent_uid""".split())
CRASH = {"use_noise", "cache_type"}          # (end the 5.3.0 module without Hindsight too: crash-noise1)
CURVES = {"ColorRamp", "CurveMapping", "CurveProfile"}
PHYS = ("collision", "field")                 # on the object: read apart

def at(expr):
    try: return eval(expr, {"D": D, "S": S})
    except Exception: return None

def subs(expr, depth=0):
    """(expression, struct) of every struct below expr."""
    st = at(expr)
    if st is None: return
    for p in st.bl_rna.properties:
        i = p.identifier
        if p.type != "POINTER" or not p.is_readonly or i in NO or i.startswith("active") or p.is_runtime or p.is_hidden: continue
        if "session_uid" in p.fixed_type.properties or p.fixed_type.identifier in CURVES: continue
        try: v = getattr(st, i)
        except Exception: continue
        if v is None or isinstance(v, bpy.types.ID): continue
        yield f"{expr}.{i}", v
        if depth < 4: yield from subs(f"{expr}.{i}", depth + 1)

def owners():
    """{name of the history: [expressions]}"""
    out = {}
    for o in S().objects:
        e = f'D.objects["{o.name}"]'; L_ = out.setdefault(o.name, [])
        L_ += [x for x, _ in subs(e)]
        if o.field and o.field.type != "NONE" and e + ".field" not in L_: L_.append(e + ".field")
        for m in o.modifiers:
            L_ += [x for x, _ in subs(f'{e}.modifiers["{m.name}"]')]
        if o.data is not None and o.type != "EMPTY":
            L_ += [x for x, _ in subs(e + ".data")]
            for i, mt in enumerate(getattr(o.data, "materials", ()) or ()):
                if mt is None: continue
                q = f'D.materials["{mt.name}"]'
                L_ += [x for x, _ in subs(q)]
                if mt.node_tree:
                    for n in mt.node_tree.nodes: L_ += [x for x, _ in subs(f'{q}.node_tree.nodes["{n.name}"]')]
    out["Scene"] = [x for x, _ in subs("S()")]
    if S().world: out["Scene"] += [x for x, _ in subs("S().world")]
    for vl in S().view_layers: out["Scene"] += [x for x, _ in subs(f'S().view_layers["{vl.name}"]')]
    return {k: list(dict.fromkeys(v)) for k, v in out.items() if v}

def props(st, kinds=("FLOAT", "INT", "BOOLEAN", "ENUM")):
    return [p for p in st.bl_rna.properties if p.type in kinds and not p.is_readonly and not p.is_runtime and p.identifier not in UI and not p.is_hidden]

def val(st, i):
    try: v = getattr(st, i)
    except Exception: return None
    if isinstance(v, set): return sorted(v)
    if hasattr(v, "__len__") and not isinstance(v, str): return [tuple(x) if hasattr(x, "__len__") else x for x in v]
    return v

def snap(exprs):
    out = {}
    for e in exprs:
        st = at(e)
        if st is None: out[e] = None; continue
        for p in props(st): out[f"{e}.{p.identifier}"] = val(st, p.identifier)
    return out

def other(st, p, second=False):
    """another value this property can take"""
    i = p.identifier; cur = val(st, i)
    if p.type == "BOOLEAN":
        return [not cur[0]] + list(cur[1:]) if p.is_array else not cur
    if p.type == "ENUM":
        if p.is_enum_flag: 
            all_ = {x.identifier for x in p.enum_items}
            return (set(cur) ^ {sorted(all_)[0]}) if all_ else None
        for x in p.enum_items:
            if x.identifier != cur:
                try: setattr(st, i, x.identifier)
                except Exception: continue
                if getattr(st, i) != cur: 
                    v = getattr(st, i); setattr(st, i, cur); return v
        return None
    if p.is_array:
        try: v = list(cur); v[0] = v[0] + (0.25 if p.type == "FLOAT" else 1) if v[0] + 0.25 <= p.hard_max else v[0] - 0.25; return v
        except Exception: return None
    lo, hi = max(p.soft_min, p.hard_min), min(p.soft_max, p.hard_max)
    if p.type == "INT":
        v = cur + (3 if second else 1); 
        return v if v <= hi else max(lo, cur - 1)
    d = max(abs(cur) * 0.5, 0.11) * (1.7 if second else 1)
    v = cur + d
    return v if v <= hi else max(lo, cur - d)

def worlds():
    return owners()
