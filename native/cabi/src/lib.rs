//! Hindsight's engine as a C ABI (#203), for the Unity package (#173, #189): the crash journal (#180), format 5's
//! parts (#181, #182), a history's push and goto (#179), and step data (#189): the delta codec (diff, apply, pack,
//! unpack), the codec, and crossing packed steps; over the same core the Blender add-on runs on.
//!
//! Rules of the boundary: every function returns an error code (HS_OK is 0) or a plain value; a failed call's words
//! are in `hs_last_error` (per thread). Handles are opaque and freed by their `_free` (or `hs_journal_close`); a null
//! handle or pointer is HS_ERR_ARG, never a crash. No panic crosses the boundary: one is caught and is HS_ERR_PANIC.
//! Bytes the engine hands back are either an `HsBuf` (freed by `hs_buf_free`) or offsets into the caller's own bytes,
//! or pointers into a handle, valid until that handle changes or is freed. A handle is used by one thread at a time.

use std::cell::RefCell;
use std::ffi::{c_char, CStr};
use std::fs;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::Path;

use hindsight_core::by_size;
use hindsight_core::delta::{self, pack_vals};
use hindsight_core::{codec, step};
use hindsight_core::format5 as f5;
use hindsight_core::history::History;
use hindsight_core::journal::{self, Fail, Inner, VecRecords};

pub const HS_OK: i32 = 0;
/// A null handle or pointer, or an argument out of range.
pub const HS_ERR_ARG: i32 = 1;
/// The file system refused (the OS's words are in hs_last_error).
pub const HS_ERR_IO: i32 = 2;
/// The journal was closed after a failed write it could not cut back.
pub const HS_ERR_CLOSED: i32 = 3;
/// The bytes are damaged, cut short, or not this kind of part; or a step lost from a salvaged part.
pub const HS_ERR_DAMAGED: i32 = 4;
/// A bug in the engine, caught at the boundary.
pub const HS_ERR_PANIC: i32 = 5;
/// An allocation failed.
pub const HS_ERR_MEM: i32 = 6;

/// Bytes the engine allocated: give them back with hs_buf_free.
#[repr(C)]
pub struct HsBuf {
    pub data: *mut u8,
    pub len: usize,
}

/// Bytes the caller owns.
#[repr(C)]
pub struct HsSlice {
    pub data: *const u8,
    pub len: usize,
}

pub struct HsJournal {
    path: String,
    inner: Inner,
}

pub struct HsRecords(Vec<(u8, Vec<u8>, Vec<u8>)>);

pub struct HsPart {
    first: u64,
    count: usize,
    rows: Vec<f5::Found>, // sorted by slot
    metas: Option<(usize, usize)>,
}

pub struct HsHistory(History<Vec<u8>>);

type Res = Result<(), (i32, String)>;

thread_local! {
    static LAST: RefCell<String> = const { RefCell::new(String::new()) };
}

fn fail<T>(code: i32, msg: impl Into<String>) -> Result<T, (i32, String)> {
    Err((code, msg.into()))
}

/// Runs `f` at the boundary: its error code, its words kept for hs_last_error, a panic caught.
fn call(f: impl FnOnce() -> Res) -> i32 {
    let (code, msg) = match catch_unwind(AssertUnwindSafe(f)) {
        Ok(Ok(())) => return HS_OK,
        Ok(Err(e)) => e,
        Err(p) => {
            let m = p.downcast_ref::<&str>().map(|s| s.to_string()).or_else(|| p.downcast_ref::<String>().cloned());
            (HS_ERR_PANIC, format!("engine panic: {}", m.unwrap_or_default()))
        }
    };
    LAST.with(|l| *l.borrow_mut() = msg);
    code
}

/// `n` bytes at `p`; null is only fine for none.
unsafe fn bytes<'a>(p: *const u8, n: usize) -> Result<&'a [u8], (i32, String)> {
    match (p.is_null(), n) {
        (true, 0) => Ok(&[]),
        (true, _) => fail(HS_ERR_ARG, "null pointer with a length"),
        _ => Ok(std::slice::from_raw_parts(p, n)),
    }
}

