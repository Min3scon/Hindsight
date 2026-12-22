//! Format 5's save and open (#135, 24.7): `registry_to_format5` (the index part and the step parts, only the steps
//! added since the last save encoded, only the step parts they changed built: `located`, `history_parts`, `_Part`,
//! `encode_raw`), `hand_over` and `take_back` (Blender holds the step parts while a save runs), `index_doc` and
//! `registry_from_format5` (damaged step parts checked finer), `join_parts`, and the header JSON (`meta_json_default`,
//! `meta_for_json`, `hist_doc`, `registry_doc`). The Python they replace is tests/reference/format5.py. Every function
//! does what the Python did, in the same order, through the same Python operations (the step part bytes are still
//! format5.rs's, called as the Python called them), so results and exceptions are the reference's; the loops over the
//! steps, the lookups by identity and the step parts' bookkeeping run here.
//! persist.py calls `format5_setup(itself)` at import: its PART_LIMIT, WRITER, SAVE_WORK, ENCODED_ON_THREADS,
//! _ENCODE_THREADS, _PAR_MIN_BYTES, NEWER_STEP_LABEL, NewerFormatError, Slice, crc32, _is_unknown and _N (the engine)
//! are read from it at each call, as the Python read its globals (tests set them).
use std::collections::HashMap;
use std::sync::Mutex;

use pyo3::exceptions::{PyMemoryError, PyRuntimeError, PyValueError};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyBytes, PyDict, PyFrozenSet, PyList, PyModule, PySet, PyString, PyTuple};
use pyo3::{PyTraverseError, PyVisit};

use crate::guard;
use hindsight_core::codec::plausible;
use hindsight_core::format5;

/// The index part's format number: 5 for format 5's layout; 6 since #175 (encoding 5 steps, metas through zstd),
/// so a build before it says "saved by a newer Hindsight" and keeps the history untouched (decision 7, #283).
const INDEX_FORMAT: i64 = 6;
/// #144: steps an index part may list for one history, 42 times the old step cap's most (100,000; no cap since
/// decision 3, #283) and past any real history; more is MemoryError, needing no part data.
/// tests/reference/format5.py's MOST_STEPS.
const MOST_STEPS: usize = 1 << 22;
/// The bytes a step takes at least: its "HSS3" and CRC-32.
const LEAST_STEP: u64 = 8;

static MODULE: Mutex<Option<PyObject>> = Mutex::new(None);

static MODS: [GILOnceCell<Py<PyModule>>; 5] = [GILOnceCell::new(), GILOnceCell::new(), GILOnceCell::new(),
                                               GILOnceCell::new(), GILOnceCell::new()];
const NAMES: [&str; 5] = ["builtins", "numpy", "weakref", "concurrent.futures", "itertools"];
const BUILTINS: usize = 0;
const NUMPY: usize = 1;
const WEAKREF: usize = 2;
const FUTURES: usize = 3;
const ITERTOOLS: usize = 4;

fn imp(py: Python<'_>, k: usize) -> PyResult<&Bound<'_, PyModule>> {
    Ok(MODS[k].get_or_try_init(py, || py.import_bound(NAMES[k]).map(Bound::unbind))?.bind(py))
}

fn builtin<'py>(py: Python<'py>, name: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    imp(py, BUILTINS)?.getattr(name)
}

/// persist.py, given by format5_setup.
fn md(py: Python<'_>) -> PyResult<Bound<'_, PyAny>> {
    MODULE.lock().unwrap_or_else(|e| e.into_inner()).as_ref().map(|m| m.clone_ref(py).into_bound(py))
        .ok_or_else(|| PyRuntimeError::new_err("hindsight_native: format5_setup was not called"))
}

fn engine(py: Python<'_>) -> PyResult<Bound<'_, PyAny>> {
    md(py)?.getattr(intern!(py, "_N"))
}

fn id(o: &Bound<'_, PyAny>) -> usize {
    o.as_ptr() as usize
}

fn int<'py>(py: Python<'py>, v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    builtin(py, intern!(py, "int"))?.call1((v,))
}

/// crc32(b) & 0xFFFFFFFF, persist.py's crc32.
fn crc<'py>(py: Python<'py>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    md(py)?.getattr(intern!(py, "crc32"))?.call1((b,))?.bitand(0xFFFF_FFFFu32)
}

/// format5_setup(persist): the module whose settings and names the functions below read at each call.
#[pyfunction]
fn format5_setup(module: PyObject) -> PyResult<()> {
    guard(|| {
        *MODULE.lock().unwrap_or_else(|e| e.into_inner()) = Some(module);
        Ok(())
    })
}

// ------------------------------------------------------------------------------------------- the header JSON
/// meta_json_default(o): numpy scalars and arrays, sets and tuples as JSON; None for anything else (the step's
/// bytes keep the real data).
#[pyfunction]
fn meta_json_default<'py>(py: Python<'py>, o: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let np = imp(py, NUMPY)?;
        if o.is_instance(&np.getattr(intern!(py, "integer"))?)? {
            return int(py, o);
        }
        if o.is_instance(&np.getattr(intern!(py, "floating"))?)? {
            return builtin(py, intern!(py, "float"))?.call1((o,));
        }
        if o.is_instance(&np.getattr(intern!(py, "bool_"))?)? {
            return builtin(py, intern!(py, "bool"))?.call1((o,));
        }
        if o.is_instance(&np.getattr(intern!(py, "ndarray"))?)? {
            return o.call_method0(intern!(py, "tolist"));
        }
        if o.is_instance_of::<PySet>() || o.is_instance_of::<PyFrozenSet>() || o.is_instance_of::<PyTuple>() {
            return builtin(py, intern!(py, "list"))?.call1((o,));
        }
        Ok(py.None().into_bound(py))
    })
}

fn dumps<'py>(py: Python<'py>, obj: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let kw = PyDict::new_bound(py);
    kw.set_item(intern!(py, "separators"), (",", ":"))?;
    kw.set_item(intern!(py, "default"), engine(py)?.getattr(intern!(py, "meta_json_default"))?)?;
    crate::stepjson::exact(py)?.getattr(intern!(py, "dumps"))?.call((obj,), Some(&kw))?.call_method1(intern!(py, "encode"), ("utf-8",))
}

fn loads<'py>(py: Python<'py>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let s = builtin(py, intern!(py, "bytes"))?.call1((b,))?.call_method1(intern!(py, "decode"), ("utf-8",))?;
    crate::stepjson::exact(py)?.getattr(intern!(py, "loads"))?.call1((s,))
}

/// meta_for_json(meta): a copy of a step's meta for the JSON, its extra without "_snapshots".
#[pyfunction]
fn meta_for_json<'py>(py: Python<'py>, meta: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let src = if meta.is_truthy()? { meta.clone() } else { PyDict::new_bound(py).into_any() };
        let m = builtin(py, intern!(py, "dict"))?.call1((src,))?;
        let extra = m.call_method1(intern!(py, "get"), (intern!(py, "extra"),))?;
        if let Ok(x) = extra.downcast::<PyDict>() {
            if x.contains(intern!(py, "_snapshots"))? {
                let kept = PyDict::new_bound(py);
                for (k, v) in x.iter() {
                    if k.ne(intern!(py, "_snapshots"))? {
                        kept.set_item(k, v)?;
                    }
                }
                m.set_item(intern!(py, "extra"), kept)?;
            }
        }
        Ok(m)
    })
}

