//! Byte compression: the twin of hindsight/core/codec.py (now in tests/reference).
//!
//! Blob = one codec id byte, then the payload. Ids: 0 none, 1 zlib level 1, 2 lz4 frame, 3 zstd
//! level 9 (level 3 before R116; any level decodes the same), 4 zstd strong (level 15 for data up to 1 MB, 19 above; R072), 5 zlib level 9. Ids 4 and 5
//! ("strong", written by background recompression) decode exactly like 3 and 1.
//!
//! All three libraries are C, built from source (zstd-sys, libz-sys, lz4-sys), so the bytes written
//! are those of the libraries Python used. Reading takes the first frame or stream and ignores
//! what follows it, as the Python readers did. Sizes are bounded before any allocation.

use std::cell::RefCell;
use std::os::raw::c_void;

pub const NONE: u8 = 0;
pub const ZLIB: u8 = 1;
pub const LZ4: u8 = 2;
pub const ZSTD: u8 = 3;
pub const ZSTD_MAX: u8 = 4;
/// R116 (#17): the zstd level of a quick (not strong) blob, a stroke's step as first recorded. Level 9
/// instead of 3: stroke steps 1.6% smaller at 100k and 1.9% at 1M. The level is not stored; a frame
/// written at level 3 decodes the same way.
pub const QUICK_LEVEL: i32 = 9;
pub const ZLIB_MAX: u8 = 5;
/// The strong zstd level for data over 1 MB (compressed with a window as large as the data and long
/// distance matching): a topology step's two meshes. R072 measured level 15 there at 0.15 of level
/// 19's saving, so it stays 19.
pub const STRONG_LEVEL: i32 = 19;
/// R072: the strong level for data up to 1 MB (strokes): 0.86 to 0.93 of level 19's saving for 0.44
/// to 0.55 of its CPU on real 100k and 1M stroke steps (the blobs 0.36% larger).
pub const STRONG_LEVEL_SMALL: i32 = 15;
const SMALL: usize = 1 << 20;
/// A level for every strong blob instead of the two above, set by a measurement (`_strong_level`);
/// 0: the rule above. Any level decodes the same way: this changes only the size and the time of new
/// strong blobs.
pub static STRONG_NOW: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(0);

/// A level for every quick zstd blob instead of QUICK_LEVEL, set by a test or a measurement
/// (`_quick_level`, as `_strong_level` is for strong blobs); 0: QUICK_LEVEL. The level is not stored,
/// so this changes only the size and the time of new quick blobs.
pub static QUICK_NOW: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(0);

/// The zstd level of a quick blob.
pub fn quick_level() -> i32 {
    match QUICK_NOW.load(std::sync::atomic::Ordering::Relaxed) {
        0 => QUICK_LEVEL,
        lv => lv,
    }
}

/// The zstd level of a strong blob of `n` bytes of data.
pub fn strong_level(n: usize) -> i32 {
    match STRONG_NOW.load(std::sync::atomic::Ordering::Relaxed) {
        0 if n > SMALL => STRONG_LEVEL,
        0 => STRONG_LEVEL_SMALL,
        lv => lv,
    }
}
/// Largest body a blob may claim, so a damaged length can't ask for a huge allocation.
pub const MAX_RAW: u64 = 1 << 30;

pub enum Err {
    /// A blob of no bytes (ValueError in Python, not a damaged blob).
    Empty,
    /// Damaged data (CorruptBlob).
    Blob(String),
    /// An allocation failed.
    Mem,
}

fn blob(s: &str) -> Err {
    Err::Blob(s.to_string())
}

fn damaged(e: impl std::fmt::Display) -> Err {
    Err::Blob(format!("compressed data damaged: {e}"))
}

pub fn id_of(name: &str) -> Option<u8> {
    match name {
        "none" => Some(NONE),
        "zlib" => Some(ZLIB),
        "lz4" => Some(LZ4),
        "zstd" => Some(ZSTD),
        _ => None,
    }
}