unsafe fn handle<'a, T>(h: *mut T) -> Result<&'a mut T, (i32, String)> {
    h.as_mut().ok_or((HS_ERR_ARG, "null handle".to_string()))
}

unsafe fn put<T>(out: *mut T, v: T) -> Res {
    if out.is_null() {
        return fail(HS_ERR_ARG, "null out pointer");
    }
    out.write(v);
    Ok(())
}

fn io(e: std::io::Error, path: &str) -> (i32, String) {
    (HS_ERR_IO, format!("{e}: {path}"))
}

fn fail_of(f: Fail, path: &str) -> (i32, String) {
    match f {
        Fail::Closed => (HS_ERR_CLOSED, "journal is closed".into()),
        Fail::Io(e) | Fail::Sync(e) => io(e, path),
    }
}

fn buf(v: Vec<u8>) -> HsBuf {
    let b = Box::into_raw(v.into_boxed_slice());
    HsBuf { data: b as *mut u8, len: b.len() }
}

/// The last failed call's words on this thread, copied into `out` (cut to `cap` - 1 bytes and NUL-terminated); the
/// whole length.
#[no_mangle]
pub unsafe extern "C" fn hs_last_error(out: *mut c_char, cap: usize) -> usize {
    LAST.with(|l| {
        let m = l.borrow();
        if !out.is_null() && cap > 0 {
            let n = m.len().min(cap - 1);
            std::ptr::copy_nonoverlapping(m.as_ptr(), out as *mut u8, n);
            *out.add(n) = 0;
        }
        m.len()
    })
}

#[no_mangle]
pub unsafe extern "C" fn hs_buf_free(b: HsBuf) {
    if !b.data.is_null() {
        drop(Box::from_raw(std::ptr::slice_from_raw_parts_mut(b.data, b.len)));
    }
}

/// CRC-32 (zlib's) of `n` bytes: what format 5 and the journal check (0 for a null pointer).
#[no_mangle]
pub unsafe extern "C" fn hs_crc32(data: *const u8, n: usize) -> u32 {
    bytes(data, n).map_or(0, crc32fast::hash)
}

// ------------------------------------------------------------------------------------ the journal
/// Opens (creating it and its folder) the journal at `path` (UTF-8) to append to. Its records are read back first
/// and a broken tail is cut off; with `records` not null, they are handed back (free with hs_records_free).
/// `discard` empties it instead (ignored when `records` is asked for).
#[no_mangle]
pub unsafe extern "C" fn hs_journal_open(path: *const c_char, discard: bool, out: *mut *mut HsJournal, records: *mut *mut HsRecords) -> i32 {
    call(|| {
        if path.is_null() || out.is_null() {
            return fail(HS_ERR_ARG, "null path or out pointer");
        }
        out.write(std::ptr::null_mut());
        let want = !records.is_null();
        if want {
            records.write(std::ptr::null_mut());
        }
        let p = CStr::from_ptr(path).to_str().map_err(|_| (HS_ERR_ARG, "path is not UTF-8".to_string()))?.to_string();
        if let Some(parent) = Path::new(&p).parent().filter(|d| !d.as_os_str().is_empty()) {
            fs::create_dir_all(parent).map_err(|e| io(e, &p))?;
        }
        let mut recs = VecRecords::default();
        let r = journal::open(&p, discard && !want, want.then_some(&mut recs));
        let (inner, _) = r.unwrap_or_else(|e| match e {}).map_err(|e| io(e, &p))?;
        if want {
            records.write(Box::into_raw(Box::new(HsRecords(recs.0))));
        }
        out.write(Box::into_raw(Box::new(HsJournal { path: p, inner })));
        Ok(())
    })
}

