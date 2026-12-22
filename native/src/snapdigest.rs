//! The digest of a file-level datablock's .blend snapshot (#168, 24.14): bl/adapters/snapdigest.py's `_heads`,
//! `_dna_info`, `_ptr_words`, `_digest` and `_dna_digest`. The Python they replace is tests/reference/snapdigest.py.
//! The hash is still Python's `hashlib.blake2b`, fed the same bytes in one update, and the order of the blocks'
//! addresses is numpy's `argsort` (with two blocks at one address its order decides which number a pointer gets), so
//! the digests stay bit for bit. Reads follow the reference's: Python slicing, `int.from_bytes` of what a slice gives,
//! and numpy.frombuffer's checks and messages.
use std::collections::{HashMap, HashSet};
use std::rc::Rc;

use pyo3::exceptions::{PyIndexError, PyMemoryError, PyOverflowError, PyRecursionError, PyTypeError,
                       PyValueError};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyByteArray, PyBytes, PyDict, PyLong, PyMemoryView, PyModule, PySlice, PyString, PyTuple};

use crate::{guard, Buf};

// D156: an ID's fields Blender gives again when it reads the datablock
const ID_RUNTIME: [&[u8]; 3] = [b"recalc", b"recalc_after_undo_push", b"session_uid"];
/// #443: pointers a snapshot loaded into a separate main gets or loses while the datablock is the same: where it was
/// appended from (4.2 notes that at every load), and whose an embedded node tree is (5.3: a light's, not set there).
const PTR_RUNTIME: [&[u8]; 2] = [b"*library_weak_reference", b"*owner_id"];
const TEXT_MIN: i128 = 32; // a char array at least this long is a name or path, read to its end
const NOT_OWN: [&[u8]; 6] = [b"REND", b"TEST", b"GLOB", b"DNA1", b"ENDB", b"USER"]; // the file's blocks
// shortcut: these stand in for Python's recursion limit and memory, which only hostile DNA reaches; the reference's
// RecursionError message goes on with where the limit was hit, and its MemoryError may come later or never
const MAX_DEPTH: usize = 900;
const MAX_ENTRIES: usize = 1 << 26;

static NP: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static HASHLIB: GILOnceCell<Py<PyModule>> = GILOnceCell::new();

fn module<'py>(py: Python<'py>, cell: &'static GILOnceCell<Py<PyModule>>, name: &str) -> PyResult<&'py Bound<'py, PyModule>> {
    Ok(cell.get_or_try_init(py, || py.import_bound(name).map(Bound::unbind))?.bind(py))
}

fn index_error() -> PyErr {
    PyIndexError::new_err("list index out of range")
}

fn too_big() -> PyErr {
    PyOverflowError::new_err("Python int too large to convert to C long")
}

/// Python's `b[a:e]`.
fn sl(b: &[u8], a: i64, e: i64) -> &[u8] {
    let n = b.len() as i64;
    let at = |i: i64| if i < 0 { (i + n).max(0) } else { i.min(n) };
    let (a, e) = (at(a), at(e));
    if a < e { &b[a as usize..e as usize] } else { &[] }
}

/// `int.from_bytes(b, "little")` of at most 8 bytes, and the same `signed=True`.
fn le(b: &[u8]) -> u64 {
    b.iter().rev().fold(0, |v, &x| v << 8 | x as u64)
}

fn le_signed(b: &[u8]) -> i64 {
    let bits = 8 * b.len();
    match bits {
        0 => 0,
        64 => le(b) as i64,
        _ => ((le(b) << (64 - bits)) as i64) >> (64 - bits),
    }
}

/// Python's `a // b` (b != 0).
fn fdiv(a: i64, b: i64) -> i64 {
    let q = a.wrapping_div(b);
    if a.wrapping_rem(b) != 0 && ((a < 0) != (b < 0)) { q - 1 } else { q }
}

/// `b.find(byte, start, end)`.
fn find_byte(b: &[u8], x: u8, start: i64, end: i64) -> i64 {
    let n = b.len() as i64;
    let at = |i: i64| if i < 0 { (i + n).max(0) } else { i.min(n) };
    let a = at(start);
    sl(b, a, at(end)).iter().position(|&c| c == x).map_or(-1, |i| a + i as i64)
}

