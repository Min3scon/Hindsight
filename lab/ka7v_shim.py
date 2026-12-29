# appended to tests/harness.py: soft asserts, what each step's place showed when it was made, and at a red test's end every place played
import builtins as _b, zlib as _z, traceback as _tb
import tests.runner as _r
from hindsight.core import globaltl as _g, history as _hi
from hindsight.bl import idmap as _im, datarec as _dr
_soft, _cap, _made = [], {}, []


def _SOFT(line, src, msg=""):
    _soft.append(f"{line} {src[:150]} => {str(msg)[:170]}".replace("\n", " "))


_b._SOFT = _SOFT
_hard_same = assert_same


def assert_same(a, b, msg=""):
    try:
        _hard_same(a, b, msg)
    except AssertionError as e:
        _SOFT("SAME", "assert_same", e)


def _st(h):
    out = []
    for m in h.members:
        o = _im.find(m)
        if o is None: out.append(None); continue
        if isinstance(o, bpy.types.Scene): out.append(("scene", o.frame_end, o.frame_current, o.render.resolution_x, o.render.fps)); continue
        loc = tuple(round(x, 4) for x in (*o.location, *o.scale, *o.rotation_euler)) + tuple(x.name for x in o.modifiers) if isinstance(o, bpy.types.Object) else ()
        me = o if isinstance(o, bpy.types.Mesh) else getattr(o, "data", None)
        if isinstance(me, bpy.types.Mesh):
            a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a)
            loc += (len(me.vertices), len(me.polygons), _z.crc32(a.tobytes()) % 99999)
        out.append(loc)
    return out


_push = _hi.History.push


def push(self, step, *a, **k):
    r = _push(self, step, *a, **k)
    if self.entries:
        e = self.entries[-1]
        try: _cap[self.uid, e.seq] = _st(self)
        except Exception as x: _cap[self.uid, e.seq] = repr(x)[:80]
        _made.append((self.uid, e.seq, str(e.meta.get("label"))))
    return r


_hi.History.push = push


def _back(e): return (e.meta.get("extra") or {}).get("back")


def at(after, h, i):
    """What place i should show: a Back's place is the place it went back to."""
    while i and _back(h.entries[i - 1]) is not None:
        i = _g.cursor_at(h, _back(h.entries[i - 1]), i - 1)
    return after[h.entries[i - 1].seq] if i else after.get(0, after[h.entries[0].seq])


_b._AT = at


def _tick():
    runtime._tick_once(); bpy.context.view_layer.update(); _dr.tick(); runtime._tick_once(); _dr.tick()


def _line(h): return " ".join(f"{e.seq}:B>{_g.cursor_at(h, _back(e), i)}" if _back(e) is not None else str(e.seq) for i, e in enumerate(h.entries))


def _ids(): return {(h.uid, e.seq) for h in runtime.reg().all() for e in h.entries}


def _probe():
    C = bpy.context
    hs = [h for h in runtime.reg().all() if h.entries]
    live = {h.uid for h in runtime.reg().all()}
    now = _ids()
    print("K7   lost", [(u[:4], s, l) for u, s, l in _made if u in live and (u, s) not in now][:12])
    for h in hs: print("K7   hist", h.uid[:4], getattr(_im.find(h.members[0]), "name", "?") if h.members else "-", f"{h.cursor}/{len(h.entries)}", "waits" if getattr(h, "waits", 0) else "", _line(h)[:260])
    shown, bad = {}, []
    glob = bool((runtime.scrub_info(C) or {}).get("global"))
    obs = [None] if glob else [o.name for o in C.view_layer.objects if o.type == "MESH" and runtime.history_of(o)]
    for o in obs:
        o = o and C.view_layer.objects.get(o)
        if o is None and not glob: continue
        if o is not None:
            if C.object and C.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
            C.view_layer.objects.active = o; _tick()
        n = (runtime.scrub_info(C) or {"len": 0})["len"]
        for p in [*range(n, -1, -1), *range(0, n + 1)]:
            try: runtime.goto(C, p, final=True); _tick()
            except Exception as e: bad.append(("goto", p, repr(e)[:90])); continue
            for h in hs if glob else [runtime.history_of(o)]:
                if h is None: continue
                s = _st(h)
                if shown.setdefault((h.uid, h.cursor), s) != s: bad.append((h.uid[:4], h.cursor, "TWO SHAPES", s, shown[h.uid, h.cursor]))
    nb = nr = 0
    for h in hs:
        for i in range(1, len(h.entries) + 1):
            if (h.uid, i) not in shown: continue
            e = h.entries[i - 1]
            if _back(e) is not None:
                want = shown.get((h.uid, _g.cursor_at(h, _back(e), i - 1))); nb += 1
            else: want = _cap.get((h.uid, e.seq)); nr += 1
            if want is not None and want != shown[h.uid, i]: bad.append((h.uid[:4], i, "back" if _back(e) is not None else "step", str(e.meta.get("label")), "shows", shown[h.uid, i], "not", want))
    print("K7   places", len(shown), "steps", nr, "backs", nb, "BAD", len(bad), "slider made", len(_ids() - now), "cut", len(now - _ids()))
    for x in bad[:5]: print("K7    bad", str(x)[:300])


def run(fn):
    if fn.__name__[5:] not in os.environ["K7_RED"].split(","): return
    _soft.clear(); _cap.clear(); _made.clear()
    print("K7 T", fn.__module__, fn.__name__, flush=True)
    hard = None
    try: fn()
    except _r.Skip as e: hard = f"SKIP {e}"
    except Exception as e:
        t = [x for x in _tb.extract_tb(e.__traceback__) if "/tests/" in x.filename.replace("\\", "/")][-1:]
        hard = f"HARD {type(e).__name__} {str(e)[:200]} at {t[0].name if t else '?'} | {(t[0].line or '')[:140] if t else ''}"
    print("K7  ", hard or "ran to its end", "| soft", len(_soft))
    for s in dict.fromkeys(_soft[:60]): print("K7    soft", s)
    try: _probe()
    except Exception as e: print("K7   PROBE DIED", repr(e)[:200], _tb.format_exc()[-300:].replace("\n", " / "))
    sys.stdout.flush()
