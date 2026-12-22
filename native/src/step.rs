//! The step container: the twin of hindsight/core/step.py (now in tests/reference).
//!
//! Step blob, formats 3 and 4:
//!   b"HSS3" | u32 CRC-32 of everything after this field | u16 header length | header | body
//!   header = <BBBBQdI> version (3, or 4 with data records), kind, flags (1 before, 2 after, 4 snaps,
//!   8 written quickly, 16 data records), reserved, seq, time, raw body length; then label (u16 length
//!   + utf-8), mode and target (u8 length + utf-8), extra (u32 length + JSON), deltas (u16 count),
//!   then the sizes the flags announce (before, after, snaps, records).
//!   body = codec blob of: packed deltas, before, after and extra snapshot blobs, data records JSON.
//! Format 1 and 2 (read only): b"HSS1" | u32 JSON length | header JSON | codec blob of the body.
//!
//! JSON that holds Python objects (extras and data records) stays bytes here: the facade reads and
//! writes it. Everything else, including the records of every delta, is decoded and encoded here.
//! All lengths from the data are checked in u128 (or with `get`) before they size an allocation.

use super::*;
use crate::codec;
pub(crate) use hindsight_core::step::*;

// ---------------------------------------------------------------------------------- Python side
use pyo3::types::{PyByteArray, PyList, PyTuple};

pub(crate) fn err(e: StepErr) -> PyErr {
    match e {
        StepErr::Corrupt(s) => CorruptStep::new_err(s),
        StepErr::Unknown(n) => UnknownEncoding::new_err(format!("step blob: encoding {n}, written by a newer Hindsight")),
        StepErr::Value(s) => PyValueError::new_err(s),
        StepErr::Mem => pyo3::exceptions::PyMemoryError::new_err("hindsight_native: out of memory"),
    }
}

fn codec_err(e: codec::Err) -> PyErr {
    match e {
        codec::Err::Empty => PyValueError::new_err("empty blob"),
        codec::Err::Blob(s) => CorruptBlob::new_err(s),
        codec::Err::Mem => pyo3::exceptions::PyMemoryError::new_err("hindsight_native: out of memory"),
    }
}

fn no_mem() -> PyErr {
    pyo3::exceptions::PyMemoryError::new_err("hindsight_native: out of memory")
}

/// The bytes of an argument: borrowed from a `bytes` (immutable, safe to read without the GIL),
/// copied from anything else with the buffer protocol.
pub(crate) enum In<'a> {
    B(&'a [u8]),
    V(Vec<u8>),
}

impl In<'_> {
    pub(crate) fn get(&self) -> &[u8] {
        match self {
            In::B(b) => b,
            In::V(v) => v,
        }
    }
}

pub(crate) fn input<'a>(obj: &'a Bound<'_, PyAny>) -> PyResult<In<'a>> {
    if let Ok(b) = obj.downcast::<PyBytes>() {
        return Ok(In::B(b.as_bytes()));
    }
    let buf = Buf::new(obj, false)?;
    Ok(In::V(buf.bytes().to_vec()))
}

use hindsight_core::codec::resolve_name;

/// step_encoding(blob) -> the encoding number its bytes say they use (encoding() above); CorruptStep if not a step.
#[pyfunction]
fn step_encoding(blob: &Bound<'_, PyAny>) -> PyResult<u8> {
    guard(|| {
        let inp = input(blob)?;
        encoding(inp.get()).map_err(err)
    })
}

#[pyfunction]
#[pyo3(signature = (name=None))]
fn codec_resolve(name: Option<&str>) -> &'static str {
    codec::name_of(resolve_name(name.unwrap_or("auto")))
}

#[pyfunction]
#[pyo3(signature = (data, name="auto", strong=false))]
fn codec_compress<'py>(py: Python<'py>, data: &Bound<'py, PyAny>, name: &str, strong: bool) -> PyResult<Bound<'py, PyBytes>> {
    guard(|| {
        let inp = input(data)?;
        let b = inp.get();
        let id = resolve_name(name);
        let out = py.allow_threads(|| codec::compress(b, id, strong)).map_err(codec_err)?;
        Ok(PyBytes::new_bound(py, &out))
    })
}

