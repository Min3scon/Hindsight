//! The crash journal's replay (#136, 24.8): `journal_belongs`, `save_point`, `journal_entry`, `replay_group` and
//! `replay` (with its settle), the records read by the engine's Journal (24.2). The Python they replace is
//! tests/reference/replay.py. The registry, its histories, the records' headers and the steps' metas stay Python
//! objects; every function does what the Python did, in the same order, through the same Python operations (the
//! bookkeeping dicts and sets are Python's too, so keys compare and hash as they did), so results, exceptions and
//! what a failed replay leaves behind are the reference's. The GIL is held throughout (rule 3: no other thread).
use pyo3::basic::CompareOp;
use pyo3::exceptions::{PyAttributeError, PyException, PyTypeError, PyValueError};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyBool, PyBytes, PyDict, PyList, PyModule, PySet, PySlice, PyString, PyTuple};

use crate::guard;
use crate::history::History;
use crate::registry::{clamp_hist, int_of};
use crate::stepjson::read_header;
use crate::types::{step_from_bytes, Entry};

const SHARED_META: [&str; 4] = ["label", "mode", "target", "kind"];

macro_rules! s {
    ($py:expr, $t:literal) => {
        intern!($py, $t).as_any()
    };
}

fn num(py: Python<'_>, v: isize) -> Bound<'_, PyAny> {
    v.to_object(py).into_bound(py)
}

/// getattr(o, name, None)
fn attr_or_none<'py>(o: &Bound<'py, PyAny>, name: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    match o.getattr(name) {
        Ok(v) => Ok(v),
        Err(e) if e.is_instance_of::<PyAttributeError>(o.py()) => Ok(o.py().None().into_bound(o.py())),
        Err(e) => Err(e),
    }
}

/// hasattr(o, name)
fn has<'py>(o: &Bound<'py, PyAny>, name: &Bound<'py, PyString>) -> PyResult<bool> {
    match o.getattr(name) {
        Ok(_) => Ok(true),
        Err(e) if e.is_instance_of::<PyAttributeError>(o.py()) => Ok(false),
        Err(e) => Err(e),
    }
}

/// d.get(key, default): an exact dict's own lookup, anything else's get method.
fn get<'py>(d: &Bound<'py, PyAny>, key: &Bound<'py, PyAny>, default: &Bound<'py, PyAny>)
            -> PyResult<Bound<'py, PyAny>> {
    if let Ok(dd) = d.downcast_exact::<PyDict>() {
        return Ok(dd.get_item(key)?.unwrap_or_else(|| default.clone()));
    }
    d.call_method1(intern!(d.py(), "get"), (key, default))
}

/// x or {}
fn or_dict<'py>(x: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(if x.is_truthy()? { x } else { PyDict::new_bound(x.py()).into_any() })
}

/// o[:stop] and o[start:], with Python's slice of any int
fn head<'py>(o: &Bound<'py, PyAny>, stop: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    o.get_item(o.py().get_type_bound::<PySlice>().call1((o.py().None(), stop))?)
}

fn tail<'py>(o: &Bound<'py, PyAny>, start: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    o.get_item(o.py().get_type_bound::<PySlice>().call1((start, o.py().None()))?)
}

/// list(x)
fn list_of<'py>(x: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    x.py().get_type_bound::<PyList>().call1((x,))
}

fn len_of<'py>(o: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(o.len()?.to_object(o.py()).into_bound(o.py()))
}

/// d.setdefault(v, v)
fn setdefault<'py>(d: &Bound<'py, PyAny>, v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    if let Ok(dd) = d.downcast_exact::<PyDict>() {
        if let Some(s) = dd.get_item(v)? {
            return Ok(s);
        }
        dd.set_item(v, v)?;
        return Ok(v.clone());
    }
    d.call_method1(intern!(d.py(), "setdefault"), (v, v))
}

static UNPACK: GILOnceCell<PyObject> = GILOnceCell::new();

