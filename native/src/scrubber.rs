//! The slider's layout and shapes (#140, 24.12b): bl/scrubber.py's layout, pos_from_x, x_from_pos, hit_test, the shapes
//! (arcs, rects, discs, capsules, rings), geometry and the layout cache. The Python they replace is
//! tests/reference/scrubber_shapes.py. Each is the same Python operations in the same order: the layout's sums on the
//! floats `float()` gave, everything else through Python's number protocol, so the points are the same values and the
//! same types, and a wrong input raises what the Python raised. The arcs' cosines and sines are Python's own
//! `math.cos` and `math.sin` (the libm Python was built with; Rust's may be another), kept per arc as the Python did.
use std::f64::consts::PI;
use std::sync::{Arc, Mutex};

use pyo3::exceptions::{PyAttributeError, PyValueError};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyDict, PyFloat, PyList, PyLong, PyModule, PyTuple};
use crate::guard;

// scrubber.py's HIT_PAD, FONT_SIZE and WIDE_PANEL
const HIT_PAD: f64 = 10.0;
const FONT_SIZE: f64 = 11.0;
const WIDE_PANEL: f64 = 96.0;
const LAYOUT_PREFS: [&str; 4] = ["scrub_height", "scrub_margin", "scrub_width_pct", "scrub_show_counter"];

// Python's own unpacking of anything but a tuple of the right length: its errors differ between Python versions.
const UNPACK: &str = "def unpack(v, n):\n    if n == 3:\n        a, b, c = v\n        return a, b, c\n    \
                      a, b, c, d = v\n    return a, b, c, d\n";

struct Cache {
    cos: PyObject,
    sin: PyObject,
    floor: PyObject,
    unpack: PyObject,
}

static PYS: GILOnceCell<Cache> = GILOnceCell::new();

fn pys(py: Python<'_>) -> PyResult<&Cache> {
    PYS.get_or_try_init(py, || {
        let math = py.import_bound("math")?;
        let m = PyModule::from_code_bound(py, UNPACK, "hindsight_native_scrubber.py", "hindsight_native_scrubber")?;
        Ok(Cache {
            cos: math.getattr("cos")?.unbind(),
            sin: math.getattr("sin")?.unbind(),
            floor: math.getattr("floor")?.unbind(),
            unpack: m.getattr("unpack")?.unbind(),
        })
    })
}

/// `a, b, ... = v` for N names.
fn unpack<'py, const N: usize>(v: &Bound<'py, PyAny>) -> PyResult<[Bound<'py, PyAny>; N]> {
    let t = match v.downcast_exact::<PyTuple>() {
        Ok(t) if t.len() == N => t.clone(),
        _ => pys(v.py())?.unpack.bind(v.py()).call1((v, N))?.downcast_into::<PyTuple>()?,
    };
    Ok(std::array::from_fn(|i| t.get_item(i).expect("N items")))
}

fn fl(py: Python<'_>, v: f64) -> Bound<'_, PyAny> {
    PyFloat::new_bound(py, v).into_any()
}

/// float(v)
fn to_float(v: &Bound<'_, PyAny>) -> PyResult<f64> {
    v.py().get_type_bound::<PyFloat>().call1((v,))?.extract()
}

/// int(v)
fn to_int<'py>(v: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    v.py().get_type_bound::<PyLong>().call1((v,))
}

/// Python's max(a, b) and min(a, b): the second only when it compares greater (less).
fn max2<'py>(a: Bound<'py, PyAny>, b: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(if b.gt(&a)? { b } else { a })
}

fn min2<'py>(a: Bound<'py, PyAny>, b: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    Ok(if b.lt(&a)? { b } else { a })
}

