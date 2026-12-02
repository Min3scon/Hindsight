//! The data recorder's comparisons (#139, 24.11): hindsight/bl/datarec.py's `_same_values`, `_fast_diff_ok`, `_diff`,
//! `_data_diff` and `_moves_only`. Their Python is tests/reference/datarec_compare.py. Each takes the datarec module
//! and reads its globals (adapters, MISSING, adapter_ok, _adapter_failed, _fast_diff_ok, _diff, _moves_only,
//! _STRICT_SAME, _MAT_PATHS) at every call, as the Python did, so a test's patch of one is seen. The values stay
//! Python objects, and the engine runs the reference's operations in the same order. An adapter's own `changed`,
//! adapter_ok, the kind checks and the ownership paths are still Python calls.
//!
//! Done natively: walking dicts and keys of exact types, the "body:" test on an exact str, and two decisions. While
//! every adapter compares exactly, identical values are found by R070's strict walk (`same_values`) before marshal is
//! asked. The base `Adapter.changed` (`not adapters.core.same(old, new)`) is decided over exact builtin values
//! (float, int, str, bool, None, list, dict with str or int keys, tuples of those, up to MAX_DEPTH deep); any other
//! value goes to the Python method. Input of other shapes to `_diff` and `_moves_only` (not an exact dict, a key that
//! isn't a 2-tuple of str, a change that isn't a 2-tuple) gives up before any effect and runs the reference's Python,
//! embedded below, so the exceptions are CPython's own, word for word.
//!
//! Values the strict walk finds identical are ones marshal (version 2) writes to the same bytes: the same exact types,
//! floats by bits, dicts in the same order; a str interned on one side only writes the same on Python 3.11 and 3.13.
//! So the reference's marshal compare would `continue` too, and `changed` is not asked either way (the equivalence
//! tests log every call to an adapter's own `changed`).

use pyo3::exceptions::{PyAttributeError, PyException};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::pyclass::CompareOp;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyDict, PyList, PyModule, PySet, PyString, PyTuple};
use std::ptr::addr_of_mut;

use crate::guard;

const MAX_DEPTH: u32 = 64;

const FALLBACK: &str = r#"
import marshal


def diff(DR, old, new):
    """datarec._diff for input the engine doesn't take fast: the reference's, with datarec's globals."""
    adapters, MISSING = DR.adapters, DR.MISSING
    out = {}
    failed = set()
    exact = DR._fast_diff_ok()
    dumps = marshal.dumps
    for k in set(old) | set(new):
        aid = k[0]
        if aid in failed or not DR.adapter_ok(aid):
            continue
        a, b = old.get(k, MISSING), new.get(k, MISSING)
        if a is MISSING and b is MISSING:
            continue
        if k[1].startswith("body:"):
            continue
        if b is MISSING:
            kd = adapters.kind_of(*k)
            if kd is not None and not adapters.kind_on(kd):
                continue
        if a is b:
            continue
        if exact and a is not MISSING and b is not MISSING:
            try:
                if dumps(a, 2) == dumps(b, 2):
                    continue
            except Exception:
                pass
        try:
            changed = a is MISSING or b is MISSING or adapters.ADAPTERS[aid].changed(k[1], a, b)
        except Exception as e:
            DR._adapter_failed(aid, e, "diff")
            failed.add(aid)
            continue
        if changed:
            out[k] = (a, b)
    if failed:
        out = {k: v for k, v in out.items() if k[0] not in failed}
    return out


