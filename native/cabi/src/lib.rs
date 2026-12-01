//! Hindsight's engine as a C ABI (#203), for the Unity package (#173, #189): the crash journal (#180), format 5's
//! parts (#181, #182) and a history's push and goto (#179), over the same core the Blender add-on runs on.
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

/// Where the index part's JSON lies in `part`; HS_ERR_DAMAGED when it is damaged, cut short or not an index part.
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

/// Where the metas JSON lies in the part; HS_ERR_DAMAGED when the metas are damaged.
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
