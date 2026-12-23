"""Throwaway (#499): switches the try on."""


def on():
    from hindsight.bl import runtime
    runtime.ONE[0] = True
