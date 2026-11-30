//! The registry and the reading of formats 1 to 4 (#134, 24.6): `Registry` (the histories by uid, which history each
//! object uses, the step counter and the file's settings) and `new_uid`; `registry_from_bytes` (a history blob or a
//! history file read in slices, `FileBytes`), with `settings_from_doc`, `registry_entry`, `put_history` and
//! `clamp_hist` (format 5, persist5.rs, and the journal replay, replay.rs, call them too); the history folder: `sidecar_dir`,
//! `sidecar_file`, `load_sidecar`, `set_aside`, `sidecar_missing`. The Python they replace is
//! tests/reference/registry.py and tests/reference/format4_reader.py. The settings, metas and histories stay Python
//! objects; every function does what the Python did, in the same order, through the same Python operations, so results
//! and exceptions are the reference's. The steps' bytes are cut out, checked and made into entries here.
use std::sync::Mutex;

use pyo3::exceptions::{PyAttributeError, PyException, PyMemoryError, PyTypeError, PyUnicodeDecodeError, PyValueError};
use pyo3::ffi;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyBool, PyBytes, PyDict, PyList, PyLong, PyModule, PySet, PySlice, PyString, PyTuple};
use pyo3::{PyTraverseError, PyVisit};

use crate::history::History;
use crate::types::Entry;
use crate::{guard, Buf};

const REG_MAGIC: &[u8] = b"HSR1";
const TRAILER: &[u8] = b"HSRT";
const FORMAT_VERSION: u32 = 4;
const HSR_NAME: &str = "history.hsr";
const LIST_MAX: usize = isize::MAX as usize / std::mem::size_of::<usize>();  // PY_SSIZE_T_MAX / sizeof(PyObject *)

// persist.py's NewerFormatError, given again after a reload of the add-on (its handlers catch the new class)
static NEWER: Mutex<Option<PyObject>> = Mutex::new(None);
// hindsight/core/registry.py: create names histories with its new_uid, looked up at the call (tests set it)
static MODULE: Mutex<Option<PyObject>> = Mutex::new(None);

static MODS: [GILOnceCell<Py<PyModule>>; 5] = [GILOnceCell::new(), GILOnceCell::new(), GILOnceCell::new(),
                                               GILOnceCell::new(), GILOnceCell::new()];
const NAMES: [&str; 5] = ["builtins", "os.path", "os", "time", "json"];
const BUILTINS: usize = 0;
const OSPATH: usize = 1;
const OS: usize = 2;
const TIME: usize = 3;
const JSON: usize = 4;

fn module(py: Python<'_>, k: usize) -> PyResult<&Bound<'_, PyModule>> {
    Ok(MODS[k].get_or_try_init(py, || py.import_bound(NAMES[k]).map(Bound::unbind))?.bind(py))
}

fn call<'py>(py: Python<'py>, k: usize, name: &Bound<'py, PyString>, args: impl IntoPy<Py<PyTuple>>)
             -> PyResult<Bound<'py, PyAny>> {
    module(py, k)?.getattr(name)?.call1(args)
}

pub(crate) fn int_of<'py>(py: Python<'py>, v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    if v.is_exact_instance_of::<PyLong>() {
        return Ok(v.clone());           // int(x) of an int is x itself
    }
    py.get_type_bound::<PyLong>().call1((v,))
}

fn bool_of<'py>(py: Python<'py>, v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(PyBool::new_bound(py, v.is_truthy()?).to_owned().into_any())
}

fn get<'py>(py: Python<'py>, d: &Bound<'py, PyAny>, key: &Bound<'py, PyString>, default: impl ToPyObject)
            -> PyResult<Bound<'py, PyAny>> {
    d.call_method1(intern!(py, "get"), (key, default.to_object(py)))
}

/// registry_setup(NewerFormatError): the class persist.py raises for a format from the future.
#[pyfunction]
fn registry_setup(newer: PyObject) -> PyResult<()> {
    guard(|| {
        *NEWER.lock().unwrap_or_else(|e| e.into_inner()) = Some(newer);
        Ok(())
    })
}

/// registry_module(module): the module whose new_uid Registry.create calls (hindsight/core/registry.py).
#[pyfunction]
fn registry_module(module: PyObject) -> PyResult<()> {
    guard(|| {
        *MODULE.lock().unwrap_or_else(|e| e.into_inner()) = Some(module);
        Ok(())
    })
}

fn newer_error(py: Python<'_>, found: &Bound<'_, PyAny>) -> PyErr {
    let cls = NEWER.lock().unwrap_or_else(|e| e.into_inner()).as_ref().map(|c| c.clone_ref(py));
    match cls {
        Some(c) => match c.bind(py).call1((found,)) {
            Ok(e) => PyErr::from_value_bound(e),
            Err(e) => e,
        },
        None => PyTypeError::new_err("hindsight_native: registry_setup was not called"),
    }
}

