//! The tiers and the history's size (#154, 24.5a): `enforce_tiers`, `total_bytes`, `enforce`, `caps_sig`,
//! `packer_key` and `store_can_gain`. Nothing is ever dropped (decision 3, #283): the caps, `enforce_caps` and the
//! caps memo are gone, `enforce` packs and reports the size. The Python they replace is tests/reference/store.py.
//! Histories, entries, the packer, the settings and the stats stay Python objects (duck-typed); every function does
//! what the Python did, in the same order, through the same Python operations (attribute reads, calls, `int()`,
//! `+=`, rich comparisons), so results and exceptions are the reference's.
//! Only exact `bytes` and `bytearray` are read in Rust (`store_can_gain`: their items are ints 0 to 255).
use pyo3::ffi;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::pyclass::CompareOp;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyByteArray, PyBytes, PyDict, PyFrozenSet, PyModule, PyTuple};
use crate::guard;

const STEP_MAGIC: &[u8; 4] = b"HSS3";
const QUICK_FLAG: u8 = 8; // step.QUICK_FLAG
const STRONG: [u8; 3] = [4, 5, 0]; // codec.ZSTD_MAX, ZLIB_MAX, NONE: codec.is_strong's codes

static STRONG_SET: GILOnceCell<PyObject> = GILOnceCell::new();

fn int_obj(py: Python<'_>, v: i64) -> Bound<'_, PyAny> {
    v.to_object(py).into_bound(py)
}

fn owned<'py>(py: Python<'py>, p: *mut ffi::PyObject) -> PyResult<Bound<'py, PyAny>> {
    unsafe { Bound::from_owned_ptr_or_err(py, p) }
}

/// `int(x)`
fn int_<'py>(x: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    owned(x.py(), unsafe { ffi::PyNumber_Long(x.as_ptr()) })
}

/// `a += b`
fn iadd<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    owned(a.py(), unsafe { ffi::PyNumber_InPlaceAdd(a.as_ptr(), b.as_ptr()) })
}

/// `max(lo, v)`: v if v > lo else lo
fn max_<'py>(lo: i64, v: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(if v.gt(lo)? { v } else { int_obj(v.py(), lo) })
}

/// `id(x)`
fn id_(x: &Bound<'_, PyAny>) -> PyObject {
    (x.as_ptr() as usize).to_object(x.py())
}

fn len_obj<'py>(x: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(x.len()?.to_object(x.py()).into_bound(x.py()))
}

fn nbytes<'py>(e: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    e.call_method0(intern!(e.py(), "nbytes"))
}

fn can_gain_bytes(b: &[u8]) -> bool {
    let n = b.len();
    if n < 13 || &b[..4] != STEP_MAGIC {
        return true;
    }
    let hl = b[8] as usize | ((b[9] as usize) << 8);
    if n <= 10 + hl {
        return true;
    }
    b[12] & QUICK_FLAG != 0 || !STRONG.contains(&b[10 + hl])
}

/// store._can_gain: False for a blob step.recompress() would leave as it is without trying, told from its first
/// bytes alone.
#[pyfunction]
pub(crate) fn store_can_gain(py: Python<'_>, blob: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        if let Ok(b) = blob.downcast_exact::<PyBytes>() {
            return Ok(can_gain_bytes(b.as_bytes()));
        }
        if let Ok(b) = blob.downcast_exact::<PyByteArray>() {
            return Ok(can_gain_bytes(&b.to_vec()));
        }
        let n = blob.len()?;
        if n < 13 {
            return Ok(true);
        }
        let four = int_obj(py, 4);
        let head = blob.get_item(owned(py, unsafe { ffi::PySlice_New(std::ptr::null_mut(), four.as_ptr(), std::ptr::null_mut()) })?)?;
        if head.rich_compare(PyBytes::new_bound(py, STEP_MAGIC), CompareOp::Ne)?.is_truthy()? {
            return Ok(true);
        }
        let b8 = blob.get_item(8)?;
        let b9 = blob.get_item(9)?;
        let hl = b8.bitor(b9.lshift(8)?)?;
        let n = n.to_object(py).into_bound(py);
        if n.le(int_obj(py, 10).add(&hl)?)? {
            return Ok(true);
        }
        if blob.get_item(12)?.bitand(QUICK_FLAG)?.is_truthy()? {
            return Ok(true);
        }
        let code = blob.get_item(int_obj(py, 10).add(&hl)?)?;
        let strong = STRONG_SET.get_or_try_init(py, || PyFrozenSet::new_bound(py, &STRONG).map(|s| s.into_any().unbind()))?;
        Ok(!strong.bind(py).contains(code)?)
    })
}