def moves_only(DR, changes):
    """datarec._moves_only for input the engine doesn't take fast: the reference's, with datarec's globals."""
    adapters, MISSING, _MAT_PATHS = DR.adapters, DR.MISSING, DR._MAT_PATHS
    assigned = any(k[0] == "object" and adapters.assignment_path(k[1]) for k in changes)
    old, new = ({m for row in v[:-1] for m in row[1:] if m} if v is not MISSING else set()
                for v in changes.get(("object", "slots"), (MISSING, MISSING)))
    slotted = old ^ new
    return [k for k, (a, b) in changes.items()
            if (a is MISSING or b is MISSING) and adapters.owned_path(k[0], k[1])
            and not (assigned and k[1].startswith(adapters.ACT_PREFIX))
            and not (k[1].startswith(_MAT_PATHS) and k[1].split(":", 1)[1].split("|", 1)[0] in slotted)]
"#;

static FB: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static MARSHAL: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static METHOD_TYPE: GILOnceCell<PyObject> = GILOnceCell::new();
static STRICT: GILOnceCell<PyObject> = GILOnceCell::new(); // this module's same_values (R070)

/// A global of the datarec module: its dict first (what LOAD_GLOBAL reads), else an attribute lookup.
fn global<'py>(dr: &Bound<'py, PyAny>, name: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    if let Ok(m) = dr.downcast::<PyModule>() {
        if let Some(v) = m.dict().get_item(name)? {
            return Ok(v);
        }
    }
    dr.getattr(name)
}

fn fallback(py: Python<'_>) -> PyResult<&Bound<'_, PyModule>> {
    Ok(FB
        .get_or_try_init(py, || {
            PyModule::from_code_bound(py, FALLBACK, "hindsight_native/datarec.py", "hindsight_native._datarec")
                .map(Bound::unbind)
        })?
        .bind(py))
}

fn marshal_dumps(py: Python<'_>) -> PyResult<Bound<'_, PyAny>> {
    MARSHAL.get_or_try_init(py, || py.import_bound("marshal").map(Bound::unbind))?.bind(py).getattr(intern!(py, "dumps"))
}

fn owned<'py>(py: Python<'py>, p: *mut ffi::PyObject) -> PyResult<Bound<'py, PyAny>> {
    unsafe { Bound::from_owned_ptr_or_err(py, p) }
}

fn is_exc(py: Python<'_>, e: &PyErr) -> bool {
    e.is_instance_of::<PyException>(py)
}

/// `getattr(x, name, default)`: only an AttributeError gives the default.
fn getattr_or<'py>(x: &Bound<'py, PyAny>, name: &Bound<'py, PyString>, default: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    match x.getattr(name) {
        Ok(v) => Ok(v),
        Err(e) if e.is_instance_of::<PyAttributeError>(x.py()) => Ok(default),
        Err(e) => Err(e),
    }
}

/// A truth value: known, or an object asked each time it is tested (as Python does).
enum Truth<'py> {
    Known(bool),
    Obj(Bound<'py, PyAny>),
}

impl Truth<'_> {
    fn get(&self) -> PyResult<bool> {
        match self {
            Truth::Known(b) => Ok(*b),
            Truth::Obj(o) => o.is_truthy(),
        }
    }
}

