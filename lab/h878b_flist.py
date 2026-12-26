S, R, P = "hindsight/core/store.py", "hindsight/bl/runtime.py", "hindsight/bl/persistence.py"
F = [("none", S, "", ""),
 ("1 thread always", S, "daemon=True) if threaded else None\n        if threaded:", "daemon=True)\n        if True:"),
 ("2 no limit", S, "while self._thread is None and self._waiting > WAITING_MAX[0]", "while False"),
 ("3 waiting never falls", S, "self._waiting -= size", "pass"),
 ("4 journal thread", P, "if runtime.NO_THREADS or getattr(payload_fn, \"on_main\", False):", "if False:"),
 ("5 save packs", P, "if not turning_off and not runtime.NO_THREADS:", "if not turning_off:"),
 ("6 always at rest", R, "return now - _REST[1] >= TOPO_PACK_IDLE_S", "return True"),
 ("7 topology thread", R, "if not _PACKING and not NO_THREADS:", "if not _PACKING:"),
 ("8 register with a thread", R, "Packer(threaded=not NO_THREADS)", "Packer()"),
 ("9 all at once", R, "p._run(once=True)  ", "p.drain()  ")]