pub fn name_of(id: u8) -> &'static str {
    match id {
        NONE => "none",
        ZLIB | ZLIB_MAX => "zlib",
        LZ4 => "lz4",
        ZSTD | ZSTD_MAX => "zstd",
        _ => "?",
    }
}

/// True if the blob (codec id first) can't get smaller by recompressing.
pub fn is_strong(id: u8) -> bool {
    matches!(id, ZSTD_MAX | ZLIB_MAX | NONE)
}

fn vec_with(n: usize) -> Result<Vec<u8>, Err> {
    let mut v = Vec::new();
    v.try_reserve_exact(n).map_err(|_| Err::Mem)?;
    Ok(v)
}

thread_local! {
    static CCTX: RefCell<Option<(zstd_safe::CCtx<'static>, zstd_safe::CCtx<'static>)>> = const { RefCell::new(None) };
    pub static DCTX: RefCell<Option<zstd_safe::DCtx<'static>>> = const { RefCell::new(None) };
}

fn zstd_compress(data: &[u8], strong: bool) -> Result<Vec<u8>, Err> {
    CCTX.with(|c| {
        let mut g = c.borrow_mut();
        if g.is_none() {
            let mk = |level: i32| -> Result<zstd_safe::CCtx<'static>, Err> {
                let mut x = zstd_safe::CCtx::create();
                x.set_parameter(zstd_safe::CParameter::CompressionLevel(level))
                    .map_err(|_| blob("zstd: bad level"))?;
                Ok(x)
            };
            *g = Some((mk(QUICK_LEVEL)?, mk(STRONG_LEVEL)?));
        }
        let (n, s) = g.as_mut().unwrap();
        let ctx = if strong { s } else { n };
        let level = if strong { strong_level(data.len()) } else { quick_level() };
        ctx.set_parameter(zstd_safe::CParameter::CompressionLevel(level)).map_err(|_| blob("zstd: bad level"))?;
        // A body over 1 MB gets a window as large as itself (up to 128 MB, zstd's default decoder limit) and long
        // distance matching:
        // the two meshes of a TOPO step are alike, and the default window (2 MB at level 3) never sees the
        // first one while it writes the second. Smaller bodies keep the level's own window (0).
        let wl = if data.len() > (1 << 20) { (64 - (data.len() as u64 - 1).leading_zeros()).clamp(10, 27) } else { 0 };
        // long distance matching finds them: the level's small hash table forgets what is 6 MB behind
        let big = wl > 0;
        ctx.set_parameter(zstd_safe::CParameter::WindowLog(wl)).map_err(|_| blob("zstd: bad window"))?;
        ctx.set_parameter(zstd_safe::CParameter::EnableLongDistanceMatching(big)).map_err(|_| blob("zstd: bad ldm"))?;
        if big {
            ctx.set_parameter(zstd_safe::CParameter::LdmHashLog(20)).map_err(|_| blob("zstd: bad ldm"))?;
        }
        let bound = zstd_safe::compress_bound(data.len());
        let mut out = vec_with(1 + bound)?;
        out.resize(1 + bound, 0);
        out[0] = if strong { ZSTD_MAX } else { ZSTD };
        let n = ctx.compress2(&mut out[1..], data).map_err(|c| damaged(zstd_safe::get_error_name(c)))?;
        out.truncate(1 + n);
        Ok(out)
    })
}

#[repr(C)]
struct Lz4Info {
    block_size_id: u32,
    block_mode: u32,
    content_checksum: u32,
    frame_type: u32,
    content_size: u64,
    dict_id: u32,
    block_checksum: u32,
}

#[repr(C)]
struct Lz4Prefs {
    info: Lz4Info,
    level: i32,
    auto_flush: u32,
    favor_dec_speed: u32,
    reserved: [u32; 3],
}

extern "C" {
    fn LZ4F_compressFrameBound(src_size: usize, prefs: *const Lz4Prefs) -> usize;
    fn LZ4F_compressFrame(dst: *mut c_void, cap: usize, src: *const c_void, n: usize, prefs: *const Lz4Prefs) -> usize;
}

