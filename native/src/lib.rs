//! hindsight_native: the number work of hindsight/core/delta.py, bit for bit.
//!
//! Every function here is a twin of the Python code it replaces and must return exactly the same
//! bytes. Python keeps the header parsing, the argument checks and the error types; these functions
//! get raw byte buffers (anything with the buffer protocol, contiguous) and:
//!   diff    changed elements and their wrapping differences new - old
//!   apply   a delta applied in place, forwards or backwards (ADD) or as XOR
//!   pack    index coding, prediction, zigzag and byte planes of a format 3 record
//!   unpack  the reverse, with every length and index from the data checked
//!
//! Values are little-endian (numpy's byte view on every platform Blender supports). Nothing panics
//! on bad data: every slice is bounds-checked, and a panic (a bug) is still caught and turned into a
//! RuntimeError instead of crossing into Python.

#![allow(unexpected_cfgs)]

#[cfg(target_endian = "big")]
compile_error!("hindsight_native assumes a little-endian target");

use std::mem::MaybeUninit;
use std::panic::{catch_unwind, AssertUnwindSafe};

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::ffi;
use pyo3::prelude::*;

use hindsight_core::by_size;
use hindsight_core::delta::*;
pub(crate) use hindsight_core::codec;

/// pyo3 0.22's names for what 0.29 calls `Py<PyAny>` and `into_pyobject`. A conversion fails only without memory,
/// and panics then, as 0.22's did.
pub(crate) type PyObject = Py<PyAny>;
pub(crate) trait IntoPy<'py>: IntoPyObject<'py> + Sized {
    fn into_py(self, py: Python<'py>) -> PyObject {
        pyo3::IntoPyObjectExt::into_py_any(self, py).expect("a Python object from a Rust value")
    }
}
impl<'py, T: IntoPyObject<'py>> IntoPy<'py> for T {}

pyo3::create_exception!(hindsight_native, CorruptStep, PyValueError, "A step blob is damaged or not a step at all.");
pyo3::create_exception!(hindsight_native, UnknownEncoding, PyValueError, "A step in an encoding this build has no decoder for (a newer Hindsight's).");
pyo3::create_exception!(hindsight_native, CorruptBlob, PyValueError, "Compressed data is damaged.");
pyo3::create_exception!(hindsight_native, CorruptDelta, PyValueError, "A packed delta is damaged or not a delta at all.");
use pyo3::types::{PyByteArray, PyBytes, PyDict, PyList, PyString};

/// Bumped when a function's meaning changes; hindsight/core/native.py refuses a different one.
const API: u32 = 25;

// ----------------------------------------------------------------------------------- buffers
/// A contiguous buffer borrowed from a Python object for the duration of one call (GIL held).
struct Buf {
    view: Box<ffi::Py_buffer>,
}

impl Buf {
    fn new(obj: &Bound<'_, PyAny>, writable: bool) -> PyResult<Self> {
        let mut raw: Box<MaybeUninit<ffi::Py_buffer>> = Box::new(MaybeUninit::uninit());
        let flags = if writable { ffi::PyBUF_WRITABLE } else { ffi::PyBUF_SIMPLE };
        // SAFETY: `obj` is alive and the GIL is held (it is a Bound); `raw` is storage for one
        // Py_buffer. PyBUF_SIMPLE asks for a contiguous buffer of bytes, or fails.
        let rc = unsafe { ffi::PyObject_GetBuffer(obj.as_ptr(), raw.as_mut_ptr(), flags) };
        if rc != 0 {
            return Err(PyErr::fetch(obj.py()));
        }
        // SAFETY: PyObject_GetBuffer succeeded, so it filled the struct.
        let view = unsafe { raw.assume_init() };
        let b = Buf { view };
        if b.view.len < 0 || (b.view.len > 0 && b.view.buf.is_null()) {
            return Err(PyValueError::new_err("hindsight_native: bad buffer"));
        }
        Ok(b)
    }

    fn len(&self) -> usize {
        self.view.len as usize
    }

    fn bytes(&self) -> &[u8] {
        if self.len() == 0 {
            return &[];
        }
        // SAFETY: the exporter guarantees `len` readable bytes at `buf` while the view is held.
        unsafe { std::slice::from_raw_parts(self.view.buf as *const u8, self.len()) }
    }

