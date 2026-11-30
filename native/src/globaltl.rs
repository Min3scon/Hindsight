//! The global timeline and jump planning (#137, 24.9): `visible_histories`, `group_key`, `global_groups`,
//! `global_length`, `position_index`, `global_position`, `plan_index`, `plan_global_goto`, `transition`, `stroke_step`,
//! `pivot_entry`, and bl/runtime.py's kept groups (`hist_sig`, `kept_groups`, `extend_groups`, its globals passed in).
//! The Python they replace is tests/reference/globaltl.py. The registry, histories, entries, metas, groups and indexes
//! stay Python objects (duck-typed); every function does what the Python did, in the same order, through the same
//! Python operations (attribute and item reads, `int()`, `+`, rich comparisons, `list.sort`, `bisect_left`), so results
//! and exceptions are the reference's. Unpacking an item that isn't an exact tuple of the right length runs the
//! reference's own unpacking in Python, so its error is CPython's.
use pyo3::ffi;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyDict, PyList, PyModule, PyString, PyTuple};
use crate::guard;

struct Cache {
    range: PyObject,
    max: PyObject,
    frozenset: PyObject,
    first: PyObject,       // operator.itemgetter(0)
    bisect_left: PyObject,
    strokes: PyObject,     // _STROKE_MODES
    unpack: Py<PyModule>,
}

static PYS: GILOnceCell<Cache> = GILOnceCell::new();

const UNPACK: &str = "def u3(t):\n    a, b, c = t\n    return a, b, c\n\n\ndef u4(t):\n    a, b, c, d = t\n    return a, b, c, d\n";

fn pys(py: Python<'_>) -> PyResult<&Cache> {
    PYS.get_or_try_init(py, || {
        let b = py.import_bound("builtins")?;
        let modes = PyTuple::new_bound(py, ["SCULPT", "VERTEX_PAINT", "WEIGHT_PAINT", "TEXTURE_PAINT", "EDIT"]);
        Ok(Cache {
            range: b.getattr("range")?.unbind(),
            max: b.getattr("max")?.unbind(),
            frozenset: b.getattr("frozenset")?.unbind(),
            first: py.import_bound("operator")?.getattr("itemgetter")?.call1((0,))?.unbind(),
            bisect_left: py.import_bound("bisect")?.getattr("bisect_left")?.unbind(),
            strokes: b.getattr("frozenset")?.call1((modes,))?.unbind(),
            unpack: PyModule::from_code_bound(py, UNPACK, "globaltl_unpack.py", "globaltl_unpack")?.unbind(),
        })
    })
}

fn owned<'py>(py: Python<'py>, p: *mut ffi::PyObject) -> PyResult<Bound<'py, PyAny>> {
    unsafe { Bound::from_owned_ptr_or_err(py, p) }
}

/// `int(x)`
fn int_<'py>(x: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    owned(x.py(), unsafe { ffi::PyNumber_Long(x.as_ptr()) })
}

/// `a + b`
fn add<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    owned(a.py(), unsafe { ffi::PyNumber_Add(a.as_ptr(), b.as_ptr()) })
}

/// `a - b`
fn sub<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    owned(a.py(), unsafe { ffi::PyNumber_Subtract(a.as_ptr(), b.as_ptr()) })
}

fn int<'py>(py: Python<'py>, v: i64) -> Bound<'py, PyAny> {
    v.to_object(py).into_bound(py)
}

/// `id(x)`
fn id_<'py>(x: &Bound<'py, PyAny>) -> Bound<'py, PyAny> {
    (x.as_ptr() as usize).to_object(x.py()).into_bound(x.py())
}

/// `len(x)`, as a Python int
fn len_<'py>(x: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(x.len()?.to_object(x.py()).into_bound(x.py()))
}

/// `o.get(k)` (exact dicts read directly; k interned)
fn get<'py>(o: &Bound<'py, PyAny>, k: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    let py = o.py();
    if let Ok(d) = o.downcast_exact::<PyDict>() {
        return Ok(d.get_item(k)?.unwrap_or_else(|| py.None().into_bound(py)));
    }
    o.call_method1(intern!(py, "get"), (k,))
}