/// Appends a record: `rtype` 1 to 8 (STEP, CURSOR, TRUNC, DROP, RESET, META, SAVE, META_EVERYTHING), its header
/// JSON (none is {}) and its payload. Buffered: hs_journal_flush makes it durable.
#[no_mangle]
pub unsafe extern "C" fn hs_journal_append(j: *mut HsJournal, rtype: u8, header: *const u8, header_len: usize, payload: *const u8, payload_len: usize) -> i32 {
    call(|| {
        let j = handle(j)?;
        if !(1..=8).contains(&rtype) {
            return fail(HS_ERR_ARG, format!("no record type {rtype}"));
        }
        let h = match bytes(header, header_len)? {
            [] => &b"{}"[..],
            h => h,
        };
        if h.len() as u64 > journal::MAX_HEADER {
            return fail(HS_ERR_ARG, format!("journal header too long ({} bytes, at most {})", h.len(), journal::MAX_HEADER));
        }
        // a header that isn't JSON would stop the Python reader at this record
        if serde_json::from_slice::<serde_json::Value>(h).is_err() {
            return fail(HS_ERR_ARG, "journal header is not JSON");
        }
        let d = bytes(payload, payload_len)?;
        let prefix = journal::record_prefix(rtype, h, d.len());
        let crc = journal::record_crc(&prefix, d);
        j.inner.append(&j.path, &prefix, d, crc).map(|_| ()).map_err(|e| fail_of(e, &j.path))
    })
}

/// Writes out what is buffered; with `fsync`, to the disk.
#[no_mangle]
pub unsafe extern "C" fn hs_journal_flush(j: *mut HsJournal, fsync: bool) -> i32 {
    call(|| {
        let j = handle(j)?;
        j.inner.flush(&j.path, fsync).map_err(|e| fail_of(e, &j.path))
    })
}

/// The journal's size in bytes (what is written and buffered).
#[no_mangle]
pub unsafe extern "C" fn hs_journal_size(j: *const HsJournal) -> u64 {
    j.as_ref().map_or(0, |j| j.inner.size)
}

/// The journal's records as they are on the disk now (flush first for the buffered ones).
#[no_mangle]
pub unsafe extern "C" fn hs_journal_read(j: *mut HsJournal, out: *mut *mut HsRecords) -> i32 {
    call(|| {
        let j = handle(j)?;
        let f = fs::File::open(&j.path).map_err(|e| io(e, &j.path))?;
        let mut recs = VecRecords::default();
        let (_, err) = journal::scan(f, j.inner.size, Some(&mut recs)).unwrap_or_else(|e| match e {});
        if let Some(e) = err {
            return Err(io(e, &j.path));
        }
        put(out, Box::into_raw(Box::new(HsRecords(recs.0))))
    })
}

/// Flushes, syncs and closes the journal, and frees its handle (also when the flush fails).
#[no_mangle]
pub unsafe extern "C" fn hs_journal_close(j: *mut HsJournal) -> i32 {
    call(|| {
        if j.is_null() {
            return fail(HS_ERR_ARG, "null handle");
        }
        let mut j = Box::from_raw(j);
        let r = j.inner.flush(&j.path, true);
        j.inner.fh = None;
        r.map_err(|e| fail_of(e, &j.path))
    })
}

#[no_mangle]
pub unsafe extern "C" fn hs_records_count(r: *const HsRecords) -> usize {
    r.as_ref().map_or(0, |r| r.0.len())
}

/// Record `i`: its type, header JSON and payload, pointing into the handle.
#[no_mangle]
pub unsafe extern "C" fn hs_records_get(r: *const HsRecords, i: usize, rtype: *mut u8, header: *mut *const u8, header_len: *mut usize,
                                        payload: *mut *const u8, payload_len: *mut usize) -> i32 {
    call(|| {
        let r = r.as_ref().ok_or((HS_ERR_ARG, "null handle".to_string()))?;
        let (t, h, p) = r.0.get(i).ok_or((HS_ERR_ARG, format!("no record {i}")))?;
        put(rtype, *t)?;
        put(header, h.as_ptr())?;
        put(header_len, h.len())?;
        put(payload, p.as_ptr())?;
        put(payload_len, p.len())
    })
}

#[no_mangle]
pub unsafe extern "C" fn hs_records_free(r: *mut HsRecords) {
    if !r.is_null() {
        drop(Box::from_raw(r));
    }
}

// ------------------------------------------------------------------------------------ format 5
/// The index part around `doc` (its JSON).
#[no_mangle]
pub unsafe extern "C" fn hs_f5_index_build(doc: *const u8, len: usize, out: *mut HsBuf) -> i32 {
    call(|| {
        let v = f5::index_build(bytes(doc, len)?).map_err(|e| (HS_ERR_ARG, e))?;
        put(out, buf(v))
    })
}