fn lz4_compress(data: &[u8]) -> Result<Vec<u8>, Err> {
    // what lz4.frame.compress writes by default: 64 KB linked blocks, no checksums, size stored
    let prefs = Lz4Prefs {
        info: Lz4Info {
            block_size_id: 0,
            block_mode: 0,
            content_checksum: 0,
            frame_type: 0,
            content_size: data.len() as u64,
            dict_id: 0,
            block_checksum: 0,
        },
        level: 0,
        auto_flush: 0,
        favor_dec_speed: 0,
        reserved: [0; 3],
    };
    // SAFETY: the bound and the frame are computed from valid slices and a valid preferences struct.
    unsafe {
        let bound = LZ4F_compressFrameBound(data.len(), &prefs);
        let mut out = vec_with(bound.checked_add(1).ok_or(Err::Mem)?)?;
        out.push(LZ4);
        let n = LZ4F_compressFrame(out.as_mut_ptr().add(1) as *mut c_void, bound, data.as_ptr() as *const c_void, data.len(), &prefs);
        if lz4_sys::LZ4F_isError(n) != 0 {
            return Err(blob("compressed data damaged: lz4 failed"));
        }
        out.set_len(1 + n);
        Ok(out)
    }
}

fn zlib_compress(data: &[u8], strong: bool) -> Result<Vec<u8>, Err> {
    let level = if strong { 9 } else { 1 };
    let n = data.len();
    let bound = n + (n >> 12) + (n >> 14) + (n >> 25) + 64;
    let mut out = vec_with(bound + 1)?;
    out.push(if strong { ZLIB_MAX } else { ZLIB });
    let mut c = flate2::Compress::new(flate2::Compression::new(level), true);
    loop {
        match c.compress_vec(&data[c.total_in() as usize..], &mut out, flate2::FlushCompress::Finish) {
            Ok(flate2::Status::StreamEnd) => return Ok(out),
            Ok(_) => out.try_reserve(out.capacity() / 2 + 64).map_err(|_| Err::Mem)?,
            Err(e) => return Err(damaged(e)),
        }
    }
}

/// codec id byte + compressed `data`. `id` is NONE, ZLIB, LZ4 or ZSTD; `strong` picks the
/// slower, smaller setting of zlib and zstd (ignored by the others).
pub fn compress(data: &[u8], id: u8, strong: bool) -> Result<Vec<u8>, Err> {
    match id {
        ZSTD => zstd_compress(data, strong),
        LZ4 => lz4_compress(data),
        NONE => {
            let mut out = vec_with(data.len() + 1)?;
            out.push(NONE);
            out.extend_from_slice(data);
            Ok(out)
        }
        _ => zlib_compress(data, strong),
    }
}

fn zstd_decompress(data: &[u8], expected: Option<u64>) -> Result<Vec<u8>, Err> {
    let fs = zstd_safe::find_frame_compressed_size(data).map_err(|c| damaged(zstd_safe::get_error_name(c)))?;
    let frame = &data[..fs];
    let size = match zstd_safe::get_frame_content_size(frame) {
        Ok(Some(n)) => n,
        Ok(None) => {
            return Err(match expected {
                Some(_) => blob("compressed data: zstd size doesn't match"),
                None => damaged("could not determine content size in frame header"),
            })
        }
        Err(_) => return Err(damaged("bad zstd frame header")),
    };
    if let Some(e) = expected {
        if size != e {
            return Err(blob("compressed data: zstd size doesn't match"));
        }
    } else if size > MAX_RAW || !plausible(size, data.len() as u64, 65536, 65536) {
        return Err(blob("compressed data: implausible size"));
    }
    let mut out = vec_with(size as usize)?;
    DCTX.with(|d| {
        let mut g = d.borrow_mut();
        let ctx = g.get_or_insert_with(zstd_safe::DCtx::create);
        ctx.decompress(&mut out, frame).map_err(|c| damaged(zstd_safe::get_error_name(c)))
    })?;
    Ok(out)
}