fn fmax(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

fn fmin(a: f64, b: f64) -> f64 {
    if b < a { b } else { a }
}

/// float(round(v))
fn round_f(py: Python<'_>, v: f64) -> PyResult<f64> {
    fl(py, v).call_method0(intern!(py, "__round__"))?.extract()
}

/// scrubber._pref: the preference, or the default when it is missing or None.
fn pref<'py>(defaults: &Bound<'py, PyAny>, p: &Bound<'py, PyAny>, name: &str) -> PyResult<Bound<'py, PyAny>> {
    let v = if p.is_none() {
        None
    } else {
        match p.getattr(name) {
            Ok(v) => Some(v),
            Err(e) if e.is_instance_of::<PyAttributeError>(p.py()) => None,
            Err(e) => return Err(e),
        }
    };
    match v {
        Some(v) if !v.is_none() => Ok(v),
        _ => defaults.getattr(name),
    }
}

/// An argument that may be left out (None is a value here).
pub enum Opt<'py> {
    Missing,
    Given(Bound<'py, PyAny>),
}

impl<'py> FromPyObject<'py> for Opt<'py> {
    fn extract_bound(ob: &Bound<'py, PyAny>) -> PyResult<Self> {
        Ok(Opt::Given(ob.clone()))
    }
}

/// `left, right, bottom = (max(0.0, float(v)) for v in insets)`
fn insets3(v: &Bound<'_, PyAny>) -> PyResult<[f64; 3]> {
    let mut it = v.iter()?;
    let mut out = [0.0; 3];
    for (i, o) in out.iter_mut().enumerate() {
        match it.next() {
            Some(x) => *o = fmax(0.0, to_float(&x?)?),
            None => return Err(PyValueError::new_err(format!("not enough values to unpack (expected 3, got {i})"))),
        }
    }
    if let Some(x) = it.next() {
        to_float(&x?)?;
        return Err(PyValueError::new_err("too many values to unpack (expected 3)"));
    }
    Ok(out)
}

fn layout<'py>(defaults: &Bound<'py, PyAny>, region_w: &Bound<'py, PyAny>, region_h: &Bound<'py, PyAny>,
               ui_scale: &Bound<'py, PyAny>, prefs: &Bound<'py, PyAny>, insets: Option<&Bound<'py, PyAny>>,
               digits: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyDict>> {
    let py = defaults.py();
    let s = if ui_scale.is_truthy()? && ui_scale.gt(0)? { to_float(ui_scale)? } else { 1.0 };
    let [left, right, bottom] = match insets {
        Some(v) => insets3(v)?,
        None => [0.0; 3],
    };
    let region_wf = to_float(region_w)?;
    let h = fmax(1.0, to_float(&pref(defaults, prefs, "scrub_height")?)?) * s;
    let m = fmax(0.0, to_float(&pref(defaults, prefs, "scrub_margin")?)?) * s + bottom;
    let pct = fmin(100.0, fmax(1.0, to_float(&pref(defaults, prefs, "scrub_width_pct")?)?));
    let cap = h / 2.0;
    let r = fmax(5.0, to_float(&pref(defaults, prefs, "scrub_height")?)? / 2.0 + 3.0) * s;
    let gap = 8.0 * s;
    let font = FONT_SIZE * s;
    let left_extra = cap + gap + 2.0 * r;
    let mut right_extra = cap;
    if pref(defaults, prefs, "scrub_show_counter")?.is_truthy()? {
        let n = match digits {
            Some(d) => to_int(d)?,
            None => 3i32.into_py(py).into_bound(py), // MIN_DIGITS
        };
        let k = if n.gt(1)? { n.extract::<f64>()? } else { 1.0 };
        right_extra += gap + font * (1.2 * k + 1.0);
    }
    let avail = fmax(40.0 * s, region_wf - left - right);
    let w = fmin(avail * pct / 100.0, fmax(20.0 * s, avail - left_extra - right_extra));
    let wide = WIDE_PANEL * s;
    let lo = if left > wide { left } else { 0.0 };
    let hi = if right > wide { region_wf - right } else { region_wf };
    let group = left_extra + w + right_extra;
    let gx0 = (lo + hi) / 2.0 - group / 2.0;
    let gx0 = fmax(left, fmin(gx0, region_wf - right - group));
    let x0 = gx0 + left_extra;
    let x1 = x0 + w;
    let y0 = round_f(py, m)?;
    let y1 = y0 + round_f(py, h)?;
    let cy = (y0 + y1) / 2.0;
    let dot_cx = x0 - cap - gap - r;
    let t = |v: &[f64]| PyTuple::new_bound(py, v.iter().map(|x| PyFloat::new_bound(py, *x)));
    let region = (to_int(&fl(py, region_wf))?, to_int(region_h)?);
    let d = PyDict::new_bound(py);
    d.set_item(intern!(py, "bar"), t(&[x0, y0, x1, y1]))?;
    d.set_item(intern!(py, "dot"), t(&[dot_cx, cy, r]))?;
    d.set_item(intern!(py, "counter"), t(&[x1 + cap + gap, cy - font * 0.35]))?;
    d.set_item(intern!(py, "extent"), t(&[gx0, gx0 + group]))?;
    d.set_item(intern!(py, "hint"), t(&[(x0 + x1) / 2.0, y1 + 7.0 * s]))?;
    d.set_item(intern!(py, "global"), t(&[dot_cx - r * 0.45, cy + r + 4.0 * s]))?;
    d.set_item(intern!(py, "font_size"), font)?;
    d.set_item(intern!(py, "scale"), s)?;
    d.set_item(intern!(py, "hit_pad"), HIT_PAD * s)?;
    d.set_item(intern!(py, "hit_pad_x"), cap + 2.0 * s)?;
    d.set_item(intern!(py, "dot_pad"), 3.0 * s)?;
    d.set_item(intern!(py, "handle_r"), cap + 3.0 * s)?;
    d.set_item(intern!(py, "region"), region)?;
    Ok(d)
}

