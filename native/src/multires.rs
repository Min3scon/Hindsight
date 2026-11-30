//! The blocks of a .blend file a Multires visit writes (#140, 24.12): bl/multires.py's `blend_blocks` and `hash_of`.
//! The Python they replace is tests/reference/multires_blocks.py. The digest is still Python's own
//! `hashlib.blake2b(digest_size=16)`, fed the same bytes (adjacent blocks of the mesh in one `update`, which gives the
//! same digest as one per block).
//! Also bl/runtime.py's `_multires_stops` (D221, #141 owner point 7), whose Python is tests/reference/multires_stops.py.
use pyo3::exceptions::PyException;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::pyclass::CompareOp;
use pyo3::types::{PyByteArray, PyBytes, PyDict, PyList, PyMemoryView, PyModule, PySlice, PyTuple};
use crate::guard;

const OWN_IDS: [&[u8; 4]; 2] = [b"ME\0\0", b"KE\0\0"]; // the mesh and its shape keys; DATA blocks follow their owner

/// (offset, code, length) of each block, or empty if the bytes aren't read that way.
fn blocks(raw: &[u8]) -> Vec<(usize, [u8; 4], usize)> {
    if raw.len() < 7 || &raw[..7] != b"BLENDER" {
        return vec![];
    }
    // header length, block head length, where the block length is and whether it is 8 bytes
    let (mut pos, head, at, wide) = if raw.get(7..9) == Some(b"17") {
        (17usize, 32usize, 16usize, true) // code, SDNA index, old address, length, count
    } else if raw.get(7..8) == Some(b"-") && raw.get(8..9) == Some(b"v") {
        (12, 24, 4, false) // code, length, old address, SDNA index, count
    } else {
        return vec![];
    };
    let mut out = vec![];
    while pos + head <= raw.len() {
        let h = &raw[pos..pos + head];
        let n = if wide {
            i64::from_le_bytes(h[at..at + 8].try_into().unwrap()) as i128
        } else {
            i32::from_le_bytes(h[at..at + 4].try_into().unwrap()) as i128
        };
        if n < 0 || (pos + head) as i128 + n > raw.len() as i128 {
            return vec![];
        }
        let code: [u8; 4] = h[..4].try_into().unwrap();
        out.push((pos, code, head + n as usize));
        if &code == b"ENDB" {
            return out;
        }
        pos += head + n as usize;
    }
    vec![]
}

/// The bytes to read blocks from: bytes and bytearray as they are; anything else only when `raw[:7] == b"BLENDER"`,
/// through `bytes(raw)` (any Exception on the way: not blocks).
/// shortcut: a non-bytes object whose first 7 items equal b"BLENDER" but isn't a bytes-like buffer of them reads
/// differently from the reference's struct.unpack_from; upgrade if anything but bytes ever reaches hash_of.
fn source<'py>(raw: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyAny>>> {
    if raw.is_exact_instance_of::<PyBytes>() || raw.is_exact_instance_of::<PyByteArray>() {
        return Ok(Some(raw.clone()));
    }
    let py = raw.py();
    let r = (|| -> PyResult<Option<Bound<'py, PyAny>>> {
        if raw.get_item(PySlice::new_bound(py, 0, 7, 1))?.ne(PyBytes::new_bound(py, b"BLENDER"))? {
            return Ok(None);
        }
        Ok(Some(py.get_type_bound::<PyBytes>().call1((raw,))?))
    })();
    match r {
        Err(e) if e.is_instance_of::<PyException>(py) => Ok(None),
        r => r,
    }
}

fn bytes_of<'a>(b: &'a Bound<'_, PyAny>) -> &'a [u8] {
    match b.downcast::<PyBytes>() {
        Ok(x) => x.as_bytes(),
        // SAFETY: the GIL is held and nothing runs Python code while the slice is read
        Err(_) => unsafe { b.downcast_unchecked::<PyByteArray>().as_bytes() },
    }
}

fn read<'py>(raw: &Bound<'py, PyAny>) -> PyResult<(Option<Bound<'py, PyAny>>, Vec<(usize, [u8; 4], usize)>)> {
    let src = source(raw)?;
    let found = src.as_ref().map(|s| blocks(bytes_of(s))).unwrap_or_default();
    Ok((src, found))
}

