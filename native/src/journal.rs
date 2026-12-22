//! The crash journal: hindsight/core/journal.py's Journal (24.2a, #152; its Python is tests/reference/journal.py).
//!
//! Record (little endian): MAGIC(4) | type u8 | header_len u32 | payload_len u64 | header JSON | payload | crc32 of
//! everything before it. Reading stops at the first short or broken record, opening cuts a broken tail off, and a
//! failed write is cut back so the records after it aren't hidden behind a broken one: the reference's guarantees,
//! call for call. The file work runs with the GIL released and a lock held, so a helper thread's append never
//! blocks the main thread's Python. A test-only fault hook (owner point 2, dev/RUST_PLAN.md), off unless a test arms
//! it, fails the nth write, flush or fsync with an errno; `_drop` lets the file go without a clean close.
//!
//! The writer thread (24.2b, #153; its Python is tests/reference/journal_writer.py): R079's helper that encodes and
//! writes the records of big steps, in order, now a Rust thread that touches no Python object (dev/RUST_DESIGN.md,
//! rule 3). `append_later` makes a record's header JSON and takes its payload or step parts on the main thread,
//! pinning their buffers; the thread encodes and writes it; the pins go back to the main thread, which releases them
//! at its next call. A write error is kept for the next `journal_drain`, as the Python writer kept it.

use std::fs::{self, File};
use std::io::{self, Write};
use std::mem::ManuallyDrop;
use std::path::{Path, PathBuf};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Condvar, Mutex, MutexGuard};
use std::thread;
use std::time::Duration;

use pyo3::exceptions::{PyKeyError, PyOSError, PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList, PyString};

use crate::step::{self, Enc, StepErr};
use crate::{guard, stepjson, Buf};
// the file, its records and the fault hook (#203)
use hindsight_core::journal::*;

/// journal_fault(op=None, n=1, errno=0, short=False): test only. The nth `op` ("write", "flush" or "fsync") from now
/// fails with OSError(errno); a short write writes half its bytes and the write after it fails, as a full disk does (a
/// short flush writes half of what is buffered, then fails); op None turns the hook off.
#[pyfunction]
#[pyo3(signature = (op=None, n=1, errno=0, short=false))]
fn journal_fault(op: Option<&str>, n: u64, errno: i32, short: bool) -> PyResult<()> {
    let at = match op {
        None => None,
        Some(o) => Some(OPS.iter().position(|x| *x == o).ok_or_else(|| PyValueError::new_err(format!("unknown op {o:?}")))?),
    };
    if at.is_some() && n == 0 {
        return Err(PyValueError::new_err("n counts from 1"));
    }
    set_fault(at, n, errno, short);
    Ok(())
}

/// journal_calls() -> dict: test only. The writes, flushes and fsyncs, the limit of each scan and the steps the writer
/// thread encoded ("encoded"), since the last call; counting goes on from now until journal_fault(None).
#[pyfunction]
fn journal_calls(py: Python<'_>) -> PyResult<PyObject> {
    let mut f = hook();
    ON.store(true, Ordering::Relaxed);
    let d = PyDict::new_bound(py);
    for (i, k) in OPS.iter().enumerate() {
        d.set_item(k, f.calls[i])?;
    }
    d.set_item("scans", std::mem::take(&mut f.scans))?;
    d.set_item("encoded", std::mem::take(&mut f.encoded))?;
    f.calls = [0; 4];
    Ok(d.into_any().unbind())
}