/// layout(region_w, region_h, ui_scale, prefs_like, insets=(0.0, 0.0, 0.0), digits=MIN_DIGITS), with scrubber's
/// DEFAULTS first (the facade binds them).
#[pyfunction]
#[pyo3(signature = (defaults, region_w, region_h, ui_scale, prefs_like, insets = Opt::Missing, digits = Opt::Missing))]
fn scrub_layout<'py>(defaults: &Bound<'py, PyAny>, region_w: &Bound<'py, PyAny>, region_h: &Bound<'py, PyAny>,
                     ui_scale: &Bound<'py, PyAny>, prefs_like: &Bound<'py, PyAny>, insets: Opt<'py>,
                     digits: Opt<'py>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        let given = |o: &Opt<'py>| match o {
            Opt::Given(v) => Some(v.clone()),
            Opt::Missing => None,
        };
        let (insets, digits) = (given(&insets), given(&digits));
        layout(defaults, region_w, region_h, ui_scale, prefs_like, insets.as_ref(), digits.as_ref())
    })
}

/// _layout_cached(region_w, region_h, ui_scale, prefs_like, insets, digits), with DEFAULTS and the cache dict first.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn scrub_layout_cached<'py>(defaults: &Bound<'py, PyAny>, cache: &Bound<'py, PyDict>, region_w: &Bound<'py, PyAny>,
                            region_h: &Bound<'py, PyAny>, ui_scale: &Bound<'py, PyAny>, prefs_like: &Bound<'py, PyAny>,
                            insets: &Bound<'py, PyAny>, digits: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = cache.py();
        let mut key = vec![region_w.clone(), region_h.clone(), ui_scale.clone(), insets.clone(), digits.clone()];
        for n in LAYOUT_PREFS {
            key.push(pref(defaults, prefs_like, n)?);
        }
        let key = PyTuple::new_bound(py, key);
        if let Some(lay) = cache.get_item(&key)? {
            if !lay.is_none() {
                return Ok(lay);
            }
        }
        let lay = layout(defaults, region_w, region_h, ui_scale, prefs_like, Some(insets), Some(digits))?;
        if cache.len() >= 16 {
            cache.clear();
        }
        cache.set_item(key, &lay)?;
        Ok(lay.into_any())
    })
}

#[pyfunction]
fn scrub_pos_from_x<'py>(x: &Bound<'py, PyAny>, lay: &Bound<'py, PyAny>, length: &Bound<'py, PyAny>)
                         -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let py = x.py();
        let length = to_int(length)?;
        let [x0, _, x1, _] = unpack::<4>(&lay.get_item(intern!(py, "bar"))?)?;
        if length.le(0)? || x1.le(&x0)? {
            return Ok(0i32.into_py(py).into_bound(py));
        }
        let q = fl(py, to_float(x)?).sub(&x0)?.div(x1.sub(&x0)?)?;
        let t = min2(fl(py, 1.0), max2(fl(py, 0.0), q)?)?;
        let v = pys(py)?.floor.bind(py).call1((t.mul(&length)?.add(0.5)?,))?;
        to_int(&v)
    })
}