#[pyfunction]
#[pyo3(signature = (blob, expected=None))]
fn codec_decompress<'py>(py: Python<'py>, blob: &Bound<'py, PyAny>, expected: Option<i128>) -> PyResult<Bound<'py, PyBytes>> {
    guard(|| {
        let inp = input(blob)?;
        let b = inp.get();
        let exp = match expected {
            Some(e) if e < 0 || e > codec::MAX_RAW as i128 => Some(u64::MAX), // refused as implausible
            Some(e) => Some(e as u64),
            None => None,
        };
        let out = py.allow_threads(|| codec::decompress(b, exp)).map_err(codec_err)?;
        Ok(PyBytes::new_bound(py, &out))
    })
}

fn snap_obj(py: Python<'_>, body: &[u8], r: &Range) -> PyResult<PyObject> {
    let b = &body[r.clone()];
    let d = parse_snapshot(b).map_err(PyValueError::new_err)?;
    let counts = PyList::empty_bound(py);
    for (k, v) in &d.counts {
        counts.append((k, *v))?;
    }
    let arrays = PyList::empty_bound(py);
    for (k, dt, rg) in &d.arrays {
        arrays.append((k, dt, PyByteArray::new_bound(py, &b[rg.clone()])))?;
    }
    Ok((counts, arrays).into_py(py))
}

/// snapshot_decode(blob) -> ([(count name, n)], [(key, dtype string, bytearray)]).
#[pyfunction]
fn snapshot_decode(py: Python<'_>, blob: &Bound<'_, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let inp = input(blob)?;
        let b = inp.get();
        snap_obj(py, b, &(0..b.len()))
    })
}

fn opt_snap(py: Python<'_>, body: &[u8], r: &Option<Range>) -> PyResult<PyObject> {
    match r {
        Some(r) => snap_obj(py, body, r),
        None => Ok(py.None()),
    }
}

/// step_decode(blob) -> (version, seq, time, kind, label, mode, target, extra JSON bytes, written
/// quickly, [(key, add, exists before, exists after, k, width, itemsize, index bytearray, value
/// bytearray)], before, after, [(uid, snapshot)] or None, records JSON bytes or None). A snapshot is
/// (counts, arrays) as snapshot_decode returns it. Damage raises CorruptStep.
#[pyfunction]
fn step_decode(py: Python<'_>, blob: &Bound<'_, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let inp = input(blob)?;
        let b = inp.get();
        let d = py.allow_threads(|| decode(b)).map_err(err)?;
        let deltas = PyList::empty_bound(py);
        for x in &d.deltas {
            let (ib, vb) = if x.k == 0 {
                (py.None(), py.None())
            } else {
                (PyByteArray::new_bound(py, &x.idx).into_py(py), PyByteArray::new_bound(py, &x.vals).into_py(py))
            };
            deltas.append((x.key.as_str(), x.add as u8, x.exists.0, x.exists.1, x.k, x.w, x.isz, ib, vb))?;
        }
        let snaps = match &d.snaps {
            Some(v) => {
                let l = PyList::empty_bound(py);
                for (uid, r) in v {
                    l.append((uid.as_str(), snap_obj(py, &d.body, r)?))?;
                }
                l.into_py(py)
            }
            None => py.None(),
        };
        let records = match &d.records {
            Some(r) => PyBytes::new_bound(py, &d.body[r.clone()]).into_py(py),
            None => py.None(),
        };
        let out: Vec<PyObject> = vec![
            d.version.into_py(py),
            d.seq.into_py(py),
            d.time.into_py(py),
            d.kind.as_str().into_py(py),
            d.label.as_str().into_py(py),
            d.mode.as_str().into_py(py),
            d.target.as_str().into_py(py),
            PyBytes::new_bound(py, &d.extra).into_py(py),
            d.quick.into_py(py),
            deltas.into_py(py),
            opt_snap(py, &d.body, &d.before)?,
            opt_snap(py, &d.body, &d.after)?,
            snaps,
            records,
        ];
        Ok(PyTuple::new_bound(py, out).into_py(py))
    })
}