// ------------------------------------------------------------------------------------ errors
/// The OSError Python's own call would raise: errno and the OS's words (on Windows from its error code, as CPython
/// does), the file name.
fn os_error(py: Python<'_>, e: &io::Error, name: Option<&str>) -> PyErr {
    let r = (|| -> PyResult<PyErr> {
        let os = py.import_bound("os")?;
        let ty = py.get_type_bound::<PyOSError>();
        let v = if let Some(h) = e.get_ref().and_then(|x| x.downcast_ref::<Hooked>()) {
            ty.call1((h.0, os.call_method1("strerror", (h.0,))?))?
        } else if let Some(code) = e.raw_os_error() {
            if cfg!(windows) {
                let s = e.to_string();
                let words = s.rsplit_once(" (os error").map_or(s.as_str(), |x| x.0);
                ty.call1((0, words.trim_end_matches(|c: char| c == '.' || c.is_whitespace()), name, code))?
            } else {
                ty.call1((code, os.call_method1("strerror", (code,))?, name))?
            }
        } else {
            ty.call1((e.to_string(),))?
        };
        Ok(PyErr::from_value_bound(v))
    })();
    r.unwrap_or_else(|x| x)
}

/// An fsync error that means "this file system has nothing to sync" (some network and FUSE ones), not "the data
/// didn't reach the disk".
fn no_sync(py: Python<'_>, err: &PyErr) -> PyResult<bool> {
    let n = err.value_bound(py).getattr("errno")?;
    let m = py.import_bound("errno")?;
    for k in ["EINVAL", "ENOTSUP", "EOPNOTSUPP"] {
        if let Ok(v) = m.getattr(k) {
            if n.eq(v)? {
                return Ok(true);
            }
        }
    }
    Ok(false)
}


fn done(py: Python<'_>, r: Result<(), Fail>, path: &str) -> PyResult<()> {
    match r {
        Ok(()) => Ok(()),
        Err(Fail::Closed) => Err(PyValueError::new_err("journal is closed")),
        Err(Fail::Io(e)) => Err(os_error(py, &e, Some(path))),
        Err(Fail::Sync(e)) => {
            let err = os_error(py, &e, None);
            if no_sync(py, &err)? {
                Ok(())
            } else {
                Err(err)
            }
        }
    }
}

// ------------------------------------------------------------------------------------ the records read back
/// _scan and _records' list: (name, header, payload) of each record, the payload read straight into a bytes object,
/// up to the first header that isn't JSON.
struct PyRecords<'a, 'py> {
    py: Python<'py>,
    out: &'a Bound<'py, PyList>,
    ok: bool,
}

impl<'a, 'py> PyRecords<'a, 'py> {
    fn new(py: Python<'py>, out: &'a Bound<'py, PyList>) -> Self {
        PyRecords { py, out, ok: true }
    }
}

impl<'py> Records for PyRecords<'_, 'py> {
    type Payload = Bound<'py, PyBytes>;
    type Err = PyErr;

    fn payload(&mut self, n: usize, fill: &mut dyn FnMut(&mut [u8])) -> PyResult<Bound<'py, PyBytes>> {
        PyBytes::new_bound_with(self.py, n, |b| {
            fill(b);
            Ok(())
        })
    }

    fn bytes<'b>(p: &'b Bound<'py, PyBytes>) -> &'b [u8] {
        p.as_bytes()
    }

    fn record(&mut self, code: u8, hb: &[u8], payload: Bound<'py, PyBytes>) -> PyResult<()> {
        if !self.ok {
            return Ok(());
        }
        let py = self.py;
        let header = if hb.is_empty() {
            Some(PyDict::new_bound(py).into_any())
        } else {
            match stepjson::json_loads(py, PyBytes::new_bound(py, hb).as_any()) {
                Ok(v) => Some(v),
                Err(e) if e.is_instance_of::<PyValueError>(py) => None, // UnicodeDecodeError too
                Err(e) => return Err(e),
            }
        };
        match header {
            Some(hd) => self.out.append((NAMES[code as usize - 1], hd, payload))?,
            None => self.ok = false,
        }
        Ok(())
    }
}

/// int(v) clamped to 0..=u64::MAX, as min and max of the reference clamp it.
fn as_size(py: Python<'_>, v: &Bound<'_, PyAny>) -> PyResult<u64> {
    let n = py.get_type_bound::<pyo3::types::PyLong>().call1((v,))?;
    if n.lt(0)? {
        return Ok(0);
    }
    Ok(n.extract::<u64>().unwrap_or(u64::MAX))
}