/// new_uid() -> str: uuid.uuid4().hex[:16].
#[pyfunction]
fn new_uid(py: Python<'_>) -> PyResult<Bound<'_, PyAny>> {
    guard(|| {
        let u = py.import_bound(intern!(py, "uuid"))?.call_method0(intern!(py, "uuid4"))?;
        u.getattr(intern!(py, "hex"))?.get_item(PySlice::new_bound(py, 0, 16, 1))
    })
}

// --------------------------------------------------------------------------- Registry
const RS: &[&str] = &["histories", "by_object", "next_seq", "use_global", "preserve_modes", "disabled", "everything",
                      "file_default", "everything_chosen", "unnamed_on", "named_off", "load_report", "saved", "parts"];

/// Registry of all histories in the open file. No `dict`: pyo3 0.22's GC traverse would not see it.
#[pyclass(name = "Registry", weakref, subclass)]
pub struct Registry {
    #[pyo3(get, set)] histories: PyObject,          // history uid -> History
    #[pyo3(get, set)] by_object: PyObject,          // object uid -> history uid
    #[pyo3(get, set)] next_seq: PyObject,
    #[pyo3(get, set)] use_global: PyObject,
    #[pyo3(get, set)] preserve_modes: PyObject,
    #[pyo3(get, set)] disabled: PyObject,           // object uids with "Reset and Turn Off" applied
    #[pyo3(get, set)] everything: PyObject,         // datablock uids with "Record everything" on (data adapters)
    #[pyo3(get, set)] file_default: PyObject,       // everything was switched on by default at load, untouched (#10)
    #[pyo3(get, set)] everything_chosen: PyObject,  // Record everything was switched on or off here: no default (#61)
    #[pyo3(get, set)] unnamed_on: PyObject,         // #104, crash journal: on/off for objects whose ids the crash lost
    #[pyo3(get, set)] named_off: PyObject,          // #104, crash journal: ids it switched off last
    #[pyo3(get, set)] load_report: PyObject,        // set by registry_from_bytes
    #[pyo3(get, set)] saved: PyObject,              // uid -> {"mesh": fingerprint, "values": [...]} as last saved (D46)
    #[pyo3(get, set)] parts: PyObject,              // history uid -> its step parts as last saved or read (#65)
    save_id: Option<PyObject>,                      // set by settings_from_doc and persistence.py; None: not set
    replay_report: Option<PyObject>,                // set by core/persist.py's journal replay; None: not set
}

impl Registry {
    fn fresh(py: Python<'_>) -> PyResult<Self> {
        let dict = || PyDict::new_bound(py).into_any().unbind();
        let set = || PySet::empty_bound(py).map(|s| s.into_any().unbind());
        Ok(Registry {
            histories: dict(), by_object: dict(), next_seq: 1.into_py(py), use_global: false.into_py(py),
            preserve_modes: true.into_py(py), disabled: set()?, everything: set()?, file_default: false.into_py(py),
            everything_chosen: false.into_py(py), unnamed_on: py.None(), named_off: set()?, load_report: py.None(),
            saved: dict(), parts: dict(), save_id: None, replay_report: None,
        })
    }

    fn fields(&mut self) -> [&mut PyObject; 14] {
        [&mut self.histories, &mut self.by_object, &mut self.next_seq, &mut self.use_global, &mut self.preserve_modes,
         &mut self.disabled, &mut self.everything, &mut self.file_default, &mut self.everything_chosen,
         &mut self.unnamed_on, &mut self.named_off, &mut self.load_report, &mut self.saved, &mut self.parts]
    }
}

macro_rules! g { ($s:expr, $f:ident) => {{ let o = $s.borrow().$f.clone_ref($s.py()); o.into_bound($s.py()) }} }

#[pymethods]
impl Registry {
    #[new]
    fn new(py: Python<'_>) -> PyResult<Self> {
        guard(|| {
            Registry::fresh(py)
        })
    }

    fn new_seq<'py>(slf: &Bound<'py, Self>) -> PyResult<Bound<'py, PyAny>> {
        guard(|| {
            let py = slf.py();
            let s = g!(slf, next_seq);
            let one: PyObject = 1.into_py(py);
            // SAFETY: both are live objects and the GIL is held; `s += 1` as the Python did
            let n = unsafe { Bound::from_owned_ptr_or_err(py, ffi::PyNumber_InPlaceAdd(s.as_ptr(), one.as_ptr())) }?;
            slf.borrow_mut().next_seq = n.unbind();
            Ok(s)
        })
    }

    fn history_for<'py>(slf: &Bound<'py, Self>, obj_uid: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        guard(|| {
            let py = slf.py();
            // d.get(k); an exact dict and str read directly (#141: 3 to 4 calls a redraw), a subclass's get still called
            let get = |d: Bound<'py, PyAny>, k: &Bound<'py, PyAny>| match d.downcast_exact::<PyDict>() {
                Ok(dd) if k.is_exact_instance_of::<PyString>() => {
                    Ok(dd.get_item(k)?.unwrap_or_else(|| py.None().into_bound(py)))
                }
                _ => d.call_method1(intern!(py, "get"), (k,)),
            };
            let hid = get(g!(slf, by_object), obj_uid)?;
            if hid.is_truthy()? {
                get(g!(slf, histories), &hid)
            } else {
                Ok(py.None().into_bound(py))
            }
        })
    }

    fn create<'py>(slf: &Bound<'py, Self>, obj_uid: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        guard(|| {
            let py = slf.py();
            let h = slf.call_method1(intern!(py, "history_for"), (obj_uid,))?;
            if !h.is_none() {
                return Ok(h);
            }
            let module = MODULE.lock().unwrap_or_else(|e| e.into_inner()).as_ref().map(|m| m.clone_ref(py));
            let uid = match module {
                Some(m) => m.bind(py).getattr(intern!(py, "new_uid"))?.call0()?,
                None => new_uid(py)?,
            };
            let h = py.get_type_bound::<History>().call1((uid, PyList::new_bound(py, [obj_uid])))?;
            g!(slf, histories).set_item(h.getattr(intern!(py, "uid"))?, &h)?;
            g!(slf, by_object).set_item(obj_uid, h.getattr(intern!(py, "uid"))?)?;
            Ok(h)
        })
    }

    /// Make obj_uid share history h (join / merged timelines).
    fn attach(slf: &Bound<'_, Self>, obj_uid: &Bound<'_, PyAny>, h: &Bound<'_, PyAny>) -> PyResult<()> {
        guard(|| {
            let py = slf.py();
            g!(slf, by_object).set_item(obj_uid, h.getattr(intern!(py, "uid"))?)?;
            if !h.getattr(intern!(py, "members"))?.contains(obj_uid)? {
                h.getattr(intern!(py, "members"))?.call_method1(intern!(py, "append"), (obj_uid,))?;
            }
            g!(slf, histories).set_item(h.getattr(intern!(py, "uid"))?, h)
        })
    }

    fn remove_object(slf: &Bound<'_, Self>, obj_uid: &Bound<'_, PyAny>) -> PyResult<()> {
        guard(|| {
            let py = slf.py();
            let hid = g!(slf, by_object).call_method1(intern!(py, "pop"), (obj_uid, py.None()))?;
            if hid.is_none() {
                return Ok(());
            }
            let h = g!(slf, histories).call_method1(intern!(py, "get"), (&hid,))?;
            if h.is_none() {
                return Ok(());
            }
            let members = intern!(py, "members");
            if h.getattr(members)?.contains(obj_uid)? {
                h.getattr(members)?.call_method1(intern!(py, "remove"), (obj_uid,))?;
            }
            if !h.getattr(members)?.is_truthy()? {
                g!(slf, histories).call_method1(intern!(py, "pop"), (hid, py.None()))?;
            }
            Ok(())
        })
    }

    fn all<'py>(slf: &Bound<'py, Self>) -> PyResult<Bound<'py, PyAny>> {
        guard(|| {
            let py = slf.py();
            py.get_type_bound::<PyList>().call1((g!(slf, histories).call_method0(intern!(py, "values"))?,))
        })
    }

    fn clear(slf: &Bound<'_, Self>) -> PyResult<()> {
        guard(|| {
            let mut fresh = Registry::fresh(slf.py())?;
            let mut r = slf.borrow_mut();
            // the reference's clear() runs __init__, which leaves the attributes it doesn't set
            (fresh.save_id, fresh.replay_report) = (r.save_id.take(), r.replay_report.take());
            *r = fresh;
            Ok(())
        })
    }

    /// save_id: which save the history goes with; an AttributeError until set, as the reference's attribute.
    #[getter]
    fn get_save_id(&self, py: Python<'_>) -> PyResult<PyObject> {
        guard(|| {
            unset_or(py, &self.save_id, "save_id")
        })
    }

    #[setter]
    fn set_save_id(&mut self, v: PyObject) -> PyResult<()> {
        guard(|| {
            self.save_id = Some(v);
            Ok(())
        })
    }

    /// replay_report: {"stopped": {history uid: steps left out}} of the last journal replay; set as save_id is.
    #[getter]
    fn get_replay_report(&self, py: Python<'_>) -> PyResult<PyObject> {
        guard(|| {
            unset_or(py, &self.replay_report, "replay_report")
        })
    }

    #[setter]
    fn set_replay_report(&mut self, v: PyObject) -> PyResult<()> {
        guard(|| {
            self.replay_report = Some(v);
            Ok(())
        })
    }

    /// A copy (copy.deepcopy, pickle): made empty, then each attribute set from the state, as the reference's
    /// __dict__ is.
    fn __reduce__(slf: &Bound<'_, Self>) -> PyResult<PyObject> {
        guard(|| {
            let py = slf.py();
            let state = PyDict::new_bound(py);
            if let Ok(d) = slf.getattr(intern!(py, "__dict__")) {      // a Python subclass's own attributes
                state.update(d.downcast::<PyDict>()?.as_mapping())?;
            }
            for name in RS {
                state.set_item(name, slf.getattr(*name)?)?;
            }
            let r = slf.borrow();
            for (name, v) in [("save_id", &r.save_id), ("replay_report", &r.replay_report)] {
                if let Some(v) = v {
                    state.set_item(name, v)?;
                }
            }
            Ok((slf.get_type(), PyTuple::empty_bound(py), state).into_py(py))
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
        for f in [&self.histories, &self.by_object, &self.next_seq, &self.use_global, &self.preserve_modes,
                  &self.disabled, &self.everything, &self.file_default, &self.everything_chosen, &self.unnamed_on,
                  &self.named_off, &self.load_report, &self.saved, &self.parts] {
            v.call(f)?;
        }
        for s in [&self.save_id, &self.replay_report].into_iter().flatten() {
            v.call(s)?;
        }
        Ok(())
    }

    fn __clear__(&mut self) {
        Python::with_gil(|py| {
            for f in self.fields() {
                *f = py.None();
            }
        });
        (self.save_id, self.replay_report) = (None, None);
    }
}

/// An attribute the reference sets only sometimes: its value, or the AttributeError of one never set.
fn unset_or(py: Python<'_>, v: &Option<PyObject>, name: &str) -> PyResult<PyObject> {
    v.as_ref().map(|v| v.clone_ref(py))
        .ok_or_else(|| PyAttributeError::new_err(format!("'Registry' object has no attribute '{name}'")))
}

// --------------------------------------------------------------------------- reading formats 1 to 4
/// A history file read in slices (each slice is read when asked for), so loading holds each step once instead of
/// the whole file plus every step. registry_from_bytes reads it; nothing else does (no __getitem__).
#[pyclass(name = "_FileBytes")]
pub struct FileBytes {
    fh: PyObject,
    n: usize,
    pos: Option<usize>,               // where the file is now (steps are read in order: no seeks)
}

#[pymethods]
impl FileBytes {
    #[new]
    fn new(py: Python<'_>, fh: &Bound<'_, PyAny>) -> PyResult<Self> {
        guard(|| {
            let st = call(py, OS, intern!(py, "fstat"), (fh.call_method0(intern!(py, "fileno"))?,))?;
            let n = st.getattr(intern!(py, "st_size"))?.extract()?;
            Ok(FileBytes { fh: fh.clone().unbind(), n, pos: None })
        })
    }

    fn __len__(&self) -> PyResult<usize> {
        guard(|| Ok({
            self.n
        }))
    }

    fn __traverse__(&self, v: PyVisit<'_>) -> Result<(), PyTraverseError> {
        v.call(&self.fh)
    }

    fn __clear__(&mut self) {
        Python::with_gil(|py| self.fh = py.None())
    }
}

/// What registry_from_bytes reads: a contiguous buffer (held for the call) or a history file.
enum Src<'py> {
    Mem(Buf),
    File(Bound<'py, FileBytes>),
}

impl<'py> Src<'py> {
    fn open(py: Python<'py>, b: &Bound<'py, PyAny>) -> PyResult<Self> {
        if let Ok(f) = b.downcast::<FileBytes>() {
            return Ok(Src::File(f.clone()));
        }
        let mv = call(py, BUILTINS, intern!(py, "memoryview"), (b,))?;
        mv.len()?;                              // a 0-dim view: TypeError, as len(mv) raised
        let item: usize = mv.getattr(intern!(py, "itemsize"))?.extract()?;
        let shape: Vec<usize> = mv.getattr(intern!(py, "shape"))?.extract()?;
        if item * shape.iter().skip(1).product::<usize>() != 1 {
            // bytes(mv[:4]) is never 4 bytes long here, so never the magic
            return Err(PyValueError::new_err("not a Hindsight registry blob"));
        }
        if mv.getattr(intern!(py, "c_contiguous"))?.is_truthy()? {
            Ok(Src::Mem(Buf::new(&mv, false)?))
        } else {
            Ok(Src::Mem(Buf::new(&mv.call_method0(intern!(py, "tobytes"))?, false)?))
        }
    }

    fn len(&self) -> usize {
        match self {
            Src::Mem(b) => b.len(),
            Src::File(f) => f.borrow().n,
        }
    }

    /// The bytes start..stop (in range): a copy, or what the file gives there.
    fn get(&self, py: Python<'py>, start: usize, stop: usize) -> PyResult<Bound<'py, PyBytes>> {
        match self {
            Src::Mem(b) => Ok(PyBytes::new_bound(py, &b.bytes()[start..stop])),
            Src::File(f) => {
                let fh = f.borrow().fh.clone_ref(py).into_bound(py);
                if f.borrow().pos != Some(start) {
                    fh.call_method1(intern!(py, "seek"), (start,))?;
                }
                let out = fh.call_method1(intern!(py, "read"), (stop - start,))?;
                let out = out.downcast_into::<PyBytes>()?;
                f.borrow_mut().pos = Some(start + out.as_bytes().len());
                Ok(out)
            }
        }
    }

    fn uint(&self, py: Python<'py>, start: usize, k: usize) -> PyResult<u64> {
        let b = self.get(py, start, start + k)?;
        let s = b.as_bytes();
        if s.len() != k {                   // a file that shrank while read: struct's error, as _U32/_U64 raised
            let fmt = if k == 4 { "<I" } else { "<Q" };
            py.import_bound(intern!(py, "struct"))?.call_method1(intern!(py, "unpack"), (fmt, &b))?;
        }
        Ok(s.iter().rev().fold(0u64, |a, &x| (a << 8) | x as u64))
    }
}

/// registry_from_bytes(b): parse a registry blob (bytes, or a history file through _FileBytes). ValueError if it is
/// not a Hindsight blob at all, NewerFormatError for a format from the future. Damaged or missing steps are dropped
/// (never applied) and reported in ``reg.load_report``.
#[pyfunction]
fn registry_from_bytes<'py>(py: Python<'py>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let mv = Src::open(py, b)?;
        let size = mv.len();
        if size < 8 || mv.get(py, 0, 4)?.as_bytes() != REG_MAGIC {
            return Err(PyValueError::new_err("not a Hindsight registry blob"));
        }
        let jlen = mv.uint(py, 4, 4)? as usize;
        let mut pos = 8 + jlen;
        if pos > size {
            return Err(PyValueError::new_err("truncated Hindsight registry blob (header)"));
        }
        let head = mv.get(py, 8, pos)?;
        let doc = match crate::stepjson::json_loads(py, head.as_any()) {
            Ok(d) => d,
            Err(e) => {
                let jde = module(py, JSON)?.getattr(intern!(py, "JSONDecodeError"))?;
                if !e.is_instance_of::<PyUnicodeDecodeError>(py) && !e.is_instance_bound(py, &jde) {
                    return Err(e);
                }
                let v = PyValueError::new_err(format!("damaged Hindsight registry header: {}", e.value_bound(py).str()?));
                v.set_cause(py, Some(e));
                return Err(v);
            }
        };
        let (format, version) = (intern!(py, "format"), intern!(py, "version"));
        let f = get(py, &doc, format, get(py, &doc, version, 1)?)?;
        let found = int_of(py, &if f.is_truthy()? { f } else { 1i32.to_object(py).into_bound(py) })?;
        if found.gt(FORMAT_VERSION)? {
            return Err(newer_error(py, &found));
        }
        if found.ge(3)? && size >= pos + 8 && mv.get(py, size - 8, size - 4)?.as_bytes() == TRAILER {
            let want = mv.uint(py, size - 4, 4)?;
            let crc = crc32fast::hash(head.as_bytes()) as u64;
            if crc != want {
                return Err(PyValueError::new_err("damaged Hindsight registry header (checksum)"));
            }
        }

        let reg = Bound::new(py, Registry::fresh(py)?)?.into_any();
        let report = settings_from_doc(py, &reg, &doc, &found)?;
        let max_seq = PyList::new_bound(py, [0]);
        let strings = PyDict::new_bound(py);     // per load: label, mode, target and kind values shared between steps
        let mut truncated = false;
        let (uid, members, metas_k, crcs_k, n_k) =
            (intern!(py, "uid"), intern!(py, "members"), intern!(py, "metas"), intern!(py, "crcs"), intern!(py, "n_entries"));
        let history_t = py.get_type_bound::<History>();
        for hd in get(py, &doc, intern!(py, "histories"), PyList::empty_bound(py))?.iter()? {
            let hd = hd?;
            let hid = hd.get_item(uid)?;
            let mem = py.get_type_bound::<PyList>().call1((get(py, &hd, members, PyList::empty_bound(py))?,))?;
            let h = history_t.call1((hid, mem))?;
            let metas = get(py, &hd, metas_k, PyList::empty_bound(py))?;
            let crcs = hd.call_method1(intern!(py, "get"), (crcs_k,))?;
            let want = int_of(py, &get(py, &hd, n_k, 0)?)?;
            // range(want): a negative count is no steps; past the most a Python list holds, the Python's list of
            // steps fails with MemoryError whatever the memory
            let want: usize = if want.lt(0)? { 0 } else { want.extract().ok().filter(|&w| w <= LIST_MAX)
                .ok_or_else(|| PyMemoryError::new_err(()))? };
            let slots = PyList::empty_bound(py);   // per stored step: its Entry, or None when damaged
            let mut missing = 0;                   // the steps after them, all missing: counted, never listed
            for i in 0..want {
                if truncated || pos + 8 > size {
                    truncated = true;
                    missing = want - i;
                    break;
                }
                let n = mv.uint(py, pos, 8)?;
                pos += 8;
                if n > (size - pos) as u64 {
                    truncated = true;
                    missing = want - i;
                    break;
                }
                let blob = mv.get(py, pos, pos + n as usize)?;
                pos += n as usize;
                let crc = crc32fast::hash(blob.as_bytes());
                if !crcs.is_none() && i < crcs.len()? {
                    let c = int_of(py, &crcs.get_item(i)?)?;
                    if c.extract::<u64>().map_or(true, |c| c != crc as u64) {
                        slots.append(py.None())?;
                        continue;
                    }
                }
                let meta = if i < metas.len()? { metas.get_item(i)? } else { py.None().into_bound(py) };
                slots.append(entry(py, blob.as_any(), meta, crc.into_py(py).bind(py), &strings, max_seq.as_any(), None)?)?;
            }
            put_history(py, &reg, &h, &hd, slots.as_any(), missing, &report)?;
        }
        let next_seq = intern!(py, "next_seq");
        let top = max_seq.get_item(0)?;
        if reg.getattr(next_seq)?.le(&top)? {
            reg.setattr(next_seq, top.add(1)?)?;
        }
        reg.setattr(intern!(py, "load_report"), report)?;
        Ok(reg)
    })
}

