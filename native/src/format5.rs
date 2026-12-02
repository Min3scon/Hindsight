//! Format 5's parts for Python: index_build, index_read, part_build, part_read and part_salvage (#64, #69, #135).
//! The bytes are the core's (core/src/format5.rs, #203); these are the Python functions over them. The metas go in
//! and come out as JSON: they are stored through zstd when that is smaller (#175, the core's json_pack); the index
//! part's JSON stays plain, so older builds read its format number (persist5.rs's INDEX_FORMAT).

use super::*;
use hindsight_core::format5 as f5;

/// The index part around its JSON.
#[pyfunction]
fn index_build<'py>(py: Python<'py>, doc: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyBytes>> {
    guard(|| {
        let d = Buf::new(doc, false)?;
        let n = f5::index_len(d.len()).map_err(|e| bad(&e))?;
        PyBytes::new_bound_with(py, n, |out| {
            f5::index_write(d.bytes(), out);
            Ok(())
        })
    })
}

/// The index part's JSON, or None when it is damaged, cut short or not an index part.
#[pyfunction]
fn index_read<'py>(py: Python<'py>, part: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyBytes>>> {
    guard(|| {
        let p = Buf::new(part, false)?;
        Ok(f5::index_read(p.bytes()).map(|d| PyBytes::new_bound(py, d)))
    })
}

/// A step part of `steps` (bytes-like, the history's steps from number `first` on), their CRC-32s and the
/// metas JSON: (part, where its steps begin, CRC-32 of the part). The steps are copied, never decoded.
#[pyfunction]
fn part_build<'py>(
    py: Python<'py>,
    first: u64,
    steps: &Bound<'py, PyList>,
    crcs: Vec<u32>,
    metas: &Bound<'py, PyAny>,
) -> PyResult<(Bound<'py, PyBytes>, usize, u32)> {
    guard(|| {
        if crcs.len() != steps.len() {
            return Err(bad("format 5: one CRC-32 per step"));
        }
        let bufs = steps.iter().map(|s| Buf::new(&s, false)).collect::<PyResult<Vec<_>>>()?;
        let m = f5::json_pack(Buf::new(metas, false)?.bytes()).map_err(|e| bad(&e))?;
        let lens: Vec<usize> = bufs.iter().map(|b| b.len()).collect();
        let lay = f5::part_layout(&lens, m.len()).map_err(|e| bad(&e))?;
        let slices: Vec<&[u8]> = bufs.iter().map(|b| b.bytes()).collect();
        let mut whole = 0u32;
        let part = PyBytes::new_bound_with(py, lay.total, |out| {
            whole = f5::part_write(first, &slices, &crcs, &m, &lay, out);
            Ok(())
        })?;
        Ok((part, lay.begin, whole))
    })
}

/// A step part read back: (first step's number, offsets, lengths, CRC-32s of its steps, metas JSON or None
/// when the metas are damaged). CorruptBlob when the step table is damaged or doesn't fit the part.
#[pyfunction]
fn part_read<'py>(py: Python<'py>, part: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let p = Buf::new(part, false)?;
        let r = f5::part_read(p.bytes()).ok_or_else(|| CorruptBlob::new_err("format 5: the step part's step table is damaged"))?;
        let metas = r.metas.and_then(f5::json_unpack).map(|m| PyBytes::new_bound(py, &m));
        Ok((r.first, r.offs, r.lens, r.crcs, metas).into_py(py))
    })
}

/// The steps of a step part that failed its CRC-32 (core's part_salvage), told `n` and `begin` by the index part:
/// (metas JSON or None when they are damaged, n x ((offset, length, CRC-32) or None for a step that is damaged, cut
/// off or can't be found)). The n slots are Python's `[None] * n` (MemoryError for a count no memory holds, as the
/// reference's), never an allocation sized by the index part's JSON: only the steps found are held (#135 review 2).
/// A load never asks for more slots than the part's bytes, or its step table before `begin`, can hold (MemoryError
/// first, #144).
#[pyfunction]
fn part_salvage<'py>(
    py: Python<'py>,
    part: &Bound<'py, PyAny>,
    n: usize,
    begin: usize,
) -> PyResult<(Option<Bound<'py, PyBytes>>, Bound<'py, PyAny>)> {
    guard(|| {
        let p = Buf::new(part, false)?;
        let (metas, rows) = f5::part_salvage(p.bytes(), n, begin);
        let metas = metas.and_then(f5::json_unpack).map(|m| PyBytes::new_bound(py, &m));
        let s = PyList::new_bound(py, [py.None()]).as_any().mul(n)?;
        for (i, r) in rows {
            s.set_item(i, r)?;
        }
        Ok((metas, s))
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(index_build, m)?)?;
    m.add_function(wrap_pyfunction!(index_read, m)?)?;
    m.add_function(wrap_pyfunction!(part_build, m)?)?;
    m.add_function(wrap_pyfunction!(part_read, m)?)?;
    m.add_function(wrap_pyfunction!(part_salvage, m)?)?;
    Ok(())
}