/// A record's header JSON. Owner point (review of #144, problem 7): one longer than scan reads back is refused, since
/// opening the file would cut it off and every record after it; the reference writes it.
fn header_json(py: Python<'_>, header: &Bound<'_, PyAny>) -> PyResult<Vec<u8>> {
    let hb = if header.is_none() { b"{}".to_vec() } else { stepjson::journal_dumps(py, header)? };
    if hb.len() as u64 > MAX_HEADER {
        return Err(PyValueError::new_err(format!("journal header too long ({} bytes, at most {MAX_HEADER})", hb.len())));
    }
    Ok(hb)
}

/// A payload as append writes it: an exact bytes object as it is, anything else through bytes().
fn exact_bytes<'py>(py: Python<'py>, p: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyBytes>> {
    match p.downcast_exact::<PyBytes>() {
        Ok(b) => Ok(b.clone()),
        Err(_) => Ok(py.get_type_bound::<PyBytes>().call1((p,))?.downcast_into::<PyBytes>()?),
    }
}

fn rtype_code(r: &Bound<'_, PyAny>) -> PyResult<u8> {
    if let Ok(s) = r.downcast::<PyString>() {
        if let Ok(s) = s.to_cow() {
            if let Some(i) = NAMES.iter().position(|n| *n == s) {
                return Ok(i as u8 + 1);
            }
        }
    } else {
        r.hash()?; // unhashable: the TypeError of RTYPES[rtype]
    }
    Err(PyKeyError::new_err(r.clone().unbind()))
}

/// An argument as given, None included (None as a Rust value means "not given").
fn given<'py>(o: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyAny>>> {
    Ok(Some(o.clone()))
}

/// Append-only record file (see the module docstring of journal.py).
#[pyclass(module = "hindsight_native")]
pub struct Journal {
    #[pyo3(get)]
    path: String,
    inner: Arc<Mutex<Inner>>, // shared with the records waiting for the writer thread
    closed: Arc<AtomicBool>,  // Inner's
    kept: Mutex<Option<(u64, Py<PyList>)>>, // R065: (size, records) of the scan on open, until read() takes them
}

impl Journal {
    fn inner(&self) -> MutexGuard<'_, Inner> {
        self.inner.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn kept(&self) -> MutexGuard<'_, Option<(u64, Py<PyList>)>> {
        self.kept.lock().unwrap_or_else(|e| e.into_inner())
    }
}

#[pymethods]
impl Journal {
    /// keep (R065): the caller reads the journal right away (crash recovery): the scan that finds where the good
    /// records end keeps them for the first read(). discard (R067): the caller starts the journal again: what is in
    /// it is let go unread.
    #[new]
    #[pyo3(signature = (path, keep=None, discard=None))]
    fn new(py: Python<'_>, path: &Bound<'_, PyAny>, keep: Option<&Bound<'_, PyAny>>, discard: Option<&Bound<'_, PyAny>>) -> PyResult<Self> {
        guard(|| {
            let truthy = |v: Option<&Bound<'_, PyAny>>| v.map_or(Ok(false), |v| v.is_truthy());
            let (keep, discard) = (truthy(keep)?, truthy(discard)?);
            let osp = py.import_bound("os")?.getattr("path")?;
            let p: String = osp.call_method1("abspath", (path,))?.extract()?;
            let parent: String = osp.call_method1("dirname", (&p,))?.extract()?;
            if !parent.is_empty() {
                fs::create_dir_all(&parent).map_err(|e| os_error(py, &e, Some(&parent)))?;
            }
            let oserr = |e: io::Error| os_error(py, &e, Some(&p));
            let recs = if keep { Some(PyList::empty_bound(py)) } else { None };
            let mut sink = recs.as_ref().map(|r| PyRecords::new(py, r));
            let (inner, read) = open(&p, discard && !keep, sink.as_mut())?.map_err(oserr)?;
            let kept = recs.filter(|_| read).map(|r| (inner.size, r.unbind()));
            let closed = inner.closed.clone();
            Ok(Journal { path: p, inner: Arc::new(Mutex::new(inner)), closed, kept: Mutex::new(kept) })
        })
    }