#[pyfunction]
fn multires_blend_blocks<'py>(raw: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        let py = raw.py();
        let (_, found) = read(raw)?;
        Ok(PyList::new_bound(py, found.iter().map(|(p, c, n)| PyTuple::new_bound(py, [p.into_py(py), PyBytes::new_bound(py, c).into_any().unbind(), n.into_py(py)]))))
    })
}

#[pyfunction]
fn multires_hash_of<'py>(raw: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = raw.py();
        let kw = pyo3::types::PyDict::new_bound(py);
        kw.set_item("digest_size", 16)?;
        let h = py.import_bound(intern!(py, "hashlib"))?.getattr(intern!(py, "blake2b"))?.call((), Some(&kw))?;
        let update = h.getattr(intern!(py, "update"))?;
        let (src, found) = read(raw)?;
        if found.is_empty() {
            update.call1((raw,))?;
            return h.call_method0(intern!(py, "digest"));
        }
        let mv = PyMemoryView::from_bound(src.as_ref().unwrap())?;
        let mut own = false;
        let mut run: Option<(usize, usize)> = None; // adjacent own blocks, fed in one update
        for (pos, code, n) in found {
            if &code != b"DATA" {
                own = OWN_IDS.contains(&&code);
            }
            if own {
                run = match run {
                    Some((a, b)) if b == pos => Some((a, pos + n)),
                    Some((a, b)) => {
                        update.call1((mv.get_item(PySlice::new_bound(py, a as isize, b as isize, 1))?,))?;
                        Some((pos, pos + n))
                    }
                    None => Some((pos, pos + n)),
                };
            }
        }
        if let Some((a, b)) = run {
            update.call1((mv.get_item(PySlice::new_bound(py, a as isize, b as isize, 1))?,))?;
        }
        h.call_method0(intern!(py, "digest"))
    })
}

/// runtime._multires_stops (D221): where a jump to pos stops on its way, just past the last Multires step it crosses
/// if a delta step follows it (before a whole mesh). The reference's operations in its order through the object
/// protocol (cursor and entries read as often, isinstance, get, truth, ==, Python's range and int arithmetic), so a
/// history, entry or value of any kind sees the same calls and the exceptions are CPython's own.
#[pyfunction]
fn multires_stops<'py>(h: &Bound<'py, PyAny>, pos: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        let py = h.py();
        let (cursor, entries, meta, get) =
            (intern!(py, "cursor"), intern!(py, "entries"), intern!(py, "meta"), intern!(py, "get"));
        let fwd = pos.rich_compare(h.getattr(cursor)?, CompareOp::Gt)?;
        let range = py.import_bound(intern!(py, "builtins"))?.getattr(intern!(py, "range"))?;
        let walk = if fwd.is_truthy()? {
            range.call1((h.getattr(cursor)?, pos))?
        } else {
            range.call1((h.getattr(cursor)?.sub(1)?, pos.sub(1)?, -1))?
        };
        let dict = py.get_type_bound::<PyDict>();
        let (mut stop, mut delta): (Option<Bound<'py, PyAny>>, bool) = (None, false);
        for i in walk.iter()? {
            let i = i?;
            let m = h.getattr(entries)?.get_item(&i)?.getattr(meta)?;
            if !m.is_instance(&dict)? {
                continue;                   // the reference's {}: no extra, no kind
            }
            let x = m.call_method1(get, (intern!(py, "extra"),))?;
            if x.is_truthy()? && x.call_method1(get, (intern!(py, "multires"),))?.is_truthy()? {
                stop = Some(if fwd.is_truthy()? { i.add(1)? } else { i });
                delta = false;
            } else if m.call_method1(get, (intern!(py, "kind"),))?.eq(intern!(py, "TOPO"))? {
                stop = None;                // a whole mesh again
            } else if m.call_method1(get, (intern!(py, "kind"),))?.eq(intern!(py, "DELTA"))? {
                delta = true;
            }
        }
        Ok(match stop {
            Some(s) if delta => PyList::new_bound(py, [s]),
            _ => PyList::empty_bound(py),
        })
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(multires_blend_blocks, m)?)?;
    m.add_function(wrap_pyfunction!(multires_hash_of, m)?)?;
    m.add_function(wrap_pyfunction!(multires_stops, m)?)?;
    Ok(())
}