/// `b.index(tag, start)`, None where it raises ValueError.
fn find(b: &[u8], tag: &[u8], start: usize) -> Option<usize> {
    if start > b.len() {
        return None;
    }
    b[start..].windows(tag.len()).position(|w| w == tag).map(|i| start + i)
}

/// numpy.frombuffer(buf of `len` bytes, an `item`-byte dtype, count, offset)'s checks and messages: (start, items).
fn frombuffer(len: usize, item: usize, count: i64, offset: i64) -> PyResult<(usize, usize)> {
    if offset < 0 || offset as u64 > len as u64 {
        return Err(PyValueError::new_err(format!("offset must be non-negative and no greater than buffer length ({len})")));
    }
    let rest = len - offset as usize;
    let n = if count < 0 {
        if rest % item != 0 {
            return Err(PyValueError::new_err("buffer size must be a multiple of element size"));
        }
        rest / item
    } else if count as u128 * item as u128 > rest as u128 {
        return Err(PyValueError::new_err("buffer is smaller than requested size"));
    } else {
        count as usize
    };
    Ok((offset as usize, n))
}

fn word(b: &[u8], i: usize) -> u64 {
    u64::from_le_bytes(b[8 * i..8 * i + 8].try_into().unwrap())
}

fn put(b: &mut [u8], i: usize, v: u64) {
    b[8 * i..8 * i + 8].copy_from_slice(&v.to_le_bytes());
}

fn blake<'py>(py: Python<'py>, data: &Bound<'py, PyAny>, size: i64) -> PyResult<Bound<'py, PyAny>> {
    let kw = PyDict::new_bound(py);
    kw.set_item(intern!(py, "digest_size"), size)?;
    module(py, &HASHLIB, "hashlib")?.getattr(intern!(py, "blake2b"))?.call((data,), Some(&kw))
}

/// `_heads(raw)`: `raw[7:9] == b"17"` as Python reads it, for anything.
fn heads(raw: &Bound<'_, PyAny>) -> PyResult<(i64, i64)> {
    let py = raw.py();
    let two = raw.get_item(PySlice::new_bound(py, 7, 9, 1))?;
    Ok(if two.eq(PyBytes::new_bound(py, b"17"))? { (32, 4) } else { (24, 16) })
}

#[derive(PartialEq)]
enum Kind {
    Bytes,
    View,
    Other,
}

fn kind(raw: &Bound<'_, PyAny>) -> Kind {
    if raw.is_instance_of::<PyBytes>() || raw.is_instance_of::<PyByteArray>() {
        Kind::Bytes
    } else if raw.is_instance_of::<PyMemoryView>() {
        Kind::View
    } else {
        Kind::Other
    }
}

fn type_name(o: &Bound<'_, PyAny>) -> String {
    o.get_type().name().map(|n| n.to_string()).unwrap_or_default()
}

/// A block as `blend_blocks` gives it: (offset, code, length); a code that isn't bytes is no block's.
fn block(item: PyResult<Bound<'_, PyAny>>) -> PyResult<(i64, Option<Vec<u8>>, i64)> {
    let (p, c, n): (i64, Bound<'_, PyAny>, i64) = item?.extract()?;
    let code = c.downcast::<PyBytes>().map(|b| b.as_bytes().to_vec()).ok()
        .or_else(|| c.downcast::<PyByteArray>().ok().map(|b| b.to_vec()));
    Ok((p, code, n))
}

// ------------------------------------------------------------------------------------------------ the DNA's layout
struct Dna<'a> {
    names: Vec<&'a [u8]>,
    types: Vec<&'a [u8]>,
    tlen: Vec<u16>,
    strc: Vec<(usize, usize, Vec<(usize, usize)>)>, // (type, struct number, [(field type, field name)]), first-seen order
    at: HashMap<usize, usize>,                      // type -> its entry in strc (the last one read, as a dict keeps)
}

