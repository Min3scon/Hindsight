//! Movie Mode framing and the Morph History brush's target (#138, 24.10): what was hindsight/core/framing.py besides
//! `extents_into` (R085, framing.rs), hindsight/core/morph.py's `target_positions`, hindsight/bl/morph.py's
//! `_target_positions` (its cache dict handed in) and the matrix math of hindsight/bl/camrig.py's `_bone_scale`.
//! Their Python is tests/reference/framing.py, morph.py and bone_scale.py. Every function does what the Python did, in
//! the same order, through the same Python and numpy operations (numpy's matmul, norm, inv, pinv and unique go through
//! BLAS and LAPACK, whose sums are their own), so results and exceptions are the reference's; only arithmetic on
//! Python floats is done here, where IEEE gives the same bits. The arrays, histories, entries and steps stay Python
//! objects.
use pyo3::exceptions::{PyException, PyKeyError, PyIndexError, PyTypeError, PyValueError};
use pyo3::intern;
use pyo3::pyclass::CompareOp;
use pyo3::prelude::*;
use pyo3::sync::GILOnceCell;
use pyo3::types::{PyDict, PyFloat, PyList, PyLong, PySlice, PyString, PyTuple};

use crate::history::{base_right, MeshState};
use crate::types::unpack2;
use crate::guard;

const POSITION_KEY: &str = "position|POINT|FLOAT_VECTOR";
const JOIN: &str = "JOIN";
const TOPO: &str = "TOPO";
const DELTA: &str = "DELTA";
const DEG: f64 = std::f64::consts::PI / 180.0; // math.radians: x * (pi / 180)
const LIGHT_DISTANCE: f64 = 3.0;
const MAX_MARGIN: f64 = 0.9;
const MAX_GROUPS: usize = 64;
const MAX_OFFSETS: usize = 64;
const START: [f64; 6] = [f64::NEG_INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY, f64::INFINITY,
                         f64::NEG_INFINITY];
// role, azimuth and elevation (degrees), strength, angle (degrees), color: framing.py's _LIGHTS
const LIGHTS: [(&str, f64, f64, f64, f64, [f64; 3]); 3] = [
    ("key", -40.0, 35.0, 3.2, 15.0, [1.0, 0.96, 0.9]),
    ("fill", 50.0, 5.0, 0.9, 40.0, [0.86, 0.92, 1.0]),
    ("rim", 140.0, 30.0, 2.4, 10.0, [1.0, 1.0, 1.0]),
];

static NP: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static LA: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static MATH: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static OP: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static BI: GILOnceCell<Py<PyModule>> = GILOnceCell::new();
static WR: GILOnceCell<Py<PyModule>> = GILOnceCell::new();

fn module<'py>(py: Python<'py>, cell: &'static GILOnceCell<Py<PyModule>>, name: &str) -> PyResult<&'py Bound<'py, PyModule>> {
    Ok(cell.get_or_try_init(py, || py.import_bound(name).map(Bound::unbind))?.bind(py))
}
fn np<'py>(py: Python<'py>, name: &str) -> PyResult<Bound<'py, PyAny>> {
    module(py, &NP, "numpy")?.getattr(name)
}
fn la<'py>(py: Python<'py>, name: &str) -> PyResult<Bound<'py, PyAny>> {
    module(py, &LA, "numpy.linalg")?.getattr(name)
}
fn op<'py>(py: Python<'py>, name: &str) -> PyResult<Bound<'py, PyAny>> {
    module(py, &OP, "operator")?.getattr(name)
}
fn math<'py>(py: Python<'py>, name: &str, x: f64) -> PyResult<f64> {
    module(py, &MATH, "math")?.getattr(name)?.call1((x,))?.extract()
}
fn range<'py>(py: Python<'py>, args: impl IntoPy<Py<PyTuple>>) -> PyResult<Bound<'py, PyAny>> {
    module(py, &BI, "builtins")?.getattr(intern!(py, "range"))?.call1(args)
}
fn f64t(py: Python<'_>) -> PyResult<Bound<'_, PyAny>> {
    np(py, "float64")
}
fn f32t(py: Python<'_>) -> PyResult<Bound<'_, PyAny>> {
    np(py, "float32")
}
/// Python's float(x).
fn fl(x: &Bound<'_, PyAny>) -> PyResult<f64> {
    x.py().get_type_bound::<PyFloat>().call1((x,))?.extract()
}
/// Python's int(x).
fn int<'py>(x: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    x.py().get_type_bound::<PyLong>().call1((x,))
}
fn axis(py: Python<'_>, n: i64) -> PyResult<Bound<'_, PyDict>> {
    kw(py, &[("axis", n.into_py(py).into_bound(py))])
}
fn kw<'py>(py: Python<'py>, items: &[(&str, Bound<'py, PyAny>)]) -> PyResult<Bound<'py, PyDict>> {
    let d = PyDict::new_bound(py);
    for (k, v) in items {
        d.set_item(*k, v)?;
    }
    Ok(d)
}
/// np.asarray(x, dtype)
fn asarray<'py>(x: &Bound<'py, PyAny>, dtype: Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    np(x.py(), "asarray")?.call1((x, dtype))
}
/// np.array(values, np.float64), shaped.
fn arr<'py>(py: Python<'py>, v: &[f64], shape: &[usize]) -> PyResult<Bound<'py, PyAny>> {
    let a = np(py, "array")?.call1((PyList::new_bound(py, v), f64t(py)?))?;
    if shape.len() == 1 { Ok(a) } else { a.call_method1(intern!(py, "reshape"), PyTuple::new_bound(py, shape)) }
}
fn matmul<'py>(a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    op(a.py(), "matmul")?.call1((a, b))
}
/// tuple(float(v) for v in x)
fn floats<'py>(x: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    let mut v = Vec::new();
    for i in x.iter()? {
        v.push(fl(&i?)?);
    }
    Ok(PyTuple::new_bound(x.py(), v))
}
fn pf(py: Python<'_>, x: f64) -> Bound<'_, PyAny> {
    PyFloat::new_bound(py, x).into_any()
}
fn pmax(a: f64, b: f64) -> f64 {
    if b > a { b } else { a } // Python's max(a, b)
}
fn pmin(a: f64, b: f64) -> f64 {
    if b < a { b } else { a } // Python's min(a, b)
}
/// `a, b, c = (conv(v) for v in it)`: the item past the n-th is converted before the unpacking fails.
fn unpack<'py>(it: &Bound<'py, PyAny>, n: usize, conv: &dyn Fn(Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>>)
    -> PyResult<Vec<Bound<'py, PyAny>>> {
    let mut iter = it.iter()?;
    let mut out = Vec::with_capacity(n);
    while out.len() < n {
        match iter.next() {
            Some(x) => out.push(conv(x?)?),
            None => return Err(PyValueError::new_err(format!("not enough values to unpack (expected {n}, got {})", out.len()))),
        }
    }
    if let Some(x) = iter.next() {
        conv(x?)?;
        return Err(PyValueError::new_err(format!("too many values to unpack (expected {n})")));
    }
    Ok(out)
}
/// `a, b = x`, Python's own unpacking for its errors ("cannot unpack non-iterable ...").
fn pair<'py>(x: &Bound<'py, PyAny>) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
    unpack2(x.py(), x)
}
/// `with np.errstate(**kw): f()`
fn errstate<'py, T>(py: Python<'py>, keys: &[&str], f: impl FnOnce() -> PyResult<T>) -> PyResult<T> {
    let ign = PyString::new_bound(py, "ignore").into_any();
    let d = kw(py, &keys.iter().map(|k| (*k, ign.clone())).collect::<Vec<_>>())?;
    let cm = np(py, "errstate")?.call((), Some(&d))?;
    cm.call_method0(intern!(py, "__enter__"))?;
    let r = f();
    cm.call_method1(intern!(py, "__exit__"), (py.None(), py.None(), py.None()))?;
    r
}
fn is_exc<E: pyo3::PyTypeInfo>(py: Python<'_>, e: &PyErr) -> bool {
    e.is_instance_of::<E>(py)
}
fn d_true() -> PyObject {
    Python::with_gil(|py| true.into_py(py))
}
fn d_f(x: f64) -> PyObject {
    Python::with_gil(|py| x.into_py(py))
}
fn d_i(x: i64) -> PyObject {
    Python::with_gil(|py| x.into_py(py))
}