/// Where the index part's JSON lies in `part` (since #175 maybe a codec blob of it: a first byte under 6, for hs_codec_decompress);
/// HS_ERR_DAMAGED when it is damaged, cut short or not an index part.
#[no_mangle]
pub unsafe extern "C" fn hs_f5_index_read(part: *const u8, len: usize, doc_off: *mut usize, doc_len: *mut usize) -> i32 {
    call(|| {
        let b = bytes(part, len)?;
        let d = f5::index_read(b).ok_or((HS_ERR_DAMAGED, "format 5: the index part is damaged".to_string()))?;
        put(doc_off, d.as_ptr() as usize - b.as_ptr() as usize)?;
        put(doc_len, d.len())
    })
}

/// A step part of `n` steps from number `first` on, with their CRC-32s and the metas JSON; where its steps begin
/// and the CRC-32 of the whole part.
#[no_mangle]
pub unsafe extern "C" fn hs_f5_part_build(first: u64, steps: *const HsSlice, crcs: *const u32, n: usize, metas: *const u8, metas_len: usize,
                                          out: *mut HsBuf, begin: *mut usize, crc: *mut u32) -> i32 {
    call(|| {
        if n > 0 && (steps.is_null() || crcs.is_null()) {
            return fail(HS_ERR_ARG, "null steps or CRC-32s");
        }
        let s = if n == 0 { &[][..] } else { std::slice::from_raw_parts(steps, n) };
        let s = s.iter().map(|x| bytes(x.data, x.len)).collect::<Result<Vec<_>, _>>()?;
        let c = if n == 0 { &[][..] } else { std::slice::from_raw_parts(crcs, n) };
        let (v, b, w) = f5::part_build(first, &s, c, bytes(metas, metas_len)?).map_err(|e| (HS_ERR_ARG, e))?;
        if begin.is_null() || crc.is_null() {
            return fail(HS_ERR_ARG, "null out pointer");
        }
        put(out, buf(v))?;
        begin.write(b);
        crc.write(w);
        Ok(())
    })
}

/// A step part's table (free with hs_part_free); HS_ERR_DAMAGED when it is damaged or doesn't fit the part.
#[no_mangle]
pub unsafe extern "C" fn hs_f5_part_read(part: *const u8, len: usize, out: *mut *mut HsPart) -> i32 {
    call(|| {
        put(out, std::ptr::null_mut())?;
        let b = bytes(part, len)?;
        let r = f5::part_read(b).ok_or((HS_ERR_DAMAGED, "format 5: the step part's step table is damaged".to_string()))?;
        let rows = (0..r.offs.len()).map(|i| (i, (r.offs[i], r.lens[i], r.crcs[i]))).collect();
        let metas = r.metas.map(|m| (m.as_ptr() as usize - b.as_ptr() as usize, m.len()));
        out.write(Box::into_raw(Box::new(HsPart { first: r.first, count: r.offs.len(), rows, metas })));
        Ok(())
    })
}

/// The steps of a step part that failed its CRC-32, told `n` and `begin` by the index part: a part handle whose
/// lost steps are HS_ERR_DAMAGED. Only the steps found are held, never memory sized by `n`.
#[no_mangle]
pub unsafe extern "C" fn hs_f5_part_salvage(part: *const u8, len: usize, n: usize, begin: usize, out: *mut *mut HsPart) -> i32 {
    call(|| {
        put(out, std::ptr::null_mut())?;
        let b = bytes(part, len)?;
        let (metas, mut rows) = f5::part_salvage(b, n, begin);
        rows.sort_unstable_by_key(|r| r.0);
        let metas = metas.map(|m| (m.as_ptr() as usize - b.as_ptr() as usize, m.len()));
        out.write(Box::into_raw(Box::new(HsPart { first: 0, count: n, rows, metas })));
        Ok(())
    })
}

/// The first step's number (0 for a salvaged part: the index part has it).
#[no_mangle]
pub unsafe extern "C" fn hs_part_first(p: *const HsPart) -> u64 {
    p.as_ref().map_or(0, |p| p.first)
}