#[derive(Default)]
struct Lay {
    out: Vec<i128>,
    run: Vec<i128>,
    txt: Vec<(i128, i128)>,
}

/// The reference's reading of the DNA block's lists; None where it raises StopIteration or ValueError.
fn parse(d: &[u8]) -> Option<Dna<'_>> {
    fn strings<'a>(d: &'a [u8], tag: &[u8], i: usize) -> Option<(Vec<&'a [u8]>, usize)> {
        let mut i = find(d, tag, i)? + 8;
        let mut out = vec![];
        for _ in 0..le(sl(d, i as i64 - 4, i as i64)) {
            let j = find(d, b"\0", i)?;
            out.push(&d[i..j]);
            i = j + 1;
        }
        Some((out, i))
    }
    let u16_at = |at: usize| u16::from_le_bytes([d[at], d[at + 1]]);
    let (names, i) = strings(d, b"NAME", 0)?;
    let (types, i) = strings(d, b"TYPE", i)?;
    let i = find(d, b"TLEN", i)? + 4;
    let (s, c) = frombuffer(d.len(), 2, types.len() as i64, i as i64).ok()?;
    let tlen = (0..c).map(|j| u16_at(s + 2 * j)).collect();
    let mut i = find(d, b"STRC", i + 2 * types.len())? + 8;
    let (mut strc, mut at) = (Vec::new(), HashMap::new());
    for k in 0..le(sl(d, i as i64 - 4, i as i64)) as usize {
        let m = le(sl(d, i as i64 + 2, i as i64 + 4)) as usize;
        let (s, c) = frombuffer(d.len(), 2, 2 * m as i64, i as i64 + 4).ok()?;
        let fields: Vec<(usize, usize)> = (0..c / 2).map(|f| (u16_at(s + 4 * f) as usize, u16_at(s + 4 * f + 2) as usize)).collect();
        let t = le(sl(d, i as i64, i as i64 + 2)) as usize;
        match at.get(&t) {
            Some(&x) => strc[x] = (t, k, fields),
            None => {
                at.insert(t, strc.len());
                strc.push((t, k, fields));
            }
        }
        i += 4 + 4 * m;
    }
    Some(Dna { names, types, tlen, strc, at })
}

/// The product of a field name's `[n]` sizes (`re.findall(rb"\[(\d+)\]", name)`).
fn dims(nm: &[u8]) -> PyResult<i128> {
    let (mut d, mut i) = (1i128, 0);
    while i < nm.len() {
        if nm[i] == b'[' {
            let j = i + 1 + nm[i + 1..].iter().take_while(|c| c.is_ascii_digit()).count();
            if j > i + 1 && nm.get(j) == Some(&b']') {
                let mut v = 0i128;
                for &c in &nm[i + 1..j] {
                    v = v.checked_mul(10).and_then(|v| v.checked_add((c - b'0') as i128)).ok_or_else(too_big)?;
                }
                d = d.checked_mul(v).ok_or_else(too_big)?;
                i = j + 1;
                continue;
            }
        }
        i += 1;
    }
    Ok(d)
}

fn room(v: usize, more: i128) -> PyResult<()> {
    if more > (MAX_ENTRIES - v.min(MAX_ENTRIES)) as i128 {
        return Err(PyMemoryError::new_err("snapdigest: a struct's layout is too large"));
    }
    Ok(())
}

/// `v += range(start, start + len, step)`.
fn span(v: &mut Vec<i128>, start: i128, len: i128, step: i128) -> PyResult<()> {
    let n = if len > 0 { (len + step - 1) / step } else { 0 };
    room(v.len(), n)?;
    v.extend((0..n).map(|e| start + e * step));
    Ok(())
}

/// `v += [at + e * w + o for e in range(dims) for o in sub]`.
fn grow(v: &mut Vec<i128>, sub: &[i128], at: i128, w: i128, dims: i128) -> PyResult<()> {
    if sub.is_empty() {
        return Ok(());
    }
    room(v.len(), dims.saturating_mul(sub.len() as i128))?;
    for e in 0..dims {
        v.extend(sub.iter().map(|o| at + e * w + o));
    }
    Ok(())
}

