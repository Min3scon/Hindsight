//! The blocks of a .blend file a Multires visit writes (#140, 24.12): bl/multires.py's `blend_blocks` and `hash_of`.
//! The Python they replace is tests/reference/multires_blocks.py. The digest is still Python's own
//! `hashlib.blake2b(digest_size=16)`, fed the same bytes (the mesh's blocks in one `update`, which gives the same
//! digest as one per run of them); D223's structs go through snapdigest.rs's `digest`.
use pyo3::exceptions::PyException;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyByteArray, PyBytes, PyDict, PyList, PyModule, PySlice, PyTuple};
use crate::{guard, snapdigest};

const OWN_IDS: [&[u8; 4]; 2] = [b"ME\0\0", b"KE\0\0"]; // the mesh and its shape keys; DATA blocks follow their owner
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

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(multires_blend_blocks, m)?)?;
    m.add_function(wrap_pyfunction!(multires_hash_of, m)?)?;
    Ok(())
}