/// An exact int that fits an i64 (not bool or another subclass, which may have their own float()).
fn exact_i64(v: &Bound<'_, PyAny>) -> Option<i64> {
    v.downcast_exact::<PyLong>().ok().and_then(|i| i.extract::<i64>().ok())
}

fn exact_f64(v: &Bound<'_, PyAny>) -> Option<f64> {
    v.downcast_exact::<PyFloat>().ok().map(|f| f.value())
}

fn x_from_pos<'py>(pos: &Bound<'py, PyAny>, lay: &Bound<'py, PyAny>, length: &Bound<'py, PyAny>)
                   -> PyResult<Bound<'py, PyAny>> {
    let py = pos.py();
    let [x0, _, x1, _] = unpack::<4>(&lay.get_item(intern!(py, "bar"))?)?;
    // exact floats and ints: the Python's float arithmetic in f64, without its generic calls (#141, once a redraw)
    let p = exact_i64(pos).map(|p| p as f64).or_else(|| exact_f64(pos));
    if let (Some(a), Some(b), Some(n), Some(p)) = (exact_f64(&x0), exact_f64(&x1), exact_i64(length), p) {
        if n <= 0 {
            return Ok(x0);
        }
        return Ok(fl(py, a + (b - a) * fmin(1.0, fmax(0.0, p / n as f64))));
    }
    if to_int(length)?.le(0)? {
        return Ok(x0);
    }
    let q = fl(py, to_float(pos)?).div(fl(py, to_float(length)?))?;
    let t = min2(fl(py, 1.0), max2(fl(py, 0.0), q)?)?;
    x0.add(x1.sub(&x0)?.mul(t)?)
}

#[pyfunction]
fn scrub_x_from_pos<'py>(pos: &Bound<'py, PyAny>, lay: &Bound<'py, PyAny>, length: &Bound<'py, PyAny>)
                         -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        x_from_pos(pos, lay, length)
    })
}

/// "dot", "bar" or None for a region-space point.
#[pyfunction]
fn scrub_hit_test<'py>(x: &Bound<'py, PyAny>, y: &Bound<'py, PyAny>, lay: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let py = x.py();
        let get = intern!(py, "get");
        let [cx, cy, r] = unpack::<3>(&lay.get_item(intern!(py, "dot"))?)?;
        let rr = r.add(lay.call_method1(get, (intern!(py, "dot_pad"), 0.0))?)?;
        if x.sub(&cx)?.pow(2, py.None())?.add(y.sub(&cy)?.pow(2, py.None())?)?.le(rr.mul(&rr)?)? {
            return Ok(intern!(py, "dot").clone().into_any().unbind());
        }
        let [x0, y0, x1, y1] = unpack::<4>(&lay.get_item(intern!(py, "bar"))?)?;
        let pad = lay.call_method1(get, (intern!(py, "hit_pad"), HIT_PAD))?;
        let padx = lay.call_method1(get, (intern!(py, "hit_pad_x"), 0.0))?;
        if x0.sub(&padx)?.le(x)? && x.le(x1.add(&padx)?)? && y0.sub(&pad)?.le(y)? && y.le(y1.add(&pad)?)? {
            return Ok(intern!(py, "bar").clone().into_any().unbind());
        }
        Ok(py.None())
    })
}

// ------------------------------------------------------------------------------------------------ shapes
type Arc4 = Arc<Vec<[PyObject; 4]>>;

static ARCS: Mutex<Vec<((usize, u64, u64), Arc4)>> = Mutex::new(Vec::new());

/// [(cos t0, sin t0, cos t1, sin t1)] for the seg pieces of the arc a0..a1.
fn arc(py: Python<'_>, seg: usize, a0: f64, a1: f64) -> PyResult<Arc4> {
    let key = (seg, a0.to_bits(), a1.to_bits());
    if let Some((_, tab)) = ARCS.lock().unwrap().iter().find(|(k, _)| *k == key) {
        return Ok(tab.clone());
    }
    let c = pys(py)?;
    let mut tab = Vec::with_capacity(seg);
    for i in 0..seg {
        let t0 = a0 + (a1 - a0) * i as f64 / seg as f64;
        let t1 = a0 + (a1 - a0) * (i + 1) as f64 / seg as f64;
        tab.push([c.cos.call1(py, (t0,))?, c.sin.call1(py, (t0,))?, c.cos.call1(py, (t1,))?,
                  c.sin.call1(py, (t1,))?]);
    }
    let tab = Arc::new(tab);
    let mut arcs = ARCS.lock().unwrap();
    if arcs.len() > 32 {
        arcs.clear();
    }
    arcs.push((key, tab.clone()));
    Ok(tab)
}