/// hist_doc(h): a history's header in the index part (its step parts added by the save).
#[pyfunction]
fn hist_doc<'py>(py: Python<'py>, h: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        let mt = h.getattr(intern!(py, "morph_target"))?;
        let d = PyDict::new_bound(py);
        d.set_item(intern!(py, "uid"), h.getattr(intern!(py, "uid"))?)?;
        d.set_item(intern!(py, "members"), builtin(py, intern!(py, "list"))?.call1((h.getattr(intern!(py, "members"))?,))?)?;
        d.set_item(intern!(py, "cursor"), int(py, &h.getattr(intern!(py, "cursor"))?)?)?;
        d.set_item(intern!(py, "enabled"), h.getattr(intern!(py, "enabled"))?.is_truthy()?)?;
        d.set_item(intern!(py, "morph_target"), if mt.is_none() { mt } else { int(py, &mt)? })?;
        d.set_item(intern!(py, "n_entries"), h.getattr(intern!(py, "entries"))?.len()?)?;
        Ok(d)
    })
}

fn getattr_or<'py>(py: Python<'py>, o: &Bound<'py, PyAny>, name: &Bound<'py, PyString>, default: Bound<'py, PyAny>)
                   -> PyResult<Bound<'py, PyAny>> {
    builtin(py, intern!(py, "getattr"))?.call1((o, name, default))
}

/// registry_doc(reg, fmt, hjson) -> bytes: the registry's header JSON.
#[pyfunction]
fn registry_doc<'py>(py: Python<'py>, reg: &Bound<'py, PyAny>, fmt: &Bound<'py, PyAny>, hjson: &Bound<'py, PyAny>)
                     -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let none = || py.None().into_bound(py);
        let empty = || PyTuple::empty_bound(py).into_any();
        let sorted = builtin(py, intern!(py, "sorted"))?;
        let doc = PyDict::new_bound(py);
        doc.set_item(intern!(py, "version"), fmt)?;
        doc.set_item(intern!(py, "format"), fmt)?;
        doc.set_item(intern!(py, "writer"), md(py)?.getattr(intern!(py, "WRITER"))?)?;
        doc.set_item(intern!(py, "next_seq"), int(py, &reg.getattr(intern!(py, "next_seq"))?)?)?;
        doc.set_item(intern!(py, "use_global"), reg.getattr(intern!(py, "use_global"))?.is_truthy()?)?;
        doc.set_item(intern!(py, "preserve_modes"), reg.getattr(intern!(py, "preserve_modes"))?.is_truthy()?)?;
        doc.set_item(intern!(py, "by_object"), builtin(py, intern!(py, "dict"))?.call1((reg.getattr(intern!(py, "by_object"))?,))?)?;
        for k in [intern!(py, "disabled"), intern!(py, "everything")] {
            let v = getattr_or(py, reg, k, empty())?;
            doc.set_item(k, sorted.call1((if v.is_truthy()? { v } else { empty() },))?)?;
        }
        let saved = getattr_or(py, reg, intern!(py, "saved"), none())?;
        doc.set_item(intern!(py, "saved"), if saved.is_truthy()? { saved } else { PyDict::new_bound(py).into_any() })?;
        doc.set_item(intern!(py, "histories"), hjson)?;
        if getattr_or(py, reg, intern!(py, "everything_chosen"), false.into_py(py).into_bound(py))?.is_truthy()? {
            doc.set_item(intern!(py, "everything_chosen"), true)?;
        }
        let sid = getattr_or(py, reg, intern!(py, "save_id"), none())?;
        if sid.is_truthy()? {
            doc.set_item(intern!(py, "save_id"), sid.str()?)?;
        }
        dumps(py, doc.as_any())
    })
}

// ------------------------------------------------------------------------------------------- the step parts
const PA: &[&str] = &["bytes", "first", "listed", "keys", "offs", "lens", "crcs", "size", "stale"];

/// A step part as Hindsight last built or read it (#65). A save hands the same bytes over again while its steps are
/// the same Entry objects with the same bytes, and copies a raw step's bytes out of it, by offset. #125: its packed
/// steps are read out of it by offset (Slice), so the history is held once; `bytes` is None while Blender holds it
/// during a save (hand_over, take_back).
#[pyclass(name = "_Part", module = "hindsight_native")]
pub struct Part {
    #[pyo3(get, set)] bytes: PyObject,
    #[pyo3(get, set)] first: PyObject,
    #[pyo3(get, set)] listed: PyObject,
    #[pyo3(get, set)] keys: PyObject,
    #[pyo3(get, set)] offs: PyObject,
    #[pyo3(get, set)] lens: PyObject,
    #[pyo3(get, set)] crcs: PyObject,
    #[pyo3(get, set)] size: PyObject,
    /// #175 phase 3: read from a file and not yet looked at by a save (`stale_old`).
    #[pyo3(get, set)] stale: bool,
}

fn new_part<'py>(py: Python<'py>, part: &Bound<'py, PyAny>, first: &Bound<'py, PyAny>, listed: &Bound<'py, PyAny>,
                 offs: &Bound<'py, PyAny>, lens: &Bound<'py, PyAny>, crcs: &Bound<'py, PyAny>)
                 -> PyResult<Bound<'py, Part>> {
    let list = builtin(py, intern!(py, "list"))?;
    let first = int(py, first)?;
    let (offs, lens, crcs) = (list.call1((offs,))?, list.call1((lens,))?, list.call1((crcs,))?);
    let size = builtin(py, intern!(py, "sum"))?.call1((&lens,))?;
    Bound::new(py, Part { bytes: part.clone().unbind(), first: first.unbind(), listed: listed.clone().unbind(),
                          keys: PyList::empty_bound(py).into_any().unbind(), offs: offs.unbind(), lens: lens.unbind(),
                          crcs: crcs.unbind(), size: size.unbind(), stale: false })
}

/// #175 phase 3: whether a step part read from a file holds a step a save re-packs (`old_strong`: what the packer
/// left strong before encoding 5, never re-packed by it; phase 4: `old_quick`, a raw step written quick before #175),
/// looked at once: the first save after the file is opened
/// rebuilds such a step part, re-packing those steps, and keeps any other as it is.
fn stale_old(p: &Bound<'_, PyAny>) -> PyResult<bool> {
    let Ok(part) = p.downcast::<Part>() else { return Ok(false) };
    if !part.borrow().stale {
        return Ok(false);
    }
    part.borrow_mut().stale = false;
    let py = p.py();
    let b = field(p, intern!(py, "bytes"))?;
    let Ok(b) = b.downcast::<PyBytes>() else { return Ok(false) };
    let b = b.as_bytes();
    let (offs, lens) = (field(p, intern!(py, "offs"))?, field(p, intern!(py, "lens"))?);
    for k in 0..offs.len()? {
        let (o, n): (usize, usize) = (offs.get_item(k)?.extract()?, lens.get_item(k)?.extract()?);
        if b.get(o..o.saturating_add(n)).is_some_and(|s| hindsight_core::step::old_strong(s) || hindsight_core::step::old_quick(s)) {
            part.borrow_mut().stale = true;
            return Ok(true);
        }
    }
    Ok(false)
}

