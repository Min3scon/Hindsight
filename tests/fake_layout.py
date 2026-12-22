"""A UILayout that writes down what a panel draws, for tests without a window."""


class FakeLayout:
    """Accepts any UILayout call, records labels/operators/props, returns another FakeLayout."""

    def __init__(self, log=None):
        self.__dict__["log"] = log if log is not None else []

    def __setattr__(self, k, v):
        self.__dict__[k] = v

    def __getattr__(self, name):
        def fn(*args, **kw):
            self.log.append((name, args, kw))
            return FakeLayout(self.log)
        return fn

    def texts(self, kind="label"):
        return [kw.get("text", "") for n, a, kw in self.log if n == kind]