/// `o.get(k)` with a key object (exact dicts read directly)
fn get_obj<'py>(o: &Bound<'py, PyAny>, k: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = o.py();
    if let Ok(d) = o.downcast_exact::<PyDict>() {
        return Ok(d.get_item(k)?.unwrap_or_else(|| py.None().into_bound(py)));
    }
    o.call_method1(intern!(py, "get"), (k,))
}

fn is_dict(o: &Bound<'_, PyAny>) -> bool {
    o.is_instance_of::<PyDict>()
}

/// `set(a)`
fn set_<'py>(a: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    owned(a.py(), unsafe { ffi::PySet_New(a.as_ptr()) })
}

/// `not (set(members) & visible)`
fn hidden(members: &Bound<'_, PyAny>, visible: &Bound<'_, PyAny>) -> PyResult<bool> {
    let s = set_(members)?;
    Ok(!owned(s.py(), unsafe { ffi::PyNumber_And(s.as_ptr(), visible.as_ptr()) })?.is_truthy()?)
}

/// `min(a, b)`: b if b < a else a
fn min_<'py>(a: Bound<'py, PyAny>, b: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(if b.lt(&a)? { b } else { a })
}

/// `max(a, b)`: b if b > a else a
fn max_<'py>(a: Bound<'py, PyAny>, b: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(if b.gt(&a)? { b } else { a })
}

/// `a, b, c = t`
fn unpack3<'py>(t: &Bound<'py, PyAny>) -> PyResult<[Bound<'py, PyAny>; 3]> {
    if let Ok(x) = t.downcast_exact::<PyTuple>() {
        if x.len() == 3 {
            return Ok([x.get_item(0)?, x.get_item(1)?, x.get_item(2)?]);
        }
    }
    let r = pys(t.py())?.unpack.bind(t.py()).getattr("u3")?.call1((t,))?;
    Ok([r.get_item(0)?, r.get_item(1)?, r.get_item(2)?])
}

/// `a, b, c, d = t`
fn unpack4<'py>(t: &Bound<'py, PyAny>) -> PyResult<[Bound<'py, PyAny>; 4]> {
    if let Ok(x) = t.downcast_exact::<PyTuple>() {
        if x.len() == 4 {
            return Ok([x.get_item(0)?, x.get_item(1)?, x.get_item(2)?, x.get_item(3)?]);
        }
    }
    let r = pys(t.py())?.unpack.bind(t.py()).getattr("u4")?.call1((t,))?;
    Ok([r.get_item(0)?, r.get_item(1)?, r.get_item(2)?, r.get_item(3)?])
}

/// `range(a, b[, step])`, iterated
fn range<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>, step: Option<i64>) -> PyResult<Bound<'py, PyAny>> {
    let py = a.py();
    let r = pys(py)?.range.bind(py);
    Ok(match step {
        None => r.call1((a, b))?,
        Some(s) => r.call1((a, b, s))?,
    }
    .iter()?
    .into_any())
}

fn tuple3<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>, c: &Bound<'py, PyAny>) -> Bound<'py, PyAny> {
    PyTuple::new_bound(a.py(), [a, b, c]).into_any()
}

fn sort_reverse(l: &Bound<'_, PyList>) -> PyResult<()> {
    let py = l.py();
    let kw = PyDict::new_bound(py);
    kw.set_item(intern!(py, "reverse"), true)?;
    l.call_method(intern!(py, "sort"), (), Some(&kw))?;
    Ok(())
}

// ------------------------------------------------------------------------------ the timeline

fn vis_hs<'py>(reg: &Bound<'py, PyAny>, vis: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyList>> {
    let py = reg.py();
    let hs = PyList::empty_bound(py);
    for h in reg.getattr(intern!(py, "histories"))?.call_method0(intern!(py, "values"))?.iter()? {
        let h = h?;
        if let Some(v) = vis {
            if hidden(&h.getattr(intern!(py, "members"))?, v)? {
                continue;
            }
        }
        hs.append(h)?;
    }
    Ok(hs)
}

