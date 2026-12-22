"""List the except bodies and raise lines in saving and recovery that no test ran.

    python tools/ci/unreached_py.py coverage.json        # rows: file, line, function, code
"""
import ast
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FILES = ["hindsight/core/journal.py", "hindsight/core/persist.py", "hindsight/core/step.py",
         "hindsight/bl/persistence.py", "hindsight/bl/runtime.py", "hindsight/bl/datarec.py",
         "hindsight/bl/cleanup.py"]


def unreached(source, ran):
    """(line, function, code) of every except body and raise whose first line is not in `ran`."""
    text, rows = source.splitlines(), {}

    def walk(node, fn):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn = node.name
        if isinstance(node, ast.ExceptHandler) and node.body[0].lineno not in ran:
            rows[node.body[0].lineno] = fn, f"{text[node.lineno - 1].strip()} {text[node.body[0].lineno - 1].strip()}"
        elif isinstance(node, ast.Raise) and node.lineno not in ran:
            rows.setdefault(node.lineno, (fn, text[node.lineno - 1].strip()))
        for child in ast.iter_child_nodes(node):
            walk(child, fn)

    walk(ast.parse(source), "module")
    return [(n, *rows[n]) for n in sorted(rows)]


def main(path):
    with open(path, encoding="utf-8") as fh:
        files = {k.replace("\\", "/"): set(v["executed_lines"]) for k, v in json.load(fh)["files"].items()}
    for name in FILES:
        ran = next((v for k, v in files.items() if k.endswith(name)), None)
        if not ran:
            sys.exit(f"{name}: no line ran, the measurement is broken")
        with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
            for row in unreached(fh.read(), ran):
                print(name, *row, sep="\t")


CHECK = "def f():\n    try:\n        g()\n    except OSError:\n        return 1\n    raise ValueError\n"
assert [r[0] for r in unreached(CHECK, {1, 2, 3})] == [5, 6] and not unreached(CHECK, {5, 6})

if __name__ == "__main__":
    main(sys.argv[1])
