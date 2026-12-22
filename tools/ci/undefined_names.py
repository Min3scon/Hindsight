"""Names that are used but defined nowhere (#76), such as a module that was never imported: a NameError on a
line no test reaches. Needs pyflakes.

    python tools/ci/undefined_names.py hindsight tests_ui tests
"""
import ast
import sys
from pathlib import Path

from pyflakes import checker, messages


def undefined(source, name="<string>"):
    tree = ast.parse(source, name)
    # pyflakes reads the strings in bpy's property annotations (options={'HIDDEN'}) as names
    strings = {(n.lineno, n.col_offset) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    return [m for m in checker.Checker(tree, name).messages
            if isinstance(m, messages.UndefinedName) and (m.lineno, m.col) not in strings]


def main(folders):
    planted = "\n".join(["def f():", "    blf.size(0, 12)", "B = 1", "class A:", "    p: B(options={'HIDDEN'})"])
    assert [m.message_args for m in undefined(planted)] == [("blf",)], "the check itself is broken"
    files = [f for folder in folders for f in sorted(Path(folder).rglob("*.py"))]
    assert files, "no Python files"
    found = [m for f in files for m in undefined(f.read_text(encoding="utf-8-sig"), str(f))]
    for m in found:
        print(m)
    print(f"{len(files)} files, {len(found)} undefined names")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