fn field<'py>(p: &Bound<'py, PyAny>, name: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    p.getattr(name)
}

fn hold<'py>(py: Python<'py>, p: &Bound<'py, PyAny>, entries: &Bound<'py, PyAny>) -> PyResult<()> {
    let wref = imp(py, WEAKREF)?.getattr(intern!(py, "ref"))?;
    let keys = PyList::empty_bound(py);
    for e in entries.iter()? {
        let e = e?;
        keys.append((wref.call1((&e,))?, id(&e.getattr(intern!(py, "_bc"))?)))?;
    }
    p.setattr(intern!(py, "keys"), keys)
}

fn own<'py>(py: Python<'py>, p: &Bound<'py, PyAny>) -> PyResult<()> {
    let slice = md(py)?.getattr(intern!(py, "Slice"))?;
    let keys = field(p, intern!(py, "keys"))?;
    let n = keys.len()?;
    for k in 0..n {
        let kv = keys.get_item(k)?;
        let (r, bc) = (kv.get_item(0)?, kv.get_item(1)?);
        let e = r.call0()?;
        if !e.is_none() && e.getattr(intern!(py, "step"))?.is_none()
            && id(&e.getattr(intern!(py, "_bc"))?) == bc.extract::<usize>()? {
            let s = slice.call1((p, field(p, intern!(py, "offs"))?.get_item(k)?, field(p, intern!(py, "lens"))?.get_item(k)?))?;
            e.setattr(intern!(py, "_bc"), (s, field(p, intern!(py, "crcs"))?.get_item(k)?))?;
            keys.set_item(k, (r, id(&e.getattr(intern!(py, "_bc"))?)))?;
        }
    }
    Ok(())
}

#[pymethods]
impl Part {
    #[new]
    fn py_new<'py>(py: Python<'py>, part: &Bound<'py, PyAny>, first: &Bound<'py, PyAny>, listed: &Bound<'py, PyAny>,
                   offs: &Bound<'py, PyAny>, lens: &Bound<'py, PyAny>, crcs: &Bound<'py, PyAny>) -> PyResult<Self> {
        guard(|| {
            let p = new_part(py, part, first, listed, offs, lens, crcs)?;
            let b = p.borrow();
            Ok(Part { bytes: b.bytes.clone_ref(py), first: b.first.clone_ref(py), listed: b.listed.clone_ref(py),
                      keys: b.keys.clone_ref(py), offs: b.offs.clone_ref(py), lens: b.lens.clone_ref(py),
                      crcs: b.crcs.clone_ref(py), size: b.size.clone_ref(py), stale: false })
        })
    }

    /// Its steps, in order: weakly (a step that goes isn't kept alive by the last save's step parts), each with the
    /// bytes it holds (the packer swaps them whole, which a save then sees).
    #[pyo3(name = "hold")]
    fn py_hold(slf: &Bound<'_, Self>, entries: &Bound<'_, PyAny>) -> PyResult<()> {
        guard(|| hold(slf.py(), slf.as_any(), entries))
    }

    /// #125: each packed step whose bytes this step part was built from is read out of it from now on.
    #[pyo3(name = "own")]
    fn py_own(slf: &Bound<'_, Self>) -> PyResult<()> {
        guard(|| own(slf.py(), slf.as_any()))
    }

    #[classattr]
    fn __slots__(py: Python<'_>) -> PyObject { PyTuple::new_bound(py, PA.iter()).into_any().unbind() }

    fn __traverse__(&self, v: PyVisit<'_>) -> Result<(), PyTraverseError> {
        for o in [&self.bytes, &self.first, &self.listed, &self.keys, &self.offs, &self.lens, &self.crcs, &self.size] {
            v.call(o)?;
        }
        Ok(())
    }

    fn __clear__(&mut self) {
        Python::with_gil(|py| {
            for o in [&mut self.bytes, &mut self.first, &mut self.listed, &mut self.keys, &mut self.offs, &mut self.lens,
                      &mut self.crcs, &mut self.size] {
                *o = py.None();
            }
        })
    }
}

type Loc<'py> = HashMap<usize, (Bound<'py, PyAny>, usize)>;

fn located_map<'py>(py: Python<'py>, cached: &Bound<'py, PyAny>) -> PyResult<Loc<'py>> {
    let mut loc = HashMap::new();
    for p in cached.iter()? {
        let p = p?;
        for (k, kv) in field(&p, intern!(py, "keys"))?.iter()?.enumerate() {
            let kv = kv?;
            let e = kv.get_item(0)?.call0()?;
            if !e.is_none() && id(&e.getattr(intern!(py, "_bc"))?) == kv.get_item(1)?.extract::<usize>()? {
                loc.insert(id(&e), (p.clone(), k));
            }
        }
    }
    Ok(loc)
}

/// located(cached) -> {id(entry): (step part, place in it)}: the steps in `cached` that are still the same bytes.
#[pyfunction]
fn located<'py>(py: Python<'py>, cached: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        let d = PyDict::new_bound(py);
        for (k, (p, i)) in located_map(py, cached)? {
            d.set_item(k, (p, i))?;
        }
        Ok(d)
    })
}

type StepBytes<'a, 'py> = &'a mut dyn FnMut(&Bound<'py, PyAny>) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)>;

fn at<'py>(loc: &Loc<'py>, e: &Bound<'py, PyAny>) -> Option<(Bound<'py, PyAny>, usize)> {
    loc.get(&id(e)).map(|(p, k)| (p.clone(), *k))
}

fn place(loc: &Loc<'_>, e: &Bound<'_, PyAny>) -> i64 {
    loc.get(&id(e)).map_or(-1, |(_, k)| *k as i64)
}

