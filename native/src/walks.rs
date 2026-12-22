//! The last value walks under hindsight/bl/ (#169, 24.15): adapters/core.py's `same` and `_without_animated`,
//! adapters/idprops.py's `_mark_animated`, datarec.py's `split_keys` and persistence.py's `_since_save`. Their Python
//! is tests/reference/value_walks.py. The values stay Python objects, and the engine runs the reference's operations
//! in the same order through the object protocol (==, !=, truth, len, in, [], get, isinstance), so a value's own
//! methods are called as the Python called them and the exceptions are CPython's own, word for word.
//!
//! Done natively: `same` over exact builtin values (datarec.rs's walk, #139: float, int, str, bool, None, list, dict
//! with str or int keys, tuples of those, up to its MAX_DEPTH), and the parsing of an RNA path that is an exact str.
//! `same` on anything else and a path that isn't an exact str (or holds a lone surrogate) run the reference's Python,
//! embedded below. No panic is reachable: the iterators are Python's own (never pyo3's dict or list iterators, which
//! panic when their container changes size), and a path is cut only at the boundaries of ASCII characters it holds.

use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyBool, PyDict, PyList, PyModule, PySet, PySlice, PyString, PyTuple};

use crate::guard;

const FALLBACK: &str = r#"
import struct

_F64 = struct.Struct("<d")


def same(a, b):
    """adapters.core.same for values the engine doesn't walk: the reference's."""
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        return _F64.pack(a) == _F64.pack(b)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b


def mark_one(d, p, ANIMATED):
    """The loop body of adapters.idprops._mark_animated for a path that isn't an exact str: the reference's."""
    if p.startswith('["'):
        k = p[2:p.find('"]', 2)]
        rest = p[p.find('"]', 2) + 2:]
    else:
        head = p.split(".", 1)
        k, rest = head[0], ("." + head[1] if len(head) > 1 else "")
        k = k.split("[", 1)[0]
    if k not in d:
        return
    node = d
    key = k
    ok = True
    for part in [x for x in rest.split(".") if x]:
        if "[" in part or not isinstance(node.get(key), dict):
            ok = False
            break
        node, key = node[key], part
    if ok and isinstance(node, dict) and key in node:
        node[key] = ANIMATED
    else:
        d[k] = ANIMATED
"#;

static FB: GILOnceCell<Py<PyModule>> = GILOnceCell::new();

fn fallback(py: Python<'_>) -> PyResult<&Bound<'_, PyModule>> {
    Ok(FB
        .get_or_try_init(py, || {
            PyModule::from_code_bound(py, FALLBACK, "hindsight_native/walks.py", "hindsight_native._walks").map(Bound::unbind)
        })?
        .bind(py))
}

// ------------------------------------------------------------------------------------------------------ same
/// adapters.core.same(a, b): what it returns (True or False, or what `a == b` gave for values of another type).
fn same<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = a.py();
    // SAFETY: a and b are bound, so live, and the GIL is held
    match unsafe { crate::datarec::core_same(a.as_ptr(), b.as_ptr(), 0) } {
        Some(r) => Ok(PyBool::new_bound(py, r).to_owned().into_any()),
        None => fallback(py)?.getattr(intern!(py, "same"))?.call1((a, b)),
    }
}

/// adapters_same(a, b) -> adapters.core.same(a, b): exact equality of normalised values. Floats bit for bit (so -0.0
/// differs from 0.0 and a NaN equals the same NaN), lists element by element, dicts by keys and values, everything
/// else by type and value.
#[pyfunction]
fn adapters_same<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| same(a, b))
}

/// adapters_without_animated(a, b, ANIMATED) -> adapters.core._without_animated(a, b): True if a and b differ outside
/// what an animation sets (ANIMATED, whole or per item).
#[pyfunction]
fn adapters_without_animated(a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>, animated: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        let py = a.py();
        if a.eq(animated)? || b.eq(animated)? {
            return Ok(false);
        }
        let list = py.get_type_bound::<PyList>();
        if a.is_instance(&list)?
            && b.is_instance(&list)?
            && a.len()? == b.len()?
            && (a.contains(animated)? || b.contains(animated)?)
        {
            // any(not same(x, y) for x, y in zip(a, b) if x != ANIMATED and y != ANIMATED)
            let (ia, mut ib) = (a.iter()?, b.iter()?);
            for x in ia {
                let x = x?;
                let Some(y) = ib.next() else { break };
                let y = y?;
                if x.ne(animated)? && y.ne(animated)? && !same(&x, &y)?.is_truthy()? {
                    return Ok(true);
                }
            }
            return Ok(false);
        }
        Ok(!same(a, b)?.is_truthy()?)
    })
}

// ------------------------------------------------------------------------------------------------ _mark_animated
/// The property key and the parts after it of an RNA path, as _mark_animated cuts it ('["prop"].a.b', 'addon.value',
/// 'prop[0]'): Python's slicing, find and split on a str, in bytes (every cut is at an ASCII character).
fn cut(p: &str) -> (&str, impl Iterator<Item = &str>) {
    let (k, rest) = if let Some(after) = p.strip_prefix("[\"") {
        match after.find("\"]") {
            Some(j) => (&after[..j], &after[j + 2..]),
            None => {
                // p.find gave -1: k = p[2:-1], rest = p[1:]
                let last = p.char_indices().last().map_or(0, |(i, _)| i);
                (if last > 2 { &p[2..last] } else { "" }, &p[1..])
            }
        }
    } else {
        // rest is "." + what follows the first dot: the same parts as that alone
        let (head, rest) = p.split_once('.').unwrap_or((p, ""));
        (head.split_once('[').map_or(head, |(k, _)| k), rest)
    };
    (k, rest.split('.').filter(|x| !x.is_empty()))
}

