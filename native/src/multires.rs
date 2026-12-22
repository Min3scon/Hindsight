//! The blocks of a .blend file a Multires visit writes (#140, 24.12): bl/multires.py's `blend_blocks` and `hash_of`.
//! The Python they replace is tests/reference/multires_blocks.py. The digest is still Python's own
//! `hashlib.blake2b(digest_size=16)`, fed the same bytes (the mesh's blocks in one `update`, which gives the same
//! digest as one per run of them); D223's structs go through snapdigest.rs's `digest`.
//! Also bl/runtime.py's `_multires_stops` (D221, #141 owner point 7); its Python is tests/reference/multires_stops.py.
use pyo3::exceptions::PyException;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::pyclass::CompareOp;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyByteArray, PyBytes, PyDict, PyList, PyLong, PyModule, PySlice, PyString, PyTuple};
use crate::{guard, snapdigest};
use hindsight_core::blend::{datablock_words, OWN_IDS};

static DINFO: GILOnceCell<Py<PyDict>> = GILOnceCell::new(); // DNA id -> _dna_info, as snapdigest's _DINFO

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
        // D223: the own blocks as written, each without its address and a struct's body; the structs are then read
        // as snapdigest reads them (pointers by block number, IDs' runtime fields and padding left out). All of it
        // is read from the bytes before any Python runs.
        let (mut msg, mut structs, mut dna) = (vec![], vec![], vec![]);
        {
            let r = bytes_of(src.as_ref().unwrap());
            let (hs, so) = if r.get(7..9) == Some(b"17") { (32, 4) } else { (24, 16) };
            let mut own = false;
            let mut ids = datablock_words(r, &found, hs, so).into_iter().peekable(); // #406: an address in 4.5
            for &(pos, code, n) in &found {
                if &code == b"DNA1" {
                    dna.push((pos, code, n));
                }
                if &code != b"DATA" {
                    own = OWN_IDS.contains(&&code);
                }
                if !own {
                    continue;
                }
                let at = msg.len();
                msg.extend_from_slice(&r[pos..pos + n]);
                msg[at + 8..at + 16].fill(0); // the block's address
                while let Some((w, number)) = ids.next_if(|&(w, _)| w < pos + n) {
                    msg[at + w - pos..at + w - pos + 8].copy_from_slice(&number.to_le_bytes());
                }
                if r[pos + so..pos + so + 4] != [0; 4] {
                    // SDNA number 0 is raw data
                    msg[at + hs..].fill(0);
                    structs.push((pos, code, n));
                }
            }
        }
        if msg.is_empty() {
            return h.call_method0(intern!(py, "digest"));
        }
        let list = |v: &[(usize, [u8; 4], usize)]| {
            PyList::new_bound(py, v.iter().map(|(p, c, n)| PyTuple::new_bound(py, [p.into_py(py), PyBytes::new_bound(py, c).into_any().unbind(), n.into_py(py)])))
        };
        // the DNA blocks alone: _dna_of gives the same _dna_info as from every block, without a list of every block
        let (_, _, info) = snapdigest::dna_of(raw, &list(&dna), DINFO.get_or_init(py, || PyDict::new_bound(py).unbind()).bind(py))?;
        let d = snapdigest::digest(raw, &list(&structs), &info)?;
        update.call1((PyBytes::new_bound(py, &msg),))?;
        update.call1((d,))?;
        h.call_method0(intern!(py, "digest"))
    })
}

/// `m.get(k)`: an exact dict's is its own lookup (the same hash and == calls, no bound method or argument tuple);
/// anything else's through its own get.
fn get_of<'py>(m: &Bound<'py, PyAny>, k: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    match m.downcast_exact::<PyDict>() {
        Ok(d) => Ok(d.get_item(k)?.unwrap_or_else(|| m.py().None().into_bound(m.py()))),
        Err(_) => m.call_method1(intern!(m.py(), "get"), (k,)),
    }
}

/// runtime._multires_stops (D221): where a jump to pos stops on its way, just past the last Multires step it crosses
/// if a delta step follows it (before a whole mesh). The reference's operations in its order through the object
/// protocol (cursor read twice and entries once a step, isinstance, get, truth, ==), so a history, entry or value of
/// any kind sees the same calls and the exceptions are CPython's own. Exact int bounds that fit an isize are walked
/// here; any other bounds go through Python's own range and int arithmetic.
#[pyfunction]
fn multires_stops<'py>(h: &Bound<'py, PyAny>, pos: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        let py = h.py();
        let (cursor, entries, meta) = (intern!(py, "cursor"), intern!(py, "entries"), intern!(py, "meta"));
        let fwd = pos.rich_compare(h.getattr(cursor)?, CompareOp::Gt)?;
        let fwd_now = fwd.is_truthy()?;
        let c = h.getattr(cursor)?;
        let exact =
            |o: &Bound<'py, PyAny>| o.is_exact_instance_of::<PyLong>().then(|| o.extract::<isize>().ok()).flatten();
        let walk: Box<dyn Iterator<Item = PyResult<Bound<'py, PyAny>>>> = match (exact(&c), exact(pos)) {
            (Some(a), Some(b)) if fwd_now => Box::new((a..b).map(move |i| Ok(i.into_py(py).into_bound(py)))),
            (Some(a), Some(b)) => Box::new((b..a).rev().map(move |i| Ok(i.into_py(py).into_bound(py)))),
            _ => {
                let range = py.import_bound(intern!(py, "builtins"))?.getattr(intern!(py, "range"))?;
                let r = if fwd_now { range.call1((c, pos))? } else { range.call1((c.sub(1)?, pos.sub(1)?, -1))? };
                Box::new(r.iter()?)
            }
        };
        let dict = py.get_type_bound::<PyDict>();
        let (mut stop, mut delta): (Option<Bound<'py, PyAny>>, bool) = (None, false);
        for i in walk {
            let i = i?;
            let m = h.getattr(entries)?.get_item(&i)?.getattr(meta)?;
            if !m.is_instance(&dict)? {
                continue;                   // the reference's {}: no extra, no kind
            }
            let x = get_of(&m, intern!(py, "extra"))?;
            if x.is_truthy()? && get_of(&x, intern!(py, "multires"))?.is_truthy()? {
                stop = Some(if fwd.is_truthy()? { i.add(1)? } else { i });
                delta = false;
            } else if get_of(&m, intern!(py, "kind"))?.eq(intern!(py, "TOPO"))? {
                stop = None;                // a whole mesh again
            } else if get_of(&m, intern!(py, "kind"))?.eq(intern!(py, "DELTA"))? {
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