/// step_info(blob): format 3 and 4 -> (3, kind, seq, time, label, mode, target, extra JSON bytes,
/// delta count, before size, after size, [(uid, size)] or None, raw body length, written quickly,
/// records size); format 1 and 2 -> (1, header JSON bytes). Checks the checksum, not the body.
#[pyfunction]
pub(crate) fn step_info(py: Python<'_>, blob: &Bound<'_, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let inp = input(blob)?;
        let b = inp.get();
        match b.get(..4) {
            Some(m) if m == MAGIC_V1 => {
                let hl = u32le(b, 4).ok_or_else(|| CorruptStep::new_err("step blob: too short"))?;
                let hj = b.get(8..8 + hl).ok_or_else(|| CorruptStep::new_err("step blob: header cut short"))?;
                Ok((1u8, PyBytes::new_bound(py, hj)).into_py(py))
            }
            Some(m) if m == MAGIC_V3 => {
                let h = parse_head(b).map_err(err)?;
                let snaps = match &h.snaps {
                    Some(v) => v.iter().map(|(u, n)| (*u, *n)).collect::<Vec<_>>().into_py(py),
                    None => py.None(),
                };
                let out: Vec<PyObject> = vec![
                    3u8.into_py(py),
                    KINDS[h.kind as usize].into_py(py),
                    h.seq.into_py(py),
                    h.time.into_py(py),
                    h.label.into_py(py),
                    h.mode.into_py(py),
                    h.target.into_py(py),
                    PyBytes::new_bound(py, h.extra).into_py(py),
                    h.n_deltas.into_py(py),
                    h.before.into_py(py),
                    h.after.into_py(py),
                    snaps,
                    h.raw.into_py(py),
                    h.quick.into_py(py),
                    h.records.into_py(py),
                ];
                Ok(PyTuple::new_bound(py, out).into_py(py))
            }
            _ => Err(CorruptStep::new_err("step blob: not a Hindsight step (wrong header)")),
        }
    })
}

/// One delta of a step to write, its arrays borrowed from the caller for the call.
struct InDelta {
    key: String,
    e0: bool,
    e1: bool,
    add: bool,
    isz: usize,
    w: usize,
    idx: Buf,
    vals: Buf,
}

impl InDelta {
    fn rec(&self) -> RecRef<'_> {
        RecRef {
            key: &self.key,
            exists: (self.e0, self.e1),
            add: self.add,
            isz: self.isz,
            w: self.w,
            k: self.idx.len() / 4,
            idx: self.idx.bytes(),
            vals: self.vals.bytes(),
        }
    }
}

/// (key, indices, values, itemsize, width, exists before, exists after, add) per delta. The
/// arrays are only read, and only while the call runs; they must not change meanwhile (raw steps
/// never do).
fn take_deltas(deltas: &Bound<'_, PyAny>) -> PyResult<Vec<InDelta>> {
    let mut out = Vec::new();
    for it in deltas.iter()? {
        let (key, idx, vals, isz, w, e0, e1, add): (String, Bound<'_, PyAny>, Bound<'_, PyAny>, usize, usize, bool, bool, bool) = it?.extract()?;
        let row = check_size(isz, w)?;
        if w > MAX_WIDTH {
            return Err(PyValueError::new_err("hindsight_native: width too large"));
        }
        let (idx, vals) = (Buf::new(&idx, false)?, Buf::new(&vals, false)?);
        if idx.len() % 4 != 0 || (idx.len() / 4).checked_mul(row) != Some(vals.len()) {
            return Err(PyValueError::new_err(format!("pack_delta {key}: sizes don't match")));
        }
        out.push(InDelta { key, e0, e1, add, isz, w, idx, vals });
    }
    Ok(out)
}