/// settings_from_doc(reg, doc, found) -> dict: the registry's settings from a saved header (format 1 to 5); the load
/// report to fill in.
#[pyfunction]
#[pyo3(name = "settings_from_doc")]
fn settings_from_doc_py<'py>(py: Python<'py>, reg: &Bound<'py, PyAny>, doc: &Bound<'py, PyAny>,
                             found: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| settings_from_doc(py, reg, doc, found))
}

fn settings_from_doc<'py>(py: Python<'py>, reg: &Bound<'py, PyAny>, doc: &Bound<'py, PyAny>,
                          found: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let report = PyDict::new_bound(py);
    report.set_item(intern!(py, "format"), found)?;
    report.set_item(intern!(py, "writer"), get(py, doc, intern!(py, "writer"), "Hindsight 1.0.0-beta.1 or older")?)?;
    report.set_item(intern!(py, "migrated"), found.lt(FORMAT_VERSION)?)?;
    report.set_item(intern!(py, "damaged"), PyList::empty_bound(py))?;
    reg.setattr(intern!(py, "next_seq"), int_of(py, &get(py, doc, intern!(py, "next_seq"), 1)?)?)?;
    reg.setattr(intern!(py, "use_global"), bool_of(py, &get(py, doc, intern!(py, "use_global"), false)?)?)?;
    reg.setattr(intern!(py, "preserve_modes"), bool_of(py, &get(py, doc, intern!(py, "preserve_modes"), true)?)?)?;
    let by = get(py, doc, intern!(py, "by_object"), PyDict::new_bound(py))?;
    reg.setattr(intern!(py, "by_object"), py.get_type_bound::<PyDict>().call1((by,))?)?;
    let saved = doc.call_method1(intern!(py, "get"), (intern!(py, "saved"),))?;
    let saved = if saved.is_instance_of::<PyDict>() {
        py.get_type_bound::<PyDict>().call1((saved,))?
    } else {
        PyDict::new_bound(py).into_any()
    };
    reg.setattr(intern!(py, "saved"), saved)?;
    let sid = doc.call_method1(intern!(py, "get"), (intern!(py, "save_id"),))?;
    reg.setattr(intern!(py, "save_id"), if sid.is_truthy()? { sid.str()?.into_any() } else { py.None().into_bound(py) })?;
    for k in [intern!(py, "disabled"), intern!(py, "everything")] {
        if reg.hasattr(k)? {
            reg.setattr(k, py.get_type_bound::<PySet>().call1((get(py, doc, k, PyList::empty_bound(py))?,))?)?;
        }
    }
    reg.setattr(intern!(py, "everything_chosen"), bool_of(py, &get(py, doc, intern!(py, "everything_chosen"), false)?)?)?;
    Ok(report.into_any())
}