#[no_mangle]
pub unsafe extern "C" fn hs_part_count(p: *const HsPart) -> usize {
    p.as_ref().map_or(0, |p| p.count)
}

/// Step `i`: its offset in the part, length and CRC-32; HS_ERR_DAMAGED for a step a salvage lost.
#[no_mangle]
pub unsafe extern "C" fn hs_part_step(p: *const HsPart, i: usize, off: *mut usize, len: *mut u64, crc: *mut u32) -> i32 {
    call(|| {
        let p = p.as_ref().ok_or((HS_ERR_ARG, "null handle".to_string()))?;
        if i >= p.count {
            return fail(HS_ERR_ARG, format!("no step {i}"));
        }
        let k = p.rows.binary_search_by_key(&i, |r| r.0).map_err(|_| (HS_ERR_DAMAGED, format!("step {i} is lost")))?;
        let (o, l, c) = p.rows[k].1;
        put(off, o)?;
        put(len, l)?;
        put(crc, c)
    })
}

/// Where the metas JSON lies in the part (since #175 maybe a codec blob of it, as hs_f5_index_read's); HS_ERR_DAMAGED when
/// the metas are damaged.
#[no_mangle]
pub unsafe extern "C" fn hs_part_metas(p: *const HsPart, off: *mut usize, len: *mut usize) -> i32 {
    call(|| {
        let p = p.as_ref().ok_or((HS_ERR_ARG, "null handle".to_string()))?;
        let (o, l) = p.metas.ok_or((HS_ERR_DAMAGED, "format 5: the metas are damaged".to_string()))?;
        put(off, o)?;
        put(len, l)
    })
}

#[no_mangle]
pub unsafe extern "C" fn hs_part_free(p: *mut HsPart) {
    if !p.is_null() {
        drop(Box::from_raw(p));
    }
}

// ------------------------------------------------------------------------------------ the history
/// An empty history of step blobs (free with hs_history_free).
#[no_mangle]
pub extern "C" fn hs_history_new() -> *mut HsHistory {
    Box::into_raw(Box::new(HsHistory(History::default())))
}

#[no_mangle]
pub unsafe extern "C" fn hs_history_free(h: *mut HsHistory) {
    if !h.is_null() {
        drop(Box::from_raw(h));
    }
}

/// A new step at the cursor (copied): the steps after the cursor go, the cursor moves past it.
#[no_mangle]
pub unsafe extern "C" fn hs_history_push(h: *mut HsHistory, step: *const u8, len: usize) -> i32 {
    call(|| {
        let h = handle(h)?;
        h.0.push(bytes(step, len)?.to_vec());
        Ok(())
    })
}

#[no_mangle]
pub unsafe extern "C" fn hs_history_len(h: *const HsHistory) -> usize {
    h.as_ref().map_or(0, |h| h.0.entries.len())
}

#[no_mangle]
pub unsafe extern "C" fn hs_history_cursor(h: *const HsHistory) -> usize {
    h.as_ref().map_or(0, |h| h.0.cursor)
}

/// Step `i`'s bytes, pointing into the handle until it changes.
#[no_mangle]
pub unsafe extern "C" fn hs_history_step(h: *const HsHistory, i: usize, data: *mut *const u8, len: *mut usize) -> i32 {
    call(|| {
        let h = h.as_ref().ok_or((HS_ERR_ARG, "null handle".to_string()))?;
        let s = h.0.entries.get(i).ok_or((HS_ERR_ARG, format!("no step {i}")))?;
        put(data, s.as_ptr())?;
        put(len, s.len())
    })
}

/// The cursor goes to `pos` (clamped to 0..=len). The caller crosses the steps: forward (`to` > `from`) it redoes
/// steps from..to-1 in that order, backward it undoes from-1 down to to.
#[no_mangle]
pub unsafe extern "C" fn hs_history_goto(h: *mut HsHistory, pos: usize, from: *mut usize, to: *mut usize) -> i32 {
    call(|| {
        let h = handle(h)?;
        if from.is_null() || to.is_null() {
            return fail(HS_ERR_ARG, "null out pointer");
        }
        let c = h.0.cursor;
        let reach = (0, h.0.entries.len());
        h.0.goto(pos, reach);
        from.write(c);
        to.write(h.0.cursor);
        Ok(())
    })
}