    fn bytes_mut(&mut self) -> &mut [u8] {
        if self.len() == 0 {
            return &mut [];
        }
        // SAFETY: requested with PyBUF_WRITABLE; callers check it doesn't overlap other views.
        unsafe { std::slice::from_raw_parts_mut(self.view.buf as *mut u8, self.len()) }
    }

    fn overlaps(&self, other: &Buf) -> bool {
        let (a0, b0) = (self.view.buf as usize, other.view.buf as usize);
        self.len() > 0 && other.len() > 0 && a0 < b0 + other.len() && b0 < a0 + self.len()
    }
}

// SAFETY: a shared Buf only reads the bytes the exporter keeps valid while the view is held, from any thread; the
// release (Drop) needs ownership, and stays with the GIL holder (journal.rs's Pinned sends one across threads).
unsafe impl Sync for Buf {}

impl Drop for Buf {
    fn drop(&mut self) {
        // SAFETY: obtained by PyObject_GetBuffer and released once; the GIL is held (Bufs never
        // outlive the call that made them).
        unsafe { ffi::PyBuffer_Release(&mut *self.view) }
    }
}

/// Runs `f`, turning a panic (a bug, never expected) into a RuntimeError.
fn guard<T>(f: impl FnOnce() -> PyResult<T>) -> PyResult<T> {
    match catch_unwind(AssertUnwindSafe(f)) {
        Ok(r) => r,
        Err(_) => Err(PyRuntimeError::new_err("hindsight_native: internal error")),
    }
}

fn bad(msg: &str) -> PyErr {
    PyValueError::new_err(msg.to_string())
}

fn check_size(isz: usize, w: usize) -> PyResult<usize> {
    row_size(isz, w).map_err(bad)
}

mod step;
mod crc;
mod hash;
mod same;
mod morph;
mod framing;
mod movie;
mod format5;
mod stepjson;
mod types;
mod topo;
mod journal;
mod history;
mod store;
mod packer;
mod undo;
mod multires;
mod scrubber;
mod globaltl;
mod datarec;
mod registry;
mod persist5;
mod replay;
mod snapdigest;
mod walks;

/// diff(old, new, itemsize, width, threads=None) -> None if no element changed, else (indices as
/// uint32 bytes, new - old of the changed elements, wrapping). As delta.diff: indices of the
/// elements (rows of `width` values) whose bits differ. threads: how many threads in all, at most 4
/// (None: one below 4 MB per array, else two if there are two cores); the result is the same for any
/// number. The GIL is released from 4 MB, or when more than one thread is asked for.
#[pyfunction]
#[pyo3(signature = (old, new, isz, w, threads=None))]
fn diff<'py>(
    py: Python<'py>,
    old: &Bound<'py, PyAny>,
    new: &Bound<'py, PyAny>,
    isz: usize,
    w: usize,
    threads: Option<usize>,
) -> PyResult<Option<(Bound<'py, PyByteArray>, Bound<'py, PyByteArray>)>> {
    guard(|| {
        let row = check_size(isz, w)?;
        let (ob, nb) = (Buf::new(old, false)?, Buf::new(new, false)?);
        let (a, b) = (ob.bytes(), nb.bytes());
        if a.len() != b.len() || a.len() % row != 0 {
            return Err(bad("hindsight_native.diff: sizes don't match"));
        }
        let t = threads.unwrap_or_else(|| diff_auto_threads(a.len())).clamp(1, DIFF_MAX_THREADS);
        let parts = if t > 1 || a.len() >= DIFF_MIN_BYTES {
            py.detach(|| diff_parts(a, b, isz, w, t))
        } else {
            diff_parts(a, b, isz, w, 1)
        };
        let k: usize = parts.iter().map(|p| p.0.len()).sum();
        if k == 0 {
            return Ok(None);
        }
        let ib = PyByteArray::new_with(py, k * 4, |o| {
            let mut j = 0;
            for (idx, _) in &parts {
                for &i in idx {
                    o[4 * j..4 * j + 4].copy_from_slice(&i.to_le_bytes());
                    j += 1;
                }
            }
            Ok(())
        })?;
        let vb = PyByteArray::new_with(py, k * row, |o| {
            let mut at = 0;
            for (_, v) in &parts {
                o[at..at + v.len()].copy_from_slice(v);
                at += v.len();
            }
            Ok(())
        })?;
        Ok(Some((ib, vb)))
    })
}