    #[pyo3(signature = (rtype, header, payload=None))]
    fn append(
        &self,
        py: Python<'_>,
        rtype: &Bound<'_, PyAny>,
        header: &Bound<'_, PyAny>,
        #[pyo3(from_py_with = "given")] payload: Option<Bound<'_, PyAny>>,
    ) -> PyResult<u64> {
        guard(|| {
            if py.allow_threads(|| self.inner().fh.is_none()) {
                return Err(PyValueError::new_err("journal is closed"));
            }
            *self.kept() = None;
            let code = rtype_code(rtype)?;
            let hb = header_json(py, header)?;
            let payload = match payload {
                None => PyBytes::new_bound(py, b""),
                Some(p) => exact_bytes(py, &p)?,
            };
            let data = payload.as_bytes();
            let prefix = record_prefix(code, &hb, data.len());
            let (at, n) = (data.as_ptr() as usize, data.len());
            let r = py.allow_threads(|| {
                // SAFETY: an exact bytes object (immutable), kept alive by `payload` until this returns
                let data = unsafe { std::slice::from_raw_parts(at as *const u8, n) };
                self.inner().append(&self.path, &prefix, data, record_crc(&prefix, data))
            });
            r.or_else(|f| done(py, Err(f), &self.path).map(|_| 0))
        })
    }

    /// R079: the record goes to the writer thread, behind every record handed to it before, and is encoded and written
    /// there unless the journal is closed by then. `payload` is its bytes, or `parts` a step's (core/step.py's
    /// step_parts), encoded quick in `codec`. The header JSON is made and the payload or parts taken now, so a later
    /// change to the step doesn't change the record.
    #[pyo3(signature = (rtype, header, payload=None, parts=None, codec="auto"))]
    fn append_later(
        &self,
        py: Python<'_>,
        rtype: &Bound<'_, PyAny>,
        header: &Bound<'_, PyAny>,
        payload: Option<&Bound<'_, PyAny>>,
        parts: Option<&Bound<'_, PyAny>>,
        codec: &str,
    ) -> PyResult<()> {
        guard(|| {
            let code = rtype_code(rtype)?;
            let hb = header_json(py, header)?;
            let body = match (parts.filter(|p| !p.is_none()), payload.filter(|p| !p.is_none())) {
                (Some(p), _) => Body::Step(step::take_parts(p, codec, true)?),
                (None, Some(p)) => Body::Bytes(Buf::new(exact_bytes(py, p)?.as_any(), false)?),
                (None, None) => Body::Empty,
            };
            *self.kept() = None;
            let job = Job { inner: self.inner.clone(), path: self.path.clone(), code, hb, body: Pinned(ManuallyDrop::new(body)) };
            let r = writer_put(job);
            release(py);
            r.map_err(|e| PyRuntimeError::new_err(format!("hindsight_native: no journal writer thread ({e})")))
        })
    }

    /// Write the appended records out. Raises OSError if they could not be written (the records since the last good
    /// flush are dropped from the file again) or, with fsync, if the disk did not confirm them.
    #[pyo3(signature = (fsync=None))]
    fn flush(&self, py: Python<'_>, #[pyo3(from_py_with = "given")] fsync: Option<Bound<'_, PyAny>>) -> PyResult<()> {
        guard(|| {
            let fsync = match fsync {
                None => true,
                Some(v) => v.is_truthy()?,
            };
            let r = py.allow_threads(|| self.inner().flush(&self.path, fsync));
            done(py, r, &self.path)
        })
    }

    fn size(&self, py: Python<'_>) -> u64 {
        py.allow_threads(|| self.inner().size)
    }