fn truth(o: Bound<'_, PyAny>) -> Truth<'_> {
    let py = o.py();
    if o.is(&*pyo3::types::PyBool::new_bound(py, true)) {
        Truth::Known(true)
    } else if o.is(&*pyo3::types::PyBool::new_bound(py, false)) {
        Truth::Known(false)
    } else {
        Truth::Obj(o)
    }
}

// ------------------------------------------------------------------------------------- adapters.core.same, natively
use pyo3::ffi;

/// Exact scalars and tuples of them (to `depth`): `==` on them runs no Python code.
unsafe fn plain_tuple_item(x: *mut ffi::PyObject, depth: u32) -> bool {
    let t = ffi::Py_TYPE(x);
    if t == addr_of_mut!(ffi::PyFloat_Type)
        || t == addr_of_mut!(ffi::PyLong_Type)
        || t == addr_of_mut!(ffi::PyUnicode_Type)
        || t == addr_of_mut!(ffi::PyBool_Type)
        || x == ffi::Py_None()
    {
        return true;
    }
    if t == addr_of_mut!(ffi::PyTuple_Type) && depth < MAX_DEPTH {
        for i in 0..ffi::PyTuple_Size(x) {
            if !plain_tuple_item(ffi::PyTuple_GetItem(x, i), depth + 1) {
                return false;
            }
        }
        return true;
    }
    false
}

/// `x == y` truth on exact int, str or plain tuples (no Python code runs); None on an error (never expected).
unsafe fn eq(x: *mut ffi::PyObject, y: *mut ffi::PyObject) -> Option<bool> {
    match ffi::PyObject_RichCompareBool(x, y, ffi::Py_EQ) {
        1 => Some(true),
        0 => Some(false),
        _ => {
            ffi::PyErr_Clear();
            None
        }
    }
}

/// adapters.core.same(a, b) over exact builtin values: Some(its truth), or None when Python must answer (another
/// type, nesting past MAX_DEPTH). Runs no Python code. SAFETY: a and b are live, the GIL is held.
pub(crate) unsafe fn core_same(a: *mut ffi::PyObject, b: *mut ffi::PyObject, depth: u32) -> Option<bool> {
    let t = ffi::Py_TYPE(a);
    if t != ffi::Py_TYPE(b) {
        return Some(false);
    }
    if depth > MAX_DEPTH {
        return None;
    }
    if t == addr_of_mut!(ffi::PyFloat_Type) {
        return Some(ffi::PyFloat_AsDouble(a).to_bits() == ffi::PyFloat_AsDouble(b).to_bits());
    }
    if t == addr_of_mut!(ffi::PyList_Type) {
        let n = ffi::PyList_Size(a);
        if n != ffi::PyList_Size(b) {
            return Some(false);
        }
        for i in 0..n {
            if !core_same(ffi::PyList_GetItem(a, i), ffi::PyList_GetItem(b, i), depth + 1)? {
                return Some(false);
            }
        }
        return Some(true);
    }
    if t == addr_of_mut!(ffi::PyDict_Type) {
        // a.keys() == b.keys(): the same size and every key of a in b (str and int keys hash and compare in C)
        let (mut pos, mut k, mut v) = (0, std::ptr::null_mut(), std::ptr::null_mut());
        let mut keys = Vec::new();
        while ffi::PyDict_Next(a, &mut pos, &mut k, &mut v) != 0 {
            let kt = ffi::Py_TYPE(k);
            if kt != addr_of_mut!(ffi::PyUnicode_Type) && kt != addr_of_mut!(ffi::PyLong_Type) {
                return None;
            }
            keys.push((k, v));
        }
        if ffi::PyDict_Size(a) != ffi::PyDict_Size(b) {
            return Some(false);
        }
        // b's keys too: a lookup in b compares with them, and no Python code may run while a's are borrowed
        pos = 0;
        while ffi::PyDict_Next(b, &mut pos, &mut k, &mut v) != 0 {
            let kt = ffi::Py_TYPE(k);
            if kt != addr_of_mut!(ffi::PyUnicode_Type) && kt != addr_of_mut!(ffi::PyLong_Type) {
                return None;
            }
        }
        for &(k, _) in &keys {
            match ffi::PyDict_Contains(b, k) {
                1 => {}
                0 => return Some(false),
                _ => {
                    ffi::PyErr_Clear();
                    return None;
                }
            }
        }
        // all(same(a[k], b[k]) for k in a)
        for &(k, va) in &keys {
            let vb = ffi::PyDict_GetItem(b, k); // borrowed; present (checked above, nothing ran since)
            if vb.is_null() || !core_same(va, vb, depth + 1)? {
                return if vb.is_null() { None } else { Some(false) };
            }
        }
        return Some(true);
    }
    if t == addr_of_mut!(ffi::PyLong_Type) || t == addr_of_mut!(ffi::PyUnicode_Type) {
        return eq(a, b);
    }
    if t == addr_of_mut!(ffi::PyBool_Type) || a == ffi::Py_None() {
        return Some(a == b);
    }
    if t == addr_of_mut!(ffi::PyTuple_Type) && plain_tuple_item(a, depth) && plain_tuple_item(b, depth) {
        return eq(a, b);
    }
    None
}

// ------------------------------------------------------------------------------------------------ _same_values
/// datarec_same_values(datarec, old, new) -> datarec._same_values(old, new).
#[pyfunction]
fn datarec_same_values(py: Python<'_>, dr: &Bound<'_, PyAny>, old: &Bound<'_, PyAny>, new: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        if old.len()? != new.len()? {
            return Ok(false);
        }
        match same_values_body(py, dr, old, new) {
            Err(e) if is_exc(py, &e) => Ok(false),
            r => r,
        }
    })
}