/// The history's step parts (see tests/reference/format5.py's _history_parts): each cached step part whose steps are
/// all still there, in order, under the same numbers, handed over as it is; the rest built, up to PART_LIMIT bytes of
/// steps each and never across the start of a step part that may be reused.
fn history_parts_of<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, cached: &Bound<'py, PyAny>, loc: &Loc<'py>,
                         step_bytes: StepBytes<'_, 'py>, built: &mut Vec<Bound<'py, PyAny>>)
                         -> PyResult<Vec<Bound<'py, PyAny>>> {
    let m = md(py)?;
    let eng = engine(py)?;
    let limit: i64 = m.getattr(intern!(py, "PART_LIMIT"))?.extract()?;
    let save_work = m.getattr(intern!(py, "SAVE_WORK"))?;
    let ents: Vec<Bound<'py, PyAny>> = h.getattr(intern!(py, "entries"))?.iter()?.collect::<PyResult<_>>()?;
    let n_ents = ents.len();
    let first_of = |p: &Bound<'py, PyAny>| -> PyResult<i64> { field(p, intern!(py, "first"))?.extract() };
    // numbered from the first step still in a step part: the steps before it may be from a damaged one (#69)
    let base = match ents.iter().enumerate().find_map(|(i, e)| at(loc, e).map(|hit| (i, hit))) {
        Some((i, (p, k))) => 0i64.max(first_of(&p)? + k as i64 - i as i64),
        None if cached.is_truthy()? => first_of(&cached.get_item(0)?)?,
        None => 0,
    };
    let (mut out, mut i) = (Vec::new(), 0usize);
    while i < n_ents {
        if let Some((p, 0)) = at(loc, &ents[i]) {
            let n = field(&p, intern!(py, "keys"))?.len()?;
            if !stale_old(&p)? && first_of(&p)? == base + i as i64 && i + n <= n_ents
                && (0..n).all(|j| matches!(loc.get(&id(&ents[i + j])), Some((q, k)) if q.is(&p) && *k == j))
                && (i + n == n_ents || place(loc, &ents[i + n]) == 0      // a build stops there too
                    || field(&p, intern!(py, "size"))?.extract::<i64>()? + step_bytes(&ents[i + n])?.0.len()? as i64
                        > limit) {
                out.push(p);
                i += n;
                continue;
            }
        }
        let (mut j, mut size) = (i, 0i64);
        let (blobs, crcs) = (PyList::empty_bound(py), PyList::empty_bound(py));
        let mut lens = Vec::new();
        while j < n_ents {
            let (b, c) = step_bytes(&ents[j])?;
            let len = b.len()?;
            if j > i && (size + len as i64 > limit || place(loc, &ents[j]) == 0) {
                break;
            }
            blobs.append(b)?;
            crcs.append(c)?;
            lens.push(len);
            size += len as i64;
            j += 1;
        }
        let metas = PyList::empty_bound(py);
        for e in &ents[i..j] {
            metas.append(meta_for_json(py, &e.getattr(intern!(py, "meta"))?)?)?;
        }
        let ms = dumps(py, metas.as_any())?;
        let first = base + i as i64;
        let r = eng.getattr(intern!(py, "part_build"))?.call1((first, &blobs, crcs.clone(), ms))?;
        let (part, begin, crc) = (r.get_item(0)?, r.get_item(1)?, r.get_item(2)?);
        save_work.set_item(intern!(py, "built"), save_work.get_item(intern!(py, "built"))?.add(1)?)?;
        drop(blobs);
        let mut off: u64 = begin.extract()?;
        let offs = PyList::empty_bound(py);
        for l in &lens {
            offs.append(off)?;
            off += *l as u64;
        }
        let listed = PyDict::new_bound(py);
        listed.set_item(intern!(py, "n"), j - i)?;
        listed.set_item(intern!(py, "len"), part.len()?)?;
        listed.set_item(intern!(py, "crc"), crc)?;
        listed.set_item(intern!(py, "begin"), &begin)?;
        let mut rows = Vec::with_capacity(lens.len());
        for (l, c) in lens.iter().zip(crcs.iter()) {
            rows.push((*l as u64, c.extract::<u32>()?));
        }
        listed.set_item(intern!(py, "steps"), format5::steps_crc(rows))?;
        let p = new_part(py, &part, &first.into_py(py).into_bound(py), listed.as_any(), offs.as_any(),
                         PyList::new_bound(py, &lens).as_any(), crcs.as_any())?.into_any();
        hold(py, &p, PyList::new_bound(py, &ents[i..j]).as_any())?;
        out.push(p.clone());
        built.push(p);
        i = j;
    }
    Ok(out)
}

/// history_parts(h, cached, loc, step_bytes, built) -> [step parts]: as tests/reference/format5.py's _history_parts.
#[pyfunction]
fn history_parts<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, cached: &Bound<'py, PyAny>, loc: &Bound<'py, PyDict>,
                      step_bytes: &Bound<'py, PyAny>, built: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        let mut l: Loc<'py> = HashMap::new();
        for (k, v) in loc.iter() {
            l.insert(k.extract()?, (v.get_item(0)?, v.get_item(1)?.extract()?));
        }
        let mut f = |e: &Bound<'py, PyAny>| -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
            let r = step_bytes.call1((e,))?;
            Ok((r.get_item(0)?, r.get_item(1)?))
        };
        let mut b = Vec::new();
        let out = history_parts_of(py, h, cached, &l, &mut f, &mut b)?;
        for p in b {
            built.call_method1(intern!(py, "append"), (p,))?;
        }
        Ok(PyList::new_bound(py, out))
    })
}

/// The effort a save writes raw steps at: normal (#175: smaller than quick, and no slower to write).
const RAW_EFFORT: u8 = 1;

/// encode_one(e, codec) -> (bytes, crc): a raw step's bytes, at normal effort (on a thread of encode_raw's).
#[pyfunction]
fn encode_one<'py>(py: Python<'py>, e: &Bound<'py, PyAny>, codec: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let b = e.call_method1(intern!(py, "to_bytes"), (codec, RAW_EFFORT))?;
        let c = crc(py, &b)?;
        Ok(PyTuple::new_bound(py, [b, c]))
    })
}

type Done<'py> = HashMap<usize, (Bound<'py, PyAny>, Bound<'py, PyAny>)>;

fn encode_raw_map<'py>(py: Python<'py>, raw: &[Bound<'py, PyAny>], codec: &Bound<'py, PyAny>) -> PyResult<Done<'py>> {
    let m = md(py)?;
    let on_threads = m.getattr(intern!(py, "ENCODED_ON_THREADS"))?;
    on_threads.set_item(0, 0)?;
    let threads = m.getattr(intern!(py, "_ENCODE_THREADS"))?;
    if threads.lt(2)? || raw.len() < 2 {
        return Ok(HashMap::new());
    }
    let mut total = 0i64.into_py(py).into_bound(py);
    for e in raw {
        total = total.add(e.call_method0(intern!(py, "nbytes"))?)?;
    }
    if total.lt(m.getattr(intern!(py, "_PAR_MIN_BYTES"))?)? {
        return Ok(HashMap::new());
    }
    let n = raw.len().into_py(py).into_bound(py);
    let workers = if threads.lt(&n)? { threads } else { n };
    let kw = PyDict::new_bound(py);
    kw.set_item(intern!(py, "max_workers"), workers)?;
    let pool = imp(py, FUTURES)?.getattr(intern!(py, "ThreadPoolExecutor"))?.call((), Some(&kw))?;
    let enc = engine(py)?.getattr(intern!(py, "encode_one"))?;
    let rep = imp(py, ITERTOOLS)?.getattr(intern!(py, "repeat"))?.call1((codec,))?;
    let res = pool.call_method1(intern!(py, "map"), (enc, PyList::new_bound(py, raw), rep))
        .and_then(|it| builtin(py, intern!(py, "list"))?.call1((it,)));
    let shut = pool.call_method1(intern!(py, "shutdown"), (true,));   // `with` waits for the threads, error or not
    let done = res?;
    shut?;
    on_threads.set_item(0, raw.len())?;
    let mut out = HashMap::new();
    for (e, r) in raw.iter().zip(done.iter()?) {
        let r = r?;
        out.insert(id(e), (r.get_item(0)?, r.get_item(1)?));
    }
    Ok(out)
}