impl Dna<'_> {
    /// `ptr_offsets(t)`: the byte offsets of the pointers, the runtime fields and padding, and the names and paths
    /// (offset, length) in struct type t, its embedded structs' too. A struct that holds itself recurses for ever in
    /// the reference: RecursionError.
    fn lay(&self, t: usize, memo: &mut HashMap<usize, Rc<Lay>>, busy: &mut HashSet<usize>, depth: usize) -> PyResult<Rc<Lay>> {
        if let Some(l) = memo.get(&t) {
            return Ok(l.clone());
        }
        if depth >= MAX_DEPTH || !busy.insert(t) {
            return Err(PyRecursionError::new_err("maximum recursion depth exceeded"));
        }
        let mut l = Lay::default();
        let mut at = 0i128;
        for &(ft, fname) in &self.strc[self.at[&t]].2 {
            let nm = *self.names.get(fname).ok_or_else(index_error)?;
            let dims = dims(nm)?;
            if nm.starts_with(b"*") || nm.starts_with(b"(*") {
                let len = dims.checked_mul(8).ok_or_else(too_big)?;
                if PTR_RUNTIME.contains(&nm) {
                    span(&mut l.run, at, 8, 1)?;
                } else {
                    span(&mut l.out, at, len, 8)?;
                }
                at = at.checked_add(len).ok_or_else(too_big)?;
                continue;
            }
            let own = *self.types.get(t).ok_or_else(index_error)?;
            if (own == b"ID" && ID_RUNTIME.contains(&nm)) || nm.starts_with(b"_pad") {
                let w = *self.tlen.get(ft).ok_or_else(index_error)? as i128;
                span(&mut l.run, at, w.checked_mul(dims).ok_or_else(too_big)?, 1)?;
            } else if *self.types.get(ft).ok_or_else(index_error)? == b"char"
                && nm.iter().filter(|&&c| c == b'[').count() == 1 && dims >= TEXT_MIN {
                l.txt.push((at, dims));
            }
            let w = self.tlen[ft] as i128; // ft is in range: checked just above
            if self.at.contains_key(&ft) {
                let sub = self.lay(ft, memo, busy, depth + 1)?;
                grow(&mut l.out, &sub.out, at, w, dims)?;
                grow(&mut l.run, &sub.run, at, w, dims)?;
                if !sub.txt.is_empty() {
                    room(l.txt.len(), dims.saturating_mul(sub.txt.len() as i128))?;
                    for e in 0..dims {
                        l.txt.extend(sub.txt.iter().map(|&(o, m)| (at + e * w + o, m)));
                    }
                }
            }
            at = w.checked_mul(dims).and_then(|x| at.checked_add(x)).ok_or_else(too_big)?;
        }
        busy.remove(&t);
        let l = Rc::new(l);
        memo.insert(t, l.clone());
        Ok(l)
    }

    /// (the SDNA number of IDProperty or -1, {SDNA number: (struct size, pointers, runtime and padding, names)}, the
    /// SDNA number of LibraryWeakReference, when there is one: its blocks are left out).
    fn info<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyTuple>> {
        let np = module(py, &NP, "numpy")?;
        let (fromb, int64) = (np.getattr(intern!(py, "frombuffer"))?, np.getattr(intern!(py, "int64"))?);
        let arr = |vals: &mut dyn ExactSizeIterator<Item = i128>, pairs: bool| -> PyResult<PyObject> {
            let mut b = Vec::with_capacity(8 * vals.len());
            for v in vals {
                b.extend_from_slice(&i64::try_from(v).map_err(|_| too_big())?.to_le_bytes());
            }
            let a = fromb.call1((PyByteArray::new_bound(py, &b), &int64))?;
            Ok(if pairs && !b.is_empty() { a.call_method1(intern!(py, "reshape"), ((-1i64, 2i64),))? } else { a }.unbind())
        };
        let (mut memo, mut busy) = (HashMap::new(), HashSet::new());
        let ptrs = PyDict::new_bound(py);
        for (t, k, _) in &self.strc {
            if *k == 0 {
                continue; // struct 0 is raw data's SDNA number: no layout to read
            }
            let size = *self.tlen.get(*t).ok_or_else(index_error)?;
            let l = self.lay(*t, &mut memo, &mut busy, 0)?;
            let out = arr(&mut l.out.iter().copied(), false)?;
            let run = arr(&mut l.run.iter().copied(), false)?;
            let txt = arr(&mut l.txt.iter().flat_map(|&(a, m)| [a, m]).collect::<Vec<_>>().into_iter(), true)?;
            ptrs.set_item(k, (size, out, run, txt))?;
        }
        let idp = self.types.iter().position(|&x| x == b"IDProperty").and_then(|i| self.at.get(&i)).map_or(-1, |&x| self.strc[x].1 as i64);
        let mut info = vec![idp.into_py(py), ptrs.into_any().unbind()];
        info.extend(self.strc.iter().filter(|x| self.types.get(x.0) == Some(&&b"LibraryWeakReference"[..])).map(|x| x.1.into_py(py)));
        Ok(PyTuple::new_bound(py, info))
    }
}