/// record(kind, seq, time, label, mode, target, extra JSON bytes, channels, quick, codec, strong)
/// -> the step blob of a stroke, or None if no channel changed: the diff of every channel, the
/// packing and the codec in one call, the GIL released. `channels` is [(key, old, new, itemsize,
/// width, exists before, exists after)] with flat arrays; old or new None stands for zeros (a
/// channel that appears or goes). A channel whose sizes differ is left out.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn record<'py>(
    py: Python<'py>,
    kind: &str,
    seq: u64,
    time: f64,
    label: &str,
    mode: &str,
    target: &str,
    extra: &Bound<'py, PyAny>,
    channels: &Bound<'py, PyAny>,
    quick: bool,
    name: &str,
    strong: bool,
) -> PyResult<Option<Bound<'py, PyBytes>>> {
    guard(|| {
        let ex = input(extra)?;
        struct Ch {
            key: String,
            old: Option<Buf>,
            new: Option<Buf>,
            isz: usize,
            w: usize,
            e: (bool, bool),
        }
        let mut chs = Vec::new();
        for it in channels.iter()? {
            let (key, old, new, isz, w, e0, e1): (String, Bound<'_, PyAny>, Bound<'_, PyAny>, usize, usize, bool, bool) = it?.extract()?;
            let row = check_size(isz, w)?;
            if w > MAX_WIDTH {
                return Err(PyValueError::new_err("hindsight_native: width too large"));
            }
            let o = if old.is_none() { None } else { Some(Buf::new(&old, false)?) };
            let n = if new.is_none() { None } else { Some(Buf::new(&new, false)?) };
            if let (Some(a), Some(b)) = (&o, &n) {
                if a.len() != b.len() {
                    continue;
                }
            }
            let len = o.as_ref().or(n.as_ref()).map_or(0, |b| b.len());
            if len % row != 0 {
                return Err(PyValueError::new_err(format!("record {key}: size is not a whole number of elements")));
            }
            chs.push(Ch { key, old: o, new: n, isz, w, e: (e0, e1) });
        }
        let id = resolve_name(name);
        let exb = ex.get();
        // plain slices of the borrowed arrays: what the GIL-free part gets
        let views: Vec<(&str, Option<&[u8]>, Option<&[u8]>, usize, usize, (bool, bool))> =
            chs.iter().map(|c| (c.key.as_str(), c.old.as_ref().map(|b| b.bytes()), c.new.as_ref().map(|b| b.bytes()), c.isz, c.w, c.e)).collect();
        let out = py.allow_threads(|| -> Result<Option<Vec<u8>>, StepErr> {
            let mut raw = Vec::new();
            let mut n = 0usize;
            for &(key, old, new, isz, w, e) in &views {
                let len = old.or(new).map_or(0, |b| b.len());
                let zeros;
                let (a, b): (&[u8], &[u8]) = match (old, new) {
                    (Some(a), Some(b)) => (a, b),
                    (Some(a), None) => {
                        zeros = vec![0u8; len];
                        (a, &zeros)
                    }
                    (None, Some(b)) => {
                        zeros = vec![0u8; len];
                        (&zeros, b)
                    }
                    (None, None) => continue,
                };
                let c = (key, isz, w, e);
                let r = match diff_core(a, b, c.1, c.2) {
                    Some((idx, vals)) => {
                        let ib: Vec<u8> = idx.iter().flat_map(|i| i.to_le_bytes()).collect();
                        let rec = RecRef { key: c.0, exists: c.3, add: true, isz: c.1, w: c.2, k: idx.len(), idx: &ib, vals: &vals };
                        pack_record(&rec, !quick, &mut raw)?;
                        true
                    }
                    None if c.3.0 != c.3.1 => {
                        let rec = RecRef { key: c.0, exists: c.3, add: true, isz: c.1, w: c.2, k: 0, idx: &[], vals: &[] };
                        pack_record(&rec, !quick, &mut raw)?;
                        true
                    }
                    None => false,
                };
                n += r as usize;
            }
            if n == 0 {
                return Ok(None);
            }
            let l = Layout { kind, seq, time, label, mode, target, extra: exb, n_deltas: n, before: None, after: None, snaps: None, records: None, quick };
            assemble(&l, &raw, id, strong).map(Some)
        });
        Ok(out.map_err(err)?.map(|v| PyBytes::new_bound(py, &v)))
    })
}

/// What step_encode encodes a step from, taken with the GIL: names and numbers copied, every buffer pinned (read
/// without the GIL; released when this is dropped, which needs the GIL). The journal's writer thread encodes one
/// (journal.rs, 24.2b), and gives it back to the main thread to be dropped.
pub(crate) struct Enc {
    kind: String,
    seq: u64,
    time: f64,
    label: String,
    mode: String,
    target: String,
    extra: Buf,
    deltas: Vec<InDelta>,
    before: Option<Vec<Buf>>,
    after: Option<Vec<Buf>>,
    snaps: Option<Vec<(String, Vec<Buf>)>>,
    records: Option<Buf>,
    quick: bool,
    codec: u8,
    strong: bool,
}