type Pts<'py> = Vec<Bound<'py, PyAny>>;

fn pt<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> Bound<'py, PyAny> {
    PyTuple::new_bound(a.py(), [a, b]).into_any()
}

fn rect<'py>(out: &mut Pts<'py>, x0: &Bound<'py, PyAny>, y0: &Bound<'py, PyAny>, x1: &Bound<'py, PyAny>,
             y1: &Bound<'py, PyAny>) {
    out.extend([pt(x0, y0), pt(x1, y0), pt(x1, y1), pt(x0, y0), pt(x1, y1), pt(x0, y1)]);
}

fn disc<'py>(out: &mut Pts<'py>, cx: &Bound<'py, PyAny>, cy: &Bound<'py, PyAny>, r: &Bound<'py, PyAny>, seg: usize,
             a0: f64, a1: f64) -> PyResult<()> {
    for [c0, s0, c1, s1] in arc(cx.py(), seg, a0, a1)?.iter() {
        out.push(pt(cx, cy));
        out.push(pt(&cx.add(r.mul(c0)?)?, &cy.add(r.mul(s0)?)?));
        out.push(pt(&cx.add(r.mul(c1)?)?, &cy.add(r.mul(s1)?)?));
    }
    Ok(())
}

/// Rect x0..x1 with non-overlapping half-disc caps outside it.
fn capsule<'py>(out: &mut Pts<'py>, x0: &Bound<'py, PyAny>, y0: &Bound<'py, PyAny>, x1: &Bound<'py, PyAny>,
                y1: &Bound<'py, PyAny>) -> PyResult<()> {
    let r = y1.sub(y0)?.div(2.0)?;
    let cy = y0.add(y1)?.div(2.0)?;
    if x1.gt(x0)? {
        rect(out, x0, y0, x1, y1);
    }
    disc(out, x0, &cy, &r, 10, 0.5 * PI, 1.5 * PI)?;
    disc(out, &max2(x0.clone(), x1.clone())?, &cy, &r, 10, -0.5 * PI, 0.5 * PI)
}

#[allow(clippy::too_many_arguments)]
fn annulus<'py>(out: &mut Pts<'py>, cx: &Bound<'py, PyAny>, cy: &Bound<'py, PyAny>, r0: &Bound<'py, PyAny>,
                r1: &Bound<'py, PyAny>, seg: usize, a0: f64, a1: f64) -> PyResult<()> {
    for [c0, s0, c1, s1] in arc(cx.py(), seg, a0, a1)?.iter() {
        let p0 = pt(&cx.add(r0.mul(c0)?)?, &cy.add(r0.mul(s0)?)?);
        let p1 = pt(&cx.add(r1.mul(c0)?)?, &cy.add(r1.mul(s0)?)?);
        let p2 = pt(&cx.add(r1.mul(c1)?)?, &cy.add(r1.mul(s1)?)?);
        let p3 = pt(&cx.add(r0.mul(c1)?)?, &cy.add(r0.mul(s1)?)?);
        out.extend([p0.clone(), p1, p2.clone(), p0, p2, p3]);
    }
    Ok(())
}

/// Soft edge around the two round caps of a capsule.
fn capsule_edge<'py>(out: &mut Pts<'py>, x0: &Bound<'py, PyAny>, y0: &Bound<'py, PyAny>, x1: &Bound<'py, PyAny>,
                     y1: &Bound<'py, PyAny>, w: &Bound<'py, PyAny>) -> PyResult<()> {
    let r = y1.sub(y0)?.div(2.0)?;
    let cy = y0.add(y1)?.div(2.0)?;
    annulus(out, x0, &cy, &r, &r.add(w)?, 10, 0.5 * PI, 1.5 * PI)?;
    let m = max2(x0.clone(), x1.clone())?;
    annulus(out, &m, &cy, &r, &r.add(w)?, 10, -0.5 * PI, 0.5 * PI)
}