fn zlib_decompress(data: &[u8], expected: Option<u64>) -> Result<Vec<u8>, Err> {
    // with `expected`: at most expected + 1 bytes, and the stream must end
    let limit = match expected {
        Some(e) => e + 1,
        None => MAX_RAW + 1,
    };
    let mut out = vec_with((expected.unwrap_or(data.len() as u64 * 4).min(MAX_RAW) as usize) + 1)?;
    let mut d = flate2::Decompress::new(true);
    loop {
        let before = d.total_out();
        let r = d.decompress_vec(&data[d.total_in() as usize..], &mut out, flate2::FlushDecompress::None);
        match r {
            Ok(flate2::Status::StreamEnd) => break,
            Ok(_) => {
                if out.len() as u64 >= limit {
                    return Err(match expected {
                        Some(_) => blob("compressed data: zlib stream damaged"),
                        None => blob("compressed data: implausible size"),
                    });
                }
                if d.total_out() == before && d.total_in() as usize >= data.len() {
                    // input used up, no end of stream
                    return Err(match expected {
                        Some(_) => blob("compressed data: zlib stream damaged"),
                        None => damaged("Error -5 while decompressing data: incomplete or truncated stream"),
                    });
                }
                if out.len() == out.capacity() {
                    let more = (out.capacity() / 2 + 64).min((limit as usize).saturating_sub(out.capacity()).max(1));
                    out.try_reserve(more).map_err(|_| Err::Mem)?;
                }
            }
            Err(e) => return Err(damaged(e)),
        }
    }
    if out.len() as u64 >= limit {
        return Err(blob("compressed data: wrong length"));
    }
    Ok(out)
}

fn lz4_decompress(data: &[u8], expected: Option<u64>) -> Result<Vec<u8>, Err> {
    use lz4_sys::*;
    struct Ctx(LZ4FDecompressionContext);
    impl Drop for Ctx {
        fn drop(&mut self) {
            // SAFETY: created by LZ4F_createDecompressionContext, freed once.
            unsafe { LZ4F_freeDecompressionContext(LZ4FDecompressionContext(self.0 .0)) };
        }
    }
    let mut raw = LZ4FDecompressionContext(std::ptr::null_mut());
    // SAFETY: standard LZ4F context creation; the version number is the API's.
    let rc = unsafe { LZ4F_createDecompressionContext(&mut raw, 100) };
    if unsafe { LZ4F_isError(rc) } != 0 {
        return Err(Err::Mem);
    }
    let ctx = Ctx(raw);
    let limit = expected.unwrap_or(MAX_RAW) + 1;
    let mut out = vec_with((expected.unwrap_or(data.len() as u64 * 4).min(MAX_RAW) as usize) + 1)?;
    let mut pos = 0usize;
    loop {
        if out.len() == out.capacity() {
            let more = (out.capacity() / 2 + 64).min((limit as usize).saturating_sub(out.capacity()).max(1));
            out.try_reserve(more).map_err(|_| Err::Mem)?;
        }
        let spare = out.capacity() - out.len();
        let mut dst_n = spare;
        let mut src_n = data.len() - pos;
        // SAFETY: dst is the spare capacity of `out`, src the unread part of `data`; both sizes are
        // in/out parameters of LZ4F_decompress, which writes at most dst_n bytes and reads src_n.
        let r = unsafe {
            LZ4F_decompress(
                LZ4FDecompressionContext(ctx.0 .0),
                out.as_mut_ptr().add(out.len()),
                &mut dst_n,
                data.as_ptr().add(pos),
                &mut src_n,
                std::ptr::null(),
            )
        };
        if unsafe { LZ4F_isError(r) } != 0 {
            let name = unsafe { std::ffi::CStr::from_ptr(LZ4F_getErrorName(r)) }.to_string_lossy().into_owned();
            return Err(damaged(name));
        }
        // SAFETY: LZ4F_decompress initialised dst_n bytes.
        unsafe { out.set_len(out.len() + dst_n) };
        pos += src_n;
        if out.len() as u64 >= limit {
            return Err(match expected {
                Some(_) => blob("compressed data: wrong length"),
                None => blob("compressed data: implausible size"),
            });
        }
        if r == 0 {
            break; // frame complete
        }
        // not done: more input is needed, or more room for output (the decoder filled `spare`)
        if (dst_n < spare && pos >= data.len()) || (src_n == 0 && dst_n == 0) {
            return Err(damaged("Frame incomplete"));
        }
    }
    Ok(out)
}