fn dna_info<'py>(raw: &Bound<'py, PyAny>, blocks: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    let py = raw.py();
    let none = || PyTuple::new_bound(py, [(-1i64).into_py(py), PyDict::new_bound(py).into_any().unbind()]);
    let caught = |e: PyErr| if e.is_instance_of::<PyValueError>(py) { Ok(none()) } else { Err(e) };
    let hs = match heads(raw) {
        Ok(h) => h.0,
        Err(e) => return caught(e),
    };
    let mut dna = None;
    for item in blocks.iter()? {
        match block(item) {
            Ok((p, Some(c), n)) if c == b"DNA1" => {
                dna = Some((p, n));
                break;
            }
            Ok(_) => {}
            Err(e) => return caught(e),
        }
    }
    let Some((p, n)) = dna else { return Ok(none()) };
    if kind(raw) != Kind::Bytes {
        // the reference's first read of what isn't bytes, for its error (a str's TypeError, a view's AttributeError)
        let d = raw.get_item(PySlice::new_bound(py, p.wrapping_add(hs) as isize, p.wrapping_add(n) as isize, 1))?;
        if let Err(e) = d.call_method1(intern!(py, "index"), (PyBytes::new_bound(py, b"NAME"), 0)) {
            return caught(e);
        }
        // shortcut: a sequence that has b"NAME" in it reads on in the reference; nothing passes one
        return Err(PyTypeError::new_err(format!("a bytes-like object is required, not '{}'", type_name(raw))));
    }
    let buf = Buf::new(raw, false)?;
    match parse(sl(buf.bytes(), p.wrapping_add(hs), p.wrapping_add(n))) {
        Some(d) => d.info(py),
        None => Ok(none()),
    }
}

// ------------------------------------------------------------------------------------------------ the digest
#[derive(Default)]
struct Entry {
    size: i64,
    ptrs: Vec<i64>,
    run: Vec<i64>,
    txt: Vec<(i64, i64)>,
}

fn i64s(a: &Bound<'_, PyAny>) -> PyResult<Vec<i64>> {
    Ok(Buf::new(a, false)?.bytes().chunks_exact(8).map(|c| i64::from_le_bytes(c.try_into().unwrap())).collect())
}