    #[pyo3(signature = (upto=None))]
    fn read(&self, py: Python<'_>, upto: Option<&Bound<'_, PyAny>>) -> PyResult<Py<PyList>> {
        guard(|| {
            let kept = self.kept().take();
            let size = py.allow_threads(|| self.inner().size);
            if let (Some((at, recs)), None) = (kept, upto) {
                if at == size {
                    return Ok(recs);
                }
            }
            let r = py.allow_threads(|| match self.inner().fh.as_mut() {
                Some(w) => w.flush(),
                None => Ok(()),
            });
            r.map_err(|e| os_error(py, &e, Some(&self.path)))?;
            let limit = match upto {
                None => size,
                Some(u) => as_size(py, u)?.min(size),
            };
            let out = PyList::empty_bound(py);
            if let Ok(f) = File::open(&self.path) {
                scan(f, limit, Some(&mut PyRecords::new(py, &out)))?; // a read error ends it with what was read (OSError suppressed)
            }
            Ok(out.unbind())
        })
    }

    fn truncate(&self, py: Python<'_>, size: &Bound<'_, PyAny>) -> PyResult<()> {
        guard(|| {
            *self.kept() = None;
            let want = as_size(py, size)?;
            let r = py.allow_threads(|| {
                let mut g = self.inner();
                let size = want.min(g.size);
                if let Some(mut w) = g.fh.take() {
                    self.closed.store(true, Ordering::Relaxed);
                    w.flush().map_err(Fail::Io)?;
                }
                set_len(&self.path, size).map_err(Fail::Io)?;
                (g.size, g.good, g.torn) = (size, size, false);
                g.reopen(&self.path)
            });
            done(py, r, &self.path)
        })
    }

    fn close(&self, py: Python<'_>) -> PyResult<()> {
        guard(|| {
            let r = py.allow_threads(|| {
                let mut g = self.inner();
                if g.fh.is_none() {
                    return Ok(());
                }
                let r = g.flush(&self.path, true);
                g.fh = None;
                self.closed.store(true, Ordering::Relaxed);
                r
            });
            done(py, r, &self.path)
        })
    }

    /// Test only: the process dies. What is buffered is written out (as the reference's file object closing), with
    /// no fsync and no close of the journal's own.
    fn _drop(&self, py: Python<'_>) -> PyResult<()> {
        let r = py.allow_threads(|| match self.inner().fh.take() {
            Some(mut w) => w.flush().map_err(Fail::Io),
            None => Ok(()),
        });
        self.closed.store(true, Ordering::Relaxed);
        done(py, r, &self.path)
    }

    #[getter]
    fn closed(&self) -> bool {
        self.closed.load(Ordering::Relaxed)
    }

    fn __enter__(slf: Py<Self>) -> Py<Self> {
        slf
    }

    #[pyo3(signature = (*_exc))]
    fn __exit__(&self, py: Python<'_>, _exc: &Bound<'_, pyo3::types::PyTuple>) -> PyResult<()> {
        self.close(py)
    }
}

// ------------------------------------------------------------------------------------ the writer thread
/// What the writer writes a record's payload from.
enum Body {
    Empty,
    Bytes(Buf),
    Step(Enc),
}

/// A record's pinned buffers on their way to the writer thread and back. The writer only reads them; releasing them
/// needs the GIL, so they go back to the main thread (`release`). One dropped anywhere else is leaked, never released
/// without the GIL.
struct Pinned(ManuallyDrop<Body>);

// SAFETY: the buffers are only read off the main thread (Buf is Sync); the only release is `Pinned::release`, with
// the GIL.
unsafe impl Send for Pinned {}

impl Pinned {
    fn release(mut self, _py: Python<'_>) {
        // SAFETY: taken once, here, with the GIL held (the token)
        unsafe { ManuallyDrop::drop(&mut self.0) }
    }
}

/// A record handed to the writer: its header JSON made, its payload pinned, the file it goes to.
struct Job {
    inner: Arc<Mutex<Inner>>,
    path: String,
    code: u8,
    hb: Vec<u8>,
    body: Pinned,
}

enum WErr {
    Io(Fail, String),
    Step(StepErr),
    Panic,
}