/// Whether `asked` bytes can come of the `held` bytes really there: `each` for every one of them, and `spare` more.
/// The one rule for sizes and counts a file states, checked before any memory is taken for them.
pub fn plausible(asked: u64, held: u64, each: u64, spare: u64) -> bool {
    asked <= held.saturating_mul(each).saturating_add(spare)
}

/// Whether a payload of `held` bytes may say it unpacks to `raw`. Up to MAX_RAW nearly anything; past it 64 bytes for
/// each byte there. The step writer keeps to it too, so a step it wrote always reads back.
pub fn fits(raw: u64, held: u64) -> bool {
    plausible(raw, held, 65536, 65536) && (raw <= MAX_RAW || plausible(raw, held, 64, 0))
}

/// The payload of a blob (codec id first). With `expected`, the result is exactly that long.
pub fn decompress(blob_: &[u8], expected: Option<u64>) -> Result<Vec<u8>, Err> {
    let (&cid, payload) = blob_.split_first().ok_or(Err::Empty)?;
    if let Some(e) = expected {
        if !fits(e, payload.len() as u64) {
            return Err(blob("compressed data: implausible size"));
        }
    }
    let out = match cid {
        NONE => {
            let mut v = vec_with(payload.len())?;
            v.extend_from_slice(payload);
            v
        }
        ZLIB | ZLIB_MAX => zlib_decompress(payload, expected)?,
        ZSTD | ZSTD_MAX => zstd_decompress(payload, expected)?,
        LZ4 => lz4_decompress(payload, expected)?,
        _ => return Err(Err::Blob(format!("unknown codec id {cid}"))),
    };
    if let Some(e) = expected {
        if out.len() as u64 != e {
            return Err(blob("compressed data: wrong length"));
        }
    }
    Ok(out)
}

/// The codec a name asks for: "auto" (or none) is zstd, an unknown name zlib.
pub fn resolve_name(name: &str) -> u8 {
    let n = if name.is_empty() { "auto".to_string() } else { name.to_lowercase() };
    if n == "auto" {
        return ZSTD;
    }
    id_of(&n).unwrap_or(ZLIB)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_size_past_max_raw_needs_the_bytes_for_it() {
        assert!(fits(MAX_RAW, 16384) && !fits(MAX_RAW, 16382)); // up to MAX_RAW as before
        assert!(!fits(MAX_RAW + 1, 16384) && !fits(MAX_RAW + 1, MAX_RAW / 64)); // past it a small blob is refused
        assert!(fits(MAX_RAW + 64, MAX_RAW / 64 + 1));
        for raw in [0, 1, 65536, MAX_RAW - 1, MAX_RAW, MAX_RAW + 1, 3 * MAX_RAW, u32::MAX as u64] {
            assert!(fits(raw, raw)); // stored as is: any body a step can have
        }
    }
    #[test]
    fn a_name_resolves_as_the_binding_always_did() {
        assert_eq!([resolve_name(""), resolve_name("AUTO"), resolve_name("lz4"), resolve_name("brotli")], [ZSTD, ZSTD, LZ4, ZLIB]);
        let data = vec![5u8; 4096];
        for id in [NONE, ZLIB, LZ4, ZSTD, ZSTD_MAX, ZLIB_MAX] {
            let z = compress(&data, id, false).ok().expect("compressed");
            assert_eq!(decompress(&z, Some(4096)).ok(), Some(data.clone()), "{}", name_of(id));
        }
    }
}