/// The `try:` of _same_values.
fn same_values_body(py: Python<'_>, dr: &Bound<'_, PyAny>, old: &Bound<'_, PyAny>, new: &Bound<'_, PyAny>) -> PyResult<bool> {
    let ss = global(dr, intern!(py, "_STRICT_SAME"))?;
    let strict = match STRICT.get(py) {
        Some(f) if ss.is(f) => crate::same::same_values(old, new)?, // the engine's own: no Python call
        _ => ss.call1((old, new))?.is_truthy()?,
    };
    if strict {
        return Ok(true);
    }
    let ko = old.call_method0(intern!(py, "keys"))?;
    if ko.ne(new.call_method0(intern!(py, "keys"))?)? {
        return Ok(false);
    }
    // ks = [k for k, v in new.items() if old[k] is not v]
    let mut ks = Vec::new();
    for item in new.call_method0(intern!(py, "items"))?.iter()? {
        let mut it = item?.iter()?;
        let k = it.next().ok_or_else(|| PyException::new_err("unpack"))??;
        let v = it.next().ok_or_else(|| PyException::new_err("unpack"))??;
        if it.next().is_some() {
            return Err(PyException::new_err("unpack"));
        }
        if !old.get_item(&k)?.is(&v) {
            ks.push(k);
        }
    }
    let dumps = marshal_dumps(py)?;
    let side = |d: &Bound<'_, PyAny>| -> PyResult<PyObject> {
        let vals = ks.iter().map(|k| d.get_item(k)).collect::<PyResult<Vec<_>>>()?;
        Ok(dumps.call1((PyList::new_bound(py, vals), 2))?.unbind())
    };
    let a = side(old)?;
    let b = side(new)?;
    a.bind(py).eq(b)
}

// ------------------------------------------------------------------------------------------------ _fast_diff_ok
/// datarec_fast_diff_ok(datarec) -> datarec._fast_diff_ok().
#[pyfunction]
fn datarec_fast_diff_ok(py: Python<'_>, dr: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        let ad = global(dr, intern!(py, "adapters"))?;
        let base = ad.getattr(intern!(py, "Adapter"))?.getattr(intern!(py, "changed"))?;
        for a in ad.getattr(intern!(py, "ADAPTERS"))?.call_method0(intern!(py, "values"))?.iter()? {
            let f = getattr_or(&a?.getattr(intern!(py, "changed"))?, intern!(py, "__func__"), py.None().into_bound(py))?;
            if !f.is(&base)
                && !getattr_or(&f, intern!(py, "equal_means_unchanged"), pyo3::types::PyBool::new_bound(py, false).to_owned().into_any())?
                    .is_truthy()?
            {
                return Ok(false);
            }
        }
        Ok(true)
    })
}