// ------------------------------------------------------------------ camera
#[pyfunction]
#[pyo3(name = "framing_view_basis")]
fn view_basis<'py>(py: Python<'py>, azimuth: &Bound<'py, PyAny>, elevation: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let az = fl(azimuth)?;
        let el = fl(elevation)?;
        let (ca, sa) = (pf(py, math(py, "cos", az)?), pf(py, math(py, "sin", az)?));
        let (ce, se) = (pf(py, math(py, "cos", el)?), pf(py, math(py, "sin", el)?));
        // Python floats and numpy for the arithmetic: a NaN's sign and payload come out as theirs
        let array = np(py, "array")?;
        let back = array.call1((PyList::new_bound(py, [sa.mul(&ce)?, ca.neg()?.mul(&ce)?, se]), f64t(py)?))?;
        let right = array.call1((PyList::new_bound(py, [ca, sa, pf(py, 0.0)]), f64t(py)?))?;
        let up = np(py, "cross")?.call1((&back, &right))?;
        let up = op(py, "itruediv")?.call1((&up, la(py, "norm")?.call1((&up,))?))?;
        np(py, "column_stack")?.call1(((right, up, back),))
    })
}

#[pyfunction]
#[pyo3(name = "framing_lens_tangents",
       signature = (lens_mm, sensor_width, sensor_height, sensor_fit, res_x, res_y, aspect_x = d_f(1.0), aspect_y = d_f(1.0)))]
#[allow(clippy::too_many_arguments)]
fn lens_tangents<'py>(py: Python<'py>, lens_mm: &Bound<'py, PyAny>, sensor_width: &Bound<'py, PyAny>,
                      sensor_height: &Bound<'py, PyAny>, sensor_fit: &Bound<'py, PyAny>, res_x: &Bound<'py, PyAny>,
                      res_y: &Bound<'py, PyAny>, aspect_x: PyObject, aspect_y: PyObject) -> PyResult<(f64, f64)> {
    let lens = pf(py, pmax(fl(lens_mm)?, 1e-6));
    let fx = pf(py, pmax(fl(res_x)?, 1.0)).mul(pmax(fl(aspect_x.bind(py))?, 1e-6))?;
    let fy = pf(py, pmax(fl(res_y)?, 1.0)).mul(pmax(fl(aspect_y.bind(py))?, 1e-6))?;
    // compared as a Python str: a lone surrogate has no Rust String
    let fit = py.get_type_bound::<PyString>().call1((sensor_fit,))?.call_method0(intern!(py, "upper"))?;
    let (horizontal, sensor) = if fit.eq("VERTICAL")? {
        (false, fl(sensor_height)?)
    } else if fit.eq("HORIZONTAL")? {
        (true, fl(sensor_width)?)
    } else {
        (fx.ge(&fy)?, fl(sensor_width)?)
    };
    let t = pf(py, pmax(sensor, 1e-6)).mul(0.5)?.div(&lens)?;
    let r = if horizontal { (t.clone(), t.mul(&fy)?.div(&fx)?) } else { (t.mul(&fx)?.div(&fy)?, t) };
    Ok((r.0.extract()?, r.1.extract()?))
}

#[pyfunction]
#[pyo3(name = "framing_shrink")]
fn shrink(py: Python<'_>, tan_x: &Bound<'_, PyAny>, tan_y: &Bound<'_, PyAny>, margin: &Bound<'_, PyAny>) -> PyResult<(f64, f64)> {
    guard(|| {
        let mut m = match fl(margin) {
            Ok(v) => v,
            Err(e) if is_exc::<PyTypeError>(py, &e) || is_exc::<PyValueError>(py, &e) => 0.0,
            Err(e) => return Err(e),
        };
        if !m.is_finite() {
            m = 0.0;
        }
        m = pmin(pmax(m, 0.0), MAX_MARGIN);
        let x = fl(tan_x)? * (1.0 - m);
        Ok((x, fl(tan_y)? * (1.0 - m)))
    })
}

/// framing.py's _points: (N,3) float64 of the finite rows, or None.
fn points_<'py>(py: Python<'py>, points: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyAny>>> {
    if points.is_none() {
        return Ok(None);
    }
    let p = match asarray(points, f64t(py)?) {
        Ok(p) => p,
        Err(e) if is_exc::<PyTypeError>(py, &e) || is_exc::<PyValueError>(py, &e) => return Ok(None),
        Err(e) => return Err(e),
    };
    let size: usize = p.getattr(intern!(py, "size"))?.extract()?;
    if size == 0 || size % 3 != 0 {
        return Ok(None);
    }
    let mut p = p.call_method1(intern!(py, "reshape"), (-1, 3))?;
    let ok = np(py, "isfinite")?.call1((&p,))?.call_method(intern!(py, "all"), (), Some(&axis(py, 1)?))?;
    if !ok.call_method0(intern!(py, "all"))?.is_truthy()? {
        p = p.get_item(&ok)?;
    }
    Ok(if p.len()? != 0 { Some(p) } else { None })
}

/// framing.py's _flat_points.
fn flat_points<'py>(py: Python<'py>, points: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyAny>>> {
    let r = (|| -> PyResult<Bound<'py, PyAny>> {
        let mut p = np(py, "asarray")?.call1((points,))?;
        let dt = p.getattr(intern!(py, "dtype"))?;
        let k: Bound<'py, PyAny> = dt.getattr(intern!(py, "kind"))?;
        let isz = dt.getattr(intern!(py, "itemsize"))?;
        if !k.eq("f")? || !(isz.eq(4)? || isz.eq(8)?) {
            p = p.call_method1(intern!(py, "astype"), (f64t(py)?,))?;
        }
        Ok(p)
    })();
    let p = match r {
        Ok(p) => p,
        Err(e) if is_exc::<PyTypeError>(py, &e) || is_exc::<PyValueError>(py, &e) => return Ok(None),
        Err(e) => return Err(e),
    };
    let size = p.getattr(intern!(py, "size"))?;
    if size.eq(0)? || size.rem(3)?.is_truthy()? {
        return Ok(None);
    }
    Ok(Some(np(py, "ascontiguousarray")?.call1((p,))?.call_method1(intern!(py, "reshape"), (-1,))?))
}

/// framing.py's _views: bases (k,3,3), tans (k,2), out (k,6) at the extents of no point.
fn views<'py>(py: Python<'py>, bases: &Bound<'py, PyAny>, tans: &Bound<'py, PyAny>)
    -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>, Bound<'py, PyAny>)> {
    let cont = np(py, "ascontiguousarray")?;
    let b = cont.call1((asarray(bases, f64t(py)?)?.call_method1(intern!(py, "reshape"), (-1, 3, 3))?,))?;
    let k = b.len()?;
    let t = cont.call1((asarray(tans, f64t(py)?)?.call_method1(intern!(py, "reshape"), (k, 2))?,))?;
    let out = np(py, "tile")?.call1((arr(py, &START, &[6])?, (k, 1)))?;
    Ok((b, t, out))
}

#[pyfunction]
#[pyo3(name = "framing_extents", signature = (points, basis, tan_x, tan_y, chunk = d_i(65536)))]
fn extents<'py>(py: Python<'py>, points: &Bound<'py, PyAny>, basis: &Bound<'py, PyAny>, tan_x: &Bound<'py, PyAny>,
                tan_y: &Bound<'py, PyAny>, chunk: PyObject) -> PyResult<PyObject> {
    guard(|| {
        let _ = chunk; // unused, kept for callers
        let Some(p) = flat_points(py, points)? else { return Ok(py.None()) };
        let b = asarray(basis, f64t(py)?)?.get_item(py.None())?;
        let tt = PyList::new_bound(py, [(fl(tan_x)?, fl(tan_y)?)]);
        let (b, t, out) = views(py, &b, &tt)?;
        if crate::framing::extents_into(py, &p, None, &b, &t, &out)? == 0 {
            return Ok(py.None());
        }
        Ok(out.get_item(0)?.unbind())
    })
}

#[pyfunction]
#[pyo3(name = "framing_shifted")]
fn shifted<'py>(py: Python<'py>, ext: &Bound<'py, PyAny>, offset: &Bound<'py, PyAny>, tan_x: &Bound<'py, PyAny>,
                tan_y: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        if ext.is_none() {
            return Ok(py.None());
        }
        let o = unpack(offset, 3, &|v| Ok(PyFloat::new_bound(v.py(), fl(&v)?).into_any()))?;
        let (ox, oy, oz) = (&o[0], &o[1], &o[2]);
        let (tx, ty) = (fl(tan_x)?, fl(tan_y)?);
        let e = asarray(ext, f64t(py)?)?;
        let v = [ox.add(oz.mul(tx)?)?, ox.neg()?.add(oz.mul(tx)?)?, oy.add(oz.mul(ty)?)?, oy.neg()?.add(oz.mul(ty)?)?,
                 oz.clone(), oz.clone()]; // Python floats: a NaN's sign comes out as theirs
        let add = np(py, "array")?.call1((PyList::new_bound(py, v), f64t(py)?))?;
        Ok(e.add(add)?.unbind())
    })
}

fn merge_<'py>(py: Python<'py>, a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let array = np(py, "array")?;
    if a.is_none() {
        return if b.is_none() { Ok(py.None().into_bound(py)) } else { array.call1((b, f64t(py)?)) };
    }
    if b.is_none() {
        return array.call1((a, f64t(py)?));
    }
    let a = asarray(a, f64t(py)?)?;
    let b = asarray(b, f64t(py)?)?;
    let out = np(py, "maximum")?.call1((&a, &b))?;
    let (a4, b4) = (a.get_item(4)?, b.get_item(4)?);
    out.set_item(4, if b4.lt(&a4)? { b4 } else { a4 })?;
    Ok(out)
}