/// `info[1].get(s)` as an Entry (a _dna_info layout); the default when there is none.
fn entry(info: &Bound<'_, PyAny>, s: i64, cache: &mut HashMap<i64, Rc<Entry>>) -> PyResult<Rc<Entry>> {
    if let Some(e) = cache.get(&s) {
        return Ok(e.clone());
    }
    let got = info.get_item(1)?.call_method1(intern!(info.py(), "get"), (s,))?;
    let e = if got.is_none() {
        Entry::default()
    } else {
        let (size, p, r, t): (i64, Bound<'_, PyAny>, Bound<'_, PyAny>, Bound<'_, PyAny>) = got.extract()?;
        let t = i64s(&t)?;
        Entry { size, ptrs: i64s(&p)?, run: i64s(&r)?, txt: t.chunks_exact(2).map(|x| (x[0], x[1])).collect() }
    };
    let e = Rc::new(e);
    cache.insert(s, e.clone());
    Ok(e)
}

/// `_ptr_words(n, info, sdna)`: the numbers of the 8-byte words that are pointers in n bytes of the struct (numpy's
/// int64 arithmetic: it wraps).
fn ptr_words(n: i64, e: &Entry) -> Vec<i64> {
    if e.ptrs.is_empty() || e.size == 0 {
        return vec![];
    }
    let lim = n - n.rem_euclid(8);
    let mut out = vec![];
    for j in 0..fdiv(n, e.size).max(0) {
        for &o in &e.ptrs {
            let b = o.wrapping_add(e.size.wrapping_mul(j));
            if b.rem_euclid(8) == 0 && b < lim {
                out.push(b.div_euclid(8));
            }
        }
    }
    out
}

fn words_array<'py>(py: Python<'py>, w: &[i64]) -> PyResult<Bound<'py, PyAny>> {
    let np = module(py, &NP, "numpy")?;
    let b: Vec<u8> = w.iter().flat_map(|x| x.to_le_bytes()).collect();
    np.getattr(intern!(py, "frombuffer"))?.call1((PyByteArray::new_bound(py, &b), np.getattr(intern!(py, "int64"))?))
}

