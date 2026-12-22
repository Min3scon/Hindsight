//! The history and its mesh state (#132, 24.4): `MeshState` (one datablock's baseline: arrays, the packed topology,
//! deltas, snapshots, recorded values) and `History` (entries, cursor, push and the chain sharing, truncate, drop the
//! oldest, `goto` and the crossing of runs of steps). The Python they replace is tests/reference/history.py. The
//! arrays, values and entries stay Python objects, held by the engine; every method does what the Python did, in the
//! same order, through the same Python operations (goto reads an exact Entry's and MeshState's fields directly, #141),
//! so results and exceptions are the reference's. `goto` hands runs of packed DELTA steps of one object to
//! `apply_steps` in one call (the GIL released there), as history.py's `_cross_runs` did; any other step is crossed
//! one at a time.
use pyo3::exceptions::{PyException, PyTypeError};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyBytes, PyDict, PyList, PyLong, PyModule, PySet, PySlice, PyString, PyTuple};
use pyo3::{PyTraverseError, PyVisit};

use std::sync::Mutex;

use crate::guard;
use crate::types::{bind, unpack2, Entry};

// the delta, step, topopack facades, given again after a reload of the add-on (as registry_setup's class)
static MODS: Mutex<Option<[PyObject; 3]>> = Mutex::new(None);
const DELTA: usize = 0;
const STEP: usize = 1;
const TOPOPACK: usize = 2;

const TOPO_MARK: &str = "__TOPO__";
const DATA_MARK: &str = "@";
const SNAPSHOTS_KEY: &str = "_snapshots";

/// `hindsight/core/history.py` hands over the facades whose names the Python called (`delta.apply`,
/// `delta.view_bits`, `step.is_unknown`, `topopack.TOPO_KEYS`, `unpack_array`, `packed_bytes`).
#[pyfunction]
fn history_setup(delta: PyObject, step: PyObject, topopack: PyObject) -> PyResult<()> {
    guard(|| {
        // the old modules are dropped after the lock is let go: their teardown may run Python
        let _old = MODS.lock().unwrap_or_else(|e| e.into_inner()).replace([delta, step, topopack]);
        Ok(())
    })
}

fn facade<'py>(py: Python<'py>, k: usize, name: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    let m = MODS.lock().unwrap_or_else(|e| e.into_inner()).as_ref().map(|m| m[k].clone_ref(py));
    m.ok_or_else(|| PyTypeError::new_err("hindsight_native: history_setup was not called"))?.bind(py).getattr(name)
}

fn delta_fn<'py>(py: Python<'py>, name: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    facade(py, DELTA, name)
}

fn topo<'py>(py: Python<'py>, name: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    facade(py, TOPOPACK, name)
}

// The modules, imported once: an import per call was most of the 2.5 us a one-step jump lost against the Python.
static ENG: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static NP: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static BUILTINS: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static OPERATOR: GILOnceCell<Py<PyModule>> = GILOnceCell::new();

fn module<'py>(py: Python<'py>, cell: &'static GILOnceCell<Py<PyModule>>, name: &str) -> PyResult<&'py Bound<'py, PyModule>> {
    Ok(cell.get_or_try_init(py, || py.import_bound(name).map(Bound::unbind))?.bind(py))
}

fn eng(py: Python<'_>) -> PyResult<&Bound<'_, PyModule>> {
    module(py, &ENG, "hindsight_native")
}

fn np(py: Python<'_>) -> PyResult<&Bound<'_, PyModule>> {
    module(py, &NP, "numpy")
}

fn builtin<'py>(py: Python<'py>, name: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    module(py, &BUILTINS, "builtins")?.getattr(name)
}

fn dict_of<'py>(py: Python<'py>, v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    py.get_type_bound::<PyDict>().call1((v,))
}

fn set_of<'py>(py: Python<'py>, v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    py.get_type_bound::<PySet>().call1((v,))
}

fn int_of<'py>(py: Python<'py>, v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    py.get_type_bound::<PyLong>().call1((v,))
}

fn slice<'py>(py: Python<'py>, a: PyObject, b: PyObject) -> PyResult<Bound<'py, PyAny>> {
    py.get_type_bound::<PySlice>().call1((a, b))
}

/// `changed.setdefault(key, set())` (changed is goto's own dict, so read and set directly, #141)
fn keys_of<'py>(changed: &Bound<'py, PyDict>, key: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    if let Some(s) = changed.get_item(key)? {
        return Ok(s);
    }
    let s = PySet::empty_bound(changed.py())?.into_any();
    changed.set_item(key, &s)?;
    Ok(s)
}

// A field's object, the borrow let go at once (a Python call may set a field meanwhile).
macro_rules! g { ($s:expr, $f:ident) => {{ let o = $s.borrow().$f.clone_ref($s.py()); o.into_bound($s.py()) }} }

// --------------------------------------------------------------------------- MeshState
const MS: &[&str] = &["counts", "_arrays", "removed", "values", "snaps", "_topo"];

/// Current recorded state of ONE datablock (the baseline shown at the cursor): mesh channels for meshes, plus the
/// values data adapters record ((adapter, path) -> value).
#[pyclass(name = "MeshState")]
pub struct MeshState {
    #[pyo3(get, set)] counts: PyObject,
    #[pyo3(get, set, name = "_arrays")] arr: PyObject,     // key -> flat native array (owned, not copied)
    #[pyo3(get, set)] removed: PyObject,                    // keys whose attribute must be deleted from the mesh
    #[pyo3(get, set)] values: PyObject,                     // (adapter, path) -> value; absent = MISSING
    #[pyo3(get, set)] snaps: PyObject,                      // uid -> Snapshot carried by crossed data steps
    #[pyo3(get, set, name = "_topo")] topo: PyObject,       // R069: {topology key: packed} while packed
    #[pyo3(get, set)] sums: PyObject,    // key -> (array, its checksum): what writes into an array takes its entry out
    #[pyo3(get, set)] at: PyObject,      // (history uid, position id) whose recorded data this is known to be, or None
}

impl MeshState {
    /// {key: xxh3-128} of every array; only those written or replaced since the last call are read.
    fn sums_now<'py>(slf: &Bound<'py, Self>) -> PyResult<Bound<'py, PyDict>> {
        let py = slf.py();
        let t = Self::topo_hashes(slf)?.into_bound(py);
        let out = if t.is_none() { PyDict::new_bound(py) } else { t.downcast_into::<PyDict>()? };
        let (old, kept) = (g!(slf, sums), PyDict::new_bound(py));
        let hash_of = topo(py, intern!(py, "hash_of"))?;
        for item in dict_of(py, &g!(slf, arr))?.call_method0(intern!(py, "items"))?.iter()? {
            let (k, a) = unpack2(py, &item?)?;
            let mut s = old.call_method1(intern!(py, "get"), (&k,))?;
            if s.is_none() || !s.get_item(0)?.is(&a) {
                s = PyTuple::new_bound(py, [a.clone(), hash_of.call1((&a,))?]).into_any();
            }
            out.set_item(&k, s.get_item(1)?)?;
            kept.set_item(k, s)?;
        }
        slf.borrow_mut().sums = kept.into_any().unbind();
        Ok(out)
    }

    fn unpack(slf: &Bound<'_, Self>) -> PyResult<()> {
        let py = slf.py();
        let t = g!(slf, topo);
        slf.borrow_mut().topo = py.None();
        let arr = g!(slf, arr);
        let unpack = topo(py, intern!(py, "unpack_array"))?;
        for item in t.call_method0(intern!(py, "items"))?.iter()? {
            let (k, p) = unpack2(py, &item?)?;
            arr.set_item(k, unpack.call1((p,))?)?;
        }
        Ok(())
    }

    fn ensure<'py>(slf: &Bound<'py, Self>, key: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        let py = slf.py();
        let arrays = g!(slf, arr);
        let mut arr = arrays.call_method1(intern!(py, "get"), (key,))?;
        if arr.is_none() {
            let e = eng(py)?;
            let domain = e.getattr(intern!(py, "split_key"))?.call1((key,))?.get_item(1)?;
            let n = int_of(py, &g!(slf, counts).get_item(domain)?)?;
            let n = n.mul(e.getattr(intern!(py, "key_width"))?.call1((key,))?)?;
            let kw = PyDict::new_bound(py);
            kw.set_item(intern!(py, "dtype"), e.getattr(intern!(py, "key_dtype"))?.call1((key,))?)?;
            arr = np(py)?.getattr(intern!(py, "zeros"))?.call((n,), Some(&kw))?;
            arrays.set_item(key, &arr)?;
        } else if !arr.getattr(intern!(py, "flags"))?.getattr(intern!(py, "c_contiguous"))?.is_truthy()? {
            arr = np(py)?.getattr(intern!(py, "ascontiguousarray"))?.call1((&arr,))?;
            arrays.set_item(key, &arr)?;
        }
        Ok(arr)
    }
}