/// registry_entry(blob, meta, crc, strings, max_seq, lost=None): a saved step as an Entry, or None when it has no
/// meta and its own bytes can't give one; a step in an unknown encoding gets the meta `lost()` gives instead, when
/// there is a `lost`.
#[pyfunction]
#[pyo3(name = "registry_entry", signature = (blob, meta, crc, strings, max_seq, lost=None))]
fn entry_py<'py>(py: Python<'py>, blob: &Bound<'py, PyAny>, meta: Bound<'py, PyAny>, crc: &Bound<'py, PyAny>,
                 strings: &Bound<'py, PyAny>, max_seq: &Bound<'py, PyAny>, lost: Option<&Bound<'py, PyAny>>)
                 -> PyResult<Bound<'py, PyAny>> {
    guard(|| entry(py, blob, meta, crc, strings, max_seq, lost))
}

fn entry<'py>(py: Python<'py>, blob: &Bound<'py, PyAny>, mut meta: Bound<'py, PyAny>, crc: &Bound<'py, PyAny>,
              strings: &Bound<'py, PyAny>, max_seq: &Bound<'py, PyAny>, lost: Option<&Bound<'py, PyAny>>)
              -> PyResult<Bound<'py, PyAny>> {
    if meta.is_none() {
        let got = blob.get_item(PySlice::full_bound(py)).and_then(|b| crate::types::step_from_bytes(py, &b))
            .and_then(|st| st.bind(py).call_method0(intern!(py, "meta")));     // a Slice gives a copy
        meta = match got {
            Ok(m) => m,
            Err(e) if e.is_instance_of::<crate::UnknownEncoding>(py) => match lost {
                None => return Ok(py.None().into_bound(py)),
                Some(l) => l.call0()?,
            },
            Err(e) if e.is_instance_of::<PyMemoryError>(py) => return Err(e),   // not damage: the load fails (#11)
            Err(e) if e.is_instance_of::<PyException>(py) => return Ok(py.None().into_bound(py)),
            Err(e) => return Err(e),
        };
    }
    if let Ok(m) = meta.downcast_exact::<PyDict>() {
        let sd = strings.downcast_exact::<PyDict>().ok();
        let keys = [intern!(py, "label"), intern!(py, "mode"), intern!(py, "target"), intern!(py, "kind")];
        for k in keys {                 // equal strings become one object (json makes one per step)
            let v = match m.get_item(&k)? {
                Some(v) if v.is_exact_instance_of::<PyString>() => v,
                _ => continue,
            };
            let shared = match sd {
                Some(sd) => match sd.get_item(&v)? {
                    Some(s) => s,
                    None => {
                        sd.set_item(&v, &v)?;
                        v
                    }
                },
                None => strings.call_method1(intern!(py, "setdefault"), (&v, &v))?,
            };
            m.set_item(k, shared)?;
        }
    }
    // max_seq[0] = max(max_seq[0], int(meta.get("seq", 0))), its TypeError, ValueError and AttributeError ignored
    let seq = || -> PyResult<()> {
        let cur = max_seq.get_item(0)?;
        let s = match meta.downcast_exact::<PyDict>() {       // meta.get("seq", 0); a dict's own get without a call
            Ok(m) => m.get_item(intern!(py, "seq"))?.unwrap_or_else(|| 0i32.to_object(py).into_bound(py)),
            Err(_) => meta.call_method1(intern!(py, "get"), (intern!(py, "seq"), 0))?,
        };
        let s = int_of(py, &s)?;
        max_seq.set_item(0, if s.gt(&cur)? { s } else { cur })
    };
    match seq() {
        Err(e) if e.is_instance_of::<PyTypeError>(py) || e.is_instance_of::<PyValueError>(py)
            || e.is_instance_of::<pyo3::exceptions::PyAttributeError>(py) => {}
        r => r?,
    }
    // Entry(blob=blob, meta=meta, crc=crc), its arguments in their order (step, blob, meta, crc): no keyword dict
    py.get_type_bound::<Entry>().call1((py.None(), blob, meta, crc))
}