#[pyfunction]
#[pyo3(signature = (reg, visible=None))]
fn visible_histories<'py>(reg: &Bound<'py, PyAny>, visible: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        vis_hs(reg, visible)
    })
}

#[pyfunction]
#[pyo3(signature = (e))]
fn group_key<'py>(e: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = e.py();
        let meta = intern!(py, "meta");
        let extra = if is_dict(&e.getattr(meta)?) { get(&e.getattr(meta)?, intern!(py, "extra"))? } else { py.None().into_bound(py) };
        let op = if is_dict(&extra) { get(&extra, intern!(py, "op"))? } else { py.None().into_bound(py) };
        if !op.is_none() {
            int_(&op)
        } else {
            e.getattr(intern!(py, "seq"))
        }
    })
}

fn groups_of<'py>(reg: &Bound<'py, PyAny>, vis: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyList>> {
    let py = reg.py();
    let by = PyDict::new_bound(py);
    for h in vis_hs(reg, vis)?.iter() {
        let uid = h.getattr(intern!(py, "uid"))?;
        for (i, e) in h.getattr(intern!(py, "entries"))?.iter()?.enumerate() {
            let e = e?;
            let m = e.getattr(intern!(py, "meta"))?;
            let (seq, op) = if is_dict(&m) {
                let seq = m.get_item(intern!(py, "seq"))?;
                let extra = get(&m, intern!(py, "extra"))?;
                (seq, if is_dict(&extra) { get(&extra, intern!(py, "op"))? } else { py.None().into_bound(py) })
            } else {
                (e.getattr(intern!(py, "seq"))?, py.None().into_bound(py))
            };
            let key = if !op.is_none() { int_(&op)? } else { seq.clone() };
            let item = tuple3(&seq, &uid, &int(py, i as i64));
            match by.get_item(&key)? {
                None => by.set_item(key, PyList::new_bound(py, [item]))?,
                Some(g) => g.downcast::<PyList>()?.append(item)?,
            }
        }
    }
    let groups = PyList::empty_bound(py);
    for g in by.values().iter() {
        let g = g.downcast_into::<PyList>()?;
        if g.len() != 1 {
            g.sort()?;               // sorted(g): g is this function's own list
        }
        groups.append(g)?;
    }
    let kw = PyDict::new_bound(py);
    kw.set_item(intern!(py, "key"), pys(py)?.first.bind(py))?;
    groups.call_method(intern!(py, "sort"), (), Some(&kw))?;
    Ok(groups)
}

#[pyfunction]
#[pyo3(signature = (reg, visible=None))]
fn global_groups<'py>(reg: &Bound<'py, PyAny>, visible: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        groups_of(reg, visible)
    })
}

#[pyfunction]
#[pyo3(signature = (reg, visible=None, groups=None))]
fn global_length<'py>(reg: &Bound<'py, PyAny>, visible: Option<&Bound<'py, PyAny>>,
                     groups: Option<&Bound<'py, PyAny>>) -> PyResult<usize> {
    guard(|| {
        match groups {
            None => Ok(groups_of(reg, visible)?.len()),
            Some(g) => g.len(),
        }
    })
}