/// idprops_mark_animated(d, anim, ANIMATED) -> adapters.idprops._mark_animated(d, anim): paths an animation or driver
/// sets ('["prop"]', 'addon.value') become ANIMATED in d.
#[pyfunction]
fn idprops_mark_animated(d: &Bound<'_, PyAny>, anim: &Bound<'_, PyAny>, animated: &Bound<'_, PyAny>) -> PyResult<()> {
    guard(|| {
        let py = d.py();
        let dict = py.get_type_bound::<PyDict>();
        let get = intern!(py, "get");
        for p in anim.iter()? {
            let p = p?;
            let s = match p.downcast_exact::<PyString>() {
                Ok(s) => s.to_str().ok(),
                Err(_) => None,
            };
            let Some(s) = s else {
                fallback(py)?.getattr(intern!(py, "mark_one"))?.call1((d, &p, animated))?;
                continue;
            };
            let (k, parts) = cut(s);
            let k = PyString::new_bound(py, k).into_any();
            if !d.contains(&k)? {
                continue;
            }
            let (mut node, mut key, mut ok) = (d.clone(), k.clone(), true);
            for part in parts {
                if part.contains('[') || !node.call_method1(get, (&key,))?.is_instance(&dict)? {
                    ok = false;
                    break;
                }
                node = node.get_item(&key)?;
                key = PyString::new_bound(py, part).into_any();
            }
            if ok && node.is_instance(&dict)? && node.contains(&key)? {
                node.set_item(&key, animated)?;
            } else {
                d.set_item(&k, animated)?;
            }
        }
        Ok(())
    })
}

// ------------------------------------------------------------------------------------------------ split_keys
/// datarec_split_keys(keys, DATA_MARK) -> datarec.split_keys(keys): (mesh keys, {adapter: {paths}}) from the changed
/// keys History.goto returns.
#[pyfunction]
fn datarec_split_keys<'py>(keys: &Bound<'py, PyAny>, mark: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let py = keys.py();
        let (mesh, data) = (PySet::empty_bound(py)?, PyDict::new_bound(py));
        let tuple = py.get_type_bound::<PyTuple>();
        for k in keys.iter()? {
            let k = k?;
            if k.is_instance(&tuple)? && k.is_truthy()? && k.get_item(0)?.eq(mark)? {
                let paths = data.call_method1(intern!(py, "setdefault"), (k.get_item(1)?, PySet::empty_bound(py)?))?;
                paths.downcast_exact::<PySet>()?.add(k.get_item(2)?)?; // always one of this call's sets
            } else {
                mesh.add(&k)?;
            }
        }
        Ok(PyTuple::new_bound(py, [mesh.into_any(), data.into_any()]))
    })
}

// ------------------------------------------------------------------------------------------------ _since_save
/// journal_since_save(recs, save_id=None) -> persistence._since_save(recs, save_id): the records after the last SAVE
/// (all of them without one), or after the last marker that the parts of save `save_id` hold every step before it
/// (#124); resync and parts markers left out.
#[pyfunction]
#[pyo3(signature = (recs, save_id=None))]
fn journal_since_save<'py>(recs: &Bound<'py, PyAny>, save_id: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        let py = recs.py();
        let (save, meta, get) = (intern!(py, "SAVE"), intern!(py, "META"), intern!(py, "get"));
        let (parts, hist, resync) = (intern!(py, "parts"), intern!(py, "hist"), intern!(py, "resync"));
        let mut start = 0usize;
        for (i, r) in recs.iter()?.enumerate() {
            let r = r?;
            // r[0] == "SAVE" or (save_id and r[0] == "META" and r[1].get("parts") == save_id)
            let hit = r.get_item(0)?.eq(save)?
                || match save_id {
                    Some(s) => {
                        s.is_truthy()?
                            && r.get_item(0)?.eq(meta)?
                            && r.get_item(1)?.call_method1(get, (parts,))?.eq(s)?
                    }
                    None => false,
                };
            if hit {
                start = i + 1;
            }
        }
        let tail = recs.get_item(py.get_type_bound::<PySlice>().call1((start, py.None()))?)?;
        let out = PyList::empty_bound(py);
        for r in tail.iter()? {
            let r = r?;
            // not (r[0] == "META" and not r[1].get("hist") and (r[1].get("resync") or r[1].get("parts")))
            let marker = r.get_item(0)?.eq(meta)?
                && !r.get_item(1)?.call_method1(get, (hist,))?.is_truthy()?
                && (r.get_item(1)?.call_method1(get, (resync,))?.is_truthy()?
                    || r.get_item(1)?.call_method1(get, (parts,))?.is_truthy()?);
            if !marker {
                out.append(r)?;
            }
        }
        Ok(out)
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(adapters_same, m)?)?;
    m.add_function(wrap_pyfunction!(adapters_without_animated, m)?)?;
    m.add_function(wrap_pyfunction!(idprops_mark_animated, m)?)?;
    m.add_function(wrap_pyfunction!(datarec_split_keys, m)?)?;
    m.add_function(wrap_pyfunction!(journal_since_save, m)?)?;
    Ok(())
}