/// `rtype, header, payload = r`: an exact 3-tuple directly, anything else through Python's own unpacking (its
/// messages are the interpreter's).
fn unpack3<'py>(r: &Bound<'py, PyAny>) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>, Bound<'py, PyAny>)> {
    let py = r.py();
    let t = match r.downcast_exact::<PyTuple>() {
        Ok(t) if t.len() == 3 => t.clone(),
        _ => {
            let f = UNPACK.get_or_try_init(py, || -> PyResult<PyObject> {
                let m = PyModule::from_code_bound(py, "def unpack(r):\n    a, b, c = r\n    return a, b, c\n",
                                                  "hindsight_native_replay.py", "hindsight_native_replay")?;
                Ok(m.getattr("unpack")?.unbind())
            })?;
            f.bind(py).call1((r,))?.downcast_into::<PyTuple>()?
        }
    };
    Ok((t.get_item(0)?, t.get_item(1)?, t.get_item(2)?))
}

// ------------------------------------------------------------------------------------- the helpers
fn save_point_of<'py>(records: &Bound<'py, PyAny>, rid: &Bound<'py, PyAny>) -> PyResult<isize> {
    let py = records.py();
    let none = py.None().into_bound(py);
    let mut at = -1;
    for (i, r) in records.iter()?.enumerate() {
        let (rtype, header, _p) = unpack3(&r?)?;
        if rtype.eq(s!(py, "SAVE"))?
            || (rid.is_truthy()? && rtype.eq(s!(py, "META"))? && !get(&header, s!(py, "hist"), &none)?.is_truthy()?
                && get(&header, s!(py, "parts"), &none)?.eq(rid)?)
        {
            at = i as isize;
        }
    }
    Ok(at)
}

/// save_point(records, rid): where the journal starts again on top of save `rid` (persist._save_point).
#[pyfunction]
fn save_point(records: &Bound<'_, PyAny>, rid: &Bound<'_, PyAny>) -> PyResult<isize> {
    guard(|| save_point_of(records, rid))
}

/// journal_belongs(reg, records): whether the records were written on top of this very save of the file.
#[pyfunction]
fn journal_belongs<'py>(reg: &Bound<'py, PyAny>, records: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = reg.py();
    guard(|| {
        let rid = attr_or_none(reg, intern!(py, "save_id"))?;
        let rid = if rid.is_truthy()? { rid } else { py.None().into_bound(py) };
        let at = save_point_of(records, &rid)?;
        if at < 0 {
            let r = !records.is_truthy()? || rid.is_none();
            return Ok(PyBool::new_bound(py, r).to_owned().into_any());
        }
        let (rtype, header, _p) = unpack3(&records.get_item(at)?)?;
        let header = or_dict(header)?;
        let key = if rtype.eq(s!(py, "META"))? { s!(py, "parts") } else { s!(py, "save_id") };
        let v = get(&header, key, &py.None().into_bound(py))?;
        let v = if v.is_truthy()? { v } else { py.None().into_bound(py) };
        v.rich_compare(&rid, CompareOp::Eq)
    })
}

fn entry_of<'py>(payload: &Bound<'py, PyAny>, strings: &Bound<'py, PyAny>, decode: Option<&Bound<'py, PyAny>>)
                 -> PyResult<Bound<'py, PyAny>> {
    let py = payload.py();
    let blob = if payload.is_exact_instance_of::<PyBytes>() {
        payload.clone()
    } else {
        py.get_type_bound::<PyBytes>().call1((payload,))?
    };
    let meta = match read_header(py, &blob).and_then(|d| get(&d, s!(py, "meta"), &py.None().into_bound(py))) {
        Ok(m) => m,
        Err(e) if e.is_instance_of::<PyException>(py) => py.None().into_bound(py),
        Err(e) => return Err(e),
    };
    let m = match meta.downcast_exact::<PyDict>() {
        Ok(m) if m.contains(s!(py, "seq"))? && m.contains(s!(py, "target"))? => m,
        _ => {
            let step = match decode {
                Some(f) => f.call1((&blob,))?,
                None => step_from_bytes(py, &blob)?.into_bound(py),
            };
            return py.get_type_bound::<Entry>().call1((step,));
        }
    };
    for k in SHARED_META {
        if let Some(v) = m.get_item(k)? {
            if v.is_exact_instance_of::<PyString>() {
                m.set_item(k, setdefault(strings, &v)?)?;
            }
        }
    }
    py.get_type_bound::<Entry>().call1((py.None(), &blob, m))
}