/// put_history(reg, h, hd, slots, report): history `h` from its saved header and its steps (None where one is
/// damaged or missing), into `reg`.
#[pyfunction]
#[pyo3(name = "put_history")]
fn put_history_py(py: Python<'_>, reg: &Bound<'_, PyAny>, h: &Bound<'_, PyAny>, hd: &Bound<'_, PyAny>,
                  slots: &Bound<'_, PyAny>, report: &Bound<'_, PyAny>) -> PyResult<()> {
    guard(|| put_history(py, reg, h, hd, slots, 0, report))
}

/// `missing`: None slots after `slots`, counted rather than listed (a header's count can claim any number).
fn put_history(py: Python<'_>, reg: &Bound<'_, PyAny>, h: &Bound<'_, PyAny>, hd: &Bound<'_, PyAny>,
               slots: &Bound<'_, PyAny>, missing: usize, report: &Bound<'_, PyAny>) -> PyResult<()> {
    let listed = slots.len()?;
    let want = listed + missing;
    let c = int_of(py, &get(py, hd, intern!(py, "cursor"), want)?)?;
    let saved_cursor: usize = if c.gt(want)? { want } else if c.gt(0)? { c.extract()? } else { 0 };
    let mut bad = Vec::new();
    for (i, e) in slots.iter()?.enumerate() {
        if e?.is_none() {
            bad.push(i);
        }
    }
    // of the missing run listed..want, only the last before the cursor and the first at or after it count below
    if missing > 0 {
        bad.extend(saved_cursor.checked_sub(1).filter(|&i| i >= listed));
        bad.extend(Some(saved_cursor.max(listed)).filter(|&i| i < want));
    }
    let mt = hd.call_method1(intern!(py, "get"), (intern!(py, "morph_target"),))?;
    let mut mt = if mt.is_none() { mt } else { int_of(py, &mt)? };
    let (entries, cursor) = if bad.is_empty() {
        (slots.clone(), saved_cursor)
    } else {
        // Every step undoes and redoes itself, so a damaged step cuts the history in two: the object was saved after
        // the steps up to the cursor, and only the steps between the last damaged one before the cursor and the
        // first damaged one after it can be reached from there. That run is kept (as if the oldest steps had been
        // dropped by the step cap).
        let early = bad.iter().rev().find(|&&i| i < saved_cursor).copied();
        let late = bad.iter().find(|&&i| i >= saved_cursor).copied();
        let lo = early.map_or(0, |i| i + 1);
        let hi = late.unwrap_or(want);
        let entries = slots.get_item(PySlice::new_bound(py, lo as isize, hi as isize, 1))?;
        if !mt.is_none() {
            mt = if mt.ge(lo)? && mt.le(hi)? { mt.sub(lo)? } else { py.None().into_bound(py) };
        }
        let kept = entries.len()?;
        let d = PyDict::new_bound(py);
        d.set_item(intern!(py, "uid"), h.getattr(intern!(py, "uid"))?)?;
        d.set_item(intern!(py, "members"), py.get_type_bound::<PyList>().call1((h.getattr(intern!(py, "members"))?,))?)?;
        d.set_item(intern!(py, "kept"), kept)?;
        d.set_item(intern!(py, "lost"), want - kept)?;
        d.set_item(intern!(py, "before_saved"), early.is_some())?;
        d.set_item(intern!(py, "lost_before"), lo)?;
        report.get_item(intern!(py, "damaged"))?.call_method1(intern!(py, "append"), (d,))?;
        (entries, saved_cursor - lo)
    };
    h.setattr(intern!(py, "entries"), entries)?;
    h.setattr(intern!(py, "cursor"), cursor)?;
    h.setattr(intern!(py, "enabled"), bool_of(py, &get(py, hd, intern!(py, "enabled"), true)?)?)?;
    h.setattr(intern!(py, "morph_target"), mt)?;
    clamp_hist(py, h)?;
    reg.getattr(intern!(py, "histories"))?.set_item(h.getattr(intern!(py, "uid"))?, h)
}