#[pyfunction]
#[pyo3(signature = (groups))]
fn position_index<'py>(groups: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        let py = groups.py();
        let by = PyDict::new_bound(py);
        for (gi, g) in groups.iter()?.enumerate() {
            let gi = int(py, gi as i64);
            for t in g?.iter()? {
                let [_seq, hid, i] = unpack3(&t?)?;
                let d = match by.get_item(&hid)? {          // by.setdefault(hid, {}): by is this function's own dict
                    Some(d) => d,
                    None => {
                        let d = PyDict::new_bound(py).into_any();
                        by.set_item(&hid, &d)?;
                        d
                    }
                };
                d.set_item(i, &gi)?;
            }
        }
        let n = len_(groups)?;
        let one = int(py, 1);
        let out = PyDict::new_bound(py);
        for (hid, d) in by.iter() {
            let top = add(&pys(py)?.max.bind(py).call1((&d,))?, &one)?;
            let suf = owned(py, unsafe { ffi::PyNumber_Multiply(PyList::new_bound(py, [&n]).as_ptr(), add(&top, &one)?.as_ptr()) })?;
            let mut m = n.clone();
            for i in range(&sub(&top, &one)?, &int(py, -1), Some(-1))?.iter()? {
                let i = i?;
                let gi = get_obj(&d, &i)?;
                if !gi.is_none() && gi.lt(&m)? {
                    m = gi;
                }
                suf.set_item(i, &m)?;
            }
            out.set_item(hid, suf)?;
        }
        Ok(out)
    })
}

#[pyfunction]
#[pyo3(signature = (reg, visible=None, groups=None, index=None))]
fn global_position<'py>(reg: &Bound<'py, PyAny>, visible: Option<&Bound<'py, PyAny>>, groups: Option<&Bound<'py, PyAny>>,
                        index: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = reg.py();
        let (uid, cursor) = (intern!(py, "uid"), intern!(py, "cursor"));
        if let (Some(index), Some(groups)) = (index, groups) {
            let mut pos = len_(groups)?;
            for h in vis_hs(reg, visible)?.iter() {
                let suf = get_obj(index, &h.getattr(uid)?)?;
                if !suf.is_none() && h.getattr(cursor)?.lt(len_(&suf)?)? {
                    let v = suf.get_item(h.getattr(cursor)?)?;
                    if v.lt(&pos)? {
                        pos = v;
                    }
                }
            }
            return Ok(pos);
        }
        let cur = PyDict::new_bound(py);
        for h in vis_hs(reg, visible)?.iter() {
            let k = h.getattr(uid)?;
            cur.set_item(k, h.getattr(cursor)?)?;
        }
        let built;
        let groups = match groups {
            Some(g) => g,
            None => {
                built = groups_of(reg, visible)?.into_any();
                &built
            }
        };
        let mut n: i64 = 0;
        'groups: for g in groups.iter()? {
            for t in g?.iter()? {
                let [_seq, hid, i] = unpack3(&t?)?;
                if !i.lt(cur.as_any().get_item(hid)?)? {
                    break 'groups;
                }
            }
            n += 1;
        }
        Ok(int(py, n))
    })
}

#[pyfunction]
#[pyo3(signature = (groups))]
fn plan_index<'py>(groups: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        let py = groups.py();
        let by = PyDict::new_bound(py);
        for (gi, grp) in groups.iter()?.enumerate() {
            let gi = int(py, gi as i64);
            for t in grp?.iter()? {
                let [_seq, hid, i] = unpack3(&t?)?;
                let l = match by.get_item(&hid)? {          // by.setdefault(hid, []).append: its own dict and lists
                    Some(l) => l.downcast_into::<PyList>()?,
                    None => {
                        let l = PyList::empty_bound(py);
                        by.set_item(&hid, &l)?;
                        l
                    }
                };
                l.append(PyTuple::new_bound(py, [&gi, &i]))?;
            }
        }
        let one = int(py, 1);
        let out = PyDict::new_bound(py);
        for (hid, items) in by.iter() {
            let items = items.downcast_into::<PyList>()?;
            items.sort()?;
            let (gis, pref) = (PyList::empty_bound(py), PyList::empty_bound(py));
            let mut m = int(py, 0);
            for it in items.iter() {
                let (gi, i) = (it.get_item(0)?, it.get_item(1)?);
                if add(&i, &one)?.gt(&m)? {
                    m = add(&i, &one)?;
                }
                gis.append(gi)?;
                pref.append(&m)?;
            }
            out.set_item(hid, PyTuple::new_bound(py, [gis.into_any(), pref.into_any()]))?;
        }
        Ok(out)
    })
}