pub(crate) fn digest<'py>(raw: &Bound<'py, PyAny>, blocks: &Bound<'py, PyAny>, info: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = raw.py();
    if !blocks.is_truthy()? {
        return blake(py, raw, 16)?.call_method0(intern!(py, "digest"));
    }
    let (hs, so) = heads(raw)?;
    let idprop: i64 = info.get_item(0)?.extract()?;
    let weak = (2..info.len()?).map(|i| info.get_item(i)?.extract()).collect::<PyResult<Vec<i64>>>()?;
    let bl = blocks.iter()?.map(block).collect::<PyResult<Vec<_>>>()?;
    let k = kind(raw);
    let py_slice = |a: i64, e: i64| raw.get_item(PySlice::new_bound(py, a as isize, e as isize, 1));
    if let (Kind::Other, Some(&(p, _, _))) = (&k, bl.first()) {
        // the reference's first read of what isn't bytes, for its error (a str's TypeError)
        py.get_type_bound::<PyLong>().call_method1(intern!(py, "from_bytes"), (py_slice(p.wrapping_add(8), p.wrapping_add(16))?, "little"))?;
        // shortcut: a list of small ints reads on in the reference; nothing passes one
        return Err(PyTypeError::new_err(format!("cannot convert '{}' object to bytes", type_name(raw))));
    }
    if bl.is_empty() {
        return blake(py, PyBytes::new_bound(py, b"").as_any(), 16)?.call_method0(intern!(py, "digest"));
    }
    let buf = Buf::new(raw, false)?;
    let r = buf.bytes();
    let addr: Vec<u64> = bl.iter().map(|b| le(sl(r, b.0.wrapping_add(8), b.0.wrapping_add(16)))).collect();
    let sdna: Vec<i64> = bl.iter().map(|b| le_signed(sl(r, b.0.wrapping_add(so), b.0.wrapping_add(so + 4)))).collect();
    let mut cache = HashMap::new();
    // what the custom property blocks point to: left out with them
    let mut held = HashSet::new();
    for (&(p, _, n), &s) in bl.iter().zip(&sdna) {
        if s == idprop && idprop >= 0 {
            let (st, _) = frombuffer(r.len(), 8, fdiv(n.wrapping_sub(hs), 8), p.wrapping_add(hs))?;
            for w in ptr_words(n.wrapping_sub(hs), &*entry(info, s, &mut cache)?) {
                held.insert(word(&r[st..], w as usize));
            }
        }
    }
    let mut kept = 0u64;
    let num: Vec<u64> = bl.iter().zip(&sdna).zip(&addr).map(|((b, &s), a)| {
        let c = b.1.as_deref();
        let left = c.is_some_and(|c| NOT_OWN.contains(&c)) || s == idprop || weak.contains(&s) || (c == Some(&b"DATA"[..]) && held.contains(a));
        if left { 0 } else { kept += 1; kept }
    }).collect();
    // numpy's order of the addresses, looked up at each call
    let np = module(py, &NP, "numpy")?;
    let ab: Vec<u8> = addr.iter().flat_map(|a| a.to_le_bytes()).collect();
    let arr = np.getattr(intern!(py, "frombuffer"))?.call1((PyBytes::new_bound(py, &ab), np.getattr(intern!(py, "uint64"))?))?;
    let order: Vec<usize> = i64s(&np.getattr(intern!(py, "argsort"))?.call1((arr,))?)?.into_iter().map(|i| i as usize).collect();
    let keys: Vec<u64> = order.iter().map(|&i| addr[i]).collect();
    let mut msg = Vec::with_capacity(r.len());
    for (i, (&(pos, ref code, n), &s)) in bl.iter().zip(&sdna).enumerate() {
        if num[i] == 0 {
            continue;
        }
        if k == Kind::View {
            py_slice(pos, pos.wrapping_add(8))?.add(py_slice(pos.wrapping_add(16), pos.wrapping_add(hs))?)?; // its error
        }
        msg.extend_from_slice(sl(r, pos, pos.wrapping_add(8)));
        msg.extend_from_slice(sl(r, pos.wrapping_add(16), pos.wrapping_add(hs)));
        let kk = fdiv(n.wrapping_sub(hs), 8);
        let (st, cnt) = frombuffer(r.len(), 8, kk, pos.wrapping_add(hs))?;
        let mut body = r[st..st + 8 * cnt].to_vec();
        // every block address, and every pointer to one, as the block's number; a pointer to nothing as 0
        let mut hit = vec![false; cnt];
        for (w, h) in hit.iter_mut().enumerate() {
            let v = word(&body, w);
            let at = keys.partition_point(|&x| x < v).min(keys.len() - 1);
            if keys[at] == v && v != 0 {
                *h = true;
                put(&mut body, w, num[order[at]]);
            }
        }
        let e = entry(info, s, &mut cache)?;
        for w in ptr_words(n.wrapping_sub(hs), &e) {
            if !hit[w as usize] {
                put(&mut body, w as usize, 0);
            }
        }
        let (size, lim) = (e.size, kk.wrapping_mul(8));
        let rows = if size != 0 { fdiv(n.wrapping_sub(hs), size).max(0) } else { 0 };
        if !e.run.is_empty() {
            for j in 0..rows {
                for &o in &e.run {
                    let x = o.wrapping_add(size.wrapping_mul(j));
                    if x < lim {
                        body[x as usize] = 0;
                    }
                }
            }
        }
        for &(a, m) in &e.txt {
            // a name or path: what is after its end is left out (each row read before any is written, as numpy does)
            let mut cut = vec![];
            for j in 0..rows {
                let s0 = a.wrapping_add(size.wrapping_mul(j));
                if s0 + m - 1 < lim {
                    let row = &body[s0 as usize..(s0 + m) as usize];
                    if let Some(z) = row.iter().position(|&c| c == 0) {
                        cut.push((s0 as usize + z, (s0 + m) as usize));
                    }
                }
            }
            for (x, y) in cut {
                body[x..y].fill(0);
            }
        }
        body.extend_from_slice(sl(r, pos.wrapping_add(hs).wrapping_add(kk.wrapping_mul(8)), pos.wrapping_add(n)));
        let end = pos.wrapping_add(n);
        let z = if code.as_deref() == Some(&b"DATA"[..]) && s == 0 { find_byte(r, 0, pos.wrapping_add(hs), end) } else { -1 };
        if z >= end - 4 {
            // a string: 4.2 rounds its block up to 4 bytes, the rest as it was in memory
            let keep = sl(&body, 0, z + 1 - pos - hs).len();
            body.truncate(keep);
            let pad = end - z - 1;
            if pad < 0 {
                return Err(PyValueError::new_err("negative count"));
            }
            body.resize(keep + pad as usize, 0);
        }
        msg.extend_from_slice(&body);
    }
    blake(py, PyBytes::new_bound(py, &msg).as_any(), 16)?.call_method0(intern!(py, "digest"))
}

