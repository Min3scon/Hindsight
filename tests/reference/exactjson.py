"""json's dumps and loads, floats as IEEE gives them also where this thread reads subnormals as 0 (denormals-are-zero:
Blender 5.3's Linux binary, the FTZ tier): float's repr writes a subnormal as 0.0 there and float() reads one as 0.0,
so those go through integers (#215). Everywhere else it is json itself: the same bytes and the same exceptions.
The engine's copy is native/src/exactjson.py, the references' tests/reference/exactjson.py; the two are the same."""
import json
import struct
from decimal import Context, Decimal
from fractions import Fraction

JSONDecodeError = json.JSONDecodeError
_EXACT = Context(prec=800)      # m / 2**1074 has at most 767 significant digits


def _flushes():
    return struct.unpack("<d", struct.pack("<q", 1))[0] == 0.0


def _repr(o):
    """float.__repr__(o); a subnormal's shortest digits that read back to it (the closest) from its bits."""
    b = struct.unpack("<Q", struct.pack("<d", o))[0]
    m = b & 0xFFFFFFFFFFFFF
    if b >> 52 & 0x7FF or not m:
        return float.__repr__(o)
    v = _EXACT.divide(Decimal(m), Decimal(1 << 1074))
    for p in range(1, 18):
        d = Context(prec=p).plus(v)
        if round(Fraction(d) * (1 << 1074)) == m:
            break
    s = "".join(map(str, d.as_tuple().digits)).rstrip("0")
    return f"{'-' if b >> 63 else ''}{s[0]}{'.' if s[1:] else ''}{s[1:]}e{d.adjusted():+03d}"


def _floatstr(o):
    # shortcut: allow_nan=False is not honoured on this path, no caller passes it; add it if one does
    if o != o:
        return "NaN"
    if o == json.encoder.INFINITY:
        return "Infinity"
    if o == -json.encoder.INFINITY:
        return "-Infinity"
    return _repr(o)


def _float(s):
    """float(s), correctly rounded with integers below 4e-308 (2**-1021: a subnormal's spacing down there)."""
    x = float(s)
    if not -4e-308 < x < 4e-308:
        return x
    d = abs(Decimal(s))
    n = round(Fraction(d) * (1 << 1074)) if d.adjusted() > -330 else 0      # below 1e-329 it is 0
    return struct.unpack("<d", struct.pack("<Q", n | s.startswith("-") << 63))[0]


def dumps(obj, **kw):
    """json.dumps(obj, **kw)."""
    if not _flushes():
        return json.dumps(obj, **kw)
    e = json.JSONEncoder(**kw)
    indent = " " * e.indent if isinstance(e.indent, int) else e.indent
    enc = json.encoder.encode_basestring_ascii if e.ensure_ascii else json.encoder.encode_basestring
    it = json.encoder._make_iterencode({} if e.check_circular else None, e.default, enc, indent, _floatstr,
                                       e.key_separator, e.item_separator, e.sort_keys, e.skipkeys, True)
    return "".join(it(obj, 0))


def loads(s, **kw):
    """json.loads(s, **kw)."""
    if _flushes():
        kw.setdefault("parse_float", _float)
    return json.loads(s, **kw)