#[pyfunction]
#[pyo3(name = "framing_merge")]
fn merge<'py>(py: Python<'py>, a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        merge_(py, a, b)
    })
}

/// IEEE floats on this thread while it lives. Blender 5.3's Linux binary runs Python with flush-to-zero and
/// denormals-are-zero on (MXCSR 0x9fe0): there fit's `tan_x > 0.0` (compiled to a test of the bits) passed a
/// subnormal that its division then read as 0 (#215). fit gives the answer it gives without them, as the reference.
#[cfg_attr(not(target_arch = "x86_64"), allow(dead_code))]
struct Ieee(u32);

impl Ieee {
    #[allow(deprecated)]
    fn new() -> Self {
        // SAFETY: this thread's MXCSR, put back by drop
        #[cfg(target_arch = "x86_64")]
        unsafe {
            let c = std::arch::x86_64::_mm_getcsr();
            std::arch::x86_64::_mm_setcsr(c & !0x8040);
            Ieee(c)
        }
        // shortcut: only x86-64's FTZ and DAZ seen (Blender's Linux binary); add ARM's FPCR.FZ if a build sets it
        #[cfg(not(target_arch = "x86_64"))]
        Ieee(0)
    }
}

impl Drop for Ieee {
    #[allow(deprecated)]
    fn drop(&mut self) {
        // SAFETY: puts back the MXCSR new() found
        #[cfg(target_arch = "x86_64")]
        unsafe {
            std::arch::x86_64::_mm_setcsr(self.0)
        }
    }
}

#[pyfunction]
#[pyo3(name = "framing_fit", signature = (ext, basis, tan_x, tan_y, min_distance = d_f(1e-3)))]
fn fit<'py>(py: Python<'py>, ext: &Bound<'py, PyAny>, basis: &Bound<'py, PyAny>, tan_x: &Bound<'py, PyAny>,
            tan_y: &Bound<'py, PyAny>, min_distance: PyObject) -> PyResult<PyObject> {
    guard(|| {
        let _ieee = Ieee::new();
        if ext.is_none() {
            return Ok(py.None());
        }
        let e = asarray(ext, f64t(py)?)?;
        let (tx, ty) = (fl(tan_x)?, fl(tan_y)?);
        let shape: Vec<usize> = e.getattr(intern!(py, "shape"))?.extract()?;
        if shape != [6] {
            return Ok(py.None());
        }
        let v: Vec<f64> = e.call_method0(intern!(py, "tolist"))?.extract()?;
        if !v.iter().all(|x| x.is_finite()) || !(tx > 0.0 && ty > 0.0) || !(tx.is_finite() && ty.is_finite()) {
            return Ok(py.None());
        }
        let mut md = fl(min_distance.bind(py))?;
        if !(md > 0.0 && md.is_finite()) {
            md = 1e-3;
        }
        let (a, b, c, d, zmin, zmax) = (v[0], v[1], v[2], v[3], v[4], v[5]);
        let cx = (a - b) * 0.5;
        let cy = (c - d) * 0.5;
        let cz = pmax(pmax((a + b) / (2.0 * tx), (c + d) / (2.0 * ty)), zmax + md);
        let m = asarray(basis, f64t(py)?)?;
        let zmid = (zmin + zmax) * 0.5;
        let loc = matmul(&m, &np(py, "array")?.call1((PyList::new_bound(py, [cx, cy, cz]),))?)?;
        let ctr = matmul(&m, &np(py, "array")?.call1((PyList::new_bound(py, [cx, cy, zmid]),))?)?;
        let out = PyDict::new_bound(py);
        out.set_item("location", floats(&loc)?)?;
        out.set_item("near", cz - zmax)?;
        out.set_item("far", cz - zmin)?;
        out.set_item("center", floats(&ctr)?)?;
        out.set_item("depth", cz - zmid)?;
        Ok(out.into_any().unbind())
    })
}

#[pyfunction]
#[pyo3(name = "framing_bounds")]
fn bounds<'py>(py: Python<'py>, points: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let quick = (|| -> PyResult<Option<PyObject>> {
            let q = np(py, "asarray")?.call1((points,))?;
            let size = q.getattr(intern!(py, "size"))?;
            if q.getattr(intern!(py, "dtype"))?.getattr(intern!(py, "kind"))?.eq("f")? && size.is_truthy()?
                && size.rem(3)?.eq(0)? {
                let q = q.call_method1(intern!(py, "reshape"), (-1, 3))?;
                let ax = axis(py, 0)?;
                let lo = q.call_method(intern!(py, "min"), (), Some(&ax))?;
                let hi = q.call_method(intern!(py, "max"), (), Some(&ax))?;
                let fin = np(py, "isfinite")?;
                if fin.call1((&lo,))?.call_method0(intern!(py, "all"))?.is_truthy()?
                    && fin.call1((&hi,))?.call_method0(intern!(py, "all"))?.is_truthy()? {
                    let lo = lo.call_method1(intern!(py, "astype"), (f64t(py)?,))?;
                    let hi = hi.call_method1(intern!(py, "astype"), (f64t(py)?,))?;
                    return Ok(Some(PyTuple::new_bound(py, [lo, hi]).into_any().unbind()));
                }
            }
            Ok(None)
        })();
        match quick {
            Ok(Some(r)) => return Ok(r),
            Ok(None) => {}
            Err(e) if is_exc::<PyTypeError>(py, &e) || is_exc::<PyValueError>(py, &e) => {}
            Err(e) => return Err(e),
        }
        let Some(p) = points_(py, points)? else { return Ok(py.None()) };
        let ax = axis(py, 0)?;
        let lo = p.call_method(intern!(py, "min"), (), Some(&ax))?;
        let hi = p.call_method(intern!(py, "max"), (), Some(&ax))?;
        Ok(PyTuple::new_bound(py, [lo, hi]).into_any().unbind())
    })
}

#[pyfunction]
#[pyo3(name = "framing_merge_bounds")]
fn merge_bounds<'py>(py: Python<'py>, a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let array = np(py, "array")?;
        let two = |x: &Bound<'py, PyAny>| -> PyResult<PyObject> {
            let lo = array.call1((x.get_item(0)?, f64t(py)?))?;
            let hi = array.call1((x.get_item(1)?, f64t(py)?))?;
            Ok(PyTuple::new_bound(py, [lo, hi]).into_any().unbind())
        };
        if a.is_none() {
            return if b.is_none() { Ok(py.None()) } else { two(b) };
        }
        if b.is_none() {
            return two(a);
        }
        let lo = np(py, "minimum")?.call1((asarray(&a.get_item(0)?, f64t(py)?)?, asarray(&b.get_item(0)?, f64t(py)?)?))?;
        let hi = np(py, "maximum")?.call1((asarray(&a.get_item(1)?, f64t(py)?)?, asarray(&b.get_item(1)?, f64t(py)?)?))?;
        Ok(PyTuple::new_bound(py, [lo, hi]).into_any().unbind())
    })
}

// ------------------------------------------------------------------ lighting
#[pyfunction]
#[pyo3(name = "framing_light_rig")]
fn light_rig<'py>(py: Python<'py>, basis: &Bound<'py, PyAny>, center: &Bound<'py, PyAny>, radius: &Bound<'py, PyAny>)
    -> PyResult<Bound<'py, PyList>> {
    guard(|| {
        let m = asarray(basis, f64t(py)?)?;
        let col = |j: usize| m.get_item((PySlice::full_bound(py), j));
        let (right, up, back) = (col(0)?, col(1)?, col(2)?);
        let c = asarray(center, f64t(py)?)?.call_method1(intern!(py, "reshape"), (3,))?;
        let mut r = fl(radius)?;
        if !(r.is_finite() && r > 0.0) {
            r = 1.0;
        }
        let out = PyList::empty_bound(py);
        let (itruediv, norm) = (op(py, "itruediv")?, la(py, "norm")?);
        let f = |x: f64| PyFloat::new_bound(py, x);
        for (role, az, el, strength, angle, color) in LIGHTS {
            let (az, el) = (az * DEG, el * DEG);
            // unit vector from the model toward the lamp; az 0 el 0 = toward the camera
            let inner = f(math(py, "cos", az)?).mul(&back)?.add(f(math(py, "sin", az)?).mul(&right)?)?;
            let toward = f(math(py, "cos", el)?).mul(inner)?.add(f(math(py, "sin", el)?).mul(&up)?)?;
            let toward = itruediv.call1((&toward, norm.call1((&toward,))?))?;
            let d = toward.neg()?;
            let lamp = PyDict::new_bound(py);
            lamp.set_item("role", role)?;
            lamp.set_item("direction", floats(&d)?)?;
            lamp.set_item("location", floats(&c.sub(d.mul(LIGHT_DISTANCE)?.mul(r)?)?)?)?;
            lamp.set_item("strength", strength)?;
            lamp.set_item("angle", angle * DEG)?;
            lamp.set_item("color", PyTuple::new_bound(py, color))?;
            out.append(lamp)?;
        }
        Ok(out)
    })
}