fn plan<'py>(reg: &Bound<'py, PyAny>, g: &Bound<'py, PyAny>, vis: Option<&Bound<'py, PyAny>>,
             groups: Option<&Bound<'py, PyAny>>, index: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyDict>> {
    let py = reg.py();
    let built;
    let groups = match groups {
        Some(g) => g,
        None => {
            built = groups_of(reg, vis)?.into_any();
            &built
        }
    };
    let g = max_(int(py, 0), min_(int_(g)?, len_(groups)?)?)?;
    let uid = intern!(py, "uid");
    let cur = PyDict::new_bound(py);
    if let Some(index) = index {
        let one = int(py, 1);
        for h in vis_hs(reg, vis)?.iter() {
            let e = get_obj(index, &h.getattr(uid)?)?;
            let k = if !e.is_none() {
                pys(py)?.bisect_left.bind(py).call1((e.get_item(0)?, &g))?
            } else {
                int(py, 0)
            };
            let v = if k.is_truthy()? { e.get_item(1)?.get_item(sub(&k, &one)?)? } else { int(py, 0) };
            cur.set_item(h.getattr(uid)?, v)?;
        }
        return Ok(cur);
    }
    for h in vis_hs(reg, vis)?.iter() {
        cur.set_item(h.getattr(uid)?, 0)?;
    }
    let slice = owned(py, unsafe { ffi::PySlice_New(std::ptr::null_mut(), g.as_ptr(), std::ptr::null_mut()) })?;
    let one = int(py, 1);
    for grp in groups.get_item(slice)?.iter()? {
        for t in grp?.iter()? {
            let [_seq, hid, i] = unpack3(&t?)?;
            let v = max_(cur.as_any().get_item(&hid)?, add(&i, &one)?)?;
            cur.set_item(hid, v)?;
        }
    }
    Ok(cur)
}

#[pyfunction]
#[pyo3(signature = (reg, g, visible=None, groups=None, index=None))]
fn plan_global_goto<'py>(reg: &Bound<'py, PyAny>, g: &Bound<'py, PyAny>, visible: Option<&Bound<'py, PyAny>>,
                         groups: Option<&Bound<'py, PyAny>>, index: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        plan(reg, g, visible, groups, index)
    })
}

fn stroke(e: &Bound<'_, PyAny>) -> PyResult<bool> {
    let py = e.py();
    let meta = intern!(py, "meta");
    let m = if is_dict(&e.getattr(meta)?) { e.getattr(meta)? } else { PyDict::new_bound(py).into_any() };
    let kind = if let Ok(d) = m.downcast_exact::<PyDict>() {
        d.get_item(intern!(py, "kind"))?.unwrap_or_else(|| intern!(py, "DELTA").clone().into_any())
    } else {
        m.call_method1(intern!(py, "get"), (intern!(py, "kind"), intern!(py, "DELTA")))?
    };
    if kind.ne(intern!(py, "DELTA"))? || !pys(py)?.strokes.bind(py).contains(get(&m, intern!(py, "mode"))?)? {
        return Ok(false);
    }
    let extra = get(&m, intern!(py, "extra"))?;
    Ok(!(is_dict(&extra) && (extra.contains(intern!(py, "op"))? || extra.contains(intern!(py, "_snapshots"))?)))
}

#[pyfunction]
#[pyo3(signature = (e))]
fn stroke_step(e: &Bound<'_, PyAny>) -> PyResult<bool> {
    guard(|| {
        stroke(e)
    })
}