/// clamp_hist(h): the cursor and the morph target inside the history's entries.
#[pyfunction]
pub(crate) fn clamp_hist(py: Python<'_>, h: &Bound<'_, PyAny>) -> PyResult<()> {
    guard(|| {
        let (cursor, morph) = (intern!(py, "cursor"), intern!(py, "morph_target"));
        let n = h.getattr(intern!(py, "entries"))?.len()?;
        if h.getattr(cursor)?.gt(n)? {
            h.setattr(cursor, n)?;
        }
        if h.getattr(cursor)?.lt(0)? {
            h.setattr(cursor, 0)?;
        }
        let mt = match h.getattr(morph) {
            Ok(m) => m,
            Err(e) if e.is_instance_of::<pyo3::exceptions::PyAttributeError>(py) => return Ok(()),
            Err(e) => return Err(e),
        };
        if !mt.is_none() && (mt.gt(n)? || mt.lt(0)?) {
            h.setattr(morph, py.None())?;
        }
        Ok(())
    })
}

// --------------------------------------------------------------------------- the history folder
fn path_fn<'py>(py: Python<'py>, name: &Bound<'py, PyString>, args: impl IntoPy<Py<PyTuple>>)
                -> PyResult<Bound<'py, PyAny>> {
    call(py, OSPATH, name, args)
}