/// apply(array, indices, values, itemsize, width, xor, forward) -> True when applied in place,
/// False (array untouched) for anything the fast path doesn't cover: indices not sorted and
/// unique, past the end, a value count that doesn't match, overlapping buffers. The caller then
/// runs the Python code, which keeps its exact behaviour for those cases.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn apply(
    arr: &Bound<'_, PyAny>,
    idx: &Bound<'_, PyAny>,
    vals: &Bound<'_, PyAny>,
    isz: usize,
    w: usize,
    xor: bool,
    forward: bool,
) -> PyResult<bool> {
    guard(|| {
        check_size(isz, w)?;
        let mut ab = match Buf::new(arr, true) {
            Ok(b) => b,
            Err(_) => return Ok(false), // read-only or not contiguous: Python decides
        };
        let (ib, vb) = (Buf::new(idx, false)?, Buf::new(vals, false)?);
        // an index or value buffer that shares memory with the target is read from a copy
        let (ic, vc);
        let (iv, v): (&[u8], &[u8]) = if ab.overlaps(&ib) || ab.overlaps(&vb) {
            ic = ib.bytes().to_vec();
            vc = vb.bytes().to_vec();
            (&ic, &vc)
        } else {
            (ib.bytes(), vb.bytes())
        };
        apply_into(ab.bytes_mut(), iv, v, isz, w, xor, forward).map_err(|m| bad(&m))
    })
}

/// pack(indices, values, itemsize, width, predict) -> None if the indices aren't sorted and
/// unique, else (index coding, index bytes, predictor tags + byte planes): the parts of a format 3
/// record after its header and key, as delta.pack_delta writes them (k >= 1).
#[pyfunction]
fn pack<'py>(
    py: Python<'py>,
    idx: &Bound<'py, PyAny>,
    vals: &Bound<'py, PyAny>,
    isz: usize,
    w: usize,
    predict: bool,
) -> PyResult<Option<(u8, Bound<'py, PyBytes>, Bound<'py, PyBytes>)>> {
    guard(|| {
        let row = check_size(isz, w)?;
        let (ib, vb) = (Buf::new(idx, false)?, Buf::new(vals, false)?);
        let iv = ib.bytes();
        let k = iv.len() / 4;
        if iv.len() % 4 != 0 || k == 0 || k.checked_mul(row) != Some(vb.len()) {
            return Err(bad("hindsight_native.pack: sizes don't match"));
        }
        let (code, ibytes) = match pack_index(iv, k) {
            Some(r) => r,
            None => return Ok(None),
        };
        let v = vb.bytes();
        let tv = PyBytes::new_with(py, w + k * row, |o| {
            by_size!(isz, pack_vals(v, k, w, predict, o));
            Ok(())
        })?;
        Ok(Some((code, PyBytes::new(py, &ibytes), tv)))
    })
}

/// unpack(index bytes, coding, k, tags + planes, itemsize, width, op_add, idx_out, vals_out):
/// decodes a format 3 record body (k >= 1) into the two given arrays (k uint32 and k * width
/// values). Damaged data raises ValueError with delta.py's CorruptDelta message.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn unpack(
    ibuf: &Bound<'_, PyAny>,
    code: u8,
    k: usize,
    vbuf: &Bound<'_, PyAny>,
    isz: usize,
    w: usize,
    add: bool,
    idx_out: &Bound<'_, PyAny>,
    vals_out: &Bound<'_, PyAny>,
) -> PyResult<()> {
    guard(|| {
        let row = check_size(isz, w)?;
        let (ib, vb) = (Buf::new(ibuf, false)?, Buf::new(vbuf, false)?);
        let (mut io, mut vo) = (Buf::new(idx_out, true)?, Buf::new(vals_out, true)?);
        k.checked_mul(row).ok_or_else(|| bad("hindsight_native.unpack: too large"))?;
        // "too large" is still named before an overlap, as before
        if io.overlaps(&vo) || [&ib, &vb].iter().any(|b| io.overlaps(b) || vo.overlaps(b)) {
            return Err(bad("hindsight_native.unpack: sizes don't match"));
        }
        unpack_into(ib.bytes(), code, k, vb.bytes(), isz, w, add, io.bytes_mut(), vo.bytes_mut()).map_err(bad)
    })
}