/// The oldest `n` steps go (at most all); how many went.
#[no_mangle]
pub unsafe extern "C" fn hs_history_drop_oldest(h: *mut HsHistory, n: usize) -> usize {
    h.as_mut().map_or(0, |h| h.0.drop_oldest(n))
}

// ------------------------------------------------------------------- the delta codec, the codec, steps (#203 stage 2)

/// Whether two byte ranges share memory.
fn overlap(a: *const u8, an: usize, b: *const u8, bn: usize) -> bool {
    let (a, b) = (a as usize, b as usize);
    an > 0 && bn > 0 && a < b + bn && b < a + an
}

fn row(isz: usize, w: usize) -> Result<usize, (i32, String)> {
    delta::row_size(isz, w).map_err(|m| (HS_ERR_ARG, m.to_string()))
}

/// The rows of `w` values of `isz` bytes (1, 2, 4 or 8) that differ between `old` and `new` (both `n` bytes): their
/// indices (uint32, little-endian) in `out_idx` and new - old (wrapping) in `out_vals`, both empty when none changed.
#[no_mangle]
pub unsafe extern "C" fn hs_delta_diff(old: *const u8, new: *const u8, n: usize, isz: usize, w: usize, out_idx: *mut HsBuf, out_vals: *mut HsBuf) -> i32 {
    call(|| {
        let r = row(isz, w)?;
        let (a, b) = (bytes(old, n)?, bytes(new, n)?);
        if out_idx.is_null() || out_vals.is_null() {
            return fail(HS_ERR_ARG, "null out pointer");
        }
        if n % r != 0 {
            return fail(HS_ERR_ARG, "hindsight_native.diff: sizes don't match");
        }
        let parts = delta::diff_parts(a, b, isz, w, delta::diff_auto_threads(n).clamp(1, delta::DIFF_MAX_THREADS));
        let idx: Vec<u8> = parts.iter().flat_map(|p| p.0.iter().flat_map(|i| i.to_le_bytes())).collect();
        let vals: Vec<u8> = parts.into_iter().flat_map(|p| p.1).collect();
        put(out_idx, buf(idx))?;
        put(out_vals, buf(vals))
    })
}

/// A delta (`idx`: uint32 row indices, `vals`: a row of values each) applied in place to `arr`: forward adds,
/// backward subtracts (wrapping), `xor` xors either way. Sizes that don't match, or an index past the end, are
/// HS_ERR_ARG with `arr` untouched. `idx` and `vals` may share memory with `arr` (they are read from a copy).
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn hs_delta_apply(
    arr: *mut u8, arr_len: usize, idx: *const u8, idx_len: usize, vals: *const u8, vals_len: usize, isz: usize, w: usize, xor: bool,
    forward: bool,
) -> i32 {
    call(|| {
        row(isz, w)?;
        let (ic, vc);
        let (iv, v) = if overlap(arr, arr_len, idx, idx_len) || overlap(arr, arr_len, vals, vals_len) {
            ic = bytes(idx, idx_len)?.to_vec();
            vc = bytes(vals, vals_len)?.to_vec();
            (&ic[..], &vc[..])
        } else {
            (bytes(idx, idx_len)?, bytes(vals, vals_len)?)
        };
        if arr.is_null() && arr_len > 0 {
            return fail(HS_ERR_ARG, "null pointer with a length");
        }
        let dst: &mut [u8] = if arr_len == 0 { &mut [] } else { std::slice::from_raw_parts_mut(arr, arr_len) };
        match delta::apply_into(dst, iv, v, isz, w, xor, forward) {
            Ok(true) => Ok(()),
            Ok(false) => fail(HS_ERR_ARG, "hindsight_native.apply: sizes don't match"),
            Err(m) => fail(HS_ERR_ARG, m),
        }
    })
}