#[pymethods]
impl MeshState {
    #[new]
    #[pyo3(signature = (*args, **kwargs))]
    fn new(py: Python<'_>, args: &Bound<'_, PyTuple>, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<Self> {
        guard(|| {
            let a = bind(py, "MeshState", &["counts", "arrays", "values"], 2, args, kwargs)?;
            let counts = dict_of(py, a[0].as_ref().unwrap())?;
            let arr = a[1].clone().unwrap();
            let values = match &a[2] {
                Some(v) if v.is_truthy()? => v.clone(),
                _ => PyDict::new_bound(py).into_any(),
            };
            let values = dict_of(py, &values)?;
            Ok(MeshState { counts: counts.unbind(), arr: arr.unbind(), removed: PySet::empty_bound(py)?.into_any().unbind(),
                           values: values.unbind(), snaps: PyDict::new_bound(py).into_any().unbind(), topo: py.None(),
                           sums: PyDict::new_bound(py).into_any().unbind(), at: py.None() })
        })
    }

    /// Every array of the baseline, the topology unpacked if it was packed (it stays unpacked until the next idle
    /// packing).
    #[getter(arrays)]
    fn get_arrays(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            if !g!(slf, topo).is_none() {
                Self::unpack(slf)?;
            }
            Ok(g!(slf, arr).unbind())
        })
    }

    #[setter(arrays)]
    fn set_arrays(slf: &Bound<'_, Self>, value: PyObject) -> PyResult<()> {
        guard(|| {
            let py = slf.py();
            let mut m = slf.borrow_mut();
            m.arr = value;
            m.topo = py.None();
            m.sums = PyDict::new_bound(py).into_any().unbind();
            m.at = py.None();
            Ok(())
        })
    }

    /// The arrays without unpacking: every channel; the topology keys only while not packed.
    #[getter]
    fn light(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| Ok(g!(slf, arr).unbind()))
    }

    fn is_packed(slf: &Bound<'_, Self>) -> PyResult<bool> {
        guard(|| Ok(!g!(slf, topo).is_none()))
    }

    /// {topology key: xxh3-128 checksum} while packed, else None.
    fn topo_hashes(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let t = g!(slf, topo);
            if t.is_none() {
                return Ok(py.None());
            }
            let out = PyDict::new_bound(py);
            for item in t.call_method0(intern!(py, "items"))?.iter()? {
                let (k, p) = unpack2(py, &item?)?;
                out.set_item(k, p.get_item(3)?)?;
            }
            Ok(out.into_any().unbind())
        })
    }

    fn all_keys(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let a = set_of(py, &g!(slf, arr))?;
            let t = g!(slf, topo);
            let t = if t.is_truthy()? { t } else { PyTuple::empty_bound(py).into_any() };
            Ok(a.bitor(set_of(py, &t)?)?.unbind())
        })
    }

    /// The topology arrays to pack now ({key: array}), or None (packed already, or none).
    fn pack_job(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            if !g!(slf, topo).is_none() {
                return Ok(py.None());
            }
            let keys = topo(py, intern!(py, "TOPO_KEYS"))?;
            let job = PyDict::new_bound(py);
            for k in keys.iter()? {
                let k = k?;
                let arr = g!(slf, arr);
                if arr.contains(&k)? {
                    job.set_item(&k, arr.get_item(&k)?)?;
                }
            }
            Ok(if job.is_truthy()? { job.into_any().unbind() } else { py.None() })
        })
    }

    /// Put the packed form in place of the arrays packed, unless any of them was replaced meanwhile (then the job
    /// is dropped). Main thread only.
    fn finish_pack(slf: &Bound<'_, Self>, job: &Bound<'_, PyAny>, packed: &Bound<'_, PyAny>) -> PyResult<bool> {
        guard(|| {
            let py = slf.py();
            if !g!(slf, topo).is_none() || set_of(py, job)?.ne(set_of(py, packed)?)? {
                return Ok(false);
            }
            for item in job.call_method0(intern!(py, "items"))?.iter()? {
                let (k, a) = unpack2(py, &item?)?;
                if !g!(slf, arr).call_method1(intern!(py, "get"), (k,))?.is(&a) {
                    return Ok(false);
                }
            }
            for k in job.iter()? {
                let k = k?;
                g!(slf, arr).del_item(&k)?;
                g!(slf, sums).call_method1(intern!(py, "pop"), (k, py.None()))?;
            }
            slf.borrow_mut().topo = packed.clone().unbind();
            Ok(true)
        })
    }

    fn checksums(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| Ok(Self::sums_now(slf)?.into_any().unbind()))
    }

    /// Its own channels; the topology, which nothing writes in place, is shared.
    fn copy(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let topo_keys = topo(py, intern!(py, "TOPO_KEYS"))?;
            let arrays = PyDict::new_bound(py);
            for item in Self::get_arrays(slf)?.into_bound(py).call_method0(intern!(py, "items"))?.iter()? {
                let (k, a) = unpack2(py, &item?)?;
                let a = if topo_keys.contains(&k)? { a } else { a.call_method0(intern!(py, "copy"))? };
                arrays.set_item(k, a)?;
            }
            Ok(slf.get_type().call1((g!(slf, counts), arrays, g!(slf, values)))?.unbind())
        })
    }

    fn _unpack_topo(slf: &Bound<'_, Self>) -> PyResult<()> {
        guard(|| {
            Self::unpack(slf)
        })
    }

    fn nbytes(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let packed_bytes = topo(py, intern!(py, "packed_bytes"))?;
            let mut total = 0i64.into_py(py).into_bound(py);
            for a in g!(slf, arr).call_method0(intern!(py, "values"))?.iter()? {
                total = total.add(a?.getattr(intern!(py, "nbytes"))?)?;
            }
            let total = int_of(py, &total)?;
            let t = g!(slf, topo);
            let extra = if t.is_truthy()? { packed_bytes.call1((t,))? } else { 0i64.into_py(py).into_bound(py) };
            Ok(total.add(extra)?.unbind())
        })
    }

    /// Set the recorded values to the side of the change we move to. Returns the changed keys.
    fn apply_record(slf: &Bound<'_, Self>, rec: &Bound<'_, PyAny>, forward: &Bound<'_, PyAny>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let out = PySet::empty_bound(py)?;
            let a = rec.getattr(intern!(py, "adapter"))?;
            let missing = eng(py)?.getattr(intern!(py, "MISSING"))?;
            for item in rec.getattr(intern!(py, "changes"))?.call_method0(intern!(py, "items"))?.iter()? {
                let (path, pair) = unpack2(py, &item?)?;
                let (old, new) = unpack2(py, &pair)?;
                let v = if forward.is_truthy()? { new } else { old };
                let k = PyTuple::new_bound(py, [&a, &path]);
                let values = g!(slf, values);
                if v.is(&missing) {
                    values.call_method1(intern!(py, "pop"), (k, py.None()))?;
                } else {
                    values.set_item(k, v)?;
                }
                out.add(PyTuple::new_bound(py, [intern!(py, DATA_MARK).clone().into_any(), a.clone(), path]))?;
            }
            Ok(out.into_any().unbind())
        })
    }

    fn _ensure(slf: &Bound<'_, Self>, key: &Bound<'_, PyAny>) -> PyResult<PyObject> {
        guard(|| {
            Ok(Self::ensure(slf, key)?.unbind())
        })
    }

    fn apply_delta(slf: &Bound<'_, Self>, d: &Bound<'_, PyAny>, forward: &Bound<'_, PyAny>) -> PyResult<()> {
        guard(|| {
            let py = slf.py();
            let key = d.getattr(intern!(py, "key"))?;
            let had = g!(slf, arr).contains(&key)?;
            let arr = Self::ensure(slf, &key)?;
            g!(slf, sums).call_method1(intern!(py, "pop"), (&key, py.None()))?;
            slf.borrow_mut().at = py.None();
            if d.getattr(intern!(py, "idx"))?.len()? != 0 {
                // idx is unique, so the fancy-index read/modify/write is exact
                if let Err(e) = delta_fn(py, intern!(py, "apply"))?.call1((arr, d, forward)) {
                    if !had {
                        g!(slf, arr).call_method1(intern!(py, "pop"), (&key, py.None()))?;
                    }
                    return Err(e);
                }
            }
            let ex = d.getattr(intern!(py, "exists"))?;
            let exists = if forward.is_truthy()? { ex.get_item(1)? } else { ex.get_item(0)? };
            if exists.is_truthy()? {
                g!(slf, removed).call_method1(intern!(py, "discard"), (&key,))?;
            } else {
                g!(slf, arr).call_method1(intern!(py, "pop"), (&key, py.None()))?;
                g!(slf, removed).call_method1(intern!(py, "add"), (&key,))?;
            }
            Ok(())
        })
    }

    fn set_snapshot(slf: &Bound<'_, Self>, snap: &Bound<'_, PyAny>) -> PyResult<()> {
        guard(|| {
            let py = slf.py();
            let topo_keys = topo(py, intern!(py, "TOPO_KEYS"))?;
            let old_keys = Self::all_keys(slf)?.into_bound(py);   // no unpacking only to be replaced
            let counts = dict_of(py, &snap.getattr(intern!(py, "counts"))?)?;
            slf.borrow_mut().counts = counts.unbind();
            let arrays = PyDict::new_bound(py);
            let n = np(py)?;
            for item in snap.getattr(intern!(py, "arrays"))?.call_method0(intern!(py, "items"))?.iter()? {
                let (k, v) = unpack2(py, &item?)?;
                if topo_keys.contains(&k)? {
                    // R080: nothing writes topology in place (a change of it is a new snapshot), so the baseline holds
                    // the step's own arrays, read-only so that a write would fail instead of changing the step. The
                    // channels are copied: strokes write the baseline's in place.
                    let a = n.getattr(intern!(py, "asarray"))?.call1((v,))?;
                    let flags = a.getattr(intern!(py, "flags"))?;
                    if flags.getattr(intern!(py, "writeable"))?.is_truthy()? {
                        flags.setattr(intern!(py, "writeable"), false)?;
                    }
                    arrays.set_item(k, a)?;
                } else {
                    let kw = PyDict::new_bound(py);
                    kw.set_item(intern!(py, "copy"), true)?;
                    arrays.set_item(k, n.getattr(intern!(py, "array"))?.call((v,), Some(&kw))?)?;
                }
            }
            Self::set_arrays(slf, arrays.into_any().unbind())?;
            let new_keys = set_of(py, &g!(slf, arr))?;
            let op = module(py, &OPERATOR, "operator")?;
            let r = op.getattr(intern!(py, "ior"))?.call1((g!(slf, removed), old_keys.sub(&new_keys)?))?;
            slf.borrow_mut().removed = r.unbind();
            let r = op.getattr(intern!(py, "isub"))?.call1((g!(slf, removed), new_keys))?;
            slf.borrow_mut().removed = r.unbind();
            Ok(())
        })
    }

    fn to_snapshot(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let counts = dict_of(py, &g!(slf, counts))?;
            let arrays = PyDict::new_bound(py);
            for item in Self::get_arrays(slf)?.into_bound(py).call_method0(intern!(py, "items"))?.iter()? {
                let (k, v) = unpack2(py, &item?)?;
                arrays.set_item(k, v.call_method0(intern!(py, "copy"))?)?;
            }
            Ok(eng(py)?.getattr(intern!(py, "Snapshot"))?.call1((counts, arrays))?.unbind())
        })
    }

    #[classattr]
    fn __slots__(py: Python<'_>) -> PyObject {
        PyTuple::new_bound(py, MS).into_py(py)
    }

    /// A copy (copy.deepcopy, pickle): rebuilt by the constructor, then every slot set as the reference's are.
    fn __reduce__(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let m = slf.borrow();
            let args = (m.counts.clone_ref(py), m.arr.clone_ref(py), m.values.clone_ref(py));
            let state = PyTuple::new_bound(py, [&m.counts, &m.arr, &m.removed, &m.values, &m.snaps, &m.topo]);
            Ok((slf.get_type(), args, state).into_py(py))
        })
    }

    fn __setstate__(slf: &Bound<'_, Self>, state: &Bound<'_, PyTuple>) -> PyResult<()> {
        guard(|| {
            let mut m = slf.borrow_mut();
            m.counts = state.get_item(0)?.unbind();
            m.arr = state.get_item(1)?.unbind();
            m.removed = state.get_item(2)?.unbind();
            m.values = state.get_item(3)?.unbind();
            m.snaps = state.get_item(4)?.unbind();
            m.topo = state.get_item(5)?.unbind();
            Ok(())
        })
    }

    fn __traverse__(&self, v: PyVisit<'_>) -> Result<(), PyTraverseError> {
        for f in [&self.counts, &self.arr, &self.removed, &self.values, &self.snaps, &self.topo, &self.sums, &self.at] {
            v.call(f)?;
        }
        Ok(())
    }

    fn __clear__(&mut self) {
        Python::with_gil(|py| {
            for f in [&mut self.counts, &mut self.arr, &mut self.removed, &mut self.values, &mut self.snaps,
                      &mut self.topo, &mut self.sums, &mut self.at] {
                *f = py.None();
            }
        })
    }
}

