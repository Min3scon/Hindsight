#!/usr/bin/env python3
"""The functions under hindsight/ that call neither Blender nor the engine (#141).

    python tools/glue_scan.py        # one line each: <file under hindsight/>:<qualified name>

The Rust rewrite (#24) leaves in Python only what needs Blender's API and the glue that only calls
Blender or the engine. This scan finds the functions that reach neither. Each must be named on a glue
line of dev/RUST_PLAN.md's "What stays in Python" with its reason (tests/test_tools_glue_scan.py).

A function reaches Blender or the engine when its body (decorators, nested functions and lambdas
included):
- names a Blender module or a name bound from one (bpy, bmesh, mathutils, gpu, blf, ...);
- names the engine: core/native.py, or a module-level name bound from it (`_N = native.ENGINE`);
- is a method of a Blender type (a class with a base from bpy);
- handles a Blender object it is given: it uses a parameter with a conventional Blender name
  (BLENDER_PARAMS: context, obj, scene, me, ...; `self` of a function outside a class, which Blender
  passes to a property's get, set and update);
- or names a function under hindsight/ that does (followed through imports, `module.name`, `self.`
  and `cls.`; naming a class names its __init__, __new__ and __post_init__).
Calls on other objects (`entry.history.push(...)`) can't be followed, so a function whose only Blender
or engine work goes through such a call is listed too, and its glue line says so.
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "hindsight"
BLENDER = {"bpy", "bmesh", "mathutils", "gpu", "gpu_extras", "blf", "bpy_extras", "bl_math", "idprop", "aud",
           "bgl", "bpy_types", "addon_utils", "rna_prop_ui", "bl_ui", "imbuf"}
BLENDER_PARAMS = {"context", "ctx", "layout", "obj", "ob", "me", "mesh", "scene", "region", "area", "event",
                  "window", "screen", "depsgraph", "bm", "space", "rv3d", "view_layer", "wm", "idb", "id_data", "scn",
                  "cam", "arm", "pbone", "bone", "mod", "modifier", "fc", "action", "coll", "gp", "nt", "kb", "sk",
                  "sc", "ts", "objs"}
ENGINE_MODULES = {"core/native.py", "hindsight_native"}
CTORS = ("__init__", "__new__", "__post_init__")


def _path(pkg, parts):
    """pkg-relative file of a dotted module (a list of parts), or None."""
    p = pkg.joinpath(*parts)
    if p.with_suffix(".py").is_file():
        return p.with_suffix(".py").relative_to(pkg).as_posix()
    if (p / "__init__.py").is_file():
        return (p / "__init__.py").relative_to(pkg).as_posix()
    return None


class Module:
    def __init__(self, pkg, rel):
        self.root = pkg
        self.rel = rel
        self.tree = ast.parse((pkg / rel).read_text(encoding="utf-8-sig"))
        parts = rel[:-3].split("/")
        self.pkg = parts[:-1]                 # the package this file is in (an __init__.py is its own package's)
        self.names = {}                       # module-level name -> ("blender",) | ("engine",) | ("mod", rel) | ("sym", rel, name)
        self.funcs = {}                       # qualified name -> FunctionDef
        self.classes = {}                     # qualified name -> ClassDef

    def imports(self, node, into):
        """Bind what one import statement binds: Blender, the engine, a hindsight module or a symbol of one."""
        if isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")[0]
                local = a.asname or top
                if top in BLENDER:
                    into[local] = ("blender",)
                elif a.name in ENGINE_MODULES:
                    into[local] = ("engine",)
            return
        if node.level == 0:
            top = (node.module or "").split(".")[0]
            for a in node.names:
                if top in BLENDER:
                    into[a.asname or a.name] = ("blender",)
                elif top in ENGINE_MODULES:
                    into[a.asname or a.name] = ("engine",)
            return
        base = self.pkg[:len(self.pkg) - (node.level - 1)]
        mod = base + (node.module.split(".") if node.module else [])
        target = _path(self.root, mod)
        for a in node.names:
            local = a.asname or a.name
            sub = _path(self.root, mod + [a.name])
            if sub:                                            # from . import native
                into[local] = ("engine",) if sub in ENGINE_MODULES else ("mod", sub)
            elif target in ENGINE_MODULES:                     # from .native import ENGINE
                into[local] = ("engine",)
            elif target:
                into[local] = ("sym", target, a.name)


def _refs(expr, mod):
    """The kinds an expression names (for module-level aliases): blender, engine."""
    kinds = set()
    for n in ast.walk(expr):
        if isinstance(n, ast.Name) and n.id in mod.names and mod.names[n.id][0] in ("blender", "engine"):
            kinds.add(mod.names[n.id][0])
    return kinds


def load(pkg=PKG):
    mods = {}
    for p in sorted(pkg.rglob("*.py")):
        rel = p.relative_to(pkg).as_posix()
        m = mods[rel] = Module(pkg, rel)
        top = list(m.tree.body)
        while top:
            node = top.pop(0)
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                m.imports(node, m.names)
            elif isinstance(node, (ast.Try, ast.If, ast.With)):     # imports and defs under a module-level try/if
                top[:0] = [*node.body, *getattr(node, "orelse", []), *getattr(node, "finalbody", []),
                           *[s for h in getattr(node, "handlers", []) for s in h.body]]
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                kinds = _refs(node.value, m)
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name) and kinds:
                            m.names[n.id] = ("engine",) if "engine" in kinds else ("blender",)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                m.funcs[node.name] = node
            elif isinstance(node, ast.ClassDef):
                _class(m, node, "")
    return mods


def _class(m, node, prefix):
    q = prefix + node.name
    m.classes[q] = node
    for s in node.body:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            m.funcs[q + "." + s.name] = s
        elif isinstance(s, ast.ClassDef):
            _class(m, s, q + ".")


def _resolve(mods, rel, name, seen=()):
    """What `name` at module level of `rel` is: ("blender",), ("engine",), ("func", rel, q), ("class", rel, q),
    ("mod", rel) or None."""
    m = mods[rel]
    if name in m.funcs:
        return ("func", rel, name)
    if name in m.classes:
        return ("class", rel, name)
    got = m.names.get(name)
    if not got:
        return None
    if got[0] == "sym":
        if (got[1], got[2]) in seen:
            return None
        return _resolve(mods, got[1], got[2], seen + ((got[1], got[2]),))
    return got


def _blender_class(mods, rel, q, seen=()):
    node = mods[rel].classes[q]
    for b in node.bases:
        for n in ast.walk(b):
            if isinstance(n, ast.Name):
                r = _resolve(mods, rel, n.id)
                if r and r[0] == "blender":
                    return True
                if r and r[0] == "class" and r not in seen and _blender_class(mods, r[1], r[2], seen + (r,)):
                    return True
    return False


def _ctors(mods, rel, q):
    return {("func", rel, q + "." + c) for c in CTORS if q + "." + c in mods[rel].funcs}


def scan(mods=None):
    """Every function as (rel, qualname) -> True when it reaches Blender or the engine."""
    mods = mods or load()
    direct, edges = {}, {}
    for rel, m in mods.items():
        for q, fn in m.funcs.items():
            key = ("func", rel, q)
            cls = q.rsplit(".", 1)[0] if "." in q else None
            hit, out = False, set()
            if cls and _blender_class(mods, rel, cls):
                hit = True
            local = {}
            for n in ast.walk(fn):
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    m.imports(n, local)
            if any(v[0] in ("blender", "engine") for v in local.values()):
                hit = True
            params = {a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs}
            blender_params = params & BLENDER_PARAMS | ({"self"} & params if cls is None else set())

            def name_ref(name):
                got = local.get(name)
                if got and got[0] == "sym":
                    return _resolve(mods, got[1], got[2])
                return got or _resolve(mods, rel, name)

            for n in ast.walk(fn):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in blender_params:
                    hit = True
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                    base = n.value.id
                    if base in ("self", "cls") and cls:
                        for c in (cls, *(_base_names(m, cls))):
                            if c + "." + n.attr in m.funcs:
                                out.add(("func", rel, c + "." + n.attr))
                                break
                    elif base not in params:
                        r = name_ref(base)
                        if r and r[0] == "mod":
                            r2 = _resolve(mods, r[1], n.attr)
                            if r2:
                                out.add(r2)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in params:
                    r = name_ref(n.id)
                    if r:
                        out.add(r)
            resolved = set()
            for r in out:
                if r[0] in ("blender", "engine"):
                    hit = True
                elif r[0] == "class":
                    if _blender_class(mods, r[1], r[2]):
                        hit = True
                    resolved |= _ctors(mods, r[1], r[2])
                elif r[0] == "func" and r != key:
                    resolved.add(r)
            direct[key] = hit
            edges[key] = resolved
    reach = {k for k, v in direct.items() if v}
    changed = True
    while changed:
        changed = False
        for k, e in edges.items():
            if k not in reach and e & reach:
                reach.add(k)
                changed = True
    return {(k[1], k[2]): k in reach for k in direct}


def _base_names(m, cls):
    node = m.classes.get(cls)
    return [b.id for b in (node.bases if node else []) if isinstance(b, ast.Name) and b.id in m.classes]


def neither(mods=None):
    """Sorted "<rel>:<qualname>" of every function that reaches neither Blender nor the engine."""
    return sorted(f"{rel}:{q}" for (rel, q), hit in scan(mods).items() if not hit)


if __name__ == "__main__":
    found = neither()
    print("\n".join(found))
    print(f"{len(found)} functions call neither Blender nor the engine", file=sys.stderr)