/// sidecar_dir(blend_path) -> str: the history folder next to the .blend, "<stem>_hindsight".
#[pyfunction]
fn sidecar_dir<'py>(py: Python<'py>, blend_path: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let d = path_fn(py, intern!(py, "dirname"), (path_fn(py, intern!(py, "abspath"), (blend_path,))?,))?;
        let base = path_fn(py, intern!(py, "basename"), (blend_path,))?;
        let stem = path_fn(py, intern!(py, "splitext"), (base,))?.get_item(0)?;
        path_fn(py, intern!(py, "join"), (d, stem.add(intern!(py, "_hindsight"))?))
    })
}

/// sidecar_file(blend_path) -> str: its history file.
#[pyfunction]
fn sidecar_file<'py>(py: Python<'py>, blend_path: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        path_fn(py, intern!(py, "join"), (sidecar_dir(py, blend_path)?, HSR_NAME))
    })
}

/// load_sidecar(blend_path): the registry in the history folder, or None when there is no history file.
#[pyfunction]
fn load_sidecar<'py>(py: Python<'py>, blend_path: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let path = path_fn(py, intern!(py, "join"), (sidecar_dir(py, blend_path)?, HSR_NAME))?;
        if !path_fn(py, intern!(py, "isfile"), (&path,))?.is_truthy()? {
            return Ok(py.None().into_bound(py));
        }
        let kw = PyDict::new_bound(py);
        kw.set_item(intern!(py, "buffering"), 1 << 20)?;    // the steps are read one by one
        let fh = module(py, BUILTINS)?.getattr(intern!(py, "open"))?.call((path, "rb"), Some(&kw))?;
        let r = FileBytes::new(py, &fh).and_then(|f| Bound::new(py, f)).and_then(|f| registry_from_bytes(py, f.as_any()));
        // shortcut: closed with close(), not __exit__ with the error; the same for files (a with block's close)
        let closed = fh.call_method0(intern!(py, "close"));
        let r = r?;
        closed?;
        Ok(r)
    })
}