// --------------------------------------------------------------------------- History
const HS: &[&str] = &["uid", "members", "entries", "cursor", "enabled", "morph_target", "unknown", "recovered_cursor"];

/// Undo timeline of one object (or of several after a join). No `dict`: pyo3 0.22's GC traverse would not see it.
#[pyclass(name = "History", weakref, subclass)]
pub struct History {
    #[pyo3(get, set)] uid: PyObject,
    #[pyo3(get, set)] members: PyObject,
    #[pyo3(get, set)] entries: PyObject,
    #[pyo3(get, set)] cursor: PyObject,
    #[pyo3(get, set)] enabled: PyObject,
    #[pyo3(get, set)] morph_target: PyObject,
    #[pyo3(get, set)] unknown: PyObject,       // steps read at open in an encoding this build doesn't know (#66)
    #[pyo3(get, set)] recovered_cursor: PyObject, // the last journaled cursor, set by core/persist.py's replay
    #[pyo3(get, set)] sums: PyObject,    // target -> {position id: {channel: checksum}} of the positions seen, in memory only
    #[pyo3(get, set)] loose: PyObject,   // targets whose mesh isn't what their state says: the next jump writes them whole
    #[pyo3(get, set)] first: PyObject,   // id of position 0: the seq of the last step dropped before it
}

