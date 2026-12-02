//! Matching Blender's own undo and redo to a recorded step (#140, 24.12): core/delta.py's `as_xor` and `same_change`,
//! bl/runtime.py's `_dyn_at`, `_deltas_match`, `_inverse_matches` and `_apply_to_state`. The Python they replace is
//! tests/reference/undo_match.py. Steps, deltas, states and snapshots stay Python objects (duck-typed): every function
//! does what the Python did, in the same order, through the same Python operations (attribute and item reads, rich
//! comparisons, truth tests, numpy calls), so results and exceptions are the reference's. Comparing two C-contiguous
//! arrays of one integer dtype (the deltas' indices and values, as diff and unpack make them) or of one plain number
//! dtype viewed as bits (a TOPO step's arrays) reads their bytes here instead of numpy's `array_equal`.
use pyo3::exceptions::PyException;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::pyclass::CompareOp;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyBool, PyDict, PyLong, PyModule};

use crate::Buf;
use crate::guard;

struct Cache {
    np: Py<PyModule>,
    eng: Py<PyModule>,
    ndarray: PyObject,
    bits: PyObject, // {1: np.uint8, 2: np.uint16, 4: np.uint32, 8: np.uint64}
}

static PYS: GILOnceCell<Cache> = GILOnceCell::new();

fn pys(py: Python<'_>) -> PyResult<&Cache> {
    PYS.get_or_try_init(py, || {
        let np = py.import_bound("numpy")?;
        let bits = PyDict::new_bound(py);
        for (n, t) in [(1, "uint8"), (2, "uint16"), (4, "uint32"), (8, "uint64")] {
            bits.set_item(n, np.getattr(t)?)?;
        }
        Ok(Cache {
            ndarray: np.getattr("ndarray")?.unbind(),
            eng: py.import_bound("hindsight_native")?.unbind(),
            np: np.unbind(),
            bits: bits.into_any().unbind(),
        })
    })
}

/// The bytes of `a` and `b` and their item size, when both are C-contiguous ndarrays of the same native-order dtype
/// object whose kind is in `kinds`; else None (the caller asks numpy).
fn plain<'py>(c: &Cache, a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>, kinds: &str) -> PyResult<Option<(Buf, Buf, usize, bool)>> {
    let py = a.py();
    let nd = c.ndarray.bind(py);
    if !a.get_type().is(nd) || !b.get_type().is(nd) {
        return Ok(None);
    }
    let (da, db) = (a.getattr(intern!(py, "dtype"))?, b.getattr(intern!(py, "dtype"))?);
    // native byte order only: is_negation reads the items as native integers
    if !da.is(&db) || !da.getattr(intern!(py, "isnative"))?.is_truthy()? {
        return Ok(None);
    }
    let kind: String = da.getattr(intern!(py, "kind"))?.extract()?;
    let size: usize = da.getattr(intern!(py, "itemsize"))?.extract()?;
    if !kinds.contains(kind.as_str()) || ![1, 2, 4, 8].contains(&size) {
        return Ok(None);
    }
    for x in [a, b] {
        if !x.getattr(intern!(py, "flags"))?.getattr(intern!(py, "c_contiguous"))?.is_truthy()? {
            return Ok(None);
        }
    }
    let same_shape = a.getattr(intern!(py, "shape"))?.eq(b.getattr(intern!(py, "shape"))?)?;
    Ok(Some((Buf::new(a, false)?, Buf::new(b, false)?, size, same_shape)))
}

/// np.array_equal(a, b); integer arrays (not bool: a bool's byte may be any non-zero) by their bytes.
fn array_equal(c: &Cache, a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>) -> PyResult<bool> {
    if let Some((x, y, _, same_shape)) = plain(c, a, b, "iu")? {
        return Ok(same_shape && x.bytes() == y.bytes());
    }
    c.np.bind(a.py()).getattr(intern!(a.py(), "array_equal"))?.call1((a, b))?.is_truthy()
}