// ------------------------------------------------------------------------------------------------ _diff
/// An exact dict whose keys are all exact 2-tuples of exact str.
fn plain_keys(d: &Bound<'_, PyDict>) -> bool {
    d.iter().all(|(k, _)| match k.downcast_exact::<PyTuple>() {
        Ok(t) => {
            t.len() == 2
                && t.get_item(0).map_or(false, |x| x.is_exact_instance_of::<PyString>())
                && t.get_item(1).map_or(false, |x| x.is_exact_instance_of::<PyString>())
        }
        Err(_) => false,
    })
}

/// datarec_diff(datarec, old, new) -> datarec._diff(old, new).
#[pyfunction]
fn datarec_diff(py: Python<'_>, dr: &Bound<'_, PyAny>, old: &Bound<'_, PyAny>, new: &Bound<'_, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        if let (Ok(o), Ok(n)) = (old.downcast_exact::<PyDict>(), new.downcast_exact::<PyDict>()) {
            if plain_keys(o) && plain_keys(n) {
                return diff_fast(py, dr, o, n);
            }
        }
        Ok(fallback(py)?.getattr(intern!(py, "diff"))?.call1((dr, old, new))?.unbind())
    })
}

fn diff_fast(py: Python<'_>, dr: &Bound<'_, PyAny>, old: &Bound<'_, PyDict>, new: &Bound<'_, PyDict>) -> PyResult<PyObject> {
    let adapters = global(dr, intern!(py, "adapters"))?;
    let missing = global(dr, intern!(py, "MISSING"))?;
    let out = PyDict::new_bound(py);
    let failed = PySet::empty_bound(py)?;
    let exact = truth(global(dr, intern!(py, "_fast_diff_ok"))?.call0()?);
    let dumps = marshal_dumps(py)?;
    let keys = owned(py, unsafe {
        let a = owned(py, ffi::PySet_New(old.as_ptr()))?;
        let b = owned(py, ffi::PySet_New(new.as_ptr()))?;
        ffi::PyNumber_Or(a.as_ptr(), b.as_ptr())
    })?;
    let adapter_ok = global(dr, intern!(py, "adapter_ok"))?;
    let body = intern!(py, "body:");
    let mut base: Option<Option<Bound<'_, PyAny>>> = None; // adapters.Adapter.changed, read once when first needed
    for k in keys.iter()? {
        let k = k?;
        let kt = k.downcast::<PyTuple>()?;
        let (aid, path) = (kt.get_item(0)?, kt.get_item(1)?);
        if failed.contains(&aid)? || !adapter_ok.call1((&aid,))?.is_truthy()? {
            continue;
        }
        let a = old.get_item(&k)?.unwrap_or_else(|| missing.clone());
        let b = new.get_item(&k)?.unwrap_or_else(|| missing.clone());
        if a.is(&missing) && b.is(&missing) {
            continue;
        }
        // SAFETY: path is an exact str (plain_keys), body a str
        if unsafe { ffi::PyUnicode_Tailmatch(path.as_ptr(), body.as_ptr(), 0, ffi::PY_SSIZE_T_MAX, -1) } == 1 {
            continue;
        }
        if b.is(&missing) {
            let kd = adapters.getattr(intern!(py, "kind_of"))?.call1(kt.clone())?;
            if !kd.is_none() && !adapters.getattr(intern!(py, "kind_on"))?.call1((&kd,))?.is_truthy()? {
                continue;
            }
        }
        if a.is(&b) {
            continue;
        }
        if exact.get()? && !a.is(&missing) && !b.is(&missing) {
            if crate::same::same_values(&a, &b)? {
                continue; // identical (see the module text): marshal and the adapter would find no change
            }
            match dumps.call1((&a, 2)).and_then(|da| da.eq(dumps.call1((&b, 2))?)) {
                Ok(true) => continue,
                Ok(false) => {}
                Err(e) if is_exc(py, &e) => {}
                Err(e) => return Err(e),
            }
        }
        let changed = (|| -> PyResult<Truth<'_>> {
            if a.is(&missing) || b.is(&missing) {
                return Ok(Truth::Known(true));
            }
            let m = adapters.getattr(intern!(py, "ADAPTERS"))?.get_item(&aid)?.getattr(intern!(py, "changed"))?;
            let base = base.get_or_insert_with(|| {
                adapters.getattr(intern!(py, "Adapter")).and_then(|c| c.getattr(intern!(py, "changed"))).ok()
            });
            if let Some(base) = base {
                if m.get_type().is(method_type(py)?) && m.getattr(intern!(py, "__func__"))?.is(&*base) {
                    // the base Adapter.changed: not adapters.core.same(a, b)
                    if let Some(s) = unsafe { core_same(a.as_ptr(), b.as_ptr(), 0) } {
                        return Ok(Truth::Known(!s));
                    }
                }
            }
            Ok(truth(m.call1((&path, &a, &b))?))
        })();
        let changed = match changed {
            Ok(c) => c,
            Err(e) if is_exc(py, &e) => {
                global(dr, intern!(py, "_adapter_failed"))?.call1((&aid, e.into_value(py), "diff"))?;
                failed.add(&aid)?;
                continue;
            }
            Err(e) => return Err(e),
        };
        if changed.get()? {
            out.set_item(&k, (&a, &b))?;
        }
    }
    if failed.len() == 0 {
        return Ok(out.into_any().unbind());
    }
    let kept = PyDict::new_bound(py);
    for (k, v) in out.items().iter().map(|it| it.extract::<(Bound<'_, PyAny>, Bound<'_, PyAny>)>()).collect::<PyResult<Vec<_>>>()? {
        if !failed.contains(k.get_item(0)?)? {
            kept.set_item(k, v)?;
        }
    }
    Ok(kept.into_any().unbind())
}