const NO_BASE: &str = "the data isn't what the steps to cross were made from";

/// Does the data with checksums `now` hold every channel of `want`?
fn holds(want: &Bound<'_, PyAny>, now: &Bound<'_, PyDict>) -> PyResult<bool> {
    for item in want.call_method0(intern!(want.py(), "items"))?.iter()? {
        let (k, s) = unpack2(want.py(), &item?)?;
        match now.get_item(k)? {
            Some(n) if n.eq(&s)? => {}
            _ => return Ok(false),
        }
    }
    Ok(true)
}

/// For the walks that only read (movie.rs): false if `state` isn't the cursor's data and can't be made it again.
pub fn base_right(h: &Bound<'_, PyAny>, target: &Bound<'_, PyAny>, state: &Bound<'_, PyAny>) -> PyResult<bool> {
    let (Ok(h), Ok(st)) = (h.downcast::<History>(), state.downcast::<MeshState>()) else { return Ok(true) };
    match History::check(h, target, st) {
        Err(e) if e.is_instance_of::<crate::WrongBase>(h.py()) => Ok(false),
        r => r.map(|()| true),
    }
}

fn kind_is(e: &Bound<'_, PyAny>, kinds: &[&str]) -> PyResult<bool> {
    let py = e.py();
    let k = e.getattr(intern!(py, "meta"))?.call_method1(intern!(py, "get"), (intern!(py, "kind"), intern!(py, "DELTA")))?;
    for x in kinds {
        if k.eq(*x)? {
            return Ok(true);
        }
    }
    Ok(false)
}

impl History {
    fn id_of<'py>(slf: &Bound<'py, Self>, pos: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        let py = slf.py();
        if !pos.is_truthy()? {
            return Ok(g!(slf, first));
        }
        g!(slf, entries).get_item(pos.sub(1)?)?.getattr(intern!(py, "seq"))
    }

    /// What a state known to hold the data of position `pos` has in `at`.
    fn mark<'py>(slf: &Bound<'py, Self>, pos: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        Ok(PyTuple::new_bound(slf.py(), [g!(slf, uid), Self::id_of(slf, pos)?]).into_any())
    }

    /// `at` of a state that a jump which raised left part of the way: the mesh, not written, still holds position `pos`.
    fn half_mark<'py>(slf: &Bound<'py, Self>, pos: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        Ok(PyTuple::new_bound(slf.py(), [g!(slf, uid), Self::id_of(slf, pos)?, false.into_py(slf.py()).into_bound(slf.py())]).into_any())
    }

    /// The mesh of a loose target holds something else than its state: it counts as changed whole, once its state is
    /// the cursor's data. It stays loose until the jump is over: one that raises writes nothing.
    fn mark_loose(slf: &Bound<'_, Self>, states: &Bound<'_, PyAny>, changed: &Bound<'_, PyDict>) -> PyResult<()> {
        let py = slf.py();
        let loose = g!(slf, loose);
        if !loose.is_truthy()? {
            return Ok(());
        }
        for t in py.get_type_bound::<PyList>().call1((&loose,))?.iter()? {
            let t = t?;
            if states.contains(&t)? {
                if let Ok(st) = states.get_item(&t)?.downcast::<MeshState>() {
                    Self::check(slf, &t, st)?;
                }
                keys_of(changed, &t)?.call_method1(intern!(py, "add"), (intern!(py, TOPO_MARK),))?;
            }
        }
        Ok(())
    }

    /// The data of the cursor's position made again from one whole state: `side` of the step at `p`, or `st` itself,
    /// which holds position `p`. None if the steps between can't be crossed or it doesn't come out as `want`.
    fn remake<'py>(slf: &Bound<'py, Self>, target: &Bound<'py, PyAny>, st: &Bound<'py, MeshState>, want: &Bound<'py, PyAny>,
                   p: usize, side: Option<&str>) -> PyResult<Option<Bound<'py, MeshState>>> {
        let py = slf.py();
        let (entries, cur) = (g!(slf, entries), g!(slf, cursor).extract::<usize>()?);
        let tmp = MeshState::copy(st)?.into_bound(py).downcast_into::<MeshState>()?;
        let mut from = p;
        if let Some(side) = side {
            let snap = entries.get_item(p)?.call_method0(intern!(py, "load"))?.getattr(side)?;
            if snap.is_none() {
                return Ok(None);
            }
            MeshState::set_snapshot(&tmp, &snap)?;
            from += usize::from(side == "after");
        }
        let mut path = Vec::new();
        for i in hindsight_core::history::crossing(from, cur) {
            let e = entries.get_item(i)?;
            if e.getattr(intern!(py, "target"))?.eq(target)? {
                if !kind_is(&e, &["DELTA", "DATA", "TOPO"])? {
                    return Ok(None);
                }
                path.push(e);
            }
        }
        let states = PyDict::new_bound(py);
        states.set_item(target, &tmp)?;
        let run = eng(py)?.getattr(intern!(py, "apply_steps"))?;
        cross_runs(py, &run, &path, from < cur, &states, &py.None().into_bound(py), &PyDict::new_bound(py), &mut 0)?;
        Ok(if holds(want, &MeshState::sums_now(&tmp)?)? { Some(tmp) } else { None })
    }
}

/// A TOPO step's `before` is the mesh the TOPO step before it left (its `after`): where the two are bit for bit the
/// same, the new step holds the older step's arrays, not a second copy of them. Only raw neighbours share.
fn share_chain<'py>(py: Python<'py>, prev: &Bound<'py, PyAny>, step: &Bound<'py, PyAny>) -> PyResult<()> {
    let ps = prev.getattr(intern!(py, "step"))?;
    let (kind, after, before, target) = (intern!(py, "kind"), intern!(py, "after"), intern!(py, "before"),
                                          intern!(py, "target"));
    if ps.is_none() || ps.getattr(kind)?.ne(intern!(py, "TOPO"))? || step.getattr(kind)?.ne(intern!(py, "TOPO"))?
        || ps.getattr(after)?.is_none() || step.getattr(before)?.is_none()
        || ps.getattr(target)?.ne(step.getattr(target)?)? {
        return Ok(());
    }
    let arrays = intern!(py, "arrays");
    let items = step.getattr(before)?.getattr(arrays)?.call_method0(intern!(py, "items"))?;
    let view_bits = delta_fn(py, intern!(py, "view_bits"))?;
    let equal = np(py)?.getattr(intern!(py, "array_equal"))?;
    for item in py.get_type_bound::<PyList>().call1((items,))?.iter()? {
        let (key, a) = unpack2(py, &item?)?;
        let b = ps.getattr(after)?.getattr(arrays)?.call_method1(intern!(py, "get"), (&key,))?;
        let (dtype, shape) = (intern!(py, "dtype"), intern!(py, "shape"));
        if b.is_none() || b.is(&a) || b.getattr(dtype)?.ne(a.getattr(dtype)?)? || b.getattr(shape)?.ne(a.getattr(shape)?)? {
            continue;
        }
        if equal.call1((view_bits.call1((&a,))?, view_bits.call1((&b,))?))?.is_truthy()? {
            step.getattr(before)?.getattr(arrays)?.set_item(key, b)?;
        }
    }
    Ok(())
}