#[pyfunction]
#[pyo3(signature = (reg, g, visible=None, groups=None, index=None))]
fn transition<'py>(reg: &Bound<'py, PyAny>, g: &Bound<'py, PyAny>, visible: Option<&Bound<'py, PyAny>>,
                   groups: Option<&Bound<'py, PyAny>>, index: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        let py = reg.py();
        let target = plan(reg, g, visible, groups, index)?;
        let (uid, cursor, entries, members, seq) =
            (intern!(py, "uid"), intern!(py, "cursor"), intern!(py, "entries"), intern!(py, "members"), intern!(py, "seq"));
        let (undo, redo, free) = (PyList::empty_bound(py), PyList::empty_bound(py), PyDict::new_bound(py));
        for h in vis_hs(reg, visible)?.iter() {
            let (k, c) = (h.getattr(uid)?, h.getattr(cursor)?);
            let t = target.get_item(&k)?.unwrap_or(c);
            let one = h.getattr(members)?.len()? == 1;
            let steps = |lo: &Bound<'py, PyAny>, hi: &Bound<'py, PyAny>, out: &Bound<'py, PyList>| -> PyResult<()> {
                for i in range(lo, hi, None)?.iter()? {
                    let i = i?;
                    out.append(tuple3(&h.getattr(entries)?.get_item(&i)?.getattr(seq)?, &h.getattr(uid)?, &i))?;
                    let f = one && stroke(&h.getattr(entries)?.get_item(&i)?)?;
                    free.set_item(PyTuple::new_bound(py, [h.getattr(uid)?, i]), f)?;
                }
                Ok(())
            };
            steps(&t, &h.getattr(cursor)?, &undo)?;
            steps(&h.getattr(cursor)?, &t, &redo)?;
        }
        let mut moves: Vec<(Bound<'py, PyAny>, Bound<'py, PyAny>, bool)> = Vec::new();
        sort_reverse(&undo)?;
        redo.sort()?;
        let one = int(py, 1);
        for (items, u) in [(undo, true), (redo, false)] {
            let run = PyDict::new_bound(py);        // R056: history uid -> its move in the current run of stroke steps
            for t in items.iter() {
                let [_seq, hid, i] = unpack3(&t)?;
                let cur = if u { i.clone() } else { add(&i, &one)? };
                let same_last = |moves: &Vec<(Bound<'py, PyAny>, Bound<'py, PyAny>, bool)>| -> PyResult<bool> {
                    Ok(match moves.last() {
                        Some(last) => last.0.eq(&hid)? && last.2 == u,
                        None => false,
                    })
                };
                if free.as_any().get_item(PyTuple::new_bound(py, [&hid, &i]))?.is_truthy()? {
                    if let Some(k) = run.get_item(&hid)? {
                        let k: usize = k.extract()?;
                        moves[k] = (hid, cur, u);
                        continue;
                    }
                    if same_last(&moves)? {
                        *moves.last_mut().unwrap() = (hid.clone(), cur, u);
                    } else {
                        moves.push((hid.clone(), cur, u));
                    }
                    run.set_item(hid, moves.len() - 1)?;
                    continue;
                }
                run.clear();
                if same_last(&moves)? {
                    *moves.last_mut().unwrap() = (hid, cur, u);
                } else {
                    moves.push((hid, cur, u));
                }
            }
        }
        let out = PyList::empty_bound(py);
        for (hid, cur, _) in moves {
            out.append(PyTuple::new_bound(py, [hid, cur]))?;
        }
        Ok(out)
    })
}

#[pyfunction]
#[pyo3(signature = (reg, old_g, new_g, visible=None, groups=None))]
fn pivot_entry<'py>(reg: &Bound<'py, PyAny>, old_g: &Bound<'py, PyAny>, new_g: &Bound<'py, PyAny>,
                    visible: Option<&Bound<'py, PyAny>>, groups: Option<&Bound<'py, PyAny>>) -> PyResult<PyObject> {
    guard(|| {
        let py = reg.py();
        let built;
        let groups = match groups {
            Some(g) => g,
            None => {
                built = groups_of(reg, visible)?.into_any();
                &built
            }
        };
        if !groups.is_truthy()? {
            return Ok(py.None());
        }
        let one = int(py, 1);
        let k = if new_g.lt(old_g)? {
            min_(new_g.clone(), sub(&len_(groups)?, &one)?)?
        } else {
            max_(int(py, 0), sub(&min_(new_g.clone(), len_(groups)?)?, &one)?)?
        };
        let [_seq, hid, i] = unpack3(&groups.get_item(k)?.get_item(0)?)?;
        Ok(PyTuple::new_bound(py, [hid, i]).into_any().unbind())
    })
}