/// A delta packed as a format 3 record's body: `*out_code` the index coding, `out_index` the index bytes, `out_vals`
/// the predictor tags and byte planes. The indices must be sorted and unique, and at least one.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn hs_delta_pack(
    idx: *const u8, idx_len: usize, vals: *const u8, vals_len: usize, isz: usize, w: usize, predict: bool, out_code: *mut u8,
    out_index: *mut HsBuf, out_vals: *mut HsBuf,
) -> i32 {
    call(|| {
        let r = row(isz, w)?;
        let (iv, v) = (bytes(idx, idx_len)?, bytes(vals, vals_len)?);
        let k = iv.len() / 4;
        if iv.len() % 4 != 0 || k == 0 || k.checked_mul(r) != Some(v.len()) {
            return fail(HS_ERR_ARG, "hindsight_native.pack: sizes don't match");
        }
        let Some((code, ib)) = delta::pack_index(iv, k) else {
            return fail(HS_ERR_ARG, "hindsight_native.pack: indices not sorted and unique");
        };
        let mut tv = vec![0u8; w + k * r];
        by_size!(isz, pack_vals(v, k, w, predict, &mut tv));
        if out_code.is_null() || out_index.is_null() || out_vals.is_null() {
            return fail(HS_ERR_ARG, "null out pointer");
        }
        put(out_code, code)?;
        put(out_index, buf(ib))?;
        put(out_vals, buf(tv))
    })
}

/// The reverse of hs_delta_pack: `k` rows decoded into `idx_out` (k uint32) and `vals_out` (k rows), every length
/// and index from the data checked. Damaged data is HS_ERR_DAMAGED.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn hs_delta_unpack(
    index: *const u8, index_len: usize, code: u8, k: usize, vals: *const u8, vals_len: usize, isz: usize, w: usize, add: bool,
    idx_out: *mut u8, idx_out_len: usize, vals_out: *mut u8, vals_out_len: usize,
) -> i32 {
    call(|| {
        let (iv, vin) = (bytes(index, index_len)?, bytes(vals, vals_len)?);
        let outs = [(idx_out as *const u8, idx_out_len), (vals_out as *const u8, vals_out_len)];
        let ins = [(index, index_len), (vals, vals_len)];
        if overlap(outs[0].0, outs[0].1, outs[1].0, outs[1].1) || outs.iter().any(|o| ins.iter().any(|i| overlap(o.0, o.1, i.0, i.1))) {
            return fail(HS_ERR_ARG, "hindsight_native.unpack: sizes don't match");
        }
        if (idx_out.is_null() && idx_out_len > 0) || (vals_out.is_null() && vals_out_len > 0) {
            return fail(HS_ERR_ARG, "null pointer with a length");
        }
        let io: &mut [u8] = if idx_out_len == 0 { &mut [] } else { std::slice::from_raw_parts_mut(idx_out, idx_out_len) };
        let vo: &mut [u8] = if vals_out_len == 0 { &mut [] } else { std::slice::from_raw_parts_mut(vals_out, vals_out_len) };
        delta::unpack_into(iv, code, k, vin, isz, w, add, io, vo)
            .map_err(|m| (if m.starts_with("delta:") { HS_ERR_DAMAGED } else { HS_ERR_ARG }, m.to_string()))
    })
}

fn codec_fail(e: codec::Err) -> (i32, String) {
    match e {
        codec::Err::Empty => (HS_ERR_ARG, "empty blob".into()),
        codec::Err::Blob(s) => (HS_ERR_DAMAGED, s),
        codec::Err::Mem => (HS_ERR_MEM, "out of memory".into()),
    }
}

/// `data` compressed by the codec `name` ("auto" or null: zstd; "zstd", "zlib", "lz4", "none"; anything else zlib),
/// `strong` for the slow small setting, with the codec's header, as the step container stores bodies.
#[no_mangle]
pub unsafe extern "C" fn hs_codec_compress(data: *const u8, n: usize, name: *const c_char, strong: bool, out: *mut HsBuf) -> i32 {
    call(|| {
        let d = bytes(data, n)?;
        let id = if name.is_null() { codec::ZSTD } else { codec::resolve_name(&CStr::from_ptr(name).to_string_lossy()) };
        let z = codec::compress(d, id, strong).map_err(codec_fail)?;
        put(out, buf(z))
    })
}