fn bufs(parts: &Bound<'_, PyAny>) -> PyResult<Vec<Buf>> {
    parts.iter()?.map(|p| Buf::new(&p?, false)).collect()
}

/// The bytes of pinned buffers, joined into `out`; also their total length.
fn join_bufs(parts: &[Buf], out: &mut Vec<u8>) -> Result<usize, StepErr> {
    let mut n = 0;
    for b in parts {
        out.try_reserve(b.len()).map_err(|_| StepErr::Mem)?;
        out.extend_from_slice(b.bytes());
        n += b.len();
    }
    Ok(n)
}

impl Enc {
    #[allow(clippy::too_many_arguments)]
    fn take(
        kind: &str,
        seq: u64,
        time: f64,
        label: &str,
        mode: &str,
        target: &str,
        extra: &Bound<'_, PyAny>,
        deltas: &Bound<'_, PyAny>,
        before: &Bound<'_, PyAny>,
        after: &Bound<'_, PyAny>,
        snaps: &Bound<'_, PyAny>,
        records: &Bound<'_, PyAny>,
        quick: bool,
        name: &str,
        strong: bool,
    ) -> PyResult<Self> {
        let extra = Buf::new(extra, false)?;
        let deltas = take_deltas(deltas)?;
        let before = if before.is_none() { None } else { Some(bufs(before)?) };
        let after = if after.is_none() { None } else { Some(bufs(after)?) };
        let snaps = if snaps.is_none() {
            None
        } else {
            let mut v = Vec::new();
            for it in snaps.iter()? {
                let (uid, sparts): (String, Bound<'_, PyAny>) = it?.extract()?;
                v.push((uid, bufs(&sparts)?));
            }
            Some(v)
        };
        let records = if records.is_none() { None } else { Some(Buf::new(records, false)?) };
        let (kind, label, mode, target) = (kind.to_owned(), label.to_owned(), mode.to_owned(), target.to_owned());
        Ok(Enc { kind, seq, time, label, mode, target, extra, deltas, before, after, snaps, records, quick, codec: resolve_name(name), strong })
    }

    /// The step blob: the delta packing, the parts copied once into the body, the codec and the checksum. Reads
    /// the pinned buffers only, so it runs without the GIL.
    pub(crate) fn encode(&self) -> Result<Vec<u8>, StepErr> {
        let mut raw = Vec::new();
        for d in &self.deltas {
            let r = d.rec();
            pack_record(&r, r.add && !self.quick, &mut raw)?;
        }
        let before = match &self.before {
            None => None,
            Some(p) => Some(join_bufs(p, &mut raw)?),
        };
        let after = match &self.after {
            None => None,
            Some(p) => Some(join_bufs(p, &mut raw)?),
        };
        let snaps = match &self.snaps {
            None => None,
            Some(s) => {
                let mut v = Vec::with_capacity(s.len());
                for (uid, p) in s {
                    v.push((uid.as_str(), join_bufs(p, &mut raw)?));
                }
                Some(v)
            }
        };
        let records = match &self.records {
            None => None,
            Some(r) => Some(join_bufs(std::slice::from_ref(r), &mut raw)?),
        };
        let l = Layout {
            kind: &self.kind,
            seq: self.seq,
            time: self.time,
            label: &self.label,
            mode: &self.mode,
            target: &self.target,
            extra: self.extra.bytes(),
            n_deltas: self.deltas.len(),
            before,
            after,
            snaps,
            records,
            quick: self.quick,
        };
        assemble(&l, &raw, self.codec, self.strong)
    }
}

/// step_parts(step), the tuple step_encode is called with (core/step.py), taken for a thread: in `codec`, not strong;
/// quick for the journal's writer (parts_to_bytes(parts, codec, QUICK)), not for the packer.
pub(crate) fn take_parts(parts: &Bound<'_, PyAny>, codec: &str, quick: bool) -> PyResult<Enc> {
    type P<'py> = Bound<'py, PyAny>;
    #[allow(clippy::type_complexity)]
    let (kind, seq, time, label, mode, target, extra, deltas, before, after, snaps, records): (String, u64, f64, String, String, String, P, P, P, P, P, P) =
        parts.extract()?;
    Enc::take(&kind, seq, time, &label, &mode, &target, &extra, &deltas, &before, &after, &snaps, &records, quick, codec, false)
}

/// step_encode(kind, seq, time, label, mode, target, extra JSON bytes, deltas, before, after, snaps,
/// records, quick, codec, strong) -> the step blob. `deltas` is [(key, indices, values, itemsize,
/// width, exists before, exists after, add)]; `before`, `after` and each snapshot of `snaps` ([(uid, parts)]) are
/// lists of buffers (packed records, snapshot blob pieces), `records` is JSON bytes or None. The buffers are
/// pinned with the GIL, then packed, copied once into the body, compressed and checksummed without it.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn step_encode<'py>(
    py: Python<'py>,
    kind: &str,
    seq: u64,
    time: f64,
    label: &str,
    mode: &str,
    target: &str,
    extra: &Bound<'py, PyAny>,
    deltas: &Bound<'py, PyAny>,
    before: &Bound<'py, PyAny>,
    after: &Bound<'py, PyAny>,
    snaps: &Bound<'py, PyAny>,
    records: &Bound<'py, PyAny>,
    quick: bool,
    name: &str,
    strong: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    guard(|| {
        let e = Enc::take(kind, seq, time, label, mode, target, extra, deltas, before, after, snaps, records, quick, name, strong)?;
        let out = py.allow_threads(|| e.encode()).map_err(err)?;
        Ok(PyBytes::new_bound(py, &out))
    })
}