// ------------------------------------------------------------------------------ bl/runtime.py's kept groups

#[pyfunction]
#[pyo3(signature = (h))]
fn hist_sig<'py>(h: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let py = h.py();
        let (entries, seq) = (intern!(py, "entries"), intern!(py, "seq"));
        let members = owned(py, unsafe { ffi::PySequence_Tuple(h.getattr(intern!(py, "members"))?.as_ptr()) })?;
        let n = len_(&h.getattr(entries)?)?;
        let end = |at: i64| -> PyResult<Bound<'py, PyAny>> {
            Ok(if h.getattr(entries)?.is_truthy()? {
                let l = h.getattr(entries)?;
                match l.downcast_exact::<PyList>() {
                    Ok(x) => x.get_item(if at < 0 { x.len() - 1 } else { 0 })?, // not empty: checked above
                    Err(_) => l.get_item(at)?,
                }
                .getattr(seq)?
            } else {
                int(py, 0)
            })
        };
        let (first, last) = (end(0)?, end(-1)?);
        Ok(PyTuple::new_bound(py, [members, n, first, last]))
    })
}

fn extend<'py>(state: &Bound<'py, PyAny>, reg: &Bound<'py, PyAny>, vis: &Bound<'py, PyAny>,
               sigs: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyList>>> {
    let py = reg.py();
    let old = get(state, intern!(py, "sigs"))?;
    if old.is_none() || get(state, intern!(py, "vis"))?.ne(vis)? || get(state, intern!(py, "reg"))?.ne(id_(reg))? || set_(&old)?.ne(set_(sigs)?)? {
        return Ok(None);
    }
    let grown = PyList::empty_bound(py);
    for u in sigs.iter()? {
        let u = u?;
        if sigs.get_item(&u)?.ne(old.get_item(&u)?)? {
            grown.append(u)?;
        }
    }
    if grown.len() != 1 {
        return Ok(None);
    }
    let u = grown.get_item(0)?;
    let [om, olen, ofirst, olast] = unpack4(&old.get_item(&u)?)?;
    let [m, n, first, last] = unpack4(&sigs.get_item(&u)?)?;
    let one = int(py, 1);
    if m.ne(&om)? || n.ne(add(&olen, &one)?)? || (olen.is_truthy()? && first.ne(&ofirst)?) || last.le(&olast)? {
        return Ok(None);
    }
    let h = reg.getattr(intern!(py, "histories"))?.get_item(&u)?;
    let groups = owned(py, unsafe { ffi::PySequence_List(state.get_item(intern!(py, "groups"))?.as_ptr()) })?.downcast_into::<PyList>()?;
    if !vis.is_none() && hidden(&h.getattr(intern!(py, "members"))?, vis)? {
        return Ok(Some(groups));                          // not on the visible timeline
    }
    if !groups.is_empty() && last.le(groups.get_item(groups.len() - 1)?.get_item(-1)?.get_item(0)?)? {
        return Ok(None);                                  // not after every kept step: build again
    }
    let seq = intern!(py, "seq");
    let e = h.getattr(intern!(py, "entries"))?.get_item(-1)?;
    let item = tuple3(&e.getattr(seq)?, &h.getattr(intern!(py, "uid"))?, &sub(&n, &one)?);
    let gk = group_key(&e)?;
    if gk.ne(e.getattr(seq)?)? {                        // D52: part of an operation already on it
        for gi in (0..groups.len()).rev() {
            let g = groups.get_item(gi)?;
            let [_seq, hid, i] = unpack3(&g.get_item(0)?)?;
            let e0 = reg.getattr(intern!(py, "histories"))?.get_item(hid)?.getattr(intern!(py, "entries"))?.get_item(i)?;
            if group_key(&e0)?.eq(&gk)? {
                let l = owned(py, unsafe { ffi::PySequence_List(add(&g, &PyList::new_bound(py, [&item]).into_any())?.as_ptr()) })?;
                l.downcast::<PyList>()?.sort()?;
                groups.set_item(gi, l)?;
                return Ok(Some(groups));
            }
        }
    }
    groups.append(PyList::new_bound(py, [item]))?;
    Ok(Some(groups))
}