/// encode_raw(raw, codec) -> {id(entry): (bytes, crc)}: the raw steps encoded on threads; {} when one thread is the
/// better choice (then the save encodes them in place). The bytes are the same.
#[pyfunction]
fn encode_raw<'py>(py: Python<'py>, raw: &Bound<'py, PyAny>, codec: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        let raw: Vec<Bound<'py, PyAny>> = raw.iter()?.collect::<PyResult<_>>()?;
        let d = PyDict::new_bound(py);
        for (k, v) in encode_raw_map(py, &raw, codec)? {
            d.set_item(k, v)?;
        }
        Ok(d)
    })
}

/// registry_to_format5(reg, codec="auto") -> (index part, {history uid: [step parts]}): every step of the registry in
/// step parts of up to PART_LIMIT bytes of steps; only the steps added since the step parts in `reg.parts` are
/// encoded, only the step parts they changed built; `reg.parts` becomes this save's.
#[pyfunction]
#[pyo3(signature = (reg, codec = None))]
fn registry_to_format5<'py>(py: Python<'py>, reg: &Bound<'py, PyAny>, codec: Option<Bound<'py, PyAny>>)
                            -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let codec = codec.unwrap_or_else(|| PyString::new_bound(py, "auto").into_any());
        let m = md(py)?;
        let slice_t = m.getattr(intern!(py, "Slice"))?;
        let hists: Vec<Bound<'py, PyAny>> = reg.getattr(intern!(py, "histories"))?.call_method0(intern!(py, "values"))?
            .iter()?.collect::<PyResult<_>>()?;
        let old = getattr_or(py, reg, intern!(py, "parts"), py.None().into_bound(py))?;
        let old = if old.is_truthy()? { old } else { PyDict::new_bound(py).into_any() };
        let cached_of = |uid: &Bound<'py, PyAny>| old.call_method1(intern!(py, "get"), (uid, PyTuple::empty_bound(py)));
        // locs[slot[uid]]: a dict keyed by uid, as the reference's, so a save is linear in the histories (#135 review 1)
        let (mut locs, slot): (Vec<Loc<'py>>, _) = (Vec::new(), PyDict::new_bound(py));
        for h in &hists {
            let uid = h.getattr(intern!(py, "uid"))?;
            let l = located_map(py, &cached_of(&uid)?)?;
            match slot.get_item(&uid)? {
                Some(k) => locs[k.extract::<usize>()?] = l,
                None => {
                    slot.set_item(&uid, locs.len())?;
                    locs.push(l);
                }
            }
        }
        let slot_of = |uid: &Bound<'py, PyAny>| -> PyResult<usize> { slot.as_any().get_item(uid)?.extract() };
        let mut raw = Vec::new();
        for h in &hists {
            let k = slot_of(&h.getattr(intern!(py, "uid"))?)?;
            for e in h.getattr(intern!(py, "entries"))?.iter()? {
                let e = e?;
                if !e.getattr(intern!(py, "step"))?.is_none() && !locs[k].contains_key(&id(&e)) {
                    raw.push(e);
                }
            }
        }
        let save_work = m.getattr(intern!(py, "SAVE_WORK"))?;
        let kw = PyDict::new_bound(py);
        kw.set_item(intern!(py, "encoded"), raw.len())?;
        kw.set_item(intern!(py, "built"), 0)?;
        save_work.call_method(intern!(py, "update"), (), Some(&kw))?;
        let mut done = encode_raw_map(py, &raw, &codec)?;
        drop(raw);
        let (hjson, out, new) = (PyList::empty_bound(py), PyDict::new_bound(py), PyDict::new_bound(py));
        let mut built = Vec::new();
        for h in &hists {
            let uid = h.getattr(intern!(py, "uid"))?;
            let loc = &locs[slot_of(&uid)?];
            let mut step_bytes = |e: &Bound<'py, PyAny>| -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
                let bc = e.getattr(intern!(py, "_bc"))?;      // R046: packed steps carry their CRC-32
                let (b, c) = (bc.get_item(0)?, bc.get_item(1)?);
                if !b.is_none() {
                    let b = if b.get_type().is(&slice_t) { b.call_method0(intern!(py, "view"))? } else { b };
                    if loc.get(&id(e)).is_some_and(|(p, _)| p.downcast::<Part>().is_ok_and(|p| p.borrow().stale)) {
                        // #175 phase 3: re-packed; phase 4: a step a save before #175 wrote quick goes out as a save
                        // writes a raw step today (a step it can't write smaller, or damaged, stays as it is)
                        let inp = crate::step::input(&b)?;
                        let bs = inp.get();
                        let new = if hindsight_core::step::old_strong(bs) {
                            py.allow_threads(|| hindsight_core::step::repack_core(bs)).ok().flatten()
                        } else if hindsight_core::step::old_quick(bs) {
                            let id = hindsight_core::codec::resolve_name(&codec.extract::<String>().unwrap_or_default());
                            py.allow_threads(|| hindsight_core::step::refresh_core(bs, id)).ok().flatten()
                        } else {
                            None
                        };
                        if let Some(v) = new {
                            let nb = PyBytes::new_bound(py, &v).into_any();
                            let nc = crc(py, &nb)?;
                            return Ok((nb, nc));
                        }
                    }
                    return Ok((b, c));
                }
                if let Some((p, k)) = loc.get(&id(e)) {      // saved before: copied out of its step part
                    let off: isize = field(p, intern!(py, "offs"))?.get_item(*k)?.extract()?;
                    let n: isize = field(p, intern!(py, "lens"))?.get_item(*k)?.extract()?;
                    let mv = builtin(py, intern!(py, "memoryview"))?.call1((field(p, intern!(py, "bytes"))?,))?;
                    let s = pyo3::types::PySlice::new_bound(py, off, off + n, 1);
                    return Ok((mv.get_item(s)?, field(p, intern!(py, "crcs"))?.get_item(*k)?));
                }
                if let Some((b, c)) = done.get(&id(e)) {
                    return Ok((b.clone(), c.clone()));
                }
                let b = e.call_method1(intern!(py, "to_bytes"), (&codec, RAW_EFFORT))?;
                let c = crc(py, &b)?;
                done.insert(id(e), (b.clone(), c.clone()));
                Ok((b, c))
            };
            let ps = history_parts_of(py, h, &cached_of(&uid)?, loc, &mut step_bytes, &mut built)?;
            let ps = PyList::new_bound(py, ps);
            new.set_item(&uid, &ps)?;
            let bytes = PyList::empty_bound(py);
            let listed = PyList::empty_bound(py);
            for p in ps.iter() {
                bytes.append(field(&p, intern!(py, "bytes"))?)?;
                listed.append(field(&p, intern!(py, "listed"))?)?;
            }
            out.set_item(&uid, bytes)?;
            let d = hist_doc(py, h)?;
            d.set_item(intern!(py, "parts"), listed)?;
            hjson.append(d)?;
        }
        let doc = registry_doc(py, reg, &INDEX_FORMAT.into_py(py).into_bound(py), hjson.as_any())?;
        let index = engine(py)?.getattr(intern!(py, "index_build"))?.call1((doc,))?;
        drop(locs);
        drop(done);
        for p in &built {       // only once every step part is built: a save that fails changes no step
            own(py, p)?;
        }
        reg.setattr(intern!(py, "parts"), new)?;
        Ok(PyTuple::new_bound(py, [index, out.into_any()]))
    })
}