#[pyfunction]
#[pyo3(name = "framing_extents_multi", signature = (points, bases, tans, chunk = d_i(65536)))]
fn extents_multi<'py>(py: Python<'py>, points: &Bound<'py, PyAny>, bases: &Bound<'py, PyAny>, tans: &Bound<'py, PyAny>,
                      chunk: PyObject) -> PyResult<PyObject> {
    guard(|| {
        let _ = chunk; // unused, kept for callers
        let Some(p) = flat_points(py, points)? else { return Ok(py.None()) };
        let (b, t, out) = views(py, bases, tans)?;
        crate::framing::extents_into(py, &p, None, &b, &t, &out)?;
        let z: f64 = out.get_item((0, 4))?.extract()?;
        Ok(if z < f64::INFINITY { out.unbind() } else { py.None() })
    })
}

#[pyfunction]
#[pyo3(name = "framing_plus")]
fn plus<'py>(py: Python<'py>, a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        if a.is_none() || b.is_none() {
            return Ok(py.None());
        }
        Ok(asarray(a, f64t(py)?)?.add(asarray(b, f64t(py)?)?)?.unbind())
    })
}

/// The five rows (1, 0, tx), (-1, 0, tx), (0, 1, ty), (0, -1, ty), (0, 0, 1), and |b @ row| of each.
fn row_norms<'py>(py: Python<'py>, b: &Bound<'py, PyAny>, tx: f64, ty: f64) -> PyResult<Bound<'py, PyAny>> {
    let a = arr(py, &[1.0, 0.0, tx, -1.0, 0.0, tx, 0.0, 1.0, ty, 0.0, -1.0, ty, 0.0, 0.0, 1.0], &[5, 3])?;
    la(py, "norm")?.call((matmul(&a, &b.getattr(intern!(py, "T"))?)?,), Some(&axis(py, 1)?))
}

#[pyfunction]
#[pyo3(name = "framing_ball_extents")]
fn ball_extents<'py>(py: Python<'py>, radius: &Bound<'py, PyAny>, basis: &Bound<'py, PyAny>, tan_x: &Bound<'py, PyAny>,
                     tan_y: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        let r = pmax(fl(radius)?, 0.0);
        let b = asarray(basis, f64t(py)?)?;
        let (tx, ty) = (fl(tan_x)?, fl(tan_y)?);
        let n = row_norms(py, &b, tx, ty)?.mul(r)?;
        let v = [n.get_item(0)?, n.get_item(1)?, n.get_item(2)?, n.get_item(3)?, n.get_item(4)?.neg()?, n.get_item(4)?];
        np(py, "array")?.call1((PyList::new_bound(py, v), f64t(py)?))
    })
}

#[pyfunction]
#[pyo3(name = "framing_box_from_extents")]
fn box_from_extents<'py>(py: Python<'py>, ext: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyTuple>> {
    guard(|| {
        let e = asarray(ext, f64t(py)?)?;
        let array = np(py, "array")?;
        let lo = array.call1((PyList::new_bound(py, [e.get_item(1)?.neg()?, e.get_item(3)?.neg()?, e.get_item(4)?]),))?;
        let hi = array.call1((PyList::new_bound(py, [e.get_item(0)?, e.get_item(2)?, e.get_item(5)?]),))?;
        Ok(PyTuple::new_bound(py, [lo, hi]))
    })
}

// ------------------------------------------------------------------ modifiers
fn corners<'py>(py: Python<'py>, lo: &Bound<'py, PyAny>, hi: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let v = [lo.get_item(0)?, hi.get_item(0)?, lo.get_item(1)?, hi.get_item(1)?, lo.get_item(2)?, hi.get_item(2)?];
    let rows = PyList::empty_bound(py);
    for x in 0..2 {
        for y in 0..2 {
            for z in 0..2 {
                rows.append(PyList::new_bound(py, [&v[x], &v[2 + y], &v[4 + z]]))?;
            }
        }
    }
    np(py, "array")?.call1((rows, f64t(py)?))
}

fn group_box<'py>(py: Python<'py>, l: &Bound<'py, PyAny>, z: &Bound<'py, PyAny>, lo: &Bound<'py, PyAny>,
                  hi: &Bound<'py, PyAny>) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
    let c = matmul(&corners(py, lo, hi)?, &asarray(l, f64t(py)?)?.getattr(intern!(py, "T"))?)?;
    let a = c.call_method1(intern!(py, "min"), (0,))?.add(z.call_method1(intern!(py, "min"), (0,))?)?;
    let b = c.call_method1(intern!(py, "max"), (0,))?.add(z.call_method1(intern!(py, "max"), (0,))?)?;
    Ok((a, b))
}

fn thin<'py>(py: Python<'py>, z: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let r = np(py, "round")?.call1((z, 12))?;
    let z = np(py, "unique")?.call((r,), Some(&axis(py, 0)?))?;
    if z.len()? > MAX_OFFSETS {
        return corners(py, &z.call_method1(intern!(py, "min"), (0,))?, &z.call_method1(intern!(py, "max"), (0,))?);
    }
    Ok(z)
}

type Groups<'py> = Vec<(Bound<'py, PyAny>, Bound<'py, PyAny>)>;

#[pyfunction]
#[pyo3(name = "framing_envelope", signature = (stack, base_lo, base_hi, exact = d_true()))]
fn envelope<'py>(py: Python<'py>, stack: &Bound<'py, PyAny>, base_lo: &Bound<'py, PyAny>, base_hi: &Bound<'py, PyAny>,
                 exact: PyObject) -> PyResult<PyObject> {
    guard(|| {
        let exact = exact.bind(py);
        let (eye, zeros) = (np(py, "eye")?, np(py, "zeros")?);
        let mut groups: Groups<'py> = vec![(eye.call1((3,))?, zeros.call1(((1, 3),))?)];
        let mut actual = true; // the offsets are real copies (not a range of possible ones)
        let lo0 = asarray(base_lo, f64t(py)?)?;
        let hi0 = asarray(base_hi, f64t(py)?)?;
        let (minimum, maximum, vstack) = (np(py, "minimum")?, np(py, "maximum")?, np(py, "vstack")?);
        let s3 = PySlice::new_bound(py, 0, 3, 1);
        for m in stack.iter()? {
            let m = m?;
            let kind = m.get_item(0)?;
            if kind.eq("MIRROR")? {
                let axes = m.get_item(1)?;
                let fr = asarray(&m.get_item(2)?, f64t(py)?)?;
                let inv = match la(py, "inv")?.call1((&fr,)) {
                    Ok(v) => v,
                    Err(e) if e.is_instance_bound(py, &la(py, "LinAlgError")?) => continue, // a flat mirror object
                    Err(e) => return Err(e),
                };
                for ax in 0..3usize {
                    if !axes.get_item(ax)?.is_truthy()? {
                        continue;
                    }
                    let s = eye.call1((4,))?;
                    s.set_item((ax, ax), -1.0)?;
                    let mm = matmul(&matmul(&fr, &s)?, &inv)?;
                    let r = mm.get_item((&s3, &s3))?;
                    let c = mm.get_item((&s3, 3))?;
                    let rt = r.getattr(intern!(py, "T"))?;
                    let mut more = Vec::with_capacity(groups.len());
                    for (l, z) in &groups {
                        more.push((matmul(&r, l)?, matmul(z, &rt)?.add(&c)?));
                    }
                    groups.extend(more);
                }
            } else if kind.eq("ARRAY")? {
                let count = int(&m.get_item(1)?)?;
                let cnst = asarray(&m.get_item(2)?, f64t(py)?)?;
                let rel = asarray(&m.get_item(3)?, f64t(py)?)?;
                if count.lt(2)? {
                    continue;
                }
                let full = np(py, "full")?;
                let mut lo = full.call1((3, f64::INFINITY))?;
                let mut hi = full.call1((3, f64::NEG_INFINITY))?;
                for (l, z) in &groups {
                    let (a, b) = group_box(py, l, z, &lo0, &hi0)?;
                    lo = minimum.call1((&lo, a))?;
                    hi = maximum.call1((&hi, b))?;
                }
                let size = maximum.call1((hi.sub(&lo)?, 0.0))?;
                // copy j is shifted by j * (const + rel * size of the input); its hull over j = 0 .. count-1 is spanned
                // by j = 0 and j = count - 1 (framing.py says when the size is known exactly)
                let mut aligned = true;
                for (l, _z) in &groups {
                    let big = np(py, "abs")?.call1((l,))?.rich_compare(1e-9, CompareOp::Gt)?;
                    let nz = np(py, "count_nonzero")?.call((big,), Some(&axis(py, 1)?))?;
                    if !nz.call_method0(intern!(py, "max"))?.le(1)? {
                        aligned = false;
                        break;
                    }
                }
                let low = if exact.is_truthy()? && aligned && actual {
                    size.clone()
                } else if exact.is_truthy()? && actual {
                    let (a, b) = group_box(py, &groups[0].0, &groups[0].1, &lo0, &hi0)?; // the identity group
                    actual = false;
                    minimum.call1((maximum.call1((b.sub(a)?, 0.0))?, &size))?
                } else {
                    actual = false;
                    zeros.call1((3,))?
                };
                let shifts = count.sub(1)?.mul(cnst.add(corners(py, &rel.mul(&low)?, &rel.mul(&size)?)?)?)?;
                let mut next = Vec::with_capacity(groups.len());
                for (l, z) in groups {
                    let parts = PyList::new_bound(py, [&z]);
                    for s in shifts.iter()? {
                        parts.append(z.add(s?)?)?;
                    }
                    next.push((l, vstack.call1((parts,))?));
                }
                groups = next;
            }
            // anything else: left to the reach
            let merged = PyDict::new_bound(py);
            for (l, z) in &groups {
                let key = np(py, "round")?.call1((l, 9))?.call_method0(intern!(py, "tobytes"))?;
                match merged.get_item(&key)? {
                    Some(had) => {
                        let had0 = had.get_item(0)?;
                        let joined = vstack.call1((PyList::new_bound(py, [had.get_item(1)?, z.clone()]),))?;
                        merged.set_item(&key, PyTuple::new_bound(py, [had0, joined]))?;
                    }
                    None => merged.set_item(&key, PyTuple::new_bound(py, [l, z]))?,
                }
            }
            if merged.len() > MAX_GROUPS {
                return Ok(py.None());
            }
            let mut next = Vec::with_capacity(merged.len());
            for v in merged.values().iter() {
                next.push((v.get_item(0)?, thin(py, &v.get_item(1)?)?));
            }
            groups = next;
        }
        let out = PyList::empty_bound(py);
        for (l, z) in groups {
            out.append(PyTuple::new_bound(py, [l, z]))?;
        }
        Ok(out.into_any().unbind())
    })
}