/// store.enforce_tiers: pack every entry older than the newest `settings.raw_steps` of each history.
#[pyfunction]
#[pyo3(signature = (histories, settings, packer=None))]
fn enforce_tiers<'py>(py: Python<'py>, histories: &Bound<'py, PyAny>, settings: &Bound<'py, PyAny>,
                      packer: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let raw = max_(0, int_(&settings.getattr(intern!(py, "raw_steps"))?)?)?;
        let codec = settings.getattr(intern!(py, "compression"))?;
        let mut saved = int_obj(py, 0);
        for h in histories.iter()? {
            let entries = h?.getattr(intern!(py, "entries"))?;
            // range(len(entries) - raw): raw >= 0, so only a hugely negative count doesn't fit
            let n: i64 = len_obj(&entries)?.sub(&raw)?.extract().unwrap_or(i64::MIN);
            for i in 0..n.max(0) {
                let e = entries.get_item(i)?;
                if e.getattr(intern!(py, "step"))?.is_none() {
                    continue;
                }
                match packer {
                    Some(p) => {
                        p.call_method1(intern!(py, "submit"), (&e, &codec))?;
                    }
                    None => {
                        let b = nbytes(&e)?;
                        e.call_method1(intern!(py, "pack"), (&codec,))?;
                        let d = b.sub(nbytes(&e)?)?;
                        saved = iadd(&saved, &d)?;
                    }
                }
            }
        }
        Ok(saved)
    })
}

/// store.total_bytes
#[pyfunction]
fn total_bytes<'py>(histories: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = histories.py();
        let mut s = int_obj(py, 0);
        for h in histories.iter()? {
            for e in h?.getattr(intern!(py, "entries"))?.iter()? {
                s = s.add(nbytes(&e?)?)?;
            }
        }
        int_(&s)
    })
}

/// store._sig: changes when a history's steps or cursor change (not when its steps are packed); bl/runtime.py's
/// memory_stats keeps each history's size by it.
#[pyfunction]
fn caps_sig<'py>(h: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let py = h.py();
        let e = h.getattr(intern!(py, "entries"))?;
        let (ih, ie, n) = (id_(h), id_(&e), e.len()?.to_object(py));
        let cur = int_(&h.getattr(intern!(py, "cursor"))?)?.unbind();
        let first = if e.is_truthy()? { id_(&e.get_item(0)?) } else { 0.to_object(py) };
        let last = if e.is_truthy()? { id_(&e.get_item(-1)?) } else { 0.to_object(py) };
        Ok(PyTuple::new_bound(py, [ih, ie, n, cur, first, last]))
    })
}

/// store._packer_key: changes whenever the packer has changed the size of a step.
#[pyfunction]
#[pyo3(signature = (packer))]
fn packer_key(py: Python<'_>, packer: Option<&Bound<'_, PyAny>>) -> PyResult<PyObject> {
    guard(|| {
        Ok(match packer {
            None => py.None(),
            Some(p) => PyTuple::new_bound(py, [p.getattr(intern!(py, "packed"))?, p.getattr(intern!(py, "recompressed"))?,
                                               p.getattr(intern!(py, "errors"))?]).into_any().unbind(),
        })
    })
}

/// store.enforce: enforce_tiers, then `stats["total"]` (bytes after packing) and `stats["over_limit"]` (past the memory
/// limit). Nothing is ever dropped (decision 3, #283): over the limit the caller warns.
#[pyfunction]
#[pyo3(signature = (histories, settings, packer=None, stats=None))]
fn enforce<'py>(py: Python<'py>, histories: &Bound<'py, PyAny>, settings: &Bound<'py, PyAny>,
                packer: Option<&Bound<'py, PyAny>>, stats: Option<&Bound<'py, PyAny>>) -> PyResult<()> {
    guard(|| {
        let stats = match stats {
            Some(s) => s.clone(),
            None => PyDict::new_bound(py).into_any(),
        };
        let total = total_bytes(histories)?.sub(enforce_tiers(py, histories, settings, packer)?)?;
        stats.set_item(intern!(py, "total"), &total)?;
        let limit = int_(&settings.getattr(intern!(py, "memory_limit_mb"))?)?.mul(1i64 << 20)?;
        stats.set_item(intern!(py, "over_limit"), total.rich_compare(&limit, CompareOp::Gt)?)?;
        Ok(())
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(store_can_gain, m)?)?;
    m.add_function(wrap_pyfunction!(enforce_tiers, m)?)?;
    m.add_function(wrap_pyfunction!(total_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(caps_sig, m)?)?;
    m.add_function(wrap_pyfunction!(packer_key, m)?)?;
    m.add_function(wrap_pyfunction!(enforce, m)?)?;
    Ok(())
}