/// journal_entry(payload, strings, decode): a journaled step as an Entry holding its bytes, the meta read from the
/// step's header (persist._journal_entry).
#[pyfunction]
fn journal_entry<'py>(payload: &Bound<'py, PyAny>, strings: &Bound<'py, PyAny>, decode: &Bound<'py, PyAny>)
                      -> PyResult<Bound<'py, PyAny>> {
    guard(|| entry_of(payload, strings, Some(decode)))
}

fn group_of<'py>(e: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = e.py();
    let meta = attr_or_none(e, intern!(py, "meta"))?;
    let ex = if meta.is_instance_of::<PyDict>() {
        get(&meta, s!(py, "extra"), &py.None().into_bound(py))?
    } else {
        attr_or_none(e, intern!(py, "extra"))?
    };
    let ex = or_dict(ex)?;
    // int(ex.get("op", e.seq)): ex.get looked up, then e.seq, then the call and int()
    let got = ex.getattr(intern!(py, "get")).and_then(|g| {
        let seq = e.getattr(intern!(py, "seq"))?;
        int_of(py, &g.call1((s!(py, "op"), seq))?)
    });
    match got {
        Err(err) if err.is_instance_of::<PyTypeError>(py) || err.is_instance_of::<PyValueError>(py) => {
            e.getattr(intern!(py, "seq"))
        }
        r => r,
    }
}

/// replay_group(e): the global position (one operation) a step belongs to (persist._group).
#[pyfunction]
fn replay_group<'py>(e: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| group_of(e))
}

// ------------------------------------------------------------------------------------- replay
struct Replay<'py> {
    py: Python<'py>,
    reg: Bound<'py, PyAny>,
    known_members: Bound<'py, PyDict>,
    stopped: Bound<'py, PyDict>,
    home: Bound<'py, PyDict>,
    resets: Bound<'py, PyDict>,
    left_ops: Bound<'py, PySet>,
}