fn directions_<'py>(py: Python<'py>, extra: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let mut v = Vec::new();
    for i in -1i32..=1 {
        for j in -1i32..=1 {
            for k in -1i32..=1 {
                let s = i.abs() + j.abs() + k.abs();
                if s == 1 || s == 3 {
                    v.extend([i as f64, j as f64, k as f64]);
                }
            }
        }
    }
    let mut d = arr(py, &v, &[v.len() / 3, 3])?;
    if !extra.is_none() {
        let e = asarray(extra, f64t(py)?)?.call_method1(intern!(py, "reshape"), (-1, 3))?;
        d = np(py, "vstack")?.call1((PyList::new_bound(py, [d, e]),))?;
    }
    let n = la(py, "norm")?.call((&d,), Some(&axis(py, 1)?))?;
    let keep = n.rich_compare(1e-12, CompareOp::Gt)?;
    let keep2 = n.rich_compare(1e-12, CompareOp::Gt)?;
    let d = d.get_item(&keep)?.div(n.get_item((&keep2, py.None()))?)?;
    d.getattr(intern!(py, "T"))
}

#[pyfunction]
#[pyo3(name = "framing_directions", signature = (extra = None))]
fn directions<'py>(py: Python<'py>, extra: Option<&Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyAny>> {
    guard(|| {
        directions_(py, extra.unwrap_or(&py.None().into_bound(py)))
    })
}

/// framing.py's _finite32: (n, 3) float32 of the finite rows.
fn finite32<'py>(py: Python<'py>, points: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let mut p = np(py, "asarray")?.call1((points,))?.call_method1(intern!(py, "reshape"), (-1, 3))?;
    if p.getattr(intern!(py, "dtype"))?.ne(f32t(py)?)? {
        p = errstate(py, &["over"], || p.call_method1(intern!(py, "astype"), (f32t(py)?,)))?;
    }
    let ok = np(py, "isfinite")?.call1((&p,))?.call_method(intern!(py, "all"), (), Some(&axis(py, 1)?))?;
    if ok.call_method0(intern!(py, "all"))?.is_truthy()? { Ok(p) } else { p.get_item(ok) }
}

/// framing.py's _support: (m,) max of points @ dirs over the finite points, in float32 products.
fn support<'py>(py: Python<'py>, points: &Bound<'py, PyAny>, dirs: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let chunk = 262144usize;
    let p = finite32(py, points)?;
    let d = asarray(dirs, f64t(py)?)?;
    let m = d.getattr(intern!(py, "shape"))?.get_item(1)?;
    let out = np(py, "full")?.call1((&m, f64::NEG_INFINITY))?;
    let (cont, f32c, iadd) = (np(py, "ascontiguousarray")?, f32t(py)?, op(py, "iadd")?);
    for a in range(py, (0, p.len()?, chunk))?.iter()? {
        let a: usize = a?.extract()?;
        let c = p.get_item(PySlice::new_bound(py, a as isize, (a + chunk) as isize, 1))?;
        let cols = [0usize, 1, 2].map(|i| c.get_item((PySlice::full_bound(py), i)).and_then(|x| cont.call1((x,))));
        let [x, y, z] = cols;
        let (x, y, z) = (x?, y?, z?);
        errstate(py, &["invalid", "over"], || {
            for j in range(py, (&m,))?.iter()? {
                let j = j?;
                let dj = unpack(&d.get_item((PySlice::full_bound(py), &j))?, 3, &|v| f32c.call1((v,)))?;
                let v = x.mul(&dj[0])?;
                let v = iadd.call1((v, y.mul(&dj[1])?))?;
                let v = iadd.call1((v, z.mul(&dj[2])?))?;
                let o = out.get_item(&j)?;
                let vm = PyFloat::new_bound(py, fl(&v.call_method0(intern!(py, "max"))?)?).into_any();
                out.set_item(&j, if vm.gt(&o)? { vm } else { o })?;
            }
            Ok(())
        })?;
    }
    Ok(out)
}

#[pyfunction]
#[pyo3(name = "framing_reach", signature = (evaluated, base, groups, dirs = None))]
fn reach<'py>(py: Python<'py>, evaluated: &Bound<'py, PyAny>, base: &Bound<'py, PyAny>, groups: &Bound<'py, PyAny>,
              dirs: Option<&Bound<'py, PyAny>>) -> PyResult<f64> {
    guard(|| {
        let ev = np(py, "asarray")?.call1((evaluated,))?.call_method1(intern!(py, "reshape"), (-1, 3))?;
        let bs = np(py, "asarray")?.call1((base,))?.call_method1(intern!(py, "reshape"), (-1, 3))?;
        if ev.len()? == 0 || bs.len()? == 0 || !groups.is_truthy()? {
            return Ok(0.0);
        }
        let u = match dirs {
            None => directions_(py, &py.None().into_bound(py))?,
            Some(d) => asarray(d, f64t(py)?)?,
        };
        let m = u.getattr(intern!(py, "shape"))?.get_item(1)?;
        let s_ev = support(py, &ev, &u)?;
        let parts = PyList::empty_bound(py);
        let mut k = 0usize;
        for g in groups.iter()? {
            let (l, _z) = pair(&g?)?;
            parts.append(matmul(&asarray(&l, f64t(py)?)?.getattr(intern!(py, "T"))?, &u)?)?;
            k += 1;
        }
        let wide = np(py, "concatenate")?.call((parts,), Some(&axis(py, 1)?))?;
        let s_b = support(py, &bs, &wide)?.call_method1(intern!(py, "reshape"), (groups.len()?, &m))?;
        let _ = k;
        let zs = PyList::empty_bound(py);
        for g in groups.iter()? {
            let (_l, z) = pair(&g?)?;
            zs.append(matmul(&asarray(&z, f64t(py)?)?, &u)?.call_method1(intern!(py, "max"), (0,))?)?;
        }
        let s_z = np(py, "stack")?.call1((zs,))?;
        let s_env = s_b.add(s_z)?.call_method1(intern!(py, "max"), (0,))?;
        let fin = np(py, "isfinite")?;
        let ok = fin.call1((&s_ev,))?.bitand(fin.call1((&s_env,))?)?;
        if !ok.call_method0(intern!(py, "any"))?.is_truthy()? {
            return Ok(0.0);
        }
        let sev = s_ev.get_item(&ok)?;
        let size = fl(&np(py, "max")?.call1((np(py, "abs")?.call1((&sev,))?,))?)?;
        let mx: f64 = np(py, "max")?.call1((sev.sub(s_env.get_item(&ok)?)?,))?.extract()?;
        Ok(pmax(0.0, mx + 1e-6 * size))
    })
}

