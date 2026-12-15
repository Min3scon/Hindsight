"""tools/glue_scan.py against dev/RUST_PLAN.md's "What stays in Python" (#141). No bpy.

The list names every module under hindsight/ and no module that is gone. Every function the scan finds
(it calls neither Blender nor the engine) is on a glue line with its reason, and a glue line names no
function the scan doesn't find (one that moved to the engine, or now calls it, leaves the list).
"""
import os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import re
import tempfile
from pathlib import Path

import tests.runner as R

import glue_scan as gs

PLAN = os.path.join(ROOT, "dev", "RUST_PLAN.md")
GLUE = re.compile(r"^- `(?P<file>[\w/]+\.py)` (?P<names>`[\w.]+`(?:, `[\w.]+`)*): (?P<reason>\S.*)$")


def _items(text):
    """The list items of a piece of markdown, each joined onto one line (continuations are indented)."""
    items = []
    for line in text.splitlines():
        if line.startswith("- "):
            items.append(line)
        elif line.startswith("  ") and items:
            items[-1] += " " + line.strip()
    return items


def _stays():
    text = Path(PLAN).read_text(encoding="utf-8")
    body = text.split("\n## What stays in Python\n", 1)[1].split("\n## ", 1)[0]
    modules, _, glue = body.partition("\n### Glue")
    assert glue, "no '### Glue' list under 'What stays in Python'"
    return modules, glue


def glue_lines():
    """{"file:name": reason} from the glue list; every item must be in the GLUE shape."""
    out = {}
    for item in _items(_stays()[1]):
        m = GLUE.match(item)
        assert m, f"a glue line not in the shape - `file` `name`, `name`: reason: {item[:120]}"
        for name in re.findall(r"`([\w.]+)`", m["names"]):
            key = f"{m['file']}:{name}"
            assert key not in out, f"{key} is on two glue lines"
            out[key] = m["reason"]
    return out


def test_every_module_is_on_the_list_and_only_those():
    named = {t.removeprefix("hindsight/") for t in re.findall(r"`([\w./]+)`", _stays()[0])}
    files = sorted(p.relative_to(gs.PKG).as_posix() for p in gs.PKG.rglob("*.py"))
    missing = [f for f in files if f not in named and not any(t.endswith("/") and f.startswith(t) for t in named)]
    assert not missing, f"modules under hindsight/ not on dev/RUST_PLAN.md's list: {missing}"
    gone = sorted(t for t in named if t.endswith(".py") and not t.startswith(("tests/", "tools/")) and not (gs.PKG / t).is_file())
    assert not gone, f"the list names modules that are gone: {gone}"


def test_every_function_the_scan_finds_is_on_a_glue_line():
    found, listed = set(gs.neither()), glue_lines()
    missing = sorted(found - set(listed))
    assert not missing, f"call neither Blender nor the engine, and not on a glue line: {missing}"


def test_the_glue_lines_name_only_what_the_scan_finds():
    stale = sorted(set(glue_lines()) - set(gs.neither()))
    assert not stale, f"on a glue line, but the scan no longer finds them (moved, or call the engine now): {stale}"


FIXTURE = {
    "core/__init__.py": "",
    "core/native.py": "ENGINE = object()\n",
    "a.py": (
        "import bpy\n"
        "from mathutils import Matrix\n"
        "def b(): return bpy.data\n"
        "def c(): return b()\n"
        "def d(x): return x + 1\n"
        "def e(obj): return len(obj)\n"
        "def f(): return Matrix()\n"
        "def g(self): return self.value\n"
        "class P(bpy.types.Panel):\n"
        "    def draw(self, context): pass\n"
        "class Q(P):\n"
        "    def poll(self): return 1\n"),
    "m.py": (
        "from .core.native import ENGINE as _N\n"
        "from . import a\n"
        "from .a import d as dd\n"
        "H = _N.H\n"
        "def f(): return H()\n"
        "def g(x): return x.y\n"
        "def h(): return a.c()\n"
        "def i(): return dd(1)\n"
        "def j():\n"
        "    from .core import native\n"
        "    return native\n"
        "class Kls:\n"
        "    def __init__(s): pass\n"
        "    def m(self): return self.n()\n"
        "    def n(self): return _N\n"
        "def k(): return Kls()\n"),
}


def test_the_scan_follows_imports_self_and_blender_types():
    with tempfile.TemporaryDirectory() as tmp:
        pkg = Path(tmp)
        for rel, src in FIXTURE.items():
            (pkg / rel).parent.mkdir(parents=True, exist_ok=True)
            (pkg / rel).write_text(src, encoding="utf-8")
        got = gs.neither(gs.load(pkg))
    assert got == ["a.py:d", "m.py:Kls.__init__", "m.py:g", "m.py:i", "m.py:k"], got


def main():
    for t in (test_the_scan_follows_imports_self_and_blender_types, test_every_module_is_on_the_list_and_only_those,
              test_every_function_the_scan_finds_is_on_a_glue_line, test_the_glue_lines_name_only_what_the_scan_finds):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