#[pyfunction]
fn snapdigest_heads(raw: &Bound<'_, PyAny>) -> PyResult<(i64, i64)> {
    guard(|| heads(raw))
}

#[pyfunction]
fn snapdigest_dna_info<'py>(raw: &Bound<'py, PyAny>, blocks: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| dna_info(raw, blocks))
}

#[pyfunction]
fn snapdigest_ptr_words<'py>(n: &Bound<'py, PyAny>, info: &Bound<'py, PyAny>, sdna: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = info.py();
        let dflt = (0i64, PyTuple::empty_bound(py));
        let two = info.get_item(1)?.call_method1(intern!(py, "get"), (sdna, dflt))?.get_item(PySlice::new_bound(py, 0, 2, 1))?;
        let (size, offs): (Bound<'_, PyAny>, Bound<'_, PyAny>) = two.extract()?;
        if offs.len()? == 0 || !size.is_truthy()? {
            return words_array(py, &[]);
        }
        let e = Entry { size: size.extract()?, ptrs: i64s(&offs)?, ..Entry::default() };
        words_array(py, &ptr_words(n.extract()?, &e))
    })
}

#[pyfunction]
fn snapdigest_digest<'py>(raw: &Bound<'py, PyAny>, blocks: &Bound<'py, PyAny>, info: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| digest(raw, blocks, info))
}

/// `_dna_of(raw, blocks)` with the cache `dinfo` (DNA id -> _dna_info): (DNA block, its id, its _dna_info).
pub(crate) fn dna_of<'py>(raw: &Bound<'py, PyAny>, blocks: &Bound<'py, PyAny>, dinfo: &Bound<'py, PyDict>) -> PyResult<(Bound<'py, PyBytes>, Bound<'py, PyAny>, Bound<'py, PyAny>)> {
    let py = raw.py();
    PyMemoryView::from_bound(raw)?; // the reference's memoryview(raw): its error for what isn't bytes
    let mut dna = vec![];
    {
        let buf = Buf::new(raw, false)?;
        for item in blocks.iter()? {
            let (p, c, n) = block(item)?;
            if c.as_deref() == Some(&b"DNA1"[..]) {
                dna.extend_from_slice(sl(buf.bytes(), p, p.wrapping_add(n)));
            }
        }
    }
    let dna = PyBytes::new_bound(py, &dna);
    let did = if blocks.is_truthy()? {
        blake(py, dna.as_any(), 8)?.call_method0(intern!(py, "hexdigest"))?
    } else {
        PyString::new_bound(py, "").into_any()
    };
    if did.is_truthy()? && !dinfo.contains(&did)? {
        dinfo.set_item(&did, dna_info(raw, blocks)?)?;
    }
    let info = match dinfo.get_item(&did)? {
        Some(i) => i,
        None => PyTuple::new_bound(py, [(-1i64).into_py(py), PyDict::new_bound(py).into_any().unbind()]).into_any(),
    };
    Ok((dna, did, info))
}

/// `_dna_digest(raw, blocks)` with the facade's cache `dinfo` (DNA id -> _dna_info): (DNA block, its id, _digest).
#[pyfunction]
fn snapdigest_dna_digest<'py>(raw: &Bound<'py, PyAny>, blocks: &Bound<'py, PyAny>, dinfo: &Bound<'py, PyDict>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let (dna, did, info) = dna_of(raw, blocks, dinfo)?;
        let d = digest(raw, blocks, &info)?;
        Ok(PyTuple::new_bound(raw.py(), [dna.into_any(), did, d]))
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(snapdigest_heads, m)?)?;
    m.add_function(wrap_pyfunction!(snapdigest_dna_info, m)?)?;
    m.add_function(wrap_pyfunction!(snapdigest_ptr_words, m)?)?;
    m.add_function(wrap_pyfunction!(snapdigest_digest, m)?)?;
    m.add_function(wrap_pyfunction!(snapdigest_dna_digest, m)?)?;
    Ok(())
}