struct Writer {
    tx: Option<mpsc::Sender<Job>>,
    thread: Option<thread::JoinHandle<()>>,
    pending: usize,      // handed over, not written yet (the Python writer's unfinished_tasks)
    error: Option<WErr>, // the last one, for the next drain
    done: Vec<Pinned>,   // written: to be released on the main thread
}

static W: Mutex<Writer> = Mutex::new(Writer { tx: None, thread: None, pending: 0, error: None, done: Vec::new() });
static IDLE: Condvar = Condvar::new();
static DELAY_US: AtomicU64 = AtomicU64::new(0);

fn writer() -> MutexGuard<'static, Writer> {
    W.lock().unwrap_or_else(|e| e.into_inner())
}

/// Encode and write one record, as the Python writer did: skipped if the journal was closed meanwhile.
fn write_job(job: &Job) -> Result<(), WErr> {
    let owned;
    let data: &[u8] = match &*job.body.0 {
        Body::Empty => &[],
        Body::Bytes(b) => b.bytes(),
        Body::Step(e) => {
            if ON.load(Ordering::Relaxed) {
                hook().encoded += 1;
            }
            owned = e.encode().map_err(WErr::Step)?;
            &owned
        }
    };
    let prefix = record_prefix(job.code, &job.hb, data.len());
    let crc = record_crc(&prefix, data);
    let mut g = job.inner.lock().unwrap_or_else(|e| e.into_inner());
    if g.fh.is_none() {
        return Ok(());
    }
    let io = |f| WErr::Io(f, job.path.clone());
    g.append(&job.path, &prefix, data, crc).map_err(io)?;
    g.flush(&job.path, false).map_err(io)
}

fn writer_loop(rx: mpsc::Receiver<Job>) {
    for job in rx {
        let us = DELAY_US.load(Ordering::Relaxed);
        if us > 0 {
            thread::sleep(Duration::from_micros(us));
        }
        let r = catch_unwind(AssertUnwindSafe(|| write_job(&job))).unwrap_or(Err(WErr::Panic));
        let mut w = writer();
        if let Err(e) = r {
            w.error = Some(e);
        }
        w.done.push(job.body);
        w.pending -= 1;
        IDLE.notify_all();
    }
}

/// Hand a record to the writer thread, starting it if it isn't running.
fn writer_put(job: Job) -> io::Result<()> {
    let mut w = writer();
    if w.thread.as_ref().map_or(true, |t| t.is_finished()) {
        let (tx, rx) = mpsc::channel();
        w.thread = Some(thread::Builder::new().name("hindsight-journal".into()).spawn(move || writer_loop(rx))?);
        w.tx = Some(tx);
    }
    w.tx.as_ref().expect("started above").send(job).map_err(|_| io::Error::other("the writer thread is gone"))?;
    w.pending += 1;
    Ok(())
}

/// Release the buffers of the records written since the last call (main thread; outside the lock, since a release
/// can run Python code).
fn release(py: Python<'_>) {
    let done = std::mem::take(&mut writer().done);
    for p in done {
        p.release(py);
    }
}

/// journal_pending() -> int: how many records handed to the writer are not written yet.
#[pyfunction]
fn journal_pending(py: Python<'_>) -> usize {
    let n = writer().pending;
    release(py);
    n
}

/// journal_drain(): wait until every record handed to the writer is written (the GIL released meanwhile); raise the
/// last write error since the last drain, as the Python writer's drain reported it.
#[pyfunction]
fn journal_drain(py: Python<'_>) -> PyResult<()> {
    py.allow_threads(|| {
        let mut w = writer();
        while w.pending > 0 {
            w = IDLE.wait(w).unwrap_or_else(|e| e.into_inner());
        }
    });
    let e = writer().error.take();
    release(py);
    match e {
        None => Ok(()),
        Some(WErr::Io(f, path)) => done(py, Err(f), &path),
        Some(WErr::Step(e)) => Err(step::err(e)),
        Some(WErr::Panic) => Err(PyRuntimeError::new_err("hindsight_native: internal error")),
    }
}