fn cross_runs<'py>(py: Python<'py>, run: &Bound<'py, PyAny>, entries: &[Bound<'py, PyAny>], forward: bool,
                   states: &Bound<'py, PyAny>, join_hook: &Bound<'py, PyAny>, changed: &Bound<'py, PyDict>,
                   i: &mut usize) -> PyResult<()> {
    let (target_s, step_s, meta_s) = (intern!(py, "target"), intern!(py, "step"), intern!(py, "meta"));
    let delta_s = intern!(py, "DELTA");
    // An exact Entry's fields (and a MeshState's) are read directly, a subclass's through getattr: per entry, the
    // getters cost about 0.5 us against the Python's 0.1 (#141). Same values, same order, same exceptions.
    let target_of = |e: &Bound<'py, PyAny>| match Entry::fields(e) {
        Some((meta, _, _)) => meta.get_item(target_s),
        None => e.getattr(target_s),
    };
    let kind_of = |meta: &Bound<'py, PyAny>| -> PyResult<Bound<'py, PyAny>> {
        match meta.downcast_exact::<PyDict>() {
            Ok(d) => Ok(d.get_item(intern!(py, "kind"))?.unwrap_or_else(|| delta_s.clone().into_any())),
            Err(_) => meta.call_method1(intern!(py, "get"), (intern!(py, "kind"), delta_s)),
        }
    };
    let n = entries.len();
    while *i < n {
        let mut e = entries[*i].clone();
        let target = target_of(&e)?;
        if !states.contains(&target)? {
            *i += 1;                    // object not being moved: skipped without unpacking
            continue;
        }
        let mut blobs = Vec::new();
        let mut j = *i;
        while j < n {
            let x = &entries[j];
            let b = match Entry::fields(x) {
                Some((meta, step, c)) => {
                    if !step.is_none() || meta.get_item(target_s)?.ne(&target)? || kind_of(&meta)?.ne(delta_s)? {
                        break;
                    }
                    Entry::blob_of(&c)?
                }
                None => {
                    if !x.getattr(step_s)?.is_none() || x.getattr(target_s)?.ne(&target)?
                        || kind_of(&x.getattr(meta_s)?)?.ne(delta_s)? {
                        break;
                    }
                    x.getattr(intern!(py, "blob"))?
                }
            };
            if !b.is_exact_instance_of::<PyBytes>() {
                break;
            }
            blobs.push(b);
            j += 1;
        }
        if !blobs.is_empty() {
            let st = states.get_item(&target)?;
            let ms = st.downcast_exact::<MeshState>().ok();
            let light = match ms {
                Some(m) => g!(m, arr),
                None => st.getattr(intern!(py, "light"))?,
            };
            let kept = ms.map(|m| g!(m, sums));
            if let Some(m) = ms {               // none kept if it raises half way
                let mut m = m.borrow_mut();
                m.sums = PyDict::new_bound(py).into_any().unbind();
                m.at = py.None();
            }
            let from = std::mem::replace(i, usize::MAX);      // how far isn't known if it raises
            let r = run.call1((PyList::new_bound(py, &blobs), light, forward))?;
            *i = from;
            let (done, keys) = unpack2(py, &r)?;     // deltas: channels only (R069)
            if let (Some(m), Some(kept)) = (ms, kept) {
                for k in keys.iter()? {
                    kept.call_method1(intern!(py, "pop"), (k?, py.None()))?;
                }
                m.borrow_mut().sums = kept.unbind();
            }
            if keys.is_truthy()? {
                keys_of(changed, &target)?.call_method1(intern!(py, "update"), (&keys,))?;
                let removed = match ms {
                    Some(m) => g!(m, removed),
                    None => st.getattr(intern!(py, "removed"))?,
                };
                removed.call_method1(intern!(py, "difference_update"), (&keys,))?;
            }
            let done: usize = done.extract()?;
            *i += done;
            if done < blobs.len() {
                e = entries[*i].clone();  // the step it stopped at, crossed below
            } else {
                continue;
            }
        }
        let step = e.call_method0(intern!(py, "load"))?;
        cross(py, &e, &step, forward, states, join_hook, changed)?;
        *i += 1;
    }
    Ok(())
}

fn cross<'py>(py: Python<'py>, entry: &Bound<'py, PyAny>, step: &Bound<'py, PyAny>, forward: bool,
              states: &Bound<'py, PyAny>, join_hook: &Bound<'py, PyAny>, changed: &Bound<'py, PyDict>) -> PyResult<()> {
    let target = entry.getattr(intern!(py, "target"))?;
    let st = states.get_item(&target)?;
    if step.getattr(intern!(py, "records"))?.is_truthy()? {
        // data records: applied before the mesh part going forward, after it going back, so a step is undone in the
        // reverse order of how it was done
        if forward {
            records(py, step, true, states, changed)?;
            return mesh(py, entry, step, true, &st, states, join_hook, changed).or_else(|e| {
                records(py, step, false, states, &PyDict::new_bound(py))?;
                Err(e)
            });
        } else {
            mesh(py, entry, step, false, &st, states, join_hook, changed)?;
            return records(py, step, false, states, changed);
        }
    }
    mesh(py, entry, step, forward, &st, states, join_hook, changed)
}

fn records<'py>(py: Python<'py>, step: &Bound<'py, PyAny>, forward: bool, states: &Bound<'py, PyAny>,
                changed: &Bound<'py, PyDict>) -> PyResult<()> {
    let snaps = if step.getattr(intern!(py, "kind"))?.eq(intern!(py, "DATA"))? {
        let extra = step.getattr(intern!(py, "extra"))?;
        let extra = if extra.is_truthy()? { extra } else { PyDict::new_bound(py).into_any() };
        extra.call_method1(intern!(py, "get"), (intern!(py, SNAPSHOTS_KEY),))?
    } else {
        py.None().into_bound(py)
    };
    let recs = step.getattr(intern!(py, "records"))?;
    let recs = if forward { recs } else { builtin(py, intern!(py, "reversed"))?.call1((recs,))? };
    for rec in recs.iter()? {
        let rec = rec?;
        let rs = states.call_method1(intern!(py, "get"), (rec.getattr(intern!(py, "target"))?,))?;
        if !rs.is_none() {
            if snaps.is_truthy()? {
                rs.getattr(intern!(py, "snaps"))?.call_method1(intern!(py, "update"), (&snaps,))?;
            }
            let keys = keys_of(changed, &rec.getattr(intern!(py, "target"))?)?;
            let upd = keys.getattr(intern!(py, "update"))?;
            upd.call1((rs.call_method1(intern!(py, "apply_record"), (&rec, forward))?,))?;
        }
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn mesh<'py>(py: Python<'py>, entry: &Bound<'py, PyAny>, step: &Bound<'py, PyAny>, forward: bool, st: &Bound<'py, PyAny>,
             states: &Bound<'py, PyAny>, join_hook: &Bound<'py, PyAny>, changed: &Bound<'py, PyDict>) -> PyResult<()> {
    let target = entry.getattr(intern!(py, "target"))?;
    let kind = step.getattr(intern!(py, "kind"))?;
    if kind.eq(intern!(py, "DATA"))? {
        return Ok(());
    }
    if kind.eq(intern!(py, "DELTA"))? {
        let deltas = step.getattr(intern!(py, "deltas"))?;
        if deltas.is_truthy()? {
            let keys = keys_of(changed, &target)?;
            let mut crossed = Vec::new();
            for d in deltas.iter()? {
                let d = d?;
                if let Err(e) = st.call_method1(intern!(py, "apply_delta"), (&d, forward)) {
                    for d in crossed.iter().rev() {           // a step is crossed whole or not at all
                        st.call_method1(intern!(py, "apply_delta"), (d, !forward))?;
                    }
                    return Err(e);
                }
                keys.call_method1(intern!(py, "add"), (d.getattr(intern!(py, "key"))?,))?;
                crossed.push(d);
            }
        }
        return Ok(());
    }
    if kind.eq(intern!(py, "JOIN"))? && !join_hook.is_none() {
        let res = join_hook.call1((step, forward, states))?;
        keys_of(changed, &target)?.call_method1(intern!(py, "add"), (intern!(py, TOPO_MARK),))?;
        if res.is_instance_of::<PyDict>() {
            for item in res.call_method0(intern!(py, "items"))?.iter()? {
                let (uid, keys) = unpack2(py, &item?)?;
                keys_of(changed, &uid)?.call_method1(intern!(py, "update"), (keys,))?;
            }
        } else if !res.is_none() {
            for uid in res.iter()? {
                keys_of(changed, &uid?)?.call_method1(intern!(py, "add"), (intern!(py, TOPO_MARK),))?;
            }
        }
        return Ok(());
    }
    // TOPO, or JOIN without hook
    let snap = step.getattr(if forward { intern!(py, "after") } else { intern!(py, "before") })?;
    if !snap.is_none() {
        st.call_method1(intern!(py, "set_snapshot"), (snap,))?;
    }
    keys_of(changed, &target)?.call_method1(intern!(py, "add"), (intern!(py, TOPO_MARK),))?;
    Ok(())
}