/// set_aside(path) -> str | None: rename an unreadable history file so the next save can't overwrite it; the new
/// name.
#[pyfunction]
fn set_aside<'py>(py: Python<'py>, path: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        if !path_fn(py, intern!(py, "isfile"), (path,))?.is_truthy()? {
            return Ok(py.None().into_bound(py));
        }
        let stamp = call(py, TIME, intern!(py, "strftime"), ("%Y%m%d-%H%M%S",))?;
        // Python strings all the way, as the f-string: a path may hold lone surrogates (surrogateescape), which no Rust
        // String can
        let fmt = |o: &Bound<'py, PyAny>| o.call_method1(intern!(py, "__format__"), ("",));
        let base = fmt(path)?.add(".unreadable-")?.add(fmt(&stamp)?)?;
        let mut dst = base.clone();
        let mut n = 1u64;
        while path_fn(py, intern!(py, "exists"), (&dst,))?.is_truthy()? {
            n += 1;
            dst = base.add(format!("-{n}"))?;
        }
        call(py, OS, intern!(py, "replace"), (path, &dst))?;
        Ok(dst)
    })
}

/// sidecar_missing(blend_path, expected) -> bool: a history folder was expected and isn't there.
#[pyfunction]
fn sidecar_missing(py: Python<'_>, blend_path: &Bound<'_, PyAny>, expected: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        Ok(expected.is_truthy()? && !path_fn(py, intern!(py, "isdir"), (sidecar_dir(py, blend_path)?,))?.is_truthy()?)
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Registry>()?;
    m.add_class::<FileBytes>()?;
    for name in ["Registry", "_FileBytes"] {
        m.getattr(name)?.setattr("__module__", "hindsight_native")?;
    }
    m.add_function(wrap_pyfunction!(registry_setup, m)?)?;
    m.add_function(wrap_pyfunction!(registry_module, m)?)?;
    m.add_function(wrap_pyfunction!(new_uid, m)?)?;
    m.add_function(wrap_pyfunction!(registry_from_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(settings_from_doc_py, m)?)?;
    m.add_function(wrap_pyfunction!(entry_py, m)?)?;
    m.add_function(wrap_pyfunction!(put_history_py, m)?)?;
    m.add_function(wrap_pyfunction!(clamp_hist, m)?)?;
    m.add_function(wrap_pyfunction!(sidecar_dir, m)?)?;
    m.add_function(wrap_pyfunction!(sidecar_file, m)?)?;
    m.add_function(wrap_pyfunction!(load_sidecar, m)?)?;
    m.add_function(wrap_pyfunction!(set_aside, m)?)?;
    m.add_function(wrap_pyfunction!(sidecar_missing, m)?)?;
    Ok(())
}