fn view_bits<'py>(c: &Cache, arr: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = arr.py();
    let np = c.np.bind(py);
    if arr.getattr(intern!(py, "dtype"))?.eq(np.getattr(intern!(py, "bool_"))?)? {
        return arr.call_method1(intern!(py, "view"), (np.getattr(intern!(py, "uint8"))?,));
    }
    let size = arr.getattr(intern!(py, "dtype"))?.getattr(intern!(py, "itemsize"))?;
    arr.call_method1(intern!(py, "view"), (c.bits.bind(py).get_item(size)?,))
}

#[pyfunction]
fn undo_as_xor<'py>(d: &Bound<'py, PyAny>, before: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = d.py();
        if d.getattr(intern!(py, "op"))?.eq(0)? || d.getattr(intern!(py, "idx"))?.getattr(intern!(py, "size"))?.eq(0)? {
            return d.getattr(intern!(py, "vals"));
        }
        let c = pys(py)?;
        let w = d.getattr(intern!(py, "vals"))?.getattr(intern!(py, "shape"))?.get_item(1)?;
        let ob = view_bits(c, before)?.call_method1(intern!(py, "reshape"), (-1, w))?.get_item(d.getattr(intern!(py, "idx"))?)?;
        ob.bitxor(ob.add(d.getattr(intern!(py, "vals"))?)?)
    })
}

/// seen == 0 - rec, wrapping, element by element (numpy's `np.zeros_like(rec) - rec` for integer arrays).
fn is_negation(s: &[u8], r: &[u8], size: usize) -> bool {
    fn go<const N: usize>(s: &[u8], r: &[u8], f: impl Fn([u8; N]) -> [u8; N]) -> bool {
        s.chunks_exact(N).zip(r.chunks_exact(N)).all(|(x, y)| x == f(y.try_into().unwrap()))
    }
    match size {
        1 => go::<1>(s, r, |v| [v[0].wrapping_neg()]),
        2 => go::<2>(s, r, |v| u16::from_ne_bytes(v).wrapping_neg().to_ne_bytes()),
        4 => go::<4>(s, r, |v| u32::from_ne_bytes(v).wrapping_neg().to_ne_bytes()),
        _ => go::<8>(s, r, |v| u64::from_ne_bytes(v).wrapping_neg().to_ne_bytes()),
    }
}

#[pyfunction]
fn undo_same_change<'py>(seen: &Bound<'py, PyAny>, rec: &Bound<'py, PyAny>, before: &Bound<'py, PyAny>,
                         inverse: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = seen.py();
        let c = pys(py)?;
        let no = || PyBool::new_bound(py, false).to_owned().into_any();
        if !array_equal(c, &seen.getattr(intern!(py, "idx"))?, &rec.getattr(intern!(py, "idx"))?)? {
            return Ok(no());
        }
        let op = intern!(py, "op");
        let vals = intern!(py, "vals");
        let shape = intern!(py, "shape");
        if seen.getattr(op)?.eq(1)? && rec.getattr(op)?.eq(1)? {
            let want = if inverse.is_truthy()? {
                let rv = rec.getattr(vals)?;
                let sv = seen.getattr(vals)?;
                if let Some((s, r, size, same_shape)) = plain(c, &sv, &rv, "iu")? {
                    return Ok(PyBool::new_bound(py, same_shape && is_negation(s.bytes(), r.bytes(), size)).to_owned().into_any());
                }
                c.np.bind(py).getattr(intern!(py, "zeros_like"))?.call1((&rv,))?.sub(rec.getattr(vals)?)?
            } else {
                rec.getattr(vals)?
            };
            let same = seen.getattr(vals)?.getattr(shape)?.rich_compare(want.getattr(shape)?, CompareOp::Eq)?;
            if !same.is_truthy()? {
                return Ok(same);
            }
            return Ok(PyBool::new_bound(py, array_equal(c, &seen.getattr(vals)?, &want)?).to_owned().into_any());
        }
        // a format 2 step (XOR) is the same change in both directions
        let a = undo_as_xor(seen, before)?;
        if !rec.getattr(op)?.eq(0)? {
            return Ok(no());
        }
        let b = rec.getattr(vals)?;
        if b.is_none() {
            return Ok(no());
        }
        let same = a.getattr(shape)?.rich_compare(b.getattr(shape)?, CompareOp::Eq)?;
        if !same.is_truthy()? {
            return Ok(same);
        }
        Ok(PyBool::new_bound(py, array_equal(c, &a, &b)?).to_owned().into_any())
    })
}