/// min(a, b) and max(a, b) as Python's builtins pick them (the first unless the second is less, or greater).
fn py_min<'py>(a: Bound<'py, PyAny>, b: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(if b.lt(&a)? { b } else { a })
}

fn py_max<'py>(a: Bound<'py, PyAny>, b: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(if b.gt(&a)? { b } else { a })
}

#[pymethods]
impl History {
    #[new]
    #[pyo3(signature = (*args, **kwargs))]
    fn new(py: Python<'_>, args: &Bound<'_, PyTuple>, kwargs: Option<&Bound<'_, PyDict>>) -> PyResult<Self> {
        guard(|| {
            let a = bind(py, "History", &["uid", "members"], 1, args, kwargs)?;
            let uid = a[0].clone().unwrap();
            let members = match &a[1] {
                Some(m) if m.is_truthy()? => py.get_type_bound::<PyList>().call1((m,))?,
                _ => PyList::new_bound(py, [&uid]).into_any(),
            };
            Ok(History { uid: uid.unbind(), members: members.unbind(), entries: PyList::empty_bound(py).into_any().unbind(),
                         cursor: 0i64.into_py(py), enabled: true.into_py(py), morph_target: py.None(),
                         unknown: 0i64.into_py(py), recovered_cursor: py.None(),
                         sums: PyDict::new_bound(py).into_any().unbind(), loose: PySet::empty_bound(py)?.into_any().unbind(),
                         first: 0i64.into_py(py) })
        })
    }

    fn __len__(slf: &Bound<'_, Self>) -> PyResult<usize> {
        guard(|| {
            g!(slf, entries).len()
        })
    }

    fn __repr__(slf: &Bound<'_, Self>) -> PyResult<String> {
        guard(|| {
            let (uid, cur) = (g!(slf, uid).repr()?, g!(slf, cursor).str()?);
            Ok(format!("<History {} {}/{}>", uid, cur, g!(slf, entries).len()?))
        })
    }