/// One shape as a list: `f` fills it.
fn shape<'py>(py: Python<'py>, f: impl FnOnce(&mut Pts<'py>) -> PyResult<()>) -> PyResult<Bound<'py, PyList>> {
    let mut v = Vec::new();
    f(&mut v)?;
    Ok(PyList::new_bound(py, v))
}

fn geo_track<'py>(lay: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    let py = lay.py();
    let [x0, y0, x1, y1] = unpack::<4>(&lay.get_item(intern!(py, "bar"))?)?;
    let s = lay.get_item(intern!(py, "scale"))?;
    let aa = fl(py, 0.9).mul(&s)?;
    let [cx, dcy, r] = unpack::<3>(&lay.get_item(intern!(py, "dot"))?)?;
    let ring = max2(fl(py, 1.5), fl(py, 1.6).mul(&s)?)?;
    let d = PyDict::new_bound(py);
    d.set_item(intern!(py, "bg"), shape(py, |o| capsule(o, &x0, &y0, &x1, &y1))?)?;
    d.set_item(intern!(py, "bg_aa"), shape(py, |o| capsule_edge(o, &x0, &y0, &x1, &y1, &aa))?)?;
    d.set_item(intern!(py, "dot_bg"), shape(py, |o| disc(o, &cx, &dcy, &r, 24, 0.0, 2.0 * PI))?)?;
    d.set_item(intern!(py, "dot"), shape(py, |o| annulus(o, &cx, &dcy, &r.sub(&ring)?, &r, 32, 0.0, 2.0 * PI))?)?;
    d.set_item(intern!(py, "dot_aa"), shape(py, |o| annulus(o, &cx, &dcy, &r, &r.add(&aa)?, 32, 0.0, 2.0 * PI))?)?;
    Ok(d)
}

fn geo_core<'py>(lay: &Bound<'py, PyAny>, hover: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    let py = lay.py();
    let [cx, dcy, r] = unpack::<3>(&lay.get_item(intern!(py, "dot"))?)?;
    let k = if hover.eq(intern!(py, "dot"))? { 0.55 } else { 0.32 };
    let d = PyDict::new_bound(py);
    d.set_item(intern!(py, "dot_core"), shape(py, |o| disc(o, &cx, &dcy, &r.mul(k)?, 24, 0.0, 2.0 * PI))?)?;
    Ok(d)
}

fn geo_fill<'py>(lay: &Bound<'py, PyAny>, xp: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    let py = lay.py();
    let [x0, y0, _, y1] = unpack::<4>(&lay.get_item(intern!(py, "bar"))?)?;
    let aa = fl(py, 0.9).mul(lay.get_item(intern!(py, "scale"))?)?;
    let d = PyDict::new_bound(py);
    d.set_item(intern!(py, "fill"), shape(py, |o| capsule(o, &x0, &y0, xp, &y1))?)?;
    d.set_item(intern!(py, "fill_aa"), shape(py, |o| capsule_edge(o, &x0, &y0, xp, &y1, &aa))?)?;
    Ok(d)
}

fn geo_handle<'py>(lay: &Bound<'py, PyAny>, xp: &Bound<'py, PyAny>, hover: &Bound<'py, PyAny>)
                   -> PyResult<Bound<'py, PyDict>> {
    let py = lay.py();
    let [_, y0, _, y1] = unpack::<4>(&lay.get_item(intern!(py, "bar"))?)?;
    let s = lay.get_item(intern!(py, "scale"))?;
    let aa = fl(py, 0.9).mul(&s)?;
    let cy = y0.add(&y1)?.div(2.0)?;
    let hr0 = lay.get_item(intern!(py, "handle_r"))?;
    let hr = hr0.add(if hover.eq(intern!(py, "bar"))? { fl(py, 1.5).mul(&s)? } else { fl(py, 0.0) })?;
    let d = PyDict::new_bound(py);
    d.set_item(intern!(py, "handle_shadow"), shape(py, |o| {
        disc(o, xp, &cy.sub(fl(py, 0.8).mul(&s)?)?, &hr.add(fl(py, 1.6).mul(&s)?)?, 24, 0.0, 2.0 * PI)
    })?)?;
    d.set_item(intern!(py, "handle"), shape(py, |o| disc(o, xp, &cy, &hr, 24, 0.0, 2.0 * PI))?)?;
    d.set_item(intern!(py, "handle_aa"), shape(py, |o| annulus(o, xp, &cy, &hr, &hr.add(&aa)?, 32, 0.0, 2.0 * PI))?)?;
    Ok(d)
}