impl<'py> Replay<'py> {
    fn none(&self) -> Bound<'py, PyAny> {
        self.py.None().into_bound(self.py)
    }

    fn get_hist(&self, uid: &Bound<'py, PyAny>, target: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyAny>> {
        let py = self.py;
        let h = get(&self.reg.getattr(intern!(py, "histories"))?, uid, &self.none())?;
        if !h.is_none() {
            return Ok(h);
        }
        let mut members = get(self.known_members.as_any(), uid, &self.none())?;
        if !members.is_truthy()? {
            members = match target {
                Some(t) if t.is_truthy()? => PyList::new_bound(py, [t]).into_any(),
                _ => PyList::empty_bound(py).into_any(),
            };
        }
        let h = py.get_type_bound::<History>().call1((uid, list_of(&members)?))?;
        self.reg.getattr(intern!(py, "histories"))?.set_item(uid, &h)?;
        for m in members.iter()? {     // only real object uids (History may default members to [uid])
            self.reg.getattr(intern!(py, "by_object"))?.call_method1(intern!(py, "setdefault"), (m?, uid))?;
        }
        Ok(h)
    }

    /// Decide what the last RESET of h was, once the records after it show it.
    fn settle(&self, h: &Bound<'py, PyAny>) -> PyResult<()> {
        let py = self.py;
        let (uid, entries, cursor) = (intern!(py, "uid"), intern!(py, "entries"), intern!(py, "cursor"));
        let st = self.resets.call_method1(intern!(py, "pop"), (h.getattr(uid)?, py.None()))?;
        if st.is_none() {
            return Ok(());
        }
        let (synced, n, whole, need) = (st.get_item(0)?, st.get_item(1)?, st.get_item(2)?, st.get_item(3)?);
        if n.eq(0)? {
            if !synced.is_truthy()? {
                self.stopped.call_method1(intern!(py, "setdefault"), (h.getattr(uid)?, 0))?;  // cleared elsewhere
            }
            return Ok(());
        }
        let flags = PyList::empty_bound(py);
        for e in head(&h.getattr(entries)?, &n)?.iter()? {
            flags.append(get(self.home.as_any(), &e?.getattr(intern!(py, "seq"))?, &self.none())?)?;
        }
        let mut p = 0usize;
        while n.gt(p)? {
            let f = flags.get_item(p)?;
            if f.is_none() || !f.get_item(0)?.is_truthy()? {
                break;
            }
            p += 1;
        }
        let back = PySet::empty_bound(py)?;
        for e in head(&h.getattr(entries)?, &n)?.iter()? {
            back.add(e?.getattr(intern!(py, "seq"))?)?;
        }
        let mut ok = whole.is_truthy()? && need.le(&back)?;
        if ok {
            for f in flags.iter() {
                if f.is_none() || !f.get_item(1)?.is_truthy()? {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            for f in flags.iter().skip(p) {
                if f.get_item(0)?.is_truthy()? {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            h.setattr(cursor, p)?;
        } else {        // the steps of the file's state aren't one run at the start: no place for it
            let total = get(self.stopped.as_any(), &h.getattr(uid)?, &num(py, 0))?.add(len_of(&h.getattr(entries)?)?)?;
            self.stopped.set_item(h.getattr(uid)?, total)?;
            for e in h.getattr(entries)?.iter()? {
                self.left_ops.add(group_of(&e?)?)?;
            }
            h.setattr(entries, PyList::empty_bound(py))?;
            h.setattr(cursor, 0)?;
        }
        clamp_hist(py, h)
    }

    fn uid_in(&self, d: &Bound<'py, PyDict>, uid: &Bound<'py, PyAny>) -> PyResult<bool> {
        d.contains(uid)
    }

    fn run(&self, records: &Bound<'py, PyAny>) -> PyResult<usize> {
        let py = self.py;
        let none = self.none();
        let zero = num(py, 0);
        let (entries, cursor, seq) = (intern!(py, "entries"), intern!(py, "cursor"), intern!(py, "seq"));
        let (stopped, home, resets, left_ops) = (&self.stopped, &self.home, &self.resets, &self.left_ops);
        let strings = PyDict::new_bound(py);  // label, mode, target and kind values shared between the steps
        let start = save_point_of(records, &attr_or_none(&self.reg, intern!(py, "save_id"))?)? + 1;
        let mut owner = if start != 0 {
            get(&or_dict(records.get_item(start - 1)?.get_item(1)?)?, s!(py, "s"), &none)?
        } else {
            none.clone()
        };
        for r in head(records, &num(py, start))?.iter()? {
            let (rtype, header, _p) = unpack3(&r?)?;
            if rtype.eq(s!(py, "META"))? && get(&header, s!(py, "hist"), &none)?.is_truthy()?
                && !get(&header, s!(py, "members"), &none)?.is_none()
            {
                let members = list_of(&header.get_item(s!(py, "members"))?)?;
                self.known_members.set_item(header.get_item(s!(py, "hist"))?, members)?;
            }
        }
        let skew = PyDict::new_bound(py);      // uid -> steps kept at the head that the session had dropped
        let gaps = PyDict::new_bound(py);      // uid -> True: a step before this one is missing, nothing more goes in
        let live = PyDict::new_bound(py);      // uid -> the session's own cursor, in the recovered history
        // (history, replayed in full?, file's steps) of those a join cleared just before
        let mut absorbed: Vec<(Bound<'py, PyAny>, bool, Bound<'py, PySet>)> = Vec::new();
        let kept = PyTuple::new_bound(py, ["RESET", "META", "STEP"]);
        let mut max_seq: Option<Bound<'py, PyAny>> = None;
        let mut applied = 0usize;
        for r in tail(records, &num(py, start))?.iter()? {
            let (rtype, header, payload) = unpack3(&r?)?;
            let header = or_dict(header)?;
            let uid = get(&header, s!(py, "hist"), &none)?;
            if rtype.eq(s!(py, "META"))? && !uid.is_truthy()? && get(&header, s!(py, "resync"), &none)?.is_truthy()? {
                owner = get(&header, s!(py, "s"), &owner)?;      // a recovered session took the journal over
            } else if !owner.is_none() && get(&header, s!(py, "s"), &owner)?.ne(&owner)? {
                continue;                                         // written by another Blender with the file open
            }
            if !kept.contains(&rtype)? {
                absorbed.clear();
            }
            let skew_of = |u: &Bound<'py, PyAny>| get(skew.as_any(), u, &zero);
            if rtype.eq(s!(py, "STEP"))? {
                if !uid.is_truthy()? {
                    continue;
                }
                if !absorbed.is_empty() {
                    // the first step after a join cleared the histories it took in (see the reference)
                    if absorbed[absorbed.len() - 1].0.ne(&uid)? && !absorbed.iter().all(|a| a.1)
                        && !self.uid_in(stopped, &uid)?
                    {
                        stopped.set_item(&uid, 0)?;
                    }
                    absorbed.clear();
                }
                let entry = entry_of(&payload, strings.as_any(), None)?;
                let h = self.get_hist(&uid, Some(&entry.getattr(intern!(py, "target"))?))?;
                let s = entry.getattr(seq)?;
                max_seq = Some(match max_seq.take() {
                    None => s,
                    Some(m) => if s.gt(&m)? { s } else { m },
                });
                let st = get(resets.as_any(), &uid, &none)?;
                if !st.is_none() {
                    if home.contains(entry.getattr(seq)?)? && !self.uid_in(stopped, &uid)? {
                        st.set_item(1, st.get_item(1)?.add(1)?)?;      // a step the history had before: put back
                    } else {
                        self.settle(&h)?;
                    }
                }
                let k = skew_of(&uid)?;
                let dflt = len_of(&h.getattr(entries)?)?.sub(&k)?;
                let at = int_of(py, &get(&header, s!(py, "at"), &dflt)?)?.add(&k)?;
                if !self.uid_in(stopped, &uid)?
                    && (self.uid_in(&gaps, &uid)? || at.gt(len_of(&h.getattr(entries)?)?)?)
                {
                    gaps.set_item(&uid, true)?;
                    left_ops.add(group_of(&entry)?)?;
                    continue;
                }
                if !self.uid_in(stopped, &uid)? && at.lt(h.getattr(cursor)?)? {
                    stopped.set_item(&uid, 0)?;           // replaces steps that lead to the saved state
                }
                if self.uid_in(stopped, &uid)? {
                    stopped.set_item(&uid, stopped.as_any().get_item(&uid)?.add(1)?)?;
                    left_ops.add(group_of(&entry)?)?;
                    continue;
                }
                if zero.le(&at)? && at.lt(len_of(&h.getattr(entries)?)?)? {
                    h.setattr(entries, head(&h.getattr(entries)?, &at)?)?;
                }
                h.getattr(entries)?.call_method1(intern!(py, "append"), (&entry,))?;
                live.set_item(&uid, len_of(&h.getattr(entries)?)?)?;
                clamp_hist(py, &h)?;
            } else if rtype.eq(s!(py, "CURSOR"))? {
                if !uid.is_truthy()? {
                    continue;
                }
                if self.uid_in(&gaps, &uid)? {
                    continue;
                }
                let h = self.get_hist(&uid, None)?;
                let rc = intern!(py, "recovered_cursor");
                h.setattr(rc, int_of(py, &get(&header, s!(py, "cursor"), &zero)?)?)?;
                live.set_item(&uid, h.getattr(rc)?.add(skew_of(&uid)?)?)?;
            } else if rtype.eq(s!(py, "TRUNC"))? {
                if !uid.is_truthy()? {
                    continue;
                }
                if self.uid_in(&gaps, &uid)? {
                    continue;
                }
                let h = self.get_hist(&uid, None)?;
                self.settle(&h)?;
                let kv = int_of(py, &get(&header, s!(py, "keep"), &len_of(&h.getattr(entries)?)?)?)?;
                let keep = (if kv.gt(&zero)? { kv } else { zero.clone() }).add(skew_of(&uid)?)?;
                if !self.uid_in(stopped, &uid)? && keep.lt(h.getattr(cursor)?)? {
                    stopped.set_item(&uid, 0)?;           // removes steps that lead to the saved state
                }
                if self.uid_in(stopped, &uid)? {
                    continue;
                }
                h.setattr(entries, head(&h.getattr(entries)?, &keep)?)?;
                clamp_hist(py, &h)?;
            } else if rtype.eq(s!(py, "DROP"))? {
                if !uid.is_truthy()? {
                    continue;
                }
                if self.uid_in(&gaps, &uid)? {
                    continue;
                }
                let h = self.get_hist(&uid, None)?;
                self.settle(&h)?;
                if self.uid_in(stopped, &uid)? {
                    continue;
                }
                let k = skew_of(&uid)?;
                let a = int_of(py, &get(&header, s!(py, "n"), &zero)?)?;
                let b = len_of(&h.getattr(entries)?)?.sub(&k)?;
                let lo = if b.lt(&a)? { b } else { a };
                let n = if lo.gt(&zero)? { lo } else { zero.clone() };
                let c = h.getattr(cursor)?;
                let d = if c.lt(&n)? { c } else { n.clone() };     // only steps before the saved state may go
                let mt = h.getattr(intern!(py, "morph_target"))?;
                if d.is_truthy()? {
                    h.call_method1(intern!(py, "drop_oldest"), (&d,))?;
                }
                if !mt.is_none() && mt.sub(&k)?.lt(&n)? {
                    h.setattr(intern!(py, "morph_target"), py.None())?;  // the session dropped its morph target
                }
                if n.gt(&d)? {
                    skew.set_item(&uid, k.add(&n)?.sub(&d)?)?;
                }
                if live.contains(&uid)? {
                    let v = live.as_any().get_item(&uid)?.sub(&d)?;
                    live.set_item(&uid, if v.gt(&zero)? { v } else { zero.clone() })?;
                }
                clamp_hist(py, &h)?;
            } else if rtype.eq(s!(py, "RESET"))? {
                if !uid.is_truthy()? {
                    continue;
                }
                let h = self.get_hist(&uid, None)?;
                self.settle(&h)?;
                if self.uid_in(&gaps, &uid)? {
                    gaps.del_item(&uid)?;            // written again from here
                }
                let clean = !self.uid_in(stopped, &uid)? && !get(skew.as_any(), &uid, &none)?.is_truthy()?;
                let at = get(&header, s!(py, "at"), &none)?;
                let where_ = if at.is_none() {
                    get(live.as_any(), &uid, &h.getattr(cursor)?)?
                } else {
                    int_of(py, &at)?.add(skew_of(&uid)?)?
                };
                for (i, e) in h.getattr(entries)?.iter()?.enumerate() {
                    let e = e?;
                    let v = PyTuple::new_bound(py, [num(py, i as isize).rich_compare(h.getattr(cursor)?, CompareOp::Lt)?,
                                                    PyBool::new_bound(py, clean).to_owned().into_any()]);
                    home.set_item(e.getattr(seq)?, v)?;
                }
                let infile = PySet::empty_bound(py)?;
                for e in head(&h.getattr(entries)?, &h.getattr(cursor)?)?.iter()? {
                    infile.add(e?.getattr(seq)?)?;
                }
                let synced = |p: Python<'py>| -> PyResult<Bound<'py, PyAny>> {
                    if clean {
                        where_.rich_compare(h.getattr(cursor)?, CompareOp::Eq)
                    } else {
                        Ok(PyBool::new_bound(p, false).to_owned().into_any())
                    }
                };
                if at.is_none() && !header.contains(s!(py, "mesh"))? {
                    // a join (joinsep writes no "at"): the histories it cleared just before go into this one
                    let whole = clean && absorbed.iter().all(|a| a.1);
                    let others = PyTuple::new_bound(py, absorbed.iter().map(|a| a.2.clone()));
                    let need = infile.call_method1(intern!(py, "union"), others)?;
                    let st = PyList::new_bound(py, [synced(py)?, zero.clone(),
                                                    PyBool::new_bound(py, whole).to_owned().into_any(), need]);
                    resets.set_item(&uid, st)?;
                    absorbed.push((uid.clone(), clean, infile));
                } else {
                    let st = PyList::new_bound(py, [synced(py)?, zero.clone(),
                                                    PyBool::new_bound(py, true).to_owned().into_any(),
                                                    PySet::empty_bound(py)?.into_any()]);
                    resets.set_item(&uid, st)?;
                }
                let prints = get(&header, s!(py, "mesh"), &none)?;  // cleared at load: a mesh changed outside
                let saved = intern!(py, "saved");
                if prints.is_instance_of::<PyDict>() && attr_or_none(&self.reg, saved)?.is_instance_of::<PyDict>() {
                    for item in prints.call_method0(intern!(py, "items"))?.iter()? {
                        let (m, fp): (Bound<'py, PyAny>, Bound<'py, PyAny>) = item?.extract()?;
                        let rec = get(&self.reg.getattr(saved)?, &m, &none)?;
                        let v = if rec.is_instance_of::<PyDict>() {
                            let kw = PyDict::new_bound(py);
                            kw.set_item(s!(py, "mesh"), &fp)?;
                            py.get_type_bound::<PyDict>().call((rec,), Some(&kw))?
                        } else {
                            let d = PyDict::new_bound(py);
                            d.set_item(s!(py, "mesh"), &fp)?;
                            d.into_any()
                        };
                        self.reg.getattr(saved)?.set_item(&m, v)?;
                    }
                }
                h.setattr(entries, PyList::empty_bound(py))?;
                h.setattr(cursor, 0)?;
                h.setattr(intern!(py, "morph_target"), py.None())?;
                if skew.contains(&uid)? {
                    skew.del_item(&uid)?;
                }
                live.set_item(&uid, 0)?;
            } else if rtype.eq(s!(py, "META_EVERYTHING"))? {
                let t = get(&header, s!(py, "uid"), &none)?;
                if header.contains(s!(py, "unnamed"))? {
                    // #104: ids given since the save are not in the .blend: on or off for those objects
                    let on = header.get_item(s!(py, "unnamed"))?.is_truthy()?;
                    self.reg.setattr(intern!(py, "unnamed_on"), on)?;
                } else if t.is_truthy()? && has(&self.reg, intern!(py, "everything"))? {
                    let on = get(&header, s!(py, "on"), &none)?.is_truthy()?;
                    let ev = self.reg.getattr(intern!(py, "everything"))?;
                    ev.getattr(if on { intern!(py, "add") } else { intern!(py, "discard") })?.call1((&t,))?;
                    if has(&self.reg, intern!(py, "named_off"))? {
                        let no = self.reg.getattr(intern!(py, "named_off"))?;
                        no.getattr(if on { intern!(py, "discard") } else { intern!(py, "add") })?.call1((&t,))?;
                    }
                    if !on {                      // #104: switched off is a choice the file keeps (#61)
                        self.reg.setattr(intern!(py, "everything_chosen"), true)?;
                    }
                }
            } else if rtype.eq(s!(py, "META"))? {
                if !uid.is_truthy()? {
                    if get(&header, s!(py, "resync"), &none)?.is_truthy()? {
                        for u in resets.keys() {
                            self.settle(&self.reg.getattr(intern!(py, "histories"))?.get_item(u)?)?;
                        }
                        skew.clear();
                        stopped.clear();
                        gaps.clear();
                        live.clear();
                        applied += 1;
                    } else if get(&header, s!(py, "saved"), &none)?.is_instance_of::<PyDict>() {
                        let saved = intern!(py, "saved");      // objects as the file holds them now
                        if attr_or_none(&self.reg, saved)?.is_instance_of::<PyDict>() {
                            self.reg.getattr(saved)?.call_method1(intern!(py, "update"),
                                                                  (header.get_item(s!(py, "saved"))?,))?;
                        }
                        applied += 1;
                    }
                    continue;
                }
                let h = self.get_hist(&uid, None)?;
                if header.contains(s!(py, "file_at"))? && !self.uid_in(stopped, &uid)? {
                    // a step made when the file was opened, for changes the file already holds
                    self.settle(&h)?;
                    h.setattr(cursor, int_of(py, &header.get_item(s!(py, "file_at"))?)?.add(skew_of(&uid)?)?)?;
                    live.set_item(&uid, h.getattr(cursor)?)?;
                }
                if !get(&header, s!(py, "members"), &none)?.is_none() {
                    let members = intern!(py, "members");
                    h.setattr(members, list_of(&header.get_item(s!(py, "members"))?)?)?;
                    self.known_members.set_item(&uid, list_of(&h.getattr(members)?)?)?;
                    for m in h.getattr(members)?.iter()? {
                        self.reg.getattr(intern!(py, "by_object"))?.set_item(m?, &uid)?;
                    }
                }
                if header.contains(s!(py, "enabled"))? {
                    h.setattr(intern!(py, "enabled"), header.get_item(s!(py, "enabled"))?.is_truthy()?)?;
                }
                if header.contains(s!(py, "morph_target"))? && !self.uid_in(stopped, &uid)? {
                    let mt = header.get_item(s!(py, "morph_target"))?;
                    let v = if mt.is_none() { none.clone() } else { int_of(py, &mt)?.add(skew_of(&uid)?)? };
                    h.setattr(intern!(py, "morph_target"), v)?;
                }
                clamp_hist(py, &h)?;
            } else {
                continue;
            }
            applied += 1;
        }
        for u in resets.keys() {
            self.settle(&self.reg.getattr(intern!(py, "histories"))?.get_item(u)?)?;
        }
        // A crash in the middle of a join can leave an object pointing at a history that no longer lists it: it
        // stays that object's history.
        let by_object = intern!(py, "by_object");
        for item in list_of(&self.reg.getattr(by_object)?.call_method0(intern!(py, "items"))?)?.iter()? {
            let (m, u): (Bound<'py, PyAny>, Bound<'py, PyAny>) = item?.extract()?;
            let h = get(&self.reg.getattr(intern!(py, "histories"))?, &u, &none)?;
            if h.is_none() {
                self.reg.getattr(by_object)?.del_item(&m)?;
            } else if !h.getattr(intern!(py, "members"))?.contains(&m)? {
                h.getattr(intern!(py, "members"))?.call_method1(intern!(py, "append"), (&m,))?;
            }
        }
        // One operation is one global position: no history keeps a step of an operation that lost a step elsewhere,
        // nor what comes after it. Steps of the file's state (before the cursor) are never touched.
        let range = py.import_bound("builtins")?.getattr(intern!(py, "range"))?;
        while !left_ops.is_empty() {
            let more = PySet::empty_bound(py)?;
            for h in self.reg.getattr(intern!(py, "histories"))?.call_method0(intern!(py, "values"))?.iter()? {
                let h = h?;
                for i in range.call1((h.getattr(cursor)?, len_of(&h.getattr(entries)?)?))?.iter()? {
                    let i = i?;
                    if left_ops.contains(group_of(&h.getattr(entries)?.get_item(&i)?)?)? {
                        let cut = tail(&h.getattr(entries)?, &i)?;
                        for e in cut.iter()? {
                            more.add(group_of(&e?)?)?;
                        }
                        h.setattr(entries, head(&h.getattr(entries)?, &i)?)?;
                        let total = get(stopped.as_any(), &h.getattr(intern!(py, "uid"))?, &zero)?.add(len_of(&cut)?)?;
                        stopped.set_item(h.getattr(intern!(py, "uid"))?, total)?;
                        clamp_hist(py, &h)?;
                        break;
                    }
                }
            }
            if !more.as_any().sub(left_ops)?.is_truthy()? {
                break;
            }
            left_ops.call_method1(intern!(py, "__ior__"), (&more,))?;
        }
        let kept_out = PyDict::new_bound(py);
        for (u, n) in stopped.iter() {
            if n.is_truthy()? {
                kept_out.set_item(u, n)?;
            }
        }
        let report = PyDict::new_bound(py);
        report.set_item(s!(py, "stopped"), kept_out)?;
        if !gaps.is_empty() {
            report.set_item(s!(py, "gaps"), gaps.keys())?;
        }
        self.reg.setattr(intern!(py, "replay_report"), report)?;
        if let Some(ms) = max_seq {
            let next = intern!(py, "next_seq");
            if self.reg.getattr(next)?.le(&ms)? {
                self.reg.setattr(next, int_of(py, &ms)?.add(1)?)?;
            }
        }
        Ok(applied)
    }
}

/// replay(reg, records): apply the journal records after the last SAVE onto reg; the records applied
/// (persist.replay: its docstring, in tests/reference/replay.py, says what the cases are).
#[pyfunction]
fn replay<'py>(reg: &Bound<'py, PyAny>, records: &Bound<'py, PyAny>) -> PyResult<usize> {
    let py = reg.py();
    guard(|| {
        let r = Replay { py, reg: reg.clone(), known_members: PyDict::new_bound(py), stopped: PyDict::new_bound(py),
                         home: PyDict::new_bound(py), resets: PyDict::new_bound(py), left_ops: PySet::empty_bound(py)? };
        r.run(records)
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(journal_belongs, m)?)?;
    m.add_function(wrap_pyfunction!(save_point, m)?)?;
    m.add_function(wrap_pyfunction!(journal_entry, m)?)?;
    m.add_function(wrap_pyfunction!(replay_group, m)?)?;
    m.add_function(wrap_pyfunction!(replay, m)?)?;
    Ok(())
}