// ------------------------------------------------------------------------------------------- hand over, take back
/// hand_over(reg, parts, put): put(history uid, number, bytes) gives Blender each step part in `parts`, and Hindsight
/// lets go of it straight away, there and in reg.parts.
#[pyfunction]
fn hand_over<'py>(py: Python<'py>, reg: &Bound<'py, PyAny>, parts: &Bound<'py, PyAny>, put: &Bound<'py, PyAny>)
                  -> PyResult<()> {
    guard(|| {
        for item in parts.call_method0(intern!(py, "items"))?.iter()? {
            let item = item?;
            let (uid, ps) = (item.get_item(0)?, item.get_item(1)?);
            let held = reg.getattr(intern!(py, "parts"))?.call_method1(intern!(py, "get"), (&uid, PyTuple::empty_bound(py)))?;
            let n = ps.len()?;
            let nheld = held.len()?;
            for i in 0..n {
                put.call1((&uid, i, ps.get_item(i)?))?;
                ps.set_item(i, py.None())?;
                if i < nheld {
                    held.get_item(i)?.setattr(intern!(py, "bytes"), py.None())?;
                }
            }
        }
        Ok(())
    })
}

fn count_unknown<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, packed_only: bool) -> PyResult<usize> {
    let is_unknown = md(py)?.getattr(intern!(py, "_is_unknown"))?;
    let mut n = 0;
    for e in h.getattr(intern!(py, "entries"))?.iter()? {
        let e = e?;
        if (!packed_only || e.getattr(intern!(py, "step"))?.is_none())
            && is_unknown.call1((e.getattr(intern!(py, "_bc"))?.get_item(0)?,))?.is_truthy()? {
            n += 1;
        }
    }
    Ok(n)
}

/// take_back(reg, take) -> steps lost: each step part handed over comes back (take(history uid, number), None when
/// it is gone); one gone or not the bytes handed over takes its packed steps with it, cut as damage cuts them.
#[pyfunction]
fn take_back<'py>(py: Python<'py>, reg: &Bound<'py, PyAny>, take: &Bound<'py, PyAny>) -> PyResult<i64> {
    guard(|| {
        let m = md(py)?;
        let slice_t = m.getattr(intern!(py, "Slice"))?;
        let eng = engine(py)?;
        let mut lost = 0i64;
        let items: Vec<Bound<'py, PyAny>> = reg.getattr(intern!(py, "parts"))?.call_method0(intern!(py, "items"))?
            .iter()?.collect::<PyResult<_>>()?;
        for item in &items {
            let (uid, ps) = (item.get_item(0)?, item.get_item(1)?);
            let mut gone = std::collections::HashSet::new();
            for (i, p) in ps.iter()?.enumerate() {
                let p = p?;
                if field(&p, intern!(py, "bytes"))?.is_none() {
                    let b = take.call1((&uid, i))?;
                    let listed = field(&p, intern!(py, "listed"))?;
                    let ok = !b.is_none()
                        && b.len()?.into_py(py).into_bound(py).eq(listed.get_item(intern!(py, "len"))?)?
                        && crc(py, &b)?.eq(listed.get_item(intern!(py, "crc"))?)?;
                    if ok {
                        p.setattr(intern!(py, "bytes"), b)?;
                    } else {
                        gone.insert(id(&p));
                    }
                }
            }
            let h = reg.getattr(intern!(py, "histories"))?.call_method1(intern!(py, "get"), (&uid,))?;
            if gone.is_empty() || h.is_none() {
                continue;
            }
            let slots = PyList::empty_bound(py);
            for e in h.getattr(intern!(py, "entries"))?.iter()? {
                let e = e?;
                let b = e.getattr(intern!(py, "_bc"))?.get_item(0)?;
                let cut = b.get_type().is(&slice_t) && gone.contains(&id(&b.getattr(intern!(py, "part"))?));
                slots.append(if cut { py.None().into_bound(py) } else { e })?;
            }
            let report = PyDict::new_bound(py);
            report.set_item(intern!(py, "damaged"), PyList::empty_bound(py))?;
            eng.getattr(intern!(py, "put_history"))?.call1((reg, &h, hist_doc(py, &h)?, &slots, report))?;
            lost += slots.len() as i64 - h.getattr(intern!(py, "entries"))?.len()? as i64;
            h.setattr(intern!(py, "unknown"), count_unknown(py, &h, true)?)?;
        }
        let parts = reg.getattr(intern!(py, "parts"))?;
        let items: Vec<Bound<'py, PyAny>> = parts.call_method0(intern!(py, "items"))?.iter()?.collect::<PyResult<_>>()?;
        for item in items {
            let kept = PyList::empty_bound(py);
            for p in item.get_item(1)?.iter()? {
                let p = p?;
                if !field(&p, intern!(py, "bytes"))?.is_none() {
                    kept.append(p)?;
                }
            }
            parts.set_item(item.get_item(0)?, kept)?;
        }
        Ok(lost)
    })
}

// ------------------------------------------------------------------------------------------- open
fn index_doc_of<'py>(py: Python<'py>, index: &Bound<'py, PyAny>, index_copy: &Bound<'py, PyAny>)
                     -> PyResult<Option<Bound<'py, PyAny>>> {
    let read = engine(py)?.getattr(intern!(py, "index_read"))?;
    for b in [index, index_copy] {
        if !b.is_instance_of::<PyBytes>() {
            continue;       // missing, or damage changed its type
        }
        let js = read.call1((b,))?;
        if !js.is_none() {
            return Ok(Some(loads(py, &js)?));
        }
    }
    Ok(None)
}

/// index_doc(index, index_copy): the index part's JSON as a dict (`index_copy`'s when `index` is damaged), None when
/// neither can be read.
#[pyfunction]
fn index_doc<'py>(py: Python<'py>, index: &Bound<'py, PyAny>, index_copy: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| Ok(index_doc_of(py, index, index_copy)?.unwrap_or_else(|| py.None().into_bound(py))))
}

/// The meta of an unknown step whose meta is lost (#11 review 3): the seq of the step before it, at the time it is
/// asked for (`slots` and `got` grow as the step parts are read).
#[pyclass(name = "_Lost", module = "hindsight_native")]
struct Lost {
    slots: Py<PyList>,
    got: Py<PyList>,
    hd: PyObject,
}

#[pymethods]
impl Lost {
    fn __call__<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        guard(|| {
            let mut prev = None;
            for l in [self.got.bind(py), self.slots.bind(py)] {
                for k in (0..l.len()).rev() {
                    let e = l.get_item(k)?;
                    if !e.is_none() {
                        prev = Some(e);
                        break;
                    }
                }
                if prev.is_some() {
                    break;
                }
            }
            let d = PyDict::new_bound(py);
            d.set_item(intern!(py, "seq"), match prev { Some(e) => e.getattr(intern!(py, "seq"))?, None => 0i64.into_py(py).into_bound(py) })?;
            d.set_item(intern!(py, "label"), md(py)?.getattr(intern!(py, "NEWER_STEP_LABEL"))?)?;
            let members = self.hd.bind(py).call_method1(intern!(py, "get"), (intern!(py, "members"),))?;
            let members = if members.is_truthy()? { members } else { PyList::new_bound(py, [""]).into_any() };
            d.set_item(intern!(py, "target"), members.get_item(0)?)?;
            Ok(d)
        })
    }

    fn __traverse__(&self, v: PyVisit<'_>) -> Result<(), PyTraverseError> {
        v.call(&self.slots)?;
        v.call(&self.got)?;
        v.call(&self.hd)
    }
}