fn geo_tick<'py>(lay: &Bound<'py, PyAny>, xm: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    let py = lay.py();
    let [_, y0, _, y1] = unpack::<4>(&lay.get_item(intern!(py, "bar"))?)?;
    let s = lay.get_item(intern!(py, "scale"))?;
    let k = |v: f64| fl(py, v).mul(&s);
    let (a, b, c, e) = (xm.sub(k(1.0)?)?, y0.sub(k(5.0)?)?, xm.add(k(1.0)?)?, y1.add(k(5.0)?)?);
    let d = PyDict::new_bound(py);
    d.set_item(intern!(py, "tick"), shape(py, |o| {
        rect(o, &a, &b, &c, &e);
        Ok(())
    })?)?;
    Ok(d)
}

fn morph_x<'py>(lay: &Bound<'py, PyAny>, morph_target: &Bound<'py, PyAny>, length: &Bound<'py, PyAny>)
                -> PyResult<Bound<'py, PyAny>> {
    if !morph_target.is_none() && exact_i64(length).map_or_else(|| length.gt(0), |n| Ok(n > 0))? {
        x_from_pos(morph_target, lay, length)
    } else {
        Ok(lay.py().None().into_bound(lay.py()))
    }
}

#[pyfunction]
fn scrub_geo_track<'py>(lay: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        geo_track(lay)
    })
}

#[pyfunction]
fn scrub_geo_core<'py>(lay: &Bound<'py, PyAny>, hover: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        geo_core(lay, hover)
    })
}

#[pyfunction]
fn scrub_geo_fill<'py>(lay: &Bound<'py, PyAny>, xp: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        geo_fill(lay, xp)
    })
}

#[pyfunction]
fn scrub_geo_handle<'py>(lay: &Bound<'py, PyAny>, xp: &Bound<'py, PyAny>, hover: &Bound<'py, PyAny>)
                         -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        geo_handle(lay, xp, hover)
    })
}

#[pyfunction]
fn scrub_geo_tick<'py>(lay: &Bound<'py, PyAny>, xm: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        geo_tick(lay, xm)
    })
}

/// x of the morph target tick, or None when there is no tick.
#[pyfunction]
fn scrub_morph_x<'py>(lay: &Bound<'py, PyAny>, morph_target: &Bound<'py, PyAny>, length: &Bound<'py, PyAny>)
                      -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        morph_x(lay, morph_target, length)
    })
}

/// {name: [(x, y), ...]} triangle lists, drawn in scrubber's DRAW_ORDER; *_aa are one-pixel soft edges.
#[pyfunction]
#[pyo3(signature = (lay, pos, length, morph_target = None, hover = None))]
fn scrub_geometry<'py>(lay: &Bound<'py, PyAny>, pos: &Bound<'py, PyAny>, length: &Bound<'py, PyAny>,
                       morph_target: Option<&Bound<'py, PyAny>>, hover: Option<&Bound<'py, PyAny>>)
                       -> PyResult<Bound<'py, PyDict>> {
    guard(|| {
        let py = lay.py();
        let none = py.None().into_bound(py);
        let (mt, hv) = (morph_target.unwrap_or(&none), hover.unwrap_or(&none));
        let xp = x_from_pos(pos, lay, length)?;
        let g = geo_track(lay)?;
        for part in [geo_fill(lay, &xp)?, geo_handle(lay, &xp, hv)?, geo_core(lay, hv)?] {
            g.update(part.as_mapping())?;
        }
        let xm = morph_x(lay, mt, length)?;
        if !xm.is_none() {
            g.update(geo_tick(lay, &xm)?.as_mapping())?;
        }
        Ok(g)
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(scrub_layout, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_layout_cached, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_pos_from_x, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_x_from_pos, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_hit_test, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_geo_track, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_geo_core, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_geo_fill, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_geo_handle, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_geo_tick, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_morph_x, m)?)?;
    m.add_function(wrap_pyfunction!(scrub_geometry, m)?)?;
    Ok(())
}