#[pyfunction]
fn undo_deltas_match(seen: &Bound<'_, PyAny>, rec: &Bound<'_, PyAny>, st: &Bound<'_, PyAny>,
                     inverse: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        let py = seen.py();
        let (kind, deltas, key) = (intern!(py, "kind"), intern!(py, "deltas"), intern!(py, "key"));
        if seen.getattr(kind)?.ne("DELTA")? || rec.getattr(kind)?.ne("DELTA")?
            || seen.getattr(deltas)?.len()? != rec.getattr(deltas)?.len()? {
            return Ok(false);
        }
        let by_key = PyDict::new_bound(py);
        for d in rec.getattr(deltas)?.iter()? {
            let d = d?;
            by_key.set_item(d.getattr(key)?, &d)?;
        }
        let c = pys(py)?;
        let eng = c.eng.bind(py);
        for d in seen.getattr(deltas)?.iter()? {
            let d = d?;
            let Some(e) = by_key.get_item(d.getattr(key)?)? else { return Ok(false) };
            if e.is_none() {
                return Ok(false);
            }
            let mut before = st.getattr(intern!(py, "light"))?.call_method1(intern!(py, "get"), (d.getattr(key)?,))?;
            if before.is_none() {
                let counts = st.getattr(intern!(py, "counts"))?;
                let dom = eng.getattr(intern!(py, "split_key"))?.call1((d.getattr(key)?,))?.get_item(1)?;
                let n = py.get_type_bound::<PyLong>().call1((counts.get_item(dom)?,))?;
                let n = n.mul(eng.getattr(intern!(py, "key_width"))?.call1((d.getattr(key)?,))?)?;
                let kw = PyDict::new_bound(py);
                kw.set_item("dtype", eng.getattr(intern!(py, "key_dtype"))?.call1((d.getattr(key)?,))?)?;
                before = c.np.bind(py).getattr(intern!(py, "zeros"))?.call((n,), Some(&kw))?;
            }
            if !undo_same_change(&d, &e, &before, inverse)?.is_truthy()? {
                return Ok(false);
            }
        }
        Ok(true)
    })
}

/// A TOPO step's two snapshots hold the same mesh: the same counts, the same arrays bit for bit.
fn same_snapshot(c: &Cache, s1: &Bound<'_, PyAny>, s2: &Bound<'_, PyAny>) -> PyResult<bool> {
    let py = s1.py();
    let arrays = intern!(py, "arrays");
    if s1.getattr(intern!(py, "counts"))?.ne(s2.getattr(intern!(py, "counts"))?)? {
        return Ok(false);
    }
    let set = py.get_type_bound::<pyo3::types::PySet>();
    let keys = set.call1((s1.getattr(arrays)?,))?.bitor(set.call1((s2.getattr(arrays)?,))?)?;
    for k in keys.iter()? {
        let k = k?;
        if !s1.getattr(arrays)?.contains(&k)? || !s2.getattr(arrays)?.contains(&k)? {
            return Ok(false);
        }
        let (a, b) = (s1.getattr(arrays)?.get_item(&k)?, s2.getattr(arrays)?.get_item(&k)?);
        if a.getattr(intern!(py, "dtype"))?.ne(b.getattr(intern!(py, "dtype"))?)? {
            return Ok(false);
        }
        // bit for bit, without a bytes copy of each mesh
        let same = match plain(c, &a, &b, "biufc")? {
            Some((x, y, _, same_shape)) => same_shape && x.bytes() == y.bytes(),
            None => array_equal(c, &view_bits(c, &a)?, &view_bits(c, &b)?)?,
        };
        if !same {
            return Ok(false);
        }
    }
    Ok(true)
}