    fn future_count(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let n = g!(slf, entries).len()?.into_py(py).into_bound(py);
            Ok(n.sub(g!(slf, cursor))?.unbind())
        })
    }

    /// (first, last) position the cursor can reach. Every step undoes and redoes itself, so the cursor can't cross a
    /// step in an encoding this build doesn't know (dev/FORMAT5_ENCODINGS.md).
    fn reach(slf: &Bound<'_, Self>) -> PyResult<(PyObject, PyObject)> {
        guard(|| {
            let py = slf.py();
            let mut lo = 0usize;
            let hi = g!(slf, entries).len()?;
            if g!(slf, unknown).is_truthy()? {
                let is_unknown = facade(py, STEP, intern!(py, "is_unknown"))?;
                for (i, e) in g!(slf, entries).iter()?.enumerate() {
                    let e = e?;
                    if e.getattr(intern!(py, "step"))?.is_none()
                        && is_unknown.call1((e.getattr(intern!(py, "_bc"))?.get_item(0)?,))?.is_truthy()? {
                        if i.into_py(py).into_bound(py).ge(g!(slf, cursor))? {
                            return Ok((lo.into_py(py), i.into_py(py)));
                        }
                        lo = i + 1;
                    }
                }
            }
            Ok((lo.into_py(py), hi.into_py(py)))
        })
    }

    /// Is a step this build can't read after the cursor? Recording would cut it, so the history is held: kept as it
    /// is and not recorded into.
    fn held(slf: &Bound<'_, Self>) -> PyResult<bool> {
        guard(|| {
            let py = slf.py();
            let hi = slf.call_method0(intern!(py, "reach"))?.get_item(1)?;
            hi.lt(g!(slf, entries).len()?)
        })
    }

    fn truncate_future(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let dropped = g!(slf, entries).get_item(slice(py, g!(slf, cursor).unbind(), py.None())?)?;
            g!(slf, entries).del_item(slice(py, g!(slf, cursor).unbind(), py.None())?)?;
            let mt = g!(slf, morph_target);
            if !mt.is_none() && mt.gt(g!(slf, cursor))? {
                slf.borrow_mut().morph_target = py.None();
            }
            for seen in g!(slf, sums).call_method0(intern!(py, "values"))?.iter()? {
                let seen = seen?;
                for e in dropped.iter()? {
                    seen.call_method1(intern!(py, "pop"), (e?.getattr(intern!(py, "seq"))?, py.None()))?;
                }
            }
            Ok(dropped.unbind())
        })
    }

    fn push(slf: &Bound<'_, Self>, step: &Bound<'_, PyAny>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let dropped = slf.call_method0(intern!(py, "truncate_future"))?;
            let e = eng(py)?;
            if step.is_instance(&e.getattr(intern!(py, "Step"))?)? && g!(slf, entries).is_truthy()? {
                share_chain(py, &g!(slf, entries).get_item(-1)?, step)?;
            }
            let entry = e.getattr(intern!(py, "Entry"))?;
            let item = if step.is_instance(&entry)? { step.clone() } else { entry.call1((step,))? };
            g!(slf, entries).call_method1(intern!(py, "append"), (item,))?;
            slf.borrow_mut().cursor = g!(slf, entries).len()?.into_py(py);
            Ok(dropped.unbind())
        })
    }

    fn drop_oldest(slf: &Bound<'_, Self>, n: &Bound<'_, PyAny>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let n = int_of(py, n)?;
            let len = g!(slf, entries).len()?.into_py(py).into_bound(py);
            let n = py_max(0i64.into_py(py).into_bound(py), py_min(n, len)?)?;
            if n.eq(0)? {
                return Ok(0i64.into_py(py));
            }
            let first = g!(slf, entries).get_item(n.sub(1)?)?.getattr(intern!(py, "seq"))?;
            slf.borrow_mut().first = first.unbind();
            g!(slf, entries).del_item(slice(py, py.None(), n.clone().unbind())?)?;
            let c = py_max(0i64.into_py(py).into_bound(py), g!(slf, cursor).sub(&n)?)?;
            slf.borrow_mut().cursor = c.unbind();
            let mt = g!(slf, morph_target);
            if !mt.is_none() {
                let mt = mt.sub(&n)?;
                slf.borrow_mut().morph_target = if mt.ge(0)? { mt.unbind() } else { py.None() };
            }
            Ok(n.unbind())
        })
    }

    fn delete_past(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            Ok(slf.call_method1(intern!(slf.py(), "drop_oldest"), (g!(slf, cursor),))?.unbind())
        })
    }

    fn reset(slf: &Bound<'_, Self>) -> PyResult<()> {
        guard(|| {
            let py = slf.py();
            let mut m = slf.borrow_mut();
            m.entries = PyList::empty_bound(py).into_any().unbind();
            m.cursor = 0i64.into_py(py);
            m.morph_target = py.None();
            m.sums = PyDict::new_bound(py).into_any().unbind();
            m.loose = PySet::empty_bound(py)?.into_any().unbind();
            Ok(())
        })
    }

    fn positions_of(slf: &Bound<'_, Self>, target: &Bound<'_, PyAny>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let out = PyList::empty_bound(py);
            for (i, e) in g!(slf, entries).iter()?.enumerate() {
                if e?.getattr(intern!(py, "target"))?.eq(target)? {
                    out.append(i)?;
                }
            }
            Ok(out.into_any().unbind())
        })
    }

    fn _id(slf: &Bound<'_, Self>, pos: &Bound<'_, PyAny>) -> PyResult<PyObject> {
        guard(|| Ok(Self::id_of(slf, pos)?.unbind()))
    }

    /// `st` and the mesh both hold target's data as recorded at the cursor: remember what that looks like.
    fn note(slf: &Bound<'_, Self>, target: &Bound<'_, PyAny>, st: &Bound<'_, MeshState>) -> PyResult<()> {
        guard(|| {
            let (py, cur) = (slf.py(), g!(slf, cursor));
            let seen = g!(slf, sums).call_method1(intern!(py, "setdefault"), (target, PyDict::new_bound(py)))?;
            seen.set_item(Self::id_of(slf, &cur)?, MeshState::sums_now(st)?)?;
            st.borrow_mut().at = Self::mark(slf, &cur)?.unbind();
            g!(slf, loose).call_method1(intern!(py, "discard"), (target,))?;
            Ok(())
        })
    }

    /// The position nearest the cursor whose recorded data `st` holds, or None.
    fn find(slf: &Bound<'_, Self>, target: &Bound<'_, PyAny>, st: &Bound<'_, MeshState>) -> PyResult<Option<usize>> {
        guard(|| {
            let py = slf.py();
            let seen = g!(slf, sums).call_method1(intern!(py, "get"), (target,))?;
            if seen.is_none() {
                return Ok(None);
            }
            let (cur, now) = (g!(slf, cursor).extract::<usize>()?, MeshState::sums_now(st)?);
            let mut ps: Vec<usize> = (0..=g!(slf, entries).len()?).collect();
            ps.sort_by_key(|p| p.abs_diff(cur));
            for p in ps {
                let id = Self::id_of(slf, &p.into_py(py).into_bound(py))?;
                let s = seen.call_method1(intern!(py, "get"), (id,))?;
                if s.is_truthy()? && holds(&s, &now)? {
                    return Ok(Some(p));
                }
            }
            Ok(None)
        })
    }

    /// The one check before differences are applied (#446): is `st` the data of the cursor's position? If it isn't,
    /// that data is made again in `st`, from the nearest position whose whole data is at hand (`st` itself when it is
    /// another position's, or a step's snapshot), and target is loose. WrongBase, with `st` as it was, if it can't be.
    /// A position never seen in this session is trusted, unless a jump that raised left `st` part of the way.
    fn check(slf: &Bound<'_, Self>, target: &Bound<'_, PyAny>, st: &Bound<'_, MeshState>) -> PyResult<()> {
        guard(|| {
            let (py, cursor) = (slf.py(), g!(slf, cursor));
            let mark = Self::mark(slf, &cursor)?;
            if g!(st, at).eq(&mark)? {
                return Ok(());
            }
            let seen = g!(slf, sums).call_method1(intern!(py, "get"), (target,))?;
            if seen.is_none() {
                return Ok(());
            }
            let want = seen.call_method1(intern!(py, "get"), (Self::id_of(slf, &cursor)?,))?;
            let half = g!(st, at).eq(Self::half_mark(slf, &cursor)?)?;
            if want.is_none() {
                return if half { Err(crate::WrongBase::new_err(NO_BASE)) } else { Ok(()) };
            }
            if holds(&want, &MeshState::sums_now(st)?)? {
                st.borrow_mut().at = mark.unbind();
                return Ok(());
            }
            let cur = cursor.extract::<usize>()?;
            let mut starts: Vec<(usize, usize, Option<&str>)> = Vec::new();
            if let Some(p) = Self::find(slf, target, st)? {
                starts.push((p.abs_diff(cur), p, None));
            }
            for (i, e) in g!(slf, entries).iter()?.enumerate() {
                let e = e?;
                if e.getattr(intern!(py, "target"))?.eq(target)? && kind_is(&e, &["TOPO"])? {
                    starts.push((i.abs_diff(cur), i, Some("before")));
                    starts.push(((i + 1).abs_diff(cur), i, Some("after")));
                }
            }
            starts.sort_by_key(|s| s.0);
            for (_, p, side) in starts {
                let tmp = match Self::remake(slf, target, st, &want, p, side) {
                    Ok(Some(tmp)) => tmp,
                    Ok(None) => continue,
                    Err(e) if e.is_instance_of::<PyException>(py) => continue,    // a damaged step on this way
                    Err(e) => return Err(e),
                };
                let snap = eng(py)?.getattr(intern!(py, "Snapshot"))?.call1((g!(tmp, counts), MeshState::get_arrays(&tmp)?))?;
                MeshState::set_snapshot(st, &snap)?;
                st.borrow_mut().at = mark.unbind();
                if !half {
                    g!(slf, loose).call_method1(intern!(py, "add"), (target,))?;
                }
                return Ok(());
            }
            Err(crate::WrongBase::new_err(NO_BASE))
        })
    }

    /// `final` false: a move of a drag, whose position isn't remembered (that hashes what changed).
    #[pyo3(signature = (pos, states, join_hook=None, r#final=true))]
    fn goto(slf: &Bound<'_, Self>, pos: &Bound<'_, PyAny>, states: &Bound<'_, PyAny>,
            join_hook: Option<&Bound<'_, PyAny>>, r#final: bool) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            // An exact History's reach called directly and its list of entries indexed in Rust; a subclass (which may
            // override reach) and other values as the Python did (#141: the generic calls cost a one-step jump 2 us)
            let (lo, hi) = if slf.as_any().is_exact_instance_of::<History>() {
                let (lo, hi) = Self::reach(slf)?;
                (lo.into_bound(py), hi.into_bound(py))
            } else {
                unpack2(py, &slf.call_method0(intern!(py, "reach"))?)?
            };
            let pos = if pos.is_exact_instance_of::<PyLong>() { pos.clone() } else { int_of(py, pos)? };
            let pos = py_max(lo, py_min(pos, hi)?)?;
            let changed = PyDict::new_bound(py);
            let cur = g!(slf, cursor);
            if pos.ne(&cur)? {
                let forward = pos.gt(&cur)?;
                let all = g!(slf, entries);
                let fast = match all.downcast_exact::<PyList>() {
                    Ok(l) if cur.is_exact_instance_of::<PyLong>() && pos.is_exact_instance_of::<PyLong>() => {
                        match (cur.extract::<usize>(), pos.extract::<usize>()) {
                            (Ok(c), Ok(p)) => Some((l, c, p)),
                            _ => None,     // negative or huge: Python's indexing
                        }
                    }
                    _ => None,
                };
                let entries = match fast {
                    Some((l, c, p)) => {
                        let order = hindsight_core::history::crossing(c, p); // the core's order (#203)
                        order.into_iter().map(|i| l.get_item(i)).collect::<PyResult<Vec<_>>>()?
                    }
                    None => {
                        let range = builtin(py, intern!(py, "range"))?;
                        let order = if forward {
                            range.call1((&cur, &pos))?
                        } else {
                            range.call1((cur.sub(1)?, pos.sub(1)?, -1))?
                        };
                        order.iter()?.map(|i| all.get_item(i?)).collect::<PyResult<Vec<_>>>()?
                    }
                };
                let checked = PySet::empty_bound(py)?;
                for e in &entries {              // every base first: a refusal comes before anything is written
                    let t = e.getattr(intern!(py, "target"))?;
                    if checked.contains(&t)? || !states.contains(&t)? || !kind_is(e, &["DELTA"])? {
                        continue;
                    }
                    if let Ok(st) = states.get_item(&t)?.downcast::<MeshState>() {
                        Self::check(slf, &t, st)?;
                    }
                    checked.add(t)?;
                }
                Self::mark_loose(slf, states, &changed)?;
                let run = eng(py)?.getattr(intern!(py, "apply_steps"))?;
                let none = py.None().into_bound(py);
                let mut done = 0;
                let hook = join_hook.unwrap_or(&none);
                if let Err(err) = cross_runs(py, &run, &entries, forward, states, hook, &changed, &mut done) {
                    // The steps crossed are taken back: the states are the cursor's data again, whole. Where that can't
                    // be done the bases were still right and nothing is written, so the meshes are (a join's hook may write)
                    let half = Self::half_mark(slf, &cur)?.unbind();
                    let mut joins = false;
                    for e in entries.iter().take(done.saturating_add(1)) {
                        joins |= kind_is(e, &["JOIN"])?;
                    }
                    if !joins && done < entries.len() {
                        let back: Vec<_> = entries[..done].iter().rev().cloned().collect();
                        if cross_runs(py, &run, &back, !forward, states, &none, &PyDict::new_bound(py), &mut 0).is_ok() {
                            return Err(err);
                        }
                    }
                    for t in checked.iter() {
                        if let Ok(st) = states.get_item(&t)?.downcast::<MeshState>() {
                            if !joins && g!(st, at).is_none() {
                                st.borrow_mut().at = half.clone_ref(py);
                            }
                        }
                    }
                    return Err(err);
                }
            } else {
                Self::mark_loose(slf, states, &changed)?;
            }
            slf.borrow_mut().cursor = pos.clone().unbind();
            let mark = Self::mark(slf, &pos)?;
            for t in changed.keys() {
                g!(slf, loose).call_method1(intern!(py, "discard"), (&t,))?;
                if states.contains(&t)? {
                    if let Ok(st) = states.get_item(&t)?.downcast::<MeshState>() {
                        st.borrow_mut().at = mark.clone().unbind();
                        // a position seen before keeps its checksums: crossing recorded steps gives the same data
                        let seen = g!(slf, sums).call_method1(intern!(py, "get"), (&t,))?;
                        if r#final && (seen.is_none() || !seen.contains(mark.get_item(1)?)?) {
                            Self::note(slf, &t, st)?;
                        }
                    }
                }
            }
            Ok(changed.into_any().unbind())
        })
    }

    /// A copy (copy.deepcopy, pickle): rebuilt by the constructor, then each attribute set from the state, as the
    /// reference's __dict__ is.
    fn __reduce__(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let state = PyDict::new_bound(py);
            if let Ok(d) = slf.getattr(intern!(py, "__dict__")) {
                state.update(d.downcast::<PyDict>()?.as_mapping())?;
            }
            for name in HS {
                state.set_item(name, slf.getattr(*name)?)?;
            }
            Ok((slf.get_type(), (g!(slf, uid),), state).into_py(py))
        })
    }

    fn __setstate__(slf: &Bound<'_, Self>, state: &Bound<'_, PyDict>) -> PyResult<()> {
        guard(|| {
            for (k, v) in state.iter() {
                slf.setattr(k.downcast_into::<PyString>()?, v)?;
            }
            Ok(())
        })
    }

    fn __traverse__(&self, v: PyVisit<'_>) -> Result<(), PyTraverseError> {
        for f in [&self.uid, &self.members, &self.entries, &self.cursor, &self.enabled, &self.morph_target,
                  &self.unknown, &self.recovered_cursor, &self.sums, &self.loose, &self.first] {
            v.call(f)?;
        }
        Ok(())
    }

    fn __clear__(&mut self) {
        Python::with_gil(|py| {
            for f in [&mut self.uid, &mut self.members, &mut self.entries, &mut self.cursor, &mut self.enabled,
                      &mut self.morph_target, &mut self.unknown, &mut self.recovered_cursor, &mut self.sums,
                      &mut self.loose, &mut self.first] {
                *f = py.None();
            }
        })
    }
}

