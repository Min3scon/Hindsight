"""#134 and #135: the corpus's histories inside .blend files (format 4's history Text, format 5's index part and step
parts), and each damaged copy, read by the engine and by the reference: the same registry or the same exception, the
checks test_core_registry_engine and test_core_format5_engine make of the corpus's other files. Reading a .blend's
history Text needs bpy, and the Native engine workflow runs the core tests without Blender (it leaves out the files
that import tests/harness), so these are here.
Run: <bpy python> tests/test_core_corpus_engine.py"""
import importlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.argv = [sys.argv[0]]
importlib.import_module("tests.harness")    # bpy, which corpus.payload needs to read a .blend's history Text
import tests.runner as R  # noqa: E402
from tests import corpus as C  # noqa: E402
from tests import test_core_format5_engine as F5, test_core_registry_engine as RE  # noqa: E402


def test_corpus_format4_texts():
    files = [(p, k) for p, k, _f in C.FILES if k == "text"]
    assert files
    n = RE.read_corpus(files)
    print(f"  test_corpus_format4_texts ({len(files)} files, {n} damaged copies)")


def test_corpus_format5_parts():
    files = [(p, k) for p, k, _f in C.FILES if k == "parts"]
    assert files
    for p, k in files:
        F5.open_corpus(C.payload(p, k))
    print(f"  test_corpus_format5_parts ({len(files)} files)")


def main():
    for t in (test_corpus_format4_texts, test_corpus_format5_parts):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