#[pyfunction]
fn undo_inverse_matches(new: &Bound<'_, PyAny>, old: &Bound<'_, PyAny>, st: &Bound<'_, PyAny>,
                        inverse: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        let py = new.py();
        let kind = intern!(py, "kind");
        if new.getattr(kind)?.eq("DELTA")? {
            return undo_deltas_match(new, old, st, inverse);
        }
        if new.getattr(kind)?.eq("TOPO")? && old.getattr(kind)?.eq("TOPO")? && !old.getattr(intern!(py, "before"))?.is_none() {
            let c = pys(py)?;
            let (before, after) = (intern!(py, "before"), intern!(py, "after"));
            return Ok((same_snapshot(c, &new.getattr(after)?, &old.getattr(before)?)?
                       && same_snapshot(c, &new.getattr(before)?, &old.getattr(after)?)?)
                || (same_snapshot(c, &new.getattr(after)?, &old.getattr(after)?)?
                    && same_snapshot(c, &new.getattr(before)?, &old.getattr(before)?)?));
        }
        Ok(false)
    })
}

#[pyfunction]
fn undo_apply_to_state(st: &Bound<'_, PyAny>, step: &Bound<'_, PyAny>) -> PyResult<()> {
    guard(|| {
        let py = st.py();
        if step.getattr(intern!(py, "kind"))?.eq("DELTA")? {
            for d in step.getattr(intern!(py, "deltas"))?.iter()? {
                st.call_method1(intern!(py, "apply_delta"), (d?, true))?;
            }
        } else {
            st.call_method1(intern!(py, "set_snapshot"), (step.getattr(intern!(py, "after"))?,))?;
        }
        st.getattr(intern!(py, "removed"))?.call_method0(intern!(py, "clear"))?;
        Ok(())
    })
}

fn dyn_record(h: &Bound<'_, PyAny>, i: Bound<'_, PyAny>, side: usize) -> PyResult<bool> {
    let py = h.py();
    let extra = h.getattr(intern!(py, "entries"))?.get_item(i)?.getattr(intern!(py, "meta"))?
        .call_method1(intern!(py, "get"), ("extra",))?;
    let extra = if extra.is_truthy()? { extra } else { PyDict::new_bound(py).into_any() };
    let d = extra.call_method1(intern!(py, "get"), ("dyn",))?;
    if !d.is_truthy()? {
        return d.is_truthy();
    }
    d.get_item(side)?.is_truthy()
}

/// Whether Dyntopo was on at history position pos (D145): any Exception reading the records means off.
#[pyfunction]
fn undo_dyn_at(h: &Bound<'_, PyAny>, pos: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        let py = h.py();
        let r = (|| -> PyResult<bool> {
            if pos.gt(0)? {
                return dyn_record(h, pos.sub(1)?, 1);
            }
            if h.getattr(intern!(py, "entries"))?.is_truthy()? {
                return dyn_record(h, 0i32.into_py(py).into_bound(py), 0);
            }
            Ok(false)
        })();
        match r {
            Err(e) if e.is_instance_of::<PyException>(py) => Ok(false),
            r => r,
        }
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(undo_as_xor, m)?)?;
    m.add_function(wrap_pyfunction!(undo_same_change, m)?)?;
    m.add_function(wrap_pyfunction!(undo_deltas_match, m)?)?;
    m.add_function(wrap_pyfunction!(undo_inverse_matches, m)?)?;
    m.add_function(wrap_pyfunction!(undo_apply_to_state, m)?)?;
    m.add_function(wrap_pyfunction!(undo_dyn_at, m)?)?;
    Ok(())
}
