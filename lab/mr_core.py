"""Loaded before a test without bpy: one RESULT line per test."""
import os, traceback
import tests.runner as R
import hindsight
only = [x for x in os.environ.get("MR_ONLY", "").split(",") if x]
run0, fin0, count = R.run, R.finish, [0, 0]
print("RESULT product", hindsight.__file__, flush=True)


def run(f):
    if only and not any(o in f.__name__ for o in only):
        return

    def g():
        count[0] += 1
        try:
            f()
            print("RESULT green", f.__name__, flush=True)
        except BaseException as e:
            if isinstance(e, R.Skip):
                raise
            count[1] += 1
            tb = traceback.extract_tb(e.__traceback__)
            print("RESULT RED", f.__name__, type(e).__name__, str(e).replace("\n", " || ")[:2600], [(os.path.basename(x.filename), x.lineno) for x in tb[-4:]], flush=True)
            raise
    g.__name__ = f.__name__
    return run0(g)


def finish(*a):
    print("RESULT end tests", count[0], "red", count[1], flush=True)
    return fin0(*a)


R.run, R.finish = run, finish
