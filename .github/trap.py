"""Make pyo3's u8 sequence conversions fail to compile when they are used: python trap.py PYO3_FOLDER"""
import pathlib, re, sys
n = 0
for f in sorted((pathlib.Path(sys.argv[1]) / "src" / "conversions").rglob("*.rs")):
    b = f.read_text(encoding="utf-8")
    c, k = re.subn(r"(fn (?:owned|borrowed)_sequence_into_pyobject<I>\([^{]*\{)",
                   r'\1 const { assert!(core::mem::size_of::<I>() == usize::MAX, "BYTE VECTOR TO PYTHON") };', b)
    if k:
        f.write_text(c, encoding="utf-8"); n += k; print("trap:", f.name, k)
assert n, "no sequence conversion found: look at the source again"