/// Test hook: while on, recompress reads its result back as a different step.
#[pyfunction]
fn _test_fault(on: bool) {
    FAULT.store(on, std::sync::atomic::Ordering::Relaxed);
}

/// Measurements (R072): _strong_level(level=None) -> the level every strong zstd blob gets (0: the
/// rule, codec::strong_level), after setting it to `level` (0, or 1 to 22) if given. Not used by the add-on.
#[pyfunction]
#[pyo3(signature = (level=None))]
fn _strong_level(level: Option<i32>) -> PyResult<i32> {
    use std::sync::atomic::Ordering::Relaxed;
    if let Some(lv) = level {
        if !(0..=22).contains(&lv) {
            return Err(PyValueError::new_err("zstd level must be 0 (the rule) or 1 to 22"));
        }
        codec::STRONG_NOW.store(lv, Relaxed);
    }
    Ok(codec::STRONG_NOW.load(Relaxed))
}

/// Tests and measurements (R116): _quick_level(level=None) -> the level every quick zstd blob gets (0:
/// codec::QUICK_LEVEL), after setting it to `level` (0, or 1 to 22) if given. Not used by the add-on.
#[pyfunction]
#[pyo3(signature = (level=None))]
fn _quick_level(level: Option<i32>) -> PyResult<i32> {
    use std::sync::atomic::Ordering::Relaxed;
    if let Some(lv) = level {
        if !(0..=22).contains(&lv) {
            return Err(PyValueError::new_err("zstd level must be 0 (QUICK_LEVEL) or 1 to 22"));
        }
        codec::QUICK_NOW.store(lv, Relaxed);
    }
    Ok(codec::QUICK_NOW.load(Relaxed))
}

/// recompress(blob) -> a smaller blob for the same step, or None (see step.recompress).
#[pyfunction]
fn recompress<'py>(py: Python<'py>, blob: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyBytes>>> {
    guard(|| {
        let inp = input(blob)?;
        let b = inp.get();
        let r = py.allow_threads(|| recompress_core(b)).map_err(err)?;
        Ok(r.map(|v| PyBytes::new_bound(py, &v)))
    })
}