/// journal_stop(): the writer thread ends once every record handed to it is written; the next record starts it
/// again. A write error stays for the next drain.
#[pyfunction]
fn journal_stop(py: Python<'_>) {
    let (tx, t) = {
        let mut w = writer();
        (w.tx.take(), w.thread.take())
    };
    drop(tx);
    if let Some(t) = t {
        py.allow_threads(|| {
            let _ = t.join();
        });
    }
    release(py);
}

/// journal_writer_delay(seconds): test only. The writer thread waits this long before each record (0: not at all).
#[pyfunction]
fn journal_writer_delay(seconds: f64) {
    DELAY_US.store((seconds.max(0.0) * 1e6) as u64, Ordering::Relaxed);
}

// ------------------------------------------------------------------------------------ journals nobody needs any more
static REMOVING: Mutex<Vec<thread::JoinHandle<()>>> = Mutex::new(Vec::new());

fn removing() -> MutexGuard<'static, Vec<thread::JoinHandle<()>>> {
    REMOVING.lock().unwrap_or_else(|e| e.into_inner())
}

/// The file, and its name in its folder, are on the disk and not only in the system's memory.
fn to_disk(path: &Path) -> io::Result<()> {
    File::options().read(true).write(true).open(path)?.sync_all()?;
    #[cfg(unix)]
    File::open(std::path::absolute(path)?.parent().unwrap_or(Path::new("/")))?.sync_all()?;
    Ok(())
}

fn remove_files(saved: Option<&Path>, mut paths: Vec<PathBuf>) {
    if saved.is_some_and(|s| to_disk(s).is_err()) {
        paths.pop();
    }
    for p in paths {
        let _ = fs::remove_file(p);
    }
}

/// On a thread of its own, which never holds the GIL; here and now if none can be started.
fn remove_beside(saved: Option<PathBuf>, paths: Vec<PathBuf>) {
    let (s, p) = (saved.clone(), paths.clone());
    let mut v = removing();
    v.retain(|t| !t.is_finished());
    match thread::Builder::new().name("hindsight-journal-remove".into()).spawn(move || remove_files(s.as_deref(), p)) {
        Ok(t) => v.push(t),
        Err(_) => remove_files(saved.as_deref(), paths),
    }
}

/// journal_remove_later(path): delete the file beside the main thread (deleting a big one takes most of a second,
/// #19 R119). A file that can't be deleted is left.
#[pyfunction]
fn journal_remove_later(path: PathBuf) {
    remove_beside(None, vec![path]);
}

/// journal_remove_when_saved(saved, paths): wait beside the main thread until the file `saved` is on the disk, then
/// delete `paths`, oldest first. If the drive can't say that it is, the last one stays.
#[pyfunction]
fn journal_remove_when_saved(saved: PathBuf, paths: Vec<PathBuf>) {
    remove_beside(Some(saved), paths);
}

/// journal_removals_wait() -> int: every file handed over above is dealt with; how many threads were waited for.
#[pyfunction]
fn journal_removals_wait(py: Python<'_>) -> usize {
    let v = std::mem::take(&mut *removing());
    let n = v.len();
    py.allow_threads(|| v.into_iter().for_each(|t| drop(t.join())));
    n
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Journal>()?;
    m.add_function(wrap_pyfunction!(journal_remove_later, m)?)?;
    m.add_function(wrap_pyfunction!(journal_remove_when_saved, m)?)?;
    m.add_function(wrap_pyfunction!(journal_removals_wait, m)?)?;
    m.add_function(wrap_pyfunction!(journal_fault, m)?)?;
    m.add_function(wrap_pyfunction!(journal_calls, m)?)?;
    m.add_function(wrap_pyfunction!(journal_pending, m)?)?;
    m.add_function(wrap_pyfunction!(journal_drain, m)?)?;
    m.add_function(wrap_pyfunction!(journal_stop, m)?)?;
    m.add_function(wrap_pyfunction!(journal_writer_delay, m)?)?;
    Ok(())
}