fn method_type(py: Python<'_>) -> PyResult<&Bound<'_, PyAny>> {
    Ok(METHOD_TYPE.get_or_try_init(py, || py.import_bound("types")?.getattr("MethodType").map(Bound::unbind))?.bind(py))
}

// ------------------------------------------------------------------------------------------------ _data_diff
/// datarec_data_diff(datarec, old, new) -> datarec._data_diff(old, new).
#[pyfunction]
fn datarec_data_diff(py: Python<'_>, dr: &Bound<'_, PyAny>, old: &Bound<'_, PyAny>, new: &Bound<'_, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let out = global(dr, intern!(py, "_diff"))?.call1((old, new))?;
        for k in global(dr, intern!(py, "_moves_only"))?.call1((&out,))?.iter()? {
            out.del_item(k?)?;
        }
        Ok(out.unbind())
    })
}

// ------------------------------------------------------------------------------------------------ _moves_only
/// datarec_moves_only(datarec, changes) -> datarec._moves_only(changes).
#[pyfunction]
fn datarec_moves_only(py: Python<'_>, dr: &Bound<'_, PyAny>, changes: &Bound<'_, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        if let Ok(ch) = changes.downcast_exact::<PyDict>() {
            if ch.iter().all(|(_, v)| v.downcast_exact::<PyTuple>().map_or(false, |t| t.len() == 2)) {
                return moves_fast(py, dr, ch);
            }
        }
        Ok(fallback(py)?.getattr(intern!(py, "moves_only"))?.call1((dr, changes))?.unbind())
    })
}

/// `v[start:stop]` with None for a missing bound, as Python builds the slice.
fn slice<'py>(v: &Bound<'py, PyAny>, start: Option<isize>, stop: Option<isize>) -> PyResult<Bound<'py, PyAny>> {
    let py = v.py();
    let bound = |x: Option<isize>| x.map_or_else(|| py.None(), |i| i.into_py(py));
    let (s, e) = (bound(start), bound(stop));
    let sl = owned(py, unsafe { ffi::PySlice_New(s.as_ptr(), e.as_ptr(), ffi::Py_None()) })?;
    v.get_item(sl)
}