#[pyfunction]
#[pyo3(name = "framing_extents_radii", signature = (points, radii, basis, tan_x, tan_y, chunk = d_i(65536)))]
#[allow(clippy::too_many_arguments)]
fn extents_radii<'py>(py: Python<'py>, points: &Bound<'py, PyAny>, radii: &Bound<'py, PyAny>, basis: &Bound<'py, PyAny>,
                      tan_x: &Bound<'py, PyAny>, tan_y: &Bound<'py, PyAny>, chunk: PyObject) -> PyResult<PyObject> {
    guard(|| {
        let asa = np(py, "asarray")?;
        let pr = (|| -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
            let p = asa.call1((points,))?.call_method1(intern!(py, "reshape"), (-1, 3))?;
            let r = asa.call1((radii,))?.call_method1(intern!(py, "reshape"), (-1,))?;
            Ok((p, r))
        })();
        let (p, r) = match pr {
            Ok(v) => v,
            Err(e) if is_exc::<PyTypeError>(py, &e) || is_exc::<PyValueError>(py, &e) => return Ok(py.None()),
            Err(e) => return Err(e),
        };
        if p.len()? == 0 || r.len()? != p.len()? {
            return Ok(py.None());
        }
        let b = asarray(basis, f64t(py)?)?;
        let (tx, ty) = (fl(tan_x)?, fl(tan_y)?);
        let g = row_norms(py, &b, tx, ty)?; // |b @ f_i|: what a unit ball adds along f_i
        let mut out = py.None().into_bound(py);
        let (maxf, minf, fin) = (np(py, "max")?, np(py, "min")?, np(py, "isfinite")?);
        for a in range(py, (0, p.len()?, chunk.bind(py)))?.iter()? {
            let a = a?;
            let end = a.add(chunk.bind(py))?;
            let sl = py.get_type_bound::<PySlice>().call1((&a, &end))?; // Python ints: a chunk may pass 64 bits
            let (mut c, mut rr) = errstate(py, &["invalid", "over"], || {
                let c = matmul(&p.get_item(&sl)?.call_method1(intern!(py, "astype"), (f64t(py)?,))?, &b)?;
                let rr = np(py, "maximum")?.call1((r.get_item(&sl)?.call_method1(intern!(py, "astype"), (f64t(py)?,))?, 0.0))?;
                Ok((c, rr))
            })?;
            let ok = fin.call1((&c,))?.call_method(intern!(py, "all"), (), Some(&axis(py, 1)?))?
                .bitand(fin.call1((&rr,))?)?;
            if !ok.call_method0(intern!(py, "all"))?.is_truthy()? {
                c = c.get_item(&ok)?;
                rr = rr.get_item(&ok)?;
            }
            if c.len()? == 0 {
                continue;
            }
            let col = |i: usize| c.get_item((PySlice::full_bound(py), i));
            let (x, y, z) = (col(0)?, col(1)?, col(2)?);
            let zx = z.mul(tx)?;
            let zy = z.mul(ty)?;
            let rg = |i: usize| rr.mul(g.get_item(i)?);
            let e = [
                maxf.call1((x.add(&zx)?.add(rg(0)?)?,))?,
                maxf.call1((zx.sub(&x)?.add(rg(1)?)?,))?,
                maxf.call1((y.add(&zy)?.add(rg(2)?)?,))?,
                maxf.call1((zy.sub(&y)?.add(rg(3)?)?,))?,
                minf.call1((z.sub(rg(4)?)?,))?,
                maxf.call1((z.add(rg(4)?)?,))?,
            ];
            let e = np(py, "array")?.call1((PyList::new_bound(py, e), f64t(py)?))?;
            out = if out.is_none() { e } else { merge_(py, &out, &e)? };
        }
        Ok(out.unbind())
    })
}

// ------------------------------------------------------------------ the history
fn pos_key(py: Python<'_>) -> &Bound<'_, PyString> {
    intern!(py, POSITION_KEY)
}

/// framing.py's _cross: what History._mesh does to the positions for one step of this object; `changed` gets the
/// vertex indices the step moved (None for every vertex).
fn cross<'py>(py: Python<'py>, ms: &Bound<'py, PyAny>, step: &Bound<'py, PyAny>, forward: bool,
              changed: &mut Vec<Bound<'py, PyAny>>) -> PyResult<bool> {
    let kind = step.getattr(intern!(py, "kind"))?;
    if kind.eq(JOIN)? {
        return Ok(false);
    }
    if kind.eq(DELTA)? {
        let nverts = int(&ms.getattr(intern!(py, "counts"))?.call_method1(intern!(py, "get"), ("POINT", 0))?)?;
        for d in step.getattr(intern!(py, "deltas"))?.iter()? {
            let d = d?;
            if d.getattr(intern!(py, "key"))?.ne(pos_key(py))? {
                continue;
            }
            let idx = d.getattr(intern!(py, "idx"))?;
            if idx.len()? != 0 && int(&idx.get_item(-1)?)?.ge(&nverts)? {
                return Ok(false);
            }
            ms.call_method1(intern!(py, "apply_delta"), (&d, forward))?;
            changed.push(d.getattr(intern!(py, "idx"))?);
        }
        return Ok(true);
    }
    if kind.eq(TOPO)? {
        let snap = step.getattr(if forward { intern!(py, "after") } else { intern!(py, "before") })?;
        if snap.is_none() {
            return Ok(false);
        }
        let p = snap.getattr(intern!(py, "arrays"))?.call_method1(intern!(py, "get"), (pos_key(py),))?;
        let nv = int(&snap.getattr(intern!(py, "counts"))?.call_method1(intern!(py, "get"), ("POINT", -1))?)?;
        if p.is_none() || p.getattr(intern!(py, "size"))?.ne(nv.mul(3)?)? {
            return Ok(false);
        }
        ms.setattr(intern!(py, "counts"), dict(py, &snap.getattr(intern!(py, "counts"))?)?)?;
        ms.setattr(intern!(py, "arrays"), copy_arrays(py, &p)?)?;
        changed.push(py.None().into_bound(py));
        return Ok(true);
    }
    Ok(true) // DATA and other kinds don't touch the mesh
}

/// dict(x)
fn dict<'py>(py: Python<'py>, x: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    py.get_type_bound::<PyDict>().call1((x,))
}

/// {POSITION_KEY: np.array(p, dtype=np.float32, copy=True).reshape(-1)}
fn copy_arrays<'py>(py: Python<'py>, p: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    let a = np(py, "array")?.call((p,), Some(&kw(py, &[("dtype", f32t(py)?), ("copy", true.into_py(py).into_bound(py))])?))?;
    let d = PyDict::new_bound(py);
    d.set_item(pos_key(py), a.call_method1(intern!(py, "reshape"), (-1,))?)?;
    Ok(d)
}

/// The walk's start: the positions at the cursor, the number of entries and the cursor; None when there are none, or
/// when they aren't the ones the steps were made from (#446).
fn walk_start<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, state: &Bound<'py, PyAny>, target_uid: &Bound<'py, PyAny>)
    -> PyResult<Option<(Bound<'py, PyAny>, isize, isize)>> {
    if !base_right(h, target_uid, state)? {
        return Ok(None);
    }
    let pos0 = if !state.is_none() {
        state.getattr(intern!(py, "light"))?.call_method1(intern!(py, "get"), (pos_key(py),))?
    } else {
        py.None().into_bound(py)
    };
    let n = h.getattr(intern!(py, "entries"))?.len()?;
    let cur = int(&h.getattr(intern!(py, "cursor"))?)?;
    if pos0.is_none() || cur.lt(0)? || cur.gt(n)? {
        return Ok(None);
    }
    Ok(Some((pos0, n as isize, cur.extract()?)))
}

/// One direction of the walk over the history: backwards from the cursor, then forwards. `each` is called with the
/// mesh state after each step of this object and the indices the step moved; Some(v) from it ends the walk with v.
fn walk<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, state: &Bound<'py, PyAny>, target_uid: &Bound<'py, PyAny>,
             pos0: &Bound<'py, PyAny>, n: isize, cur: isize,
             each: &mut dyn FnMut(&Bound<'py, PyAny>, Vec<Bound<'py, PyAny>>) -> PyResult<Option<PyObject>>)
    -> PyResult<Option<PyObject>> {
    let ms_t = py.get_type_bound::<MeshState>();
    for (forward, order) in [(false, range(py, (cur - 1, -1, -1))?), (true, range(py, (cur, n))?)] {
        let ms = ms_t.call1((dict(py, &state.getattr(intern!(py, "counts"))?)?, copy_arrays(py, pos0)?))?;
        for i in order.iter()? {
            let i = i?;
            let r = (|| -> PyResult<Option<Option<PyObject>>> {
                let e = h.getattr(intern!(py, "entries"))?.get_item(&i)?;
                if e.getattr(intern!(py, "kind"))?.eq(JOIN)? {
                    return Ok(None);
                }
                if e.getattr(intern!(py, "target"))?.ne(target_uid)? {
                    return Ok(Some(None));
                }
                let mut changed = Vec::new();
                if !cross(py, &ms, &e.call_method0(intern!(py, "load"))?, forward, &mut changed)? {
                    return Ok(None);
                }
                Ok(Some(each(&ms, changed)?))
            })();
            match r {
                Ok(None) => break,
                Ok(Some(None)) => {}
                Ok(Some(done)) => return Ok(done),
                Err(e) if is_exc::<PyException>(py, &e) => break,
                Err(e) => return Err(e),
            }
        }
    }
    Ok(None)
}