/// `tuple((h.uid, h.cursor, len(h.entries), tuple(h.members)) for h in histories.values())` in one call: runtime's
/// _scrub_key builds it up to three times per redraw, and four getters per history cost 19 us a key at 50 objects
/// (#141). A History's own fields are read directly; a subclass (which may override them) through getattr.
#[pyfunction]
fn histories_key<'py>(histories: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let py = histories.py();
        let tuple = |o: &Bound<'py, PyAny>| -> PyResult<Bound<'py, PyAny>> {
            match o.downcast_exact::<PyList>() {
                Ok(l) => Ok(l.to_tuple().into_any()),
                Err(_) => py.get_type_bound::<PyTuple>().call1((o,)),
            }
        };
        let mut out = Vec::new();
        for h in histories.call_method0(intern!(py, "values"))?.iter()? {
            let h = h?;
            let t = match h.downcast_exact::<History>() {
                Ok(c) => {  // fields cloned out before len and tuple, which may run Python that sets them
                    let (uid, cursor, entries) = {
                        let b = c.borrow();
                        (b.uid.bind(py).clone(), b.cursor.bind(py).clone(), b.entries.bind(py).clone())
                    };
                    let n = entries.len()?.into_py(py).into_bound(py);
                    let members = c.borrow().members.bind(py).clone();
                    [uid, cursor, n, tuple(&members)?]
                }
                Err(_) => {  // in the generator's order: uid, cursor, len(entries), tuple(members)
                    let (uid, cursor) = (h.getattr(intern!(py, "uid"))?, h.getattr(intern!(py, "cursor"))?);
                    let n = h.getattr(intern!(py, "entries"))?.len()?.into_py(py).into_bound(py);
                    [uid, cursor, n, tuple(&h.getattr(intern!(py, "members"))?)?]
                }
            };
            out.push(PyTuple::new_bound(py, t));
        }
        Ok(PyTuple::new_bound(py, out))
    })
}

/// `(h.cursor, len(h.entries), h.morph_target)` in one call: runtime.scrub_info's object-mode answer, three per redraw
/// (#141). A History's own fields are read directly; a subclass (which may override them) through getattr, in that order.
#[pyfunction]
fn scrub_fields<'py>(h: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let py = h.py();
        let n = |entries: Bound<'py, PyAny>| entries.len().map(|n| n.into_py(py).into_bound(py));
        let t = match h.downcast_exact::<History>() {
            Ok(c) => {  // cursor and entries cloned out before len, which may run Python that sets them
                let (cursor, entries) = {
                    let b = c.borrow();
                    (b.cursor.bind(py).clone(), b.entries.bind(py).clone())
                };
                let n = n(entries)?;
                [cursor, n, c.borrow().morph_target.bind(py).clone()]
            }
            Err(_) => {
                let cursor = h.getattr(intern!(py, "cursor"))?;
                let n = n(h.getattr(intern!(py, "entries"))?)?;
                [cursor, n, h.getattr(intern!(py, "morph_target"))?]
            }
        };
        Ok(PyTuple::new_bound(py, t))
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(histories_key, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_fields, m)?)?;
    m.add_class::<MeshState>()?;
    m.add_class::<History>()?;
    m.add("WrongBase", m.py().get_type_bound::<crate::WrongBase>())?;
    for name in ["MeshState", "History"] {
        m.getattr(name)?.setattr("__module__", "hindsight_native")?;
    }
    m.add_function(wrap_pyfunction!(history_setup, m)?)?;
    Ok(())
}