/// One step part's steps (None where one is damaged or can't be found), or None when the step part is lost whole.
#[allow(clippy::too_many_arguments)]
fn read_part<'py>(py: Python<'py>, eng: &Bound<'py, PyAny>, p: &Bound<'py, PyAny>, pd: &Bound<'py, PyAny>, n: usize,
                  hd: &Bound<'py, PyAny>, i: usize, slots: &Bound<'py, PyList>, strings: &Bound<'py, PyAny>,
                  max_seq: &Bound<'py, PyAny>, held: &Bound<'py, PyList>, report: &Bound<'py, PyAny>)
                  -> PyResult<Option<Bound<'py, PyList>>> {
    let m = md(py)?;
    let lenp = p.len()?.into_py(py).into_bound(py);
    let whole = lenp.eq(int(py, &pd.get_item(intern!(py, "len"))?)?)?
        && crc(py, p)?.eq(int(py, &pd.get_item(intern!(py, "crc"))?)?)?;
    let (metas, rows, part) = if whole {
        let r = eng.getattr(intern!(py, "part_read"))?.call1((p,))?;
        let [first, offs, lens, crcs, metas] = [0, 1, 2, 3, 4].map(|k| r.get_item(k));
        let (first, offs, lens, crcs, metas) = (first?, offs?, lens?, crcs?, metas?);
        let rows = if offs.len()? == n {
            let mut v = Vec::with_capacity(n);
            for k in 0..n {
                v.push(Some((offs.get_item(k)?, lens.get_item(k)?, crcs.get_item(k)?)));
            }
            Some(v)
        } else {
            None
        };
        let listed = builtin(py, intern!(py, "dict"))?.call1((pd,))?;
        let part = new_part(py, p, &first, &listed, &offs, &lens, &crcs)?;   // #125: steps read out of it
        part.borrow_mut().stale = true;
        let part = part.into_any();
        (metas, rows, Some(part))
    } else {            // #69: checked finer; its steps found from the step table or by prefix
        let begin = int(py, &pd.call_method1(intern!(py, "get"), (intern!(py, "begin"), 0))?)?;
        let steps = pd.call_method1(intern!(py, "get"), (intern!(py, "steps"),))?.extract::<u32>().ok();     // none in an older build's file
        let len = int(py, &pd.get_item(intern!(py, "len"))?)?.extract().unwrap_or(usize::MAX);
        if format5::is_another(p.downcast::<PyBytes>()?.as_bytes(), n, begin.extract().unwrap_or(usize::MAX), len, steps) {
            return Ok(None);        // sound, but not this part's steps: all of them are lost
        }
        let r = eng.getattr(intern!(py, "part_salvage"))?.call1((p, n, begin))?;
        let (metas, rows) = (r.get_item(0)?, r.get_item(1)?);
        let mut v = Vec::new();
        for row in rows.iter()? {
            let row = row?;
            v.push(if row.is_none() { None } else { Some((row.get_item(0)?, row.get_item(1)?, row.get_item(2)?)) });
        }
        if let (Some(s), Some(all)) = (steps, v.iter().cloned().collect::<Option<Vec<_>>>()) {
            let mut found = Vec::with_capacity(all.len());
            for (_, l, c) in &all {
                found.push((l.extract()?, c.extract()?));
            }
            if format5::steps_crc(found) != s {
                return Ok(None);    // found without its step table: another part's steps
            }
        }
        (metas, Some(v), None)
    };
    let metas = if metas.is_none() { PyList::empty_bound(py).into_any() } else { loads(py, &metas)? };
    let Some(rows) = rows else { return Ok(None) };
    let got = PyList::empty_bound(py);
    let lost = Bound::new(py, Lost { slots: slots.clone().unbind(), got: got.clone().unbind(), hd: hd.clone().unbind() })?;
    let entry = eng.getattr(intern!(py, "registry_entry"))?;
    let slice_t = m.getattr(intern!(py, "Slice"))?;
    let mut all = true;
    for (k, r) in rows.into_iter().enumerate() {
        let Some((o, l, c)) = r else {
            got.append(py.None())?;
            all = false;
            continue;
        };
        let blob = match &part {
            Some(part) => slice_t.call1((part, &o, &l))?,
            None => {
                let (o, l): (isize, isize) = (o.extract()?, l.extract()?);
                p.get_item(pyo3::types::PySlice::new_bound(py, o, o + l, 1))?
            }
        };
        let meta = if k < metas.len()? { metas.get_item(k)? } else { py.None().into_bound(py) };
        let e = entry.call1((blob, meta, c, strings, max_seq, &lost))?;
        all &= !e.is_none();
        got.append(e)?;
    }
    if all {
        match part {
            Some(part) => {     // #65: the next save hands these bytes over again
                hold(py, &part, got.as_any())?;
                held.append(part)?;
            }
            None => {           // every step found: nothing lost; the next save rebuilds it
                let d = PyDict::new_bound(py);
                d.set_item(intern!(py, "uid"), hd.get_item(intern!(py, "uid"))?)?;
                d.set_item(intern!(py, "part"), i)?;
                report.get_item(intern!(py, "mended"))?.call_method1(intern!(py, "append"), (d,))?;
            }
        }
    }
    Ok(Some(got))
}