/// pack_record(key, idx, vals, itemsize, width, exists before, exists after, add, predict) -> the
/// format 3 record of delta.pack_delta (bytes). Indices must be sorted and unique.
#[pyfunction]
#[pyo3(name = "pack_record")]
#[allow(clippy::too_many_arguments)]
fn pack_record_py<'py>(
    py: Python<'py>,
    key: &str,
    idx: &Bound<'py, PyAny>,
    vals: &Bound<'py, PyAny>,
    isz: usize,
    w: usize,
    e0: bool,
    e1: bool,
    add: bool,
    predict: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    guard(|| {
        let row = check_size(isz, w)?;
        if w > MAX_WIDTH {
            return Err(PyValueError::new_err("hindsight_native: width too large"));
        }
        let (ib, vb) = (Buf::new(idx, false)?, Buf::new(vals, false)?);
        if ib.len() % 4 != 0 || (ib.len() / 4).checked_mul(row) != Some(vb.len()) {
            return Err(PyValueError::new_err(format!("pack_delta {key}: sizes don't match")));
        }
        let (iv, vv) = (ib.bytes(), vb.bytes());
        let rec = RecRef { key, exists: (e0, e1), add, isz, w, k: iv.len() / 4, idx: iv, vals: vv };
        let mut out = Vec::new();
        py.allow_threads(|| pack_record(&rec, predict, &mut out)).map_err(err)?;
        Ok(PyBytes::new_bound(py, &out))
    })
}

/// unpack_record(buffer, offset) -> (key, add, exists before, exists after, k, width, itemsize,
/// index bytearray or None, value bytearray or None, offset after the record): delta.unpack_at.
/// Damage raises CorruptDelta with delta.py's messages.
#[pyfunction]
fn unpack_record(py: Python<'_>, buf: &Bound<'_, PyAny>, off: usize) -> PyResult<PyObject> {
    guard(|| {
        let inp = input(buf)?;
        let body = inp.get();
        if off > body.len() {
            return Err(CorruptDelta::new_err("delta: too short"));
        }
        let r = py.allow_threads(|| -> Result<(DDelta, usize), DErr> {
            let (p, next) = plan_record(body, off).map_err(DErr::Msg)?;
            Ok((decode_plan(&p)?, next))
        });
        let (d, next) = match r {
            Ok(x) => x,
            Err(DErr::Msg(m)) => return Err(CorruptDelta::new_err(m)),
            Err(DErr::Mem) => return Err(no_mem()),
        };
        let (ib, vb) = if d.k == 0 {
            (py.None(), py.None())
        } else {
            (PyByteArray::new_bound(py, &d.idx).into_py(py), PyByteArray::new_bound(py, &d.vals).into_py(py))
        };
        Ok((d.key.as_str(), d.add as u8, d.exists.0, d.exists.1, d.k, d.w, d.isz, ib, vb, next).into_py(py))
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(unpack_record, m)?)?;
    m.add_function(wrap_pyfunction!(pack_record_py, m)?)?;
    m.add_function(wrap_pyfunction!(codec_resolve, m)?)?;
    m.add_function(wrap_pyfunction!(codec_compress, m)?)?;
    m.add_function(wrap_pyfunction!(codec_decompress, m)?)?;
    m.add_function(wrap_pyfunction!(snapshot_decode, m)?)?;
    m.add_function(wrap_pyfunction!(step_decode, m)?)?;
    m.add_function(wrap_pyfunction!(step_info, m)?)?;
    m.add_function(wrap_pyfunction!(step_encoding, m)?)?;
    m.add_function(wrap_pyfunction!(step_encode, m)?)?;
    m.add_function(wrap_pyfunction!(record, m)?)?;
    m.add_function(wrap_pyfunction!(recompress, m)?)?;
    m.add_function(wrap_pyfunction!(_test_fault, m)?)?;
    m.add_function(wrap_pyfunction!(_strong_level, m)?)?;
    m.add_function(wrap_pyfunction!(_quick_level, m)?)?;
    let py = m.py();
    m.add("CorruptStep", py.get_type_bound::<CorruptStep>())?;
    m.add("UnknownEncoding", py.get_type_bound::<UnknownEncoding>())?;
    m.add("ENCODINGS", PyTuple::new_bound(py, ENCODINGS))?;
    m.add("CorruptBlob", py.get_type_bound::<CorruptBlob>())?;
    m.add("CorruptDelta", py.get_type_bound::<CorruptDelta>())?;
    Ok(())
}