#[pyfunction]
#[pyo3(signature = (state, reg, vis, sigs))]
fn extend_groups<'py>(state: &Bound<'py, PyAny>, reg: &Bound<'py, PyAny>, vis: &Bound<'py, PyAny>,
                      sigs: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyList>>> {
    guard(|| {
        extend(state, reg, vis, sigs)
    })
}

#[pyfunction]
#[pyo3(signature = (state, ver, reg, vis))]
fn kept_groups<'py>(state: &Bound<'py, PyAny>, ver: &Bound<'py, PyAny>, reg: &Bound<'py, PyAny>,
                    vis: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = reg.py();
        let vis = pys(py)?.frozenset.bind(py).call1((vis,))?;
        let sigs = PyDict::new_bound(py);
        for h in reg.getattr(intern!(py, "histories"))?.call_method0(intern!(py, "values"))?.iter()? {
            let h = h?;
            let k = h.getattr(intern!(py, "uid"))?;
            sigs.set_item(k, hist_sig(&h)?)?;
        }
        let next = reg.getattr(intern!(py, "next_seq"))?;
        let items = sigs.items();
        items.sort()?;
        let key = PyTuple::new_bound(py, [id_(reg), next, vis.clone(), items.to_tuple().into_any()]);
        if get(state, intern!(py, "key"))?.eq(&key)? {
            return state.get_item(intern!(py, "groups"));
        }
        let groups = match extend(state, reg, &vis, sigs.as_any())? {
            Some(g) => g,
            None => groups_of(reg, Some(&vis))?,
        };
        let one = int(py, 1);
        let exact = state.downcast_exact::<PyDict>().ok();
        match exact {
            Some(d) => d.clear(),
            None => drop(state.call_method0(intern!(py, "clear"))?),
        }
        let v = add(&ver.get_item(0)?, &one)?;
        let kw = PyDict::new_bound(py);
        for (k, x) in [("key", key.into_any()), ("groups", groups.clone().into_any()), ("vis", vis), ("reg", id_(reg)),
                       ("sigs", sigs.into_any()), ("ver", v)] {
            kw.set_item(k, x)?;
        }
        match exact {
            Some(d) => d.update(kw.as_mapping())?,
            None => drop(state.call_method(intern!(py, "update"), (), Some(&kw))?),
        }
        let bumped = owned(py, unsafe { ffi::PyNumber_InPlaceAdd(ver.get_item(0)?.as_ptr(), one.as_ptr()) })?;
        ver.set_item(0, bumped)?;
        Ok(groups.into_any())
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(visible_histories, m)?)?;
    m.add_function(wrap_pyfunction!(group_key, m)?)?;
    m.add_function(wrap_pyfunction!(global_groups, m)?)?;
    m.add_function(wrap_pyfunction!(global_length, m)?)?;
    m.add_function(wrap_pyfunction!(position_index, m)?)?;
    m.add_function(wrap_pyfunction!(global_position, m)?)?;
    m.add_function(wrap_pyfunction!(plan_index, m)?)?;
    m.add_function(wrap_pyfunction!(plan_global_goto, m)?)?;
    m.add_function(wrap_pyfunction!(transition, m)?)?;
    m.add_function(wrap_pyfunction!(stroke_step, m)?)?;
    m.add_function(wrap_pyfunction!(pivot_entry, m)?)?;
    m.add_function(wrap_pyfunction!(hist_sig, m)?)?;
    m.add_function(wrap_pyfunction!(extend_groups, m)?)?;
    m.add_function(wrap_pyfunction!(kept_groups, m)?)?;
    Ok(())
}