/// registry_from_format5(index, index_copy, take): the registry from its index part (`index_copy` when `index` is
/// damaged) and its step parts, asked for one at a time (take(history uid, number), None when missing). ValueError when
/// neither index part can be read, NewerFormatError for a format from the future; damaged step parts are checked
/// finer (dev/FORMAT5_DAMAGE.md).
#[pyfunction]
fn registry_from_format5<'py>(py: Python<'py>, index: &Bound<'py, PyAny>, index_copy: &Bound<'py, PyAny>,
                              take: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let m = md(py)?;
        let eng = engine(py)?;
        let Some(doc) = index_doc_of(py, index, index_copy)? else {
            return Err(PyValueError::new_err("damaged Hindsight history index (both copies)"));
        };
        let f = doc.call_method1(intern!(py, "get"), (intern!(py, "format"), 0))?;
        let found = int(py, &if f.is_truthy()? { f } else { 0i64.into_py(py).into_bound(py) })?;
        if found.gt(INDEX_FORMAT)? {
            return Err(PyErr::from_value_bound(m.getattr(intern!(py, "NewerFormatError"))?.call1((&found,))?));
        }
        let reg = eng.getattr(intern!(py, "Registry"))?.call0()?;
        let report = eng.getattr(intern!(py, "settings_from_doc"))?.call1((&reg, &doc, &found))?;
        report.set_item(intern!(py, "unknown"), PyList::empty_bound(py))?;
        report.set_item(intern!(py, "mended"), PyList::empty_bound(py))?;
        let (strings, max_seq) = (PyDict::new_bound(py), PyList::new_bound(py, [0]));
        if !index.is_instance_of::<PyBytes>() || eng.getattr(intern!(py, "index_read"))?.call1((index,))?.is_none() {
            let d = PyDict::new_bound(py);
            d.set_item(intern!(py, "index"), 0)?;
            report.get_item(intern!(py, "mended"))?.call_method1(intern!(py, "append"), (d,))?;
        }
        let floordiv = py.import_bound("operator")?.getattr(intern!(py, "floordiv"))?;
        let history_t = eng.getattr(intern!(py, "History"))?;
        let put_history = eng.getattr(intern!(py, "put_history"))?;
        let (mut listed, mut there) = (0u64, 0u64);     // over all histories: steps listed, bytes of step parts there
        for hd in doc.call_method1(intern!(py, "get"), (intern!(py, "histories"), PyList::empty_bound(py)))?.iter()? {
            let hd = hd?;
            let slots = PyList::empty_bound(py);
            let held = PyList::empty_bound(py);
            reg.getattr(intern!(py, "parts"))?.set_item(hd.get_item(intern!(py, "uid"))?, &held)?;
            let pds = hd.call_method1(intern!(py, "get"), (intern!(py, "parts"), PyList::empty_bound(py)))?;
            for (i, pd) in pds.iter()?.enumerate() {
                let pd = pd?;
                let n = int(py, &pd.get_item(intern!(py, "n"))?)?;
                let p = take.call1((hd.get_item(intern!(py, "uid"))?, i))?;
                // each step takes 8 bytes or more; the engine and the slots below trust n (#127 review 5)
                if n.lt(0)? || n.gt(floordiv.call1((int(py, &pd.get_item(intern!(py, "len"))?)?, 8))?)? {
                    return Err(PyValueError::new_err(format!("the index part lists {} steps for a step part of {} bytes",
                                                             n.str()?, pd.get_item(intern!(py, "len"))?.str()?)));
                }
                if n.add(slots.len())?.gt(MOST_STEPS)? {
                    return Err(PyMemoryError::new_err(format!(
                        "the index part lists more than {MOST_STEPS} steps for one history")));
                }
                // damage can change its type or its length
                let most = int(py, &pd.get_item(intern!(py, "len"))?)?.extract().unwrap_or(usize::MAX);
                let p = match p.downcast::<PyBytes>().ok().map(|b| b.as_bytes().len()) {
                    None => py.None().into_bound(py),
                    Some(held) if held > most => PyBytes::new_bound(py, &p.downcast::<PyBytes>()?.as_bytes()[..most]).into_any(),
                    Some(_) => p,
                };
                let size = if p.is_none() { 0 } else { p.len()? };
                if n.gt(size / 8)? {
                    let begin = int(py, &pd.call_method1(intern!(py, "get"), (intern!(py, "begin"), 0))?)?;
                    if n.gt(floordiv.call1((&begin, 8))?)? {
                        // #144: neither its bytes nor its step table (12 bytes a step, before "begin") hold n steps, so
                        // "len" lies; the n slots below would take memory no machine holds (macOS kills the process)
                        return Err(PyMemoryError::new_err(format!(
                            "the index part lists {} steps for a step part of {} bytes whose steps begin at byte {}",
                            n.str()?, size, begin.str()?)));
                    }
                }
                let nu: usize = n.extract()?;
                listed += nu as u64;
                there += size as u64;
                // the slots of lost steps are bounded over the whole file, not only for one history
                if !plausible(listed * LEAST_STEP, there, 1, MOST_STEPS as u64 * LEAST_STEP) {
                    return Err(PyMemoryError::new_err(format!(
                        "the index part lists {listed} steps in all for step parts of {there} bytes")));
                }
                let mut got = None;
                if !p.is_none() {
                    match read_part(py, &eng, &p, &pd, nu, &hd, i, &slots, strings.as_any(), max_seq.as_any(), &held,
                                    &report) {
                        Ok(g) => got = g,
                        // damage (the engine's Corrupt* are ValueErrors); anything else fails the load, which keeps
                        // every part (#11 review 1)
                        Err(e) if e.is_instance_of::<PyValueError>(py) => got = None,
                        Err(e) => return Err(e),
                    }
                }
                drop(p);
                match got {
                    Some(g) => slots.call_method1(intern!(py, "extend"), (g,))?,
                    None => slots.call_method1(intern!(py, "extend"), (PyList::new_bound(py, [py.None()]).mul(&n)?,))?,
                };
            }
            let members = builtin(py, intern!(py, "list"))?
                .call1((hd.call_method1(intern!(py, "get"), (intern!(py, "members"), PyList::empty_bound(py)))?,))?;
            let h = history_t.call1((hd.get_item(intern!(py, "uid"))?, members))?;
            put_history.call1((&reg, &h, &hd, &slots, &report))?;
            let unknown = count_unknown(py, &h, false)?;
            h.setattr(intern!(py, "unknown"), unknown)?;     // #66: kept as bytes, never decoded
            if unknown > 0 {
                let d = PyDict::new_bound(py);
                d.set_item(intern!(py, "uid"), h.getattr(intern!(py, "uid"))?)?;
                d.set_item(intern!(py, "members"), builtin(py, intern!(py, "list"))?.call1((h.getattr(intern!(py, "members"))?,))?)?;
                d.set_item(intern!(py, "n"), h.getattr(intern!(py, "unknown"))?)?;
                d.set_item(intern!(py, "held"), h.call_method0(intern!(py, "held"))?)?;
                report.get_item(intern!(py, "unknown"))?.call_method1(intern!(py, "append"), (d,))?;
            }
        }
        let top = max_seq.get_item(0)?;
        if reg.getattr(intern!(py, "next_seq"))?.le(&top)? {
            reg.setattr(intern!(py, "next_seq"), top.add(1)?)?;
        }
        reg.setattr(intern!(py, "load_report"), report)?;
        Ok(reg)
    })
}

/// join_parts(parts) -> bytes: the buffers in `parts` joined (the history as the .blend stores it, R061).
#[pyfunction]
fn join_parts<'py>(py: Python<'py>, parts: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        PyBytes::new_bound(py, b"").call_method1(intern!(py, "join"), (parts,))
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Part>()?;
    m.add_class::<Lost>()?;
    m.add_function(wrap_pyfunction!(format5_setup, m)?)?;
    m.add_function(wrap_pyfunction!(meta_json_default, m)?)?;
    m.add_function(wrap_pyfunction!(meta_for_json, m)?)?;
    m.add_function(wrap_pyfunction!(hist_doc, m)?)?;
    m.add_function(wrap_pyfunction!(registry_doc, m)?)?;
    m.add_function(wrap_pyfunction!(located, m)?)?;
    m.add_function(wrap_pyfunction!(history_parts, m)?)?;
    m.add_function(wrap_pyfunction!(encode_one, m)?)?;
    m.add_function(wrap_pyfunction!(encode_raw, m)?)?;
    m.add_function(wrap_pyfunction!(registry_to_format5, m)?)?;
    m.add_function(wrap_pyfunction!(hand_over, m)?)?;
    m.add_function(wrap_pyfunction!(take_back, m)?)?;
    m.add_function(wrap_pyfunction!(index_doc, m)?)?;
    m.add_function(wrap_pyfunction!(registry_from_format5, m)?)?;
    m.add_function(wrap_pyfunction!(join_parts, m)?)?;
    Ok(())
}