#[pyfunction]
#[pyo3(name = "framing_history_vertex_reach")]
fn history_vertex_reach<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, state: &Bound<'py, PyAny>,
                             target_uid: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let start = (|| -> PyResult<Option<(Bound<'py, PyAny>, isize, isize, Bound<'py, PyAny>, usize)>> {
            let Some((pos0, n, cur)) = walk_start(py, h, state, target_uid)? else { return Ok(None) };
            let rf = asarray(&pos0, f32t(py)?)?.call_method1(intern!(py, "reshape"), (-1, 3))?;
            let nv = rf.len()?;
            Ok(Some((pos0, n, cur, rf, nv)))
        })();
        let (_pos0, n, cur, rf, nv) = match start {
            Ok(Some(v)) => v,
            Ok(None) => return Ok(py.None()),
            Err(e) if is_exc::<PyException>(py, &e) => return Ok(py.None()),
            Err(e) => return Err(e),
        };
        let out = np(py, "zeros")?.call1((nv, f32t(py)?))?;
        let (sqrt, maximum, fin, invert) = (np(py, "sqrt")?, np(py, "maximum")?, np(py, "isfinite")?, op(py, "invert")?);
        let ax1 = axis(py, 1)?;
        let mut each = |ms: &Bound<'py, PyAny>, changed: Vec<Bound<'py, PyAny>>| -> PyResult<Option<PyObject>> {
            let a = ms.getattr(intern!(py, "arrays"))?.get_item(pos_key(py))?.call_method1(intern!(py, "reshape"), (-1, 3))?;
            if a.len()? != nv {
                return Ok(Some(py.None()));
            }
            for idx in changed {
                let sel = if idx.is_none() { PySlice::full_bound(py).into_any() } else { idx };
                let d = errstate(py, &["invalid", "over"], || {
                    let diff = a.get_item(&sel)?.sub(rf.get_item(&sel)?)?.call_method1(intern!(py, "astype"), (f64t(py)?,))?;
                    sqrt.call1((diff.pow(2, py.None())?.call_method(intern!(py, "sum"), (), Some(&ax1))?,))
                })?;
                d.set_item(invert.call1((fin.call1((&d,))?,))?, 0.0)?;
                let grown = d.mul(1.0 + 1e-6)?.call_method1(intern!(py, "astype"), (f32t(py)?,))?;
                out.set_item(&sel, maximum.call1((out.get_item(&sel)?, grown))?)?;
            }
            Ok(None)
        };
        if let Some(done) = walk(py, h, state, target_uid, &rf, n, cur, &mut each)? {
            return Ok(done);
        }
        Ok(out.unbind())
    })
}

#[pyfunction]
#[pyo3(name = "framing_history_extents_multi", signature = (h, state, target_uid, bases, tans, batch = d_i(65536)))]
fn history_extents_multi<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, state: &Bound<'py, PyAny>,
                              target_uid: &Bound<'py, PyAny>, bases: &Bound<'py, PyAny>, tans: &Bound<'py, PyAny>,
                              batch: PyObject) -> PyResult<PyObject> {
    guard(|| {
        let _ = batch; // unused, kept for callers
        let (pos0, n, cur) = match walk_start(py, h, state, target_uid) {
            Ok(Some(v)) => v,
            Ok(None) => return Ok(py.None()),
            Err(e) if is_exc::<PyException>(py, &e) => return Ok(py.None()),
            Err(e) => return Err(e),
        };
        let (b, t, out) = views(py, bases, tans)?;
        let (cont, u32t) = (np(py, "ascontiguousarray")?, np(py, "uint32")?);
        let mut each = |ms: &Bound<'py, PyAny>, changed: Vec<Bound<'py, PyAny>>| -> PyResult<Option<PyObject>> {
            let a = ms.getattr(intern!(py, "arrays"))?.get_item(pos_key(py))?;
            for idx in changed {
                let idx = if idx.is_none() {
                    None
                } else {
                    Some(cont.call((idx,), Some(&kw(py, &[("dtype", u32t.clone())])?))?)
                };
                crate::framing::extents_into(py, &a, idx.as_ref(), &b, &t, &out)?;
            }
            Ok(None)
        };
        walk(py, h, state, target_uid, &pos0, n, cur, &mut each)?;
        let z: f64 = out.get_item((0, 4))?.extract()?;
        Ok(if z < f64::INFINITY { out.unbind() } else { py.None() })
    })
}

// ------------------------------------------------------------------ Morph History target
fn target_positions_<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, state: &Bound<'py, PyAny>,
                          target_uid: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    let mt = match h.getattr(intern!(py, "morph_target")) {
        Ok(v) => v,
        Err(e) if is_exc::<pyo3::exceptions::PyAttributeError>(py, &e) => py.None().into_bound(py),
        Err(e) => return Err(e),
    };
    if mt.is_none() || state.is_none() || !base_right(h, target_uid, state)? {
        return Ok(py.None());
    }
    let pos = state.getattr(intern!(py, "light"))?.call_method1(intern!(py, "get"), (pos_key(py),))?;
    if pos.is_none() {
        return Ok(py.None());
    }
    let n = h.getattr(intern!(py, "entries"))?.len()?;
    let mt = int(&mt)?;
    if mt.lt(0)? || mt.gt(n)? {
        return Ok(py.None());
    }
    let arrays = PyDict::new_bound(py);
    arrays.set_item(pos_key(py), np(py, "array")?.call((&pos,), Some(&kw(py, &[("dtype", f32t(py)?), ("copy", true.into_py(py).into_bound(py))])?))?)?;
    let ms = py.get_type_bound::<MeshState>().call1((dict(py, &state.getattr(intern!(py, "counts"))?)?, arrays))?;
    let cur = int(&h.getattr(intern!(py, "cursor"))?)?;
    let (order, forward) = if mt.lt(&cur)? {
        (range(py, (cur.sub(1)?, mt.sub(1)?, -1))?, false)
    } else {
        (range(py, (&cur, &mt))?, true)
    };
    let nverts = ms.getattr(intern!(py, "arrays"))?.get_item(pos_key(py))?.getattr(intern!(py, "size"))?.floor_div(3)?;
    let r = (|| -> PyResult<bool> {
        for i in order.iter()? {
            let e = h.getattr(intern!(py, "entries"))?.get_item(i?)?;
            let kind = e.getattr(intern!(py, "kind"))?;
            if kind.eq(JOIN)? {
                return Ok(false);
            }
            if e.getattr(intern!(py, "target"))?.ne(target_uid)? {
                continue;
            }
            if kind.eq(TOPO)? {
                return Ok(false);
            }
            let step = e.call_method0(intern!(py, "load"))?;
            if step.getattr(intern!(py, "kind"))?.ne(DELTA)? {
                return Ok(false);
            }
            for d in step.getattr(intern!(py, "deltas"))?.iter()? {
                let d = d?;
                if d.getattr(intern!(py, "key"))?.ne(pos_key(py))? {
                    continue;
                }
                let idx = d.getattr(intern!(py, "idx"))?;
                if idx.len()? != 0 && int(&idx.get_item(-1)?)?.ge(&nverts)? {
                    return Ok(false);
                }
                ms.call_method1(intern!(py, "apply_delta"), (&d, forward))?;
            }
        }
        Ok(true)
    })();
    match r {
        Ok(true) => {}
        Ok(false) => return Ok(py.None()),
        Err(e) if is_exc::<PyIndexError>(py, &e) || is_exc::<PyValueError>(py, &e) || is_exc::<PyKeyError>(py, &e) => {
            return Ok(py.None())
        }
        Err(e) => return Err(e),
    }
    let out = ms.getattr(intern!(py, "arrays"))?.call_method1(intern!(py, "get"), (pos_key(py),))?;
    if out.is_none() || out.getattr(intern!(py, "size"))?.ne(nverts.mul(3)?)? {
        return Ok(py.None());
    }
    Ok(out.unbind())
}

#[pyfunction]
#[pyo3(name = "morph_target_positions")]
fn target_positions<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, state: &Bound<'py, PyAny>,
                         target_uid: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        target_positions_(py, h, state, target_uid)
    })
}