/// A blob of hs_codec_compress decompressed; `expected` is the length it must have (-1: not known). Damaged data, or
/// a length other than `expected`, is HS_ERR_DAMAGED; no bytes at all HS_ERR_ARG.
#[no_mangle]
pub unsafe extern "C" fn hs_codec_decompress(blob: *const u8, n: usize, expected: i64, out: *mut HsBuf) -> i32 {
    call(|| {
        let b = bytes(blob, n)?;
        let exp = match expected {
            -1 => None,
            e if e < 0 || e as u64 > codec::MAX_RAW => Some(u64::MAX), // refused as implausible
            e => Some(e as u64),
        };
        let d = codec::decompress(b, exp).map_err(codec_fail)?;
        put(out, buf(d))
    })
}

/// The encoding number a step blob says it uses (1, or 3 and up); HS_ERR_DAMAGED if it isn't a step.
#[no_mangle]
pub unsafe extern "C" fn hs_step_encoding(blob: *const u8, n: usize, out: *mut u8) -> i32 {
    call(|| {
        let e = step::encoding(bytes(blob, n)?).map_err(|_| (HS_ERR_DAMAGED, "step blob: not a Hindsight step (wrong header)".to_string()))?;
        put(out, e)
    })
}

/// One channel array of a state for hs_steps_apply: its key (UTF-8), its bytes (changed in place), its item size
/// (1, 2, 4 or 8); `changed` is set when a step crossed touches it.
#[repr(C)]
pub struct HsArray {
    pub key: *const u8,
    pub key_len: usize,
    pub data: *mut u8,
    pub len: usize,
    pub isz: usize,
    pub changed: bool,
}

/// The packed steps `blobs[0..n]` crossed one after the other on the arrays, in place, as a goto crosses them step by
/// step (forward: redo, else undo). Only plain format 3 DELTA steps whose records match the arrays are taken; it
/// stops before the first other step, leaving that one untouched, and `*out_done` is how many it crossed. `threads`
/// helper threads decode ahead (0: none, at most 3). Arrays that share bytes or have a bad item size are HS_ERR_ARG.
#[no_mangle]
pub unsafe extern "C" fn hs_steps_apply(
    blobs: *const HsSlice, n: usize, arrays: *mut HsArray, narr: usize, forward: bool, threads: usize, out_done: *mut usize,
) -> i32 {
    call(|| {
        if (blobs.is_null() && n > 0) || (arrays.is_null() && narr > 0) || out_done.is_null() {
            return fail(HS_ERR_ARG, "null pointer");
        }
        let bl = if n == 0 { &[][..] } else { std::slice::from_raw_parts(blobs, n) };
        let slices = bl.iter().map(|s| bytes(s.data, s.len)).collect::<Result<Vec<_>, _>>()?;
        let ar = if narr == 0 { &mut [][..] } else { std::slice::from_raw_parts_mut(arrays, narr) };
        let mut arrs = Vec::with_capacity(narr);
        for (i, a) in ar.iter().enumerate() {
            if !matches!(a.isz, 1 | 2 | 4 | 8) || (a.data.is_null() && a.len > 0) {
                return fail(HS_ERR_ARG, format!("array {i}: item size must be 1, 2, 4 or 8, and its bytes not null"));
            }
            if ar[..i].iter().any(|b| overlap(a.data, a.len, b.data, b.len)) {
                return fail(HS_ERR_ARG, format!("array {i} shares bytes with another"));
            }
            arrs.push(delta::Arr { key: bytes(a.key, a.key_len)?.to_vec(), ptr: a.data as usize, len: a.len, isz: a.isz });
        }
        let mut touched = vec![false; narr];
        let done = delta::run_steps(&slices, &arrs, &mut touched, forward, threads.min(delta::MAX_THREADS));
        for (a, t) in ar.iter_mut().zip(touched) {
            a.changed |= t;
        }
        put(out_done, done)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_panic_never_crosses_the_boundary() {
        assert_eq!(call(|| panic!("boom")), HS_ERR_PANIC);
        let mut b = [0 as c_char; 64];
        let n = unsafe { hs_last_error(b.as_mut_ptr(), b.len()) };
        assert_eq!(unsafe { CStr::from_ptr(b.as_ptr()) }.to_str().unwrap(), "engine panic: boom");
        assert_eq!(n, "engine panic: boom".len());
    }
}