fn moves_fast(py: Python<'_>, dr: &Bound<'_, PyAny>, ch: &Bound<'_, PyDict>) -> PyResult<PyObject> {
    let adapters = global(dr, intern!(py, "adapters"))?;
    let missing = global(dr, intern!(py, "MISSING"))?;
    let mat_paths = global(dr, intern!(py, "_MAT_PATHS"))?;
    let items: Vec<(Bound<'_, PyAny>, Bound<'_, PyAny>, Bound<'_, PyAny>)> = ch
        .items()
        .iter()
        .map(|it| {
            let (k, v): (Bound<'_, PyAny>, Bound<'_, PyTuple>) = it.extract()?;
            Ok((k, v.get_item(0)?, v.get_item(1)?))
        })
        .collect::<PyResult<_>>()?;
    // assigned = any(k[0] == "object" and adapters.assignment_path(k[1]) for k in changes)
    let object = intern!(py, "object");
    let mut assigned = false;
    for (k, _, _) in &items {
        if k.get_item(0)?.rich_compare(object, CompareOp::Eq)?.is_truthy()?
            && adapters.getattr(intern!(py, "assignment_path"))?.call1((k.get_item(1)?,))?.is_truthy()?
        {
            assigned = true;
            break;
        }
    }
    // old, new = ({m for row in v[:-1] for m in row[1:] if m} if v is not MISSING else set() for v in the slots pair)
    let slots = match ch.get_item(PyTuple::new_bound(py, [object.as_any(), intern!(py, "slots").as_any()]))? {
        Some(v) => v.downcast_into::<PyTuple>()?, // a 2-tuple (moves_only)
        None => PyTuple::new_bound(py, [&missing, &missing]),
    };
    let mut sets = Vec::with_capacity(2);
    for v in slots.iter() {
        let s = PySet::empty_bound(py)?;
        if !v.is(&missing) {
            for row in slice(&v, None, Some(-1))?.iter()? {
                for m in slice(&row?, Some(1), None)?.iter()? {
                    let m = m?;
                    if m.is_truthy()? {
                        s.add(m)?;
                    }
                }
            }
        }
        sets.push(s);
    }
    let slotted = owned(py, unsafe { ffi::PyNumber_Xor(sets[0].as_ptr(), sets[1].as_ptr()) })?;
    let out = PyList::empty_bound(py);
    for (k, a, b) in &items {
        if !(a.is(&missing) || b.is(&missing)) {
            continue;
        }
        let owned_path = adapters.getattr(intern!(py, "owned_path"))?;
        if !owned_path.call1((k.get_item(0)?, k.get_item(1)?))?.is_truthy()? {
            continue;
        }
        let startswith = intern!(py, "startswith");
        if assigned
            && k.get_item(1)?.call_method1(startswith, (adapters.getattr(intern!(py, "ACT_PREFIX"))?,))?.is_truthy()?
        {
            continue;
        }
        let p = k.get_item(1)?;
        if p.call_method1(startswith, (&mat_paths,))?.is_truthy()? {
            let split = intern!(py, "split");
            let mid = k.get_item(1)?.call_method1(split, (":", 1))?.get_item(1)?.call_method1(split, ("|", 1))?.get_item(0)?;
            if slotted.contains(mid)? {
                continue;
            }
        }
        out.append(k)?;
    }
    Ok(out.into_any().unbind())
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = STRICT.set(m.py(), m.getattr("same_values")?.unbind()); // same::register ran first (lib.rs)
    m.add_function(wrap_pyfunction!(datarec_same_values, m)?)?;
    m.add_function(wrap_pyfunction!(datarec_fast_diff_ok, m)?)?;
    m.add_function(wrap_pyfunction!(datarec_diff, m)?)?;
    m.add_function(wrap_pyfunction!(datarec_data_diff, m)?)?;
    m.add_function(wrap_pyfunction!(datarec_moves_only, m)?)?;
    Ok(())
}