/// bl/morph.py's `_target_positions` (R084): `target_positions`, kept in `targets` (its module dict) from one stroke
/// to the next, for the History object it was made from, the target index, the steps at the target and at the
/// start, and the vertex count. `walk` is the walk to the target (bl/morph.py hands core.morph's
/// target_positions, which tests may spy on).
#[pyfunction]
#[pyo3(name = "morph_cached_target")]
fn cached_target<'py>(py: Python<'py>, h: &Bound<'py, PyAny>, st: &Bound<'py, PyAny>, uid: &Bound<'py, PyAny>,
                      targets: &Bound<'py, PyAny>, walk: &Bound<'py, PyAny>) -> PyResult<PyObject> {
    guard(|| {
        let k = (|| -> PyResult<Option<(Bound<'py, PyAny>, Bound<'py, PyAny>)>> {
            let mt = int(&h.getattr(intern!(py, "morph_target"))?)?;
            let n = h.getattr(intern!(py, "entries"))?.len()?;
            if mt.lt(0)? || mt.gt(n)? {
                return Ok(None);
            }
            let entries = || h.getattr(intern!(py, "entries"));
            let at = if mt.is_truthy()? { entries()?.get_item(mt.sub(1)?)?.getattr(intern!(py, "seq"))? } else { py.None().into_bound(py) };
            let first = if n != 0 { entries()?.get_item(0)?.getattr(intern!(py, "seq"))? } else { py.None().into_bound(py) };
            let pts = if !st.is_none() {
                int(&st.getattr(intern!(py, "counts"))?.call_method1(intern!(py, "get"), ("POINT", -1))?)?
            } else {
                py.None().into_bound(py)
            };
            Ok(Some((mt.clone(), PyTuple::new_bound(py, [mt, at, first, pts]).into_any())))
        })();
        let (mt, key) = match k {
            Ok(Some(v)) => v,
            Ok(None) => return Ok(py.None()),
            Err(e) if is_exc::<PyTypeError>(py, &e) || is_exc::<PyValueError>(py, &e)
                || is_exc::<pyo3::exceptions::PyAttributeError>(py, &e) => return Ok(walk.call1((h, st, uid))?.unbind()),
            Err(e) => return Err(e),
        };
        let hit = targets.call_method1(intern!(py, "get"), (uid,))?;
        if !hit.is_none() && hit.get_item(0)?.call0()?.is(h) && hit.get_item(1)?.eq(&key)? {
            let cur = int(&h.getattr(intern!(py, "cursor"))?)?;
            let (lo, hi) = if mt.lt(&cur)? { (mt, cur) } else { (cur, mt) };
            let span = h.getattr(intern!(py, "entries"))?.get_item(py.get_type_bound::<PySlice>().call1((lo, hi))?)?;
            for e in span.iter()? {
                let e = e?;
                if e.getattr(intern!(py, "kind"))?.eq(JOIN)?
                    || (e.getattr(intern!(py, "kind"))?.eq(TOPO)? && e.getattr(intern!(py, "target"))?.eq(uid)?) {
                    return Ok(py.None());
                }
            }
            return Ok(hit.get_item(2)?.unbind());
        }
        let target = walk.call1((h, st, uid))?;
        targets.call_method1(intern!(py, "pop"), (uid, py.None()))?;
        if target.is_none() {
            return Ok(target.unbind());
        }
        let target = np(py, "ascontiguousarray")?.call((target,), Some(&kw(py, &[("dtype", f32t(py)?)])?))?;
        target.getattr(intern!(py, "flags"))?.setattr(intern!(py, "writeable"), false)?;
        let wref = module(py, &WR, "weakref")?.getattr(intern!(py, "ref"))?.call1((h,))?;
        targets.set_item(uid, PyTuple::new_bound(py, [wref, key, target.clone()]))?;
        Ok(target.unbind())
    })
}

// ------------------------------------------------------------------ bones
/// tests/reference/bone_scale.py's `_bad`: a NaN or an infinity in a float array among `xs` (LAPACK's SVD can loop
/// forever on one: numpy 2.4.6's pinv, #144's CI hang).
fn bad(xs: &[&Bound<'_, PyAny>]) -> PyResult<bool> {
    for x in xs {
        let py = x.py();
        let kind = np(py, "asarray")?.call1((*x,))?.getattr(intern!(py, "dtype"))?.getattr(intern!(py, "kind"))?;
        if PyString::new_bound(py, "fc").contains(kind)?
            && !np(py, "isfinite")?.call1((*x,))?.call_method0(intern!(py, "all"))?.is_truthy()?
        {
            return Ok(true);
        }
    }
    Ok(false)
}

/// The matrix math of bl/camrig.py's `_bone_scale`: for each deforming bone's (pose matrix, rest matrix), the
/// 2-norm of the 3x3 part of pose @ pinv(rest); the largest, at least 1. inf for a NaN or an infinity in a matrix
/// or in pose @ pinv(rest).
#[pyfunction]
#[pyo3(name = "camrig_bone_scale")]
fn bone_scale<'py>(py: Python<'py>, pairs: &Bound<'py, PyAny>) -> PyResult<f64> {
    guard(|| {
        let mut s = 1.0f64;
        let (pinv, norm) = (la(py, "pinv")?, la(py, "norm")?);
        let s3 = PySlice::new_bound(py, 0, 3, 1);
        for p in pairs.iter()? {
            let (pose, rest) = pair(&p?)?;
            if bad(&[&pose, &rest])? {
                return Ok(f64::INFINITY);
            }
            let d = matmul(&pose, &pinv.call1((rest,))?)?;
            if bad(&[&d])? {
                return Ok(f64::INFINITY);
            }
            s = pmax(s, fl(&norm.call1((d.get_item((&s3, &s3))?, 2))?)?);
        }
        Ok(s)
    })
}

/// The factor `_bone_scale` multiplies that by (bl/camrig.py's `_similarity_error`), from the armature's and the
/// mesh's world matrices: the largest over the smallest singular value of the 3x3 part of pinv(arm) @ ob (1 for a
/// change of spaces that keeps shapes), 1e6 when the smallest is at most 1e-12; inf for a NaN or an infinity in
/// either matrix or in pinv(arm) @ ob.
#[pyfunction]
#[pyo3(name = "camrig_similarity_error")]
fn similarity_error<'py>(py: Python<'py>, arm: &Bound<'py, PyAny>, ob: &Bound<'py, PyAny>) -> PyResult<f64> {
    guard(|| {
        if bad(&[arm, ob])? {
            return Ok(f64::INFINITY);
        }
        let m = matmul(&la(py, "pinv")?.call1((arm,))?, ob)?;
        if bad(&[&m])? {
            return Ok(f64::INFINITY);
        }
        let s3 = PySlice::new_bound(py, 0, 3, 1);
        let no_uv = kw(py, &[("compute_uv", false.into_py(py).into_bound(py))])?;
        let sv = la(py, "svd")?.call((m.get_item((&s3, &s3))?,), Some(&no_uv))?;
        // indexed in the Python's order (sv[-1] first), so an empty sv raises the same IndexError
        if sv.get_item(-1)?.gt(1e-12)? { fl(&sv.get_item(0)?.div(sv.get_item(-1)?)?) } else { Ok(1e6) }
    })
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(view_basis, m)?)?;
    m.add_function(wrap_pyfunction!(lens_tangents, m)?)?;
    m.add_function(wrap_pyfunction!(shrink, m)?)?;
    m.add_function(wrap_pyfunction!(extents, m)?)?;
    m.add_function(wrap_pyfunction!(shifted, m)?)?;
    m.add_function(wrap_pyfunction!(merge, m)?)?;
    m.add_function(wrap_pyfunction!(fit, m)?)?;
    m.add_function(wrap_pyfunction!(bounds, m)?)?;
    m.add_function(wrap_pyfunction!(merge_bounds, m)?)?;
    m.add_function(wrap_pyfunction!(light_rig, m)?)?;
    m.add_function(wrap_pyfunction!(extents_multi, m)?)?;
    m.add_function(wrap_pyfunction!(plus, m)?)?;
    m.add_function(wrap_pyfunction!(ball_extents, m)?)?;
    m.add_function(wrap_pyfunction!(box_from_extents, m)?)?;
    m.add_function(wrap_pyfunction!(envelope, m)?)?;
    m.add_function(wrap_pyfunction!(directions, m)?)?;
    m.add_function(wrap_pyfunction!(reach, m)?)?;
    m.add_function(wrap_pyfunction!(extents_radii, m)?)?;
    m.add_function(wrap_pyfunction!(history_vertex_reach, m)?)?;
    m.add_function(wrap_pyfunction!(history_extents_multi, m)?)?;
    m.add_function(wrap_pyfunction!(target_positions, m)?)?;
    m.add_function(wrap_pyfunction!(cached_target, m)?)?;
    m.add_function(wrap_pyfunction!(bone_scale, m)?)?;
    m.add_function(wrap_pyfunction!(similarity_error, m)?)?;
    Ok(())
}