/// The plain arrays of a dict {key: numpy array}: (views to hold, arrays). An entry that isn't a
/// str key and a writable C-contiguous array with an item size of 1, 2, 4 or 8 is left out (a
/// record that names it stops the run), as are arrays sharing memory.
fn dict_arrays(arrays: &Bound<'_, PyDict>) -> (Vec<Buf>, Vec<Arr>, Vec<Py<PyAny>>) {
    let (mut bufs, mut arrs, mut keys) = (Vec::new(), Vec::new(), Vec::new());
    // a list of the items first: nothing run below can change what is iterated
    for item in arrays.items().iter() {
        let Ok((k, v)) = item.extract::<(Bound<'_, PyAny>, Bound<'_, PyAny>)>() else { continue };
        let Ok(ks) = k.cast::<PyString>() else { continue };
        let Ok(kb) = ks.to_str() else { continue };
        let Ok(isz) = v.getattr("itemsize").and_then(|x| x.extract::<usize>()) else { continue };
        if !matches!(isz, 1 | 2 | 4 | 8) {
            continue;
        }
        let Ok(b) = Buf::new(&v, true) else { continue };
        arrs.push(Arr { key: kb.as_bytes().to_vec(), ptr: b.view.buf as usize, len: b.len(), isz });
        keys.push(k.unbind());
        bufs.push(b);
    }
    // arrays sharing memory are left out, all of them
    let shared: Vec<bool> = (0..bufs.len()).map(|i| (0..bufs.len()).any(|j| j != i && bufs[i].overlaps(&bufs[j]))).collect();
    let mut i = 0;
    arrs.retain(|_| { i += 1; !shared[i - 1] });
    let mut i = 0;
    keys.retain(|_| { i += 1; !shared[i - 1] });
    let mut i = 0;
    bufs.retain(|_| { i += 1; !shared[i - 1] });
    (bufs, arrs, keys)
}

/// apply_steps(blobs, arrays, forward, threads=None) -> (number of steps applied, keys of the
/// arrays changed). Crosses the packed steps in `blobs` (a list of bytes, in the order crossed)
/// one after the other on the channel arrays of one state (`arrays`, MeshState.arrays), in place,
/// exactly as History.goto does step by step. Stops before the first step it doesn't take (see
/// above), which it leaves untouched. The GIL is released while it works. Decompressing and
/// decoding run ahead on up to `threads` helper threads (None: none for short runs or small
/// steps, else up to 3, one less than the cores); the steps are applied in order on the calling
/// thread.
#[pyfunction]
#[pyo3(signature = (blobs, arrays, forward, threads=None))]
fn apply_steps(
    py: Python<'_>,
    blobs: &Bound<'_, PyList>,
    arrays: &Bound<'_, PyDict>,
    forward: bool,
    threads: Option<usize>,
) -> PyResult<(usize, Vec<Py<PyAny>>)> {
    guard(|| {
        // the blobs: bytes objects (immutable), kept alive by these references
        let owned: Vec<Bound<'_, PyBytes>> = blobs.iter().map_while(|b| b.cast_into::<PyBytes>().ok()).collect();
        let slices: Vec<&[u8]> = owned.iter().map(|b| b.as_bytes()).collect();
        let (bufs, arrs, keys) = dict_arrays(arrays);
        let mut touched = vec![false; arrs.len()];
        let nt = threads.unwrap_or_else(|| auto_threads(&slices)).min(MAX_THREADS);
        let done = py.detach(|| run_steps(&slices, &arrs, &mut touched, forward, nt));
        drop(bufs);
        let changed = touched.iter().zip(keys).filter(|(t, _)| **t).map(|(_, k)| k).collect();
        Ok((done, changed))
    })
}

#[pymodule]
fn hindsight_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("API", API)?;
    m.add_function(wrap_pyfunction!(apply_steps, m)?)?;
    m.add_function(wrap_pyfunction!(diff, m)?)?;
    m.add_function(wrap_pyfunction!(apply, m)?)?;
    m.add_function(wrap_pyfunction!(pack, m)?)?;
    m.add_function(wrap_pyfunction!(unpack, m)?)?;
    step::register(m)?;
    crc::register(m)?;
    hash::register(m)?;
    same::register(m)?;
    morph::register(m)?;
    framing::register(m)?;
    movie::register(m)?;
    format5::register(m)?;
    stepjson::register(m)?;
    types::register(m)?;
    topo::register(m)?;
    journal::register(m)?;
    history::register(m)?;
    store::register(m)?;
    packer::register(m)?;
    undo::register(m)?;
    multires::register(m)?;
    scrubber::register(m)?;
    globaltl::register(m)?;
    datarec::register(m)?;
    registry::register(m)?;
    persist5::register(m)?;
    replay::register(m)?;
    snapdigest::register(m)?;
    walks::register(m)?;
    Ok(())
}
