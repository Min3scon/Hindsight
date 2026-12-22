//! The step container: the twin of hindsight/core/step.py (now in tests/reference).
//!
//! Step blob, formats 3 and 4:
//!   b"HSS3" | u32 CRC-32 of everything after this field | u16 header length | header | body
//!   header = <BBBBQdI> version (3, or 4 with data records), kind, flags (1 before, 2 after, 4 snaps,
//!   8 written quickly, 16 data records), reserved, seq, time, raw body length; then label (u16 length
//!   + utf-8), mode and target (u8 length + utf-8), extra (u32 length + JSON), deltas (u16 count),
//!   then the sizes the flags announce (before, after, snaps, records).
//!   body = codec blob of: packed deltas, before, after and extra snapshot blobs, data records JSON.
//! Encoding 5 (#175): encoding 3 (4's data records by their flag) with its snapshot sections coded array by array
//! (`snap5`); written for every step with snapshots that is not written quickly.
//! Format 1 and 2 (read only): b"HSS1" | u32 JSON length | header JSON | codec blob of the body.
//!
//! JSON that holds Python objects (extras and data records) stays bytes here: the facade reads and
//! writes it. Everything else, including the records of every delta, is decoded and encoded here.
//! All lengths from the data are checked in u128 (or with `get`) before they size an allocation.

use crate::delta::*;
use crate::codec;

pub const MAGIC_V3: &[u8; 4] = b"HSS3";
pub const MAGIC_V1: &[u8; 4] = b"HSS1";
pub const SNAP_MAGIC: &[u8; 4] = b"HSN1";
pub const FIXED: usize = 24;
pub const FLAG_BEFORE: u8 = 1;
pub const FLAG_AFTER: u8 = 2;
pub const FLAG_SNAPS: u8 = 4;
pub const FLAG_QUICK: u8 = 8;
pub const FLAG_RECORDS: u8 = 16;
pub const KINDS: [&str; 4] = ["DELTA", "TOPO", "JOIN", "DATA"];
/// A decoded step may not hold more than this many bytes of decoded arrays (twice the body limit).
pub const MAX_OUT: u64 = 2 * codec::MAX_RAW;

pub enum StepErr {
    Corrupt(String),
    /// Intact, in an encoding this build has no decoder for (a later build's, dev/FORMAT5_ENCODINGS.md).
    Unknown(u8),
    Value(String),
    Mem,
}

pub fn corrupt<T>(s: impl Into<String>) -> Result<T, StepErr> {
    Err(StepErr::Corrupt(s.into()))
}

impl From<codec::Err> for StepErr {
    fn from(e: codec::Err) -> Self {
        match e {
            codec::Err::Empty => StepErr::Corrupt("step blob: empty body".into()),
            codec::Err::Blob(s) => StepErr::Corrupt(s),
            codec::Err::Mem => StepErr::Mem,
        }
    }
}

pub fn try_vec(n: usize) -> Result<Vec<u8>, StepErr> {
    let mut v = Vec::new();
    v.try_reserve_exact(n).map_err(|_| StepErr::Mem)?;
    Ok(v)
}

pub fn u16le(b: &[u8], o: usize) -> Option<usize> {
    Some(u16::from_le_bytes(b.get(o..o.checked_add(2)?)?.try_into().ok()?) as usize)
}
pub fn u32le(b: &[u8], o: usize) -> Option<usize> {
    Some(u32::from_le_bytes(b.get(o..o.checked_add(4)?)?.try_into().ok()?) as usize)
}

// ---------------------------------------------------------------------------------- records
pub struct DDelta {
    pub key: String,
    pub exists: (bool, bool),
    pub add: bool,
    pub isz: usize,
    pub w: usize,
    pub k: usize,
    pub idx: Vec<u8>,
    pub vals: Vec<u8>,
}

/// A record to write, borrowed: key, flags, and the changed indices and values as bytes.
pub struct RecRef<'a> {
    pub key: &'a str,
    pub exists: (bool, bool),
    pub add: bool,
    pub isz: usize,
    pub w: usize,
    pub k: usize,
    pub idx: &'a [u8],
    pub vals: &'a [u8],
}

impl DDelta {
    fn as_ref(&self) -> RecRef<'_> {
        RecRef { key: &self.key, exists: self.exists, add: self.add, isz: self.isz, w: self.w, k: self.k, idx: &self.idx, vals: &self.vals }
    }
}

/// One record read from the body, checked, not yet decoded.
pub struct Plan<'a> {
    key: String,
    exists: (bool, bool),
    add: bool,
    isz: usize,
    w: usize,
    k: usize,
    v1: Option<(usize, u64, &'a [u8], &'a [u8])>, // format 1: gap size, first index, gaps, planes
    code: u8,
    ibytes: &'a [u8],
    vin: &'a [u8], // tags + planes
}

pub const HDR: usize = 16; // <2sBBBBHII

/// delta.unpack_at: the record at `off` of `body`, up to its checks. -> (plan, offset after it)
pub fn plan_record(body: &[u8], off: usize) -> Result<(Plan<'_>, usize), String> {
    let end = body.len();
    if end < off + HDR {
        return Err("delta: too short".into());
    }
    let magic = &body[off..off + 2];
    let (flags, isz, w, code) = (body[off + 2], body[off + 3] as usize, body[off + 4] as usize, body[off + 5]);
    let klen = u16le(body, off + 6).unwrap() as u128;
    let k = u32le(body, off + 8).unwrap();
    let last = u32le(body, off + 12).unwrap(); // ilen (format 3) or first index (format 1)
    if magic == b"HD" {
        // format 1 and 2: <2sBBBBHII = magic, flags, xor itemsize, width, gap itemsize, key length, k, first
        let dsz = code as u128;
        let n = HDR as u128 + klen + (k.max(1) as u128 - 1) * dsz + k as u128 * isz as u128 * w as u128;
        if off as u128 + n > end as u128 {
            return Err("delta: cut short".into());
        }
        let n = n as usize;
        if !matches!(isz, 1 | 2 | 4 | 8) || !matches!(code, 1 | 2 | 4) || w == 0 || w > MAX_WIDTH {
            return Err("delta: bad header".into());
        }
        let key_at = off + HDR;
        let key = std::str::from_utf8(&body[key_at..key_at + klen as usize]).map_err(|_| "delta: bad key")?;
        let exists = (flags & 1 != 0, flags & 2 != 0);
        let mut p = Plan { key: key.to_string(), exists, add: false, isz, w, k, v1: None, code: 0, ibytes: &[], vin: &[] };
        let at = key_at + klen as usize;
        if k > 0 {
            let gl = (k - 1) * code as usize;
            p.v1 = Some((code as usize, last as u64, &body[at..at + gl], &body[at + gl..off + n]));
        }
        return Ok((p, off + n));
    }
    if magic != b"HE" {
        return Err("unpack_delta: not a Hindsight delta (wrong header)".into());
    }
    if flags & !7 != 0 || !matches!(isz, 1 | 2 | 4 | 8) || w == 0 || w > MAX_WIDTH {
        return Err("delta: bad header".into());
    }
    let key_at = off + HDR;
    if key_at as u128 + klen > end as u128 {
        return Err(E_CUT.into());
    }
    let key = std::str::from_utf8(&body[key_at..key_at + klen as usize]).map_err(|_| "delta: bad key")?;
    let at = key_at + klen as usize;
    let exists = (flags & 1 != 0, flags & 2 != 0);
    let add = flags & 4 != 0;
    let mut p = Plan { key: key.to_string(), exists, add, isz, w, k, v1: None, code, ibytes: &[], vin: &[] };
    if k == 0 {
        return Ok((p, at));
    }
    let ilen = last as u128;
    let nx = k as u128 * isz as u128 * w as u128;
    let stop = at as u128 + ilen + w as u128 + nx;
    if stop > end as u128 {
        return Err("delta: cut short".into());
    }
    let (ie, stop) = (at + ilen as usize, stop as usize);
    p.ibytes = &body[at..ie];
    p.vin = &body[ie..stop];
    Ok((p, stop))
}

impl Plan<'_> {
    /// The bytes its decoded indices and values take.
    fn out_len(&self) -> u64 {
        (self.k as u128 * (4 + self.isz as u128 * self.w as u128)).min(u64::MAX as u128) as u64
    }
}

pub fn decode_plan(p: &Plan<'_>) -> Result<DDelta, DErr> {
    let (k, isz, w) = (p.k, p.isz, p.w);
    let mut d = DDelta { key: p.key.clone(), exists: p.exists, add: p.add, isz, w, k, idx: Vec::new(), vals: Vec::new() };
    if k == 0 {
        return Ok(d);
    }
    if p.out_len() > MAX_OUT {
        return Err(DErr::Msg("delta: implausible size".into()));
    }
    d.idx = vec_zeroed(k * 4)?;
    d.vals = vec_zeroed(k * w * isz)?;
    let dam = |e: &str| DErr::Msg(e.to_string());
    if let Some((dsz, first, gaps, planes)) = p.v1 {
        put_idx(&mut d.idx, 0, first as u32);
        if k > 1 {
            let mut cur = first;
            if (0..k - 1).any(|j| le(gaps, j, dsz) == 0) {
                return Err(dam("delta: indices not increasing"));
            }
            for j in 0..k - 1 {
                cur += le(gaps, j, dsz);
                if cur > 0xFFFF_FFFF {
                    return Err(dam(E_RANGE));
                }
                put_idx(&mut d.idx, j + 1, cur as u32);
            }
        }
        for e in 0..k {
            for r in 0..isz * w {
                d.vals[e * isz * w + r] = planes[r * k + e];
            }
        }
        return Ok(d);
    }
    decode_idx(p.code, p.ibytes, k, &mut d.idx).map_err(dam)?;
    by_size!(isz, decode_vals(p.vin, k, w, p.add, &mut d.vals)).map_err(dam)?;
    Ok(d)
}

/// A record that could not be decoded: damaged (message as delta.py's) or out of memory.
pub enum DErr {
    Msg(String),
    Mem,
}

pub fn vec_zeroed(n: usize) -> Result<Vec<u8>, DErr> {
    let mut v = Vec::new();
    v.try_reserve_exact(n).map_err(|_| DErr::Mem)?;
    v.resize(n, 0);
    Ok(v)
}

/// A damaged record seen from inside a step.
pub fn in_step(e: DErr) -> StepErr {
    match e {
        DErr::Msg(m) => StepErr::Corrupt(format!("step blob: damaged ({m})")),
        DErr::Mem => StepErr::Mem,
    }
}

// ---------------------------------------------------------------------------------- snapshots
pub fn dtype_size(s: &str) -> Option<usize> {
    let b = s.as_bytes();
    if b.len() != 3 || !matches!(b[0], b'<' | b'>' | b'|' | b'=') {
        return None;
    }
    let n = (b[2] as char).to_digit(10)? as usize;
    match (b[1], n) {
        (b'b', 1) | (b'i' | b'u', 1 | 2 | 4 | 8) | (b'f', 2 | 4 | 8) => Some(n),
        _ => None,
    }
}

pub struct SnapDesc {
    pub counts: Vec<(String, i64)>,
    pub arrays: Vec<(String, String, std::ops::Range<usize>)>, // key, dtype, bytes within the blob
}

/// snapshot_from_bytes up to the arrays' bytes: b"HSN1" | u32 json_len | JSON | raw arrays.
pub fn parse_snapshot(b: &[u8]) -> Result<SnapDesc, String> {
    parse_snap(b, false)
}

/// parse_snapshot; `tagged`: an encoding 5 snapshot section, each array's bytes after its tag byte.
pub fn parse_snap(b: &[u8], tagged: bool) -> Result<SnapDesc, String> {
    let cut = || "snapshot_from_bytes: cut short".to_string();
    if b.get(..4) != Some(SNAP_MAGIC) {
        return Err("snapshot_from_bytes: not a Hindsight snapshot (wrong header)".into());
    }
    let hl = u32le(b, 4).ok_or_else(cut)?;
    let head = b.get(8..8 + hl).ok_or_else(cut)?;
    let bad = |m: &str| format!("snapshot_from_bytes: bad header ({m})");
    let v: serde_json::Value = serde_json::from_slice(head).map_err(|e| bad(&e.to_string()))?;
    let mut counts = Vec::new();
    for (k, c) in v.get("counts").and_then(|c| c.as_object()).ok_or_else(|| bad("counts"))? {
        counts.push((k.clone(), c.as_i64().ok_or_else(|| bad("counts"))?));
    }
    let mut arrays = Vec::new();
    let mut off = 8 + hl;
    for a in v.get("arrays").and_then(|a| a.as_array()).ok_or_else(|| bad("arrays"))? {
        let t = a.as_array().filter(|t| t.len() == 3).ok_or_else(|| bad("arrays"))?;
        let (key, dt) = (t[0].as_str().ok_or_else(|| bad("key"))?, t[1].as_str().ok_or_else(|| bad("dtype"))?);
        let isz = dtype_size(dt).ok_or_else(|| bad("dtype"))?;
        let len = t[2].as_i64().ok_or_else(|| bad("length"))?;
        let n = len as i128 * isz as i128;
        off += tagged as usize;
        if n < 0 || off as i128 + n > b.len() as i128 {
            return Err(cut());
        }
        arrays.push((key.to_string(), dt.to_string(), off..off + n as usize));
        off += n as usize;
    }
    Ok(SnapDesc { counts, arrays })
}

// ---------------------------------------------------------------------------------- decoding
pub type Range = std::ops::Range<usize>;

pub struct Dec {
    pub version: u8,
    pub seq: u64,
    pub time: f64,
    pub kind: String,
    pub label: String,
    pub mode: String,
    pub target: String,
    pub extra: Vec<u8>,
    pub quick: bool,
    pub deltas: Vec<DDelta>,
    pub body: Vec<u8>,
    pub before: Option<Range>,
    pub after: Option<Range>,
    pub snaps: Option<Vec<(String, Range)>>,
    pub records: Option<Range>,
    pub codec: u8,
}

/// What the header of a format 3 or 4 step says (everything but the body).
pub struct Head<'a> {
    pub ver: u8,
    pub kind: u8,
    pub seq: u64,
    pub time: f64,
    pub raw: usize,
    pub label: &'a str,
    pub mode: &'a str,
    pub target: &'a str,
    pub extra: &'a [u8],
    pub n_deltas: usize,
    pub before: Option<usize>,
    pub after: Option<usize>,
    pub snaps: Option<Vec<(&'a str, usize)>>,
    pub records: Option<usize>,
    pub quick: bool,
    pub payload: &'a [u8],
}

pub fn parse_head(b: &[u8]) -> Result<Head<'_>, StepErr> {
    if b.len() < 10 {
        return corrupt("step blob: too short");
    }
    if crc32fast::hash(&b[8..]) as usize != u32le(b, 4).unwrap() {
        return corrupt("step blob: checksum mismatch");
    }
    if let Some(&n) = b.get(10) {
        if n > ENC5 {
            return Err(StepErr::Unknown(n)); // the prefix CRC covers byte 10: a later encoding, not damage
        }
    }
    let hl = u16le(b, 8).unwrap();
    let h = b.get(10..10 + hl).ok_or_else(|| StepErr::Corrupt("step blob: header cut short".into()))?;
    let bad = |m: &str| StepErr::Corrupt(format!("step blob: bad header ({m})"));
    if hl < FIXED {
        return Err(bad("too short"));
    }
    let (ver, kind, flags) = (h[0], h[1], h[2]);
    // encoding 5 has its records flag free, and is written only for steps with snapshots
    let enc5_bad = ver == ENC5 && flags & (FLAG_BEFORE | FLAG_AFTER | FLAG_SNAPS) == 0;
    if !matches!(ver, 3..=ENC5) || kind as usize >= KINDS.len() || flags & !31 != 0
        || (ver != ENC5 && (ver == 4) != (flags & FLAG_RECORDS != 0)) || enc5_bad {
        return corrupt("step blob: bad header");
    }
    let seq = u64::from_le_bytes(h[4..12].try_into().unwrap());
    let time = f64::from_le_bytes(h[12..20].try_into().unwrap());
    let raw = u32le(h, 20).unwrap();
    let mut off = FIXED;
    let s16 = |off: &mut usize| -> Result<&str, StepErr> {
        let n = u16le(h, *off).ok_or_else(|| bad("cut"))?;
        let s = h.get(*off + 2..*off + 2 + n).ok_or_else(|| bad("cut"))?;
        *off += 2 + n;
        std::str::from_utf8(s).map_err(|_| bad("utf-8"))
    };
    let s8 = |off: &mut usize| -> Result<&str, StepErr> {
        let n = *h.get(*off).ok_or_else(|| bad("cut"))? as usize;
        let s = h.get(*off + 1..*off + 1 + n).ok_or_else(|| bad("cut"))?;
        *off += 1 + n;
        std::str::from_utf8(s).map_err(|_| bad("utf-8"))
    };
    let label = s16(&mut off)?;
    let mode = s8(&mut off)?;
    let target = s8(&mut off)?;
    let n = u32le(h, off).ok_or_else(|| bad("cut"))?;
    let extra = h.get(off + 4..off + 4 + n).ok_or_else(|| bad("cut"))?;
    off += 4 + n;
    let n_deltas = u16le(h, off).ok_or_else(|| bad("cut"))?;
    off += 2;
    let mut hd = Head {
        ver, kind, seq, time, raw, label, mode, target, extra, n_deltas,
        before: None, after: None, snaps: None, records: None, quick: flags & FLAG_QUICK != 0,
        payload: &b[10 + hl..],
    };
    if flags & FLAG_BEFORE != 0 {
        hd.before = Some(u32le(h, off).ok_or_else(|| bad("cut"))?);
        off += 4;
    }
    if flags & FLAG_AFTER != 0 {
        hd.after = Some(u32le(h, off).ok_or_else(|| bad("cut"))?);
        off += 4;
    }
    if flags & FLAG_SNAPS != 0 {
        let ns = u16le(h, off).ok_or_else(|| bad("cut"))?;
        off += 2;
        let mut v = Vec::new();
        for _ in 0..ns {
            let uid = s8(&mut off)?;
            v.push((uid, u32le(h, off).ok_or_else(|| bad("cut"))?));
            off += 4;
        }
        hd.snaps = Some(v);
    }
    if flags & FLAG_RECORDS != 0 {
        hd.records = Some(u32le(h, off).ok_or_else(|| bad("cut"))?);
        off += 4;
    }
    if off != hl {
        return corrupt("step blob: header length mismatch");
    }
    Ok(hd)
}

pub fn sections(body: &[u8], off: &mut usize, n: usize, what: &str) -> Result<Range, StepErr> {
    if *off as u128 + n as u128 > body.len() as u128 {
        return corrupt(format!("step blob: {what} cut short"));
    }
    let r = *off..*off + n;
    *off += n;
    Ok(r)
}

/// Counts a record of `n` decoded bytes into `out`, before it is decoded. The body is held meanwhile, so records and body
/// share MAX_OUT; 64 bytes more for each byte of the blob, for a step that is really big.
fn room(out: &mut u64, n: u64, body: u64, held: u64) -> Result<(), StepErr> {
    *out = out.saturating_add(n);
    if *out > MAX_OUT || !codec::plausible(out.saturating_add(body), held, 64, MAX_OUT) {
        return corrupt("step blob: damaged (delta: implausible size)");
    }
    Ok(())
}

pub fn decode_v3(b: &[u8]) -> Result<Dec, StepErr> {
    let h = parse_head(b)?;
    let body = codec::decompress(h.payload, Some(h.raw as u64))?;
    let mut off = 0usize;
    let mut deltas = Vec::new();
    let mut out_bytes = 0u64;
    for _ in 0..h.n_deltas {
        let (p, next) = plan_record(&body, off).map_err(|e| StepErr::Corrupt(format!("step blob: damaged ({e})")))?;
        room(&mut out_bytes, p.out_len(), body.len() as u64, b.len() as u64)?;
        let d = decode_plan(&p).map_err(in_step)?;
        deltas.push(d);
        off = next;
    }
    let dl = off;
    let before = h.before.map(|n| sections(&body, &mut off, n, "snapshot")).transpose()?;
    let after = h.after.map(|n| sections(&body, &mut off, n, "snapshot")).transpose()?;
    let snaps = match &h.snaps {
        Some(v) => {
            let mut o = Vec::new();
            for (uid, n) in v {
                o.push((uid.to_string(), sections(&body, &mut off, *n, "snapshot")?));
            }
            Some(o)
        }
        None => None,
    };
    let records = h.records.map(|n| sections(&body, &mut off, n, "records")).transpose()?;
    if off != body.len() {
        return corrupt("step blob: unexpected data after the last record");
    }
    let (body, before, after, snaps, records) = if h.ver == ENC5 {
        unsnap_body(&body, dl, before, after, snaps, records)?
    } else {
        (body, before, after, snaps, records)
    };
    // the snapshots are parsed (and so checked) here, as the step is read, not when first used
    for r in before.iter().chain(after.iter()).chain(snaps.iter().flatten().map(|(_, r)| r)) {
        parse_snapshot(&body[r.clone()]).map_err(|e| StepErr::Corrupt(format!("step blob: damaged ({e})")))?;
    }
    Ok(Dec {
        version: 3,
        seq: h.seq,
        time: h.time,
        kind: KINDS[h.kind as usize].to_string(),
        label: h.label.to_string(),
        mode: h.mode.to_string(),
        target: h.target.to_string(),
        extra: h.extra.to_vec(),
        quick: h.quick,
        deltas,
        body,
        before,
        after,
        snaps,
        records,
        codec: h.payload[0],
    })
}

#[derive(serde::Deserialize)]
pub struct V1Meta {
    seq: u64,
    label: String,
    mode: String,
    target: String,
    time: Option<f64>,
    kind: Option<String>,
    extra: Option<serde_json::Value>,
}
#[derive(serde::Deserialize)]
pub struct V1Delta {
    n: u64,
}
#[derive(serde::Deserialize)]
pub struct V1Head {
    meta: V1Meta,
    deltas: Vec<V1Delta>,
    before: Option<u64>,
    after: Option<u64>,
    snaps: Option<Vec<(String, u64)>>,
}

pub fn decode_v1(b: &[u8]) -> Result<Dec, StepErr> {
    let hl = u32le(b, 4).ok_or_else(|| StepErr::Corrupt("step blob: too short".into()))?;
    let hj = b.get(8..8 + hl).ok_or_else(|| StepErr::Corrupt("step blob: header cut short".into()))?;
    let head: V1Head = serde_json::from_slice(hj).map_err(|e| StepErr::Corrupt(format!("step blob: bad header ({e})")))?;
    let payload = &b[8 + hl..];
    let body = codec::decompress(payload, None)?;
    let mut off = 0usize;
    let mut deltas = Vec::new();
    let mut out_bytes = 0u64;
    let dam = |e: String| StepErr::Corrupt(format!("step blob: damaged ({e})"));
    for dh in &head.deltas {
        // the record is read from the start of its slice; bytes of the slice after it are ignored
        let end = (off as u128 + dh.n as u128).min(body.len() as u128) as usize;
        let (p, _next) = plan_record(&body[..end], off).map_err(dam)?;
        room(&mut out_bytes, p.out_len(), body.len() as u64, b.len() as u64)?;
        let d = decode_plan(&p).map_err(in_step)?;
        deltas.push(d);
        off = off.saturating_add(dh.n as usize).min(usize::MAX);
        if off > body.len() {
            off = body.len();
        }
    }
    let snap = |off: &mut usize, n: u64| -> Result<Range, StepErr> {
        let n = usize::try_from(n).map_err(|_| dam("snapshot size".into()))?;
        sections(&body, off, n, "snapshot")
    };
    let before = head.before.map(|n| snap(&mut off, n)).transpose()?;
    let after = head.after.map(|n| snap(&mut off, n)).transpose()?;
    let snaps = match &head.snaps {
        Some(v) => {
            let mut o = Vec::new();
            for (uid, n) in v {
                o.push((uid.clone(), snap(&mut off, *n)?));
            }
            Some(o)
        }
        None => None,
    };
    for r in before.iter().chain(after.iter()).chain(snaps.iter().flatten().map(|(_, r)| r)) {
        parse_snapshot(&body[r.clone()]).map_err(|e| StepErr::Corrupt(format!("step blob: damaged ({e})")))?;
    }
    let m = head.meta;
    let extra = match &m.extra {
        Some(serde_json::Value::Object(o)) if !o.is_empty() => serde_json::to_vec(o).map_err(|e| dam(e.to_string()))?,
        Some(serde_json::Value::Object(_)) | Some(serde_json::Value::Null) | None => Vec::new(),
        _ => return corrupt("step blob: damaged (extra is not an object)"),
    };
    Ok(Dec {
        version: 1,
        seq: m.seq,
        time: m.time.unwrap_or(0.0),
        kind: m.kind.unwrap_or_else(|| "DELTA".into()),
        label: m.label,
        mode: m.mode,
        target: m.target,
        extra,
        quick: false,
        deltas,
        body,
        before,
        after,
        snaps,
        records: None,
        codec: payload.first().copied().unwrap_or(0),
    })
}

/// The encodings this build decodes (dev/FORMAT5_ENCODINGS.md).
pub const ENCODINGS: [u8; 4] = [1, 3, 4, 5];

/// The encoding a step's bytes say they use: 1 for `HSS1`, byte 10 of the step prefix for `HSS3` (5 to 255: a later
/// build's). The prefix CRC is not checked: where this is asked (at open) the step part's CRC-32 vouches for the
/// bytes, and decoding checks it. HSS3 numbers 0 to 2 were never given out, so they are damage.
pub fn encoding(b: &[u8]) -> Result<u8, StepErr> {
    match (b.get(..4), b.get(10)) {
        (Some(m), _) if m == MAGIC_V1 => Ok(1),
        (Some(m), Some(&n)) if m == MAGIC_V3 && n >= 3 => Ok(n),
        _ => corrupt("step blob: not a Hindsight step (wrong header)"),
    }
}

pub fn decode(b: &[u8]) -> Result<Dec, StepErr> {
    match b.get(..4) {
        Some(m) if m == MAGIC_V3 => decode_v3(b),
        Some(m) if m == MAGIC_V1 => decode_v1(b),
        _ => corrupt("step blob: not a Hindsight step (wrong header)"),
    }
}

// ---------------------------------------------------------------------------------- encoding 5 (#175)
/// Encoding 5: encoding 3 (or 4's data records, by their flag) with every snapshot section coded array by array.
/// A section is the snapshot's `HSN1 | u32 JSON length | JSON` as it is, then for each array one tag byte and the
/// array's bytes coded by the tag (the same length), then any bytes after the last array as they are. Tags: 0 as
/// they are; 1 (integers of 4 or 8 bytes) the wrapping difference from the item before, as byte planes; 2 (floats
/// of 4 or 8 bytes) xor the step's before snapshot's array of the same key and dtype over the items both have (the
/// after snapshot only; none otherwise), as byte planes. The writer keeps 0 where the coding wouldn't compress
/// smaller (`TRY_ITEMS`), so no array costs more than its tag byte.
pub const ENC5: u8 = 5;
/// The first items of an array the writer compresses both ways (zstd level 3) to choose its tag.
pub const TRY_ITEMS: usize = 16384;

/// The tag an array of dtype `dt` may be coded with (0: none).
fn tag_for(dt: &str) -> u8 {
    match (dt.as_bytes().get(1), dtype_size(dt)) {
        (Some(b'i' | b'u'), Some(4 | 8)) => 1,
        (Some(b'f'), Some(4 | 8)) => 2,
        _ => 0,
    }
}

/// `x` (items of `w` bytes) coded by `tag` (1 or 2) into `out` (as long), `r` the reference of tag 2.
fn code(tag: u8, x: &[u8], w: usize, r: &[u8], out: &mut [u8]) {
    let n = x.len() / w;
    let mut prev = 0u64;
    for i in 0..n {
        let mut v = [0u8; 8];
        v[..w].copy_from_slice(&x[i * w..i * w + w]);
        if tag == 1 {
            let cur = u64::from_le_bytes(v);
            v = cur.wrapping_sub(prev).to_le_bytes(); // the low w bytes wrap as a w-byte integer would
            prev = cur;
        } else if let Some(ri) = r.get(i * w..i * w + w) {
            v.iter_mut().zip(ri).for_each(|(a, b)| *a ^= b);
        }
        for k in 0..w {
            out[k * n + i] = v[k];
        }
    }
}

/// `code` undone.
fn uncode(tag: u8, x: &[u8], w: usize, r: &[u8], out: &mut [u8]) {
    let n = x.len() / w;
    let mut prev = 0u64;
    for i in 0..n {
        let mut v = [0u8; 8];
        for k in 0..w {
            v[k] = x[k * n + i];
        }
        if tag == 1 {
            v = prev.wrapping_add(u64::from_le_bytes(v)).to_le_bytes();
            v[w..].fill(0);
            prev = u64::from_le_bytes(v);
        } else if let Some(ri) = r.get(i * w..i * w + w) {
            v.iter_mut().zip(ri).for_each(|(a, b)| *a ^= b);
        }
        out[i * w..i * w + w].copy_from_slice(&v[..w]);
    }
}

/// The arrays of a step's before snapshot (plain) by key, the first of a key: what tag 2 xors the after's with.
pub type Refs<'a> = std::collections::HashMap<String, (String, &'a [u8])>;

pub fn refs_of(before: Option<&[u8]>) -> Refs<'_> {
    let mut m = Refs::new();
    if let Some(b) = before {
        if let Ok(d) = parse_snapshot(b) {
            for (k, dt, r) in d.arrays {
                m.entry(k).or_insert((dt, &b[r]));
            }
        }
    }
    m
}

fn ref_for<'a>(refs: &Refs<'a>, key: &str, dt: &str) -> &'a [u8] {
    refs.get(key).filter(|r| r.0 == dt).map_or(&[], |r| r.1)
}

/// A plain snapshot as an encoding 5 section and whether any array is coded, or None when it isn't a snapshot (the
/// step then stays encoding 3).
pub fn snap5(s: &[u8], refs: &Refs) -> Result<Option<(Vec<u8>, bool)>, StepErr> {
    let Ok(d) = parse_snapshot(s) else { return Ok(None) };
    let head = 8 + u32le(s, 4).unwrap();
    let mut out = try_vec(s.len() + d.arrays.len())?;
    out.extend_from_slice(&s[..head]);
    let mut end = head;
    let (mut buf, mut coded) = (Vec::new(), false);
    for (key, dt, r) in &d.arrays {
        let (x, w, t) = (&s[r.clone()], dtype_size(dt).unwrap(), tag_for(dt));
        let rf = if t == 2 { ref_for(refs, key, dt) } else { &[][..] };
        let mut tag = 0;
        if t != 0 && !x.is_empty() {
            let m = x.len().min(TRY_ITEMS * w);
            buf.clear();
            buf.resize(m, 0);
            code(t, &x[..m], w, rf, &mut buf);
            if codec::compress(&buf, codec::ZSTD, false)?.len() < codec::compress(&x[..m], codec::ZSTD, false)?.len() {
                tag = t;
            }
        }
        out.push(tag);
        coded |= tag != 0;
        let at = out.len();
        if tag == 0 {
            out.extend_from_slice(x);
        } else {
            out.resize(at + x.len(), 0);
            code(tag, x, w, rf, &mut out[at..]);
        }
        end = r.end;
    }
    out.extend_from_slice(&s[end..]);
    Ok(Some((out, coded)))
}

/// An encoding 5 section back to the plain snapshot, into `out`, which has room for `c.len()` bytes; how many it wrote.
pub fn unsnap5(c: &[u8], refs: &Refs, out: &mut [u8]) -> Result<usize, StepErr> {
    let bad = |e: String| StepErr::Corrupt(format!("step blob: damaged ({e})"));
    let d = parse_snap(c, true).map_err(bad)?;
    let head = 8 + u32le(c, 4).unwrap();
    out[..head].copy_from_slice(&c[..head]);
    let (mut at, mut end) = (head, head);
    for (key, dt, r) in &d.arrays {
        let (x, w, tag) = (&c[r.clone()], dtype_size(dt).unwrap(), c[r.start - 1]);
        if tag != 0 && tag != tag_for(dt) {
            return Err(bad(format!("snapshot section: tag {tag} for a {dt} array")));
        }
        let to = &mut out[at..at + x.len()];
        if tag == 0 {
            to.copy_from_slice(x);
        } else {
            let rf = if tag == 2 { ref_for(refs, key, dt) } else { &[][..] };
            uncode(tag, x, w, rf, to);
        }
        at += x.len();
        end = r.end;
    }
    let n = at + c.len() - end;
    out[at..n].copy_from_slice(&c[end..]);
    Ok(n)
}

/// The layout and body of a step in encoding 5, or None when a section isn't a snapshot or no array is coded (then
/// encoding 5 would only add its tags).
fn to_enc5<'a>(l: &Layout<'a>, raw: &[u8]) -> Result<Option<(Layout<'a>, Vec<u8>)>, StepErr> {
    let sizes: Vec<usize> = l.before.iter().chain(l.after.iter()).chain(l.snaps.iter().flatten().map(|s| &s.1)).copied().collect();
    let total = sizes.iter().chain(l.records.iter()).try_fold(0usize, |t, n| t.checked_add(*n));
    let Some(dl) = total.and_then(|t| raw.len().checked_sub(t)) else { return Ok(None) };
    let mut out = try_vec(raw.len() + 64)?;
    out.extend_from_slice(&raw[..dl]);
    let (none, mut refs) = (Refs::new(), Refs::new());
    let mut new = Vec::with_capacity(sizes.len());
    let (mut off, mut coded) = (dl, false);
    for (i, n) in sizes.iter().enumerate() {
        let s = &raw[off..off + n];
        let after = l.before.is_some() as usize; // the after snapshot's place in `sizes`
        let Some((c, any)) = snap5(s, if l.after.is_some() && i == after { &refs } else { &none })? else { return Ok(None) };
        coded |= any;
        if l.before.is_some() && i == 0 {
            refs = refs_of(Some(s));
        }
        out.extend_from_slice(&c);
        new.push(c.len());
        off += n;
    }
    if !coded {
        return Ok(None);
    }
    out.extend_from_slice(&raw[off..]);
    let mut it = new.into_iter();
    let before = l.before.map(|_| it.next().unwrap());
    let after = l.after.map(|_| it.next().unwrap());
    let snaps = l.snaps.as_ref().map(|v| v.iter().map(|(u, _)| (*u, it.next().unwrap())).collect());
    let l5 = Layout {
        kind: l.kind, seq: l.seq, time: l.time, label: l.label, mode: l.mode, target: l.target, extra: l.extra,
        n_deltas: l.n_deltas, before, after, snaps, records: l.records, quick: l.quick,
    };
    Ok(Some((l5, out)))
}

type Sects = (Vec<u8>, Option<Range>, Option<Range>, Option<Vec<(String, Range)>>, Option<Range>);

/// An encoding 5 body (its deltas end at `dl`) with its snapshot sections decoded: the plain body and its sections.
fn unsnap_body(body: &[u8], dl: usize, before: Option<Range>, after: Option<Range>, snaps: Option<Vec<(String, Range)>>,
               records: Option<Range>) -> Result<Sects, StepErr> {
    let mut p = try_vec(body.len())?;
    p.extend_from_slice(&body[..dl]);
    // each section goes straight into p, reserved above: no third copy of a big snapshot
    let unsnap = |p: &mut Vec<u8>, r: Range, before: Option<Range>| -> Result<Range, StepErr> {
        let at = p.len();
        p.resize(at + r.len(), 0);
        let (done, out) = p.split_at_mut(at);
        let n = unsnap5(&body[r], &refs_of(before.map(|b| &done[b])), out)?;
        p.truncate(at + n);
        Ok(at..at + n)
    };
    let b = before.map(|r| unsnap(&mut p, r, None)).transpose()?;
    let a = after.map(|r| unsnap(&mut p, r, b.clone())).transpose()?;
    let s = match snaps {
        Some(v) => {
            let mut o = Vec::with_capacity(v.len());
            for (uid, r) in v {
                o.push((uid, unsnap(&mut p, r, None)?));
            }
            Some(o)
        }
        None => None,
    };
    let rec = match records {
        Some(r) => {
            let at = p.len();
            p.try_reserve(r.len()).map_err(|_| StepErr::Mem)?;
            p.extend_from_slice(&body[r]);
            Some(at..p.len())
        }
        None => None,
    };
    Ok((p, b, a, s, rec))
}

// ---------------------------------------------------------------------------------- encoding
/// What the header of a step to write says; the caller has the body.
pub struct Layout<'a> {
    pub kind: &'a str,
    pub seq: u64,
    pub time: f64,
    pub label: &'a str,
    pub mode: &'a str,
    pub target: &'a str,
    pub extra: &'a [u8],
    pub n_deltas: usize,
    pub before: Option<usize>,
    pub after: Option<usize>,
    pub snaps: Option<Vec<(&'a str, usize)>>,
    pub records: Option<usize>,
    pub quick: bool,
}

pub fn val(s: String) -> StepErr {
    StepErr::Value(s)
}

pub fn str8(out: &mut Vec<u8>, s: &str) -> Result<(), StepErr> {
    if s.len() > 255 {
        let head: String = s.chars().take(40).collect();
        return Err(val(format!("step field too long: {head:?}")));
    }
    out.push(s.len() as u8);
    out.extend_from_slice(s.as_bytes());
    Ok(())
}

pub fn size32(n: usize) -> Result<[u8; 4], StepErr> {
    u32::try_from(n).map(u32::to_le_bytes).map_err(|_| val("step part larger than 4 GB".into()))
}

/// A step with a body up to this size is written in encodings 5 and 3 (or 4), and the smaller kept: on small arrays
/// the tags and coding can cost more than they save.
pub const BOTH_WAYS: usize = 1 << 18;

/// The whole blob for a body (`raw`, uncompressed): header, codec, checksum. A step with snapshots that is not
/// written quickly, nor stored as it is, goes out in encoding 5 (its snapshot sections coded by `snap5`; the
/// smaller of the two up to BOTH_WAYS), any other in 3 or 4.
pub fn assemble(l: &Layout, raw: Vec<u8>, codec_id: u8, strong: bool) -> Result<Vec<u8>, StepErr> {
    let ver = if l.records.is_some() { 4 } else { 3 };
    if !l.quick && codec_id != codec::NONE && (l.before.is_some() || l.after.is_some() || l.snaps.is_some()) {
        if let Some((l5, raw5)) = to_enc5(l, &raw)? {
            if raw.len() > BOTH_WAYS {
                drop(raw); // a big body: not both copies while it is packed
                return assemble_as(&l5, &raw5, codec_id, strong, ENC5);
            }
            let b5 = assemble_as(&l5, &raw5, codec_id, strong, ENC5)?;
            let b = assemble_as(l, &raw, codec_id, strong, ver)?;
            return Ok(if b5.len() < b.len() { b5 } else { b });
        }
    }
    assemble_as(l, &raw, codec_id, strong, ver)
}

/// Whether the reader takes this step with a payload of `held` bytes: its body's size, and its records (first in
/// `raw`) decoded beside the body, by the reader's own rules.
fn reads_back(l: &Layout, raw: &[u8], held: u64) -> bool {
    let body = raw.len() as u64;
    let (mut off, mut out) = (0, 0u64);
    // an element of s bytes decodes to s + 4: records and body are never over 6 times the body
    codec::fits(body, held)
        && (body * 6 <= MAX_OUT
            || (0..l.n_deltas).all(|_| {
                plan_record(raw, off).is_ok_and(|(p, next)| {
                    off = next;
                    room(&mut out, p.out_len(), body, held).is_ok()
                })
            }))
}

/// assemble in encoding `ver` (3, 4, or 5 when `raw`'s snapshot sections are coded already).
pub fn assemble_as(l: &Layout, raw: &[u8], codec_id: u8, strong: bool, ver: u8) -> Result<Vec<u8>, StepErr> {
    let kind = KINDS.iter().position(|k| *k == l.kind).ok_or_else(|| val(format!("unknown step kind {:?}", l.kind)))?;
    let mut flags = 0u8;
    let mut tail = Vec::new();
    if let Some(n) = l.before {
        flags |= FLAG_BEFORE;
        tail.extend_from_slice(&size32(n)?);
    }
    if let Some(n) = l.after {
        flags |= FLAG_AFTER;
        tail.extend_from_slice(&size32(n)?);
    }
    if let Some(s) = &l.snaps {
        flags |= FLAG_SNAPS;
        let n = u16::try_from(s.len()).map_err(|_| val("too many snapshots".into()))?;
        tail.extend_from_slice(&n.to_le_bytes());
        for (uid, n) in s {
            str8(&mut tail, uid)?;
            tail.extend_from_slice(&size32(*n)?);
        }
    }
    if let Some(n) = l.records {
        flags |= FLAG_RECORDS;
        tail.extend_from_slice(&size32(n)?);
    }
    if l.quick && l.n_deltas > 0 {
        flags |= FLAG_QUICK;
    }
    let mut head = Vec::new();
    head.push(ver);
    head.extend_from_slice(&[kind as u8, flags, 0]);
    head.extend_from_slice(&l.seq.to_le_bytes());
    // the reference writes float(time or 0.0): a zero time of either sign goes out as +0.0 (subnormals
    // keep their bits: whether Python calls them falsy depends on the platform's FTZ/DAZ mode)
    let time = if l.time == 0.0 { 0.0f64 } else { l.time };
    head.extend_from_slice(&time.to_le_bytes());
    head.extend_from_slice(&size32(raw.len())?);
    let lb = &l.label.as_bytes()[..l.label.len().min(65535)];
    head.extend_from_slice(&(lb.len() as u16).to_le_bytes());
    head.extend_from_slice(lb);
    str8(&mut head, l.mode)?;
    str8(&mut head, l.target)?;
    head.extend_from_slice(&size32(l.extra.len())?);
    head.extend_from_slice(l.extra);
    let nd = u16::try_from(l.n_deltas).map_err(|_| val("too many deltas".into()))?;
    head.extend_from_slice(&nd.to_le_bytes());
    head.extend_from_slice(&tail);
    let hl = u16::try_from(head.len()).map_err(|_| val("step header too long".into()))?;
    let mut body = codec::compress(raw, codec_id, strong)?;
    if !reads_back(l, raw, body.len() as u64 - 1) {
        drop(body);
        if !reads_back(l, raw, raw.len() as u64) {
            return Err(val("this step is too big to save: its changes take more than 2 GB".into()));
        }
        body = codec::compress(raw, codec::NONE, false)?; // packed so small that the reader would refuse its size
    }
    let mut hasher = crc32fast::Hasher::new();
    hasher.update(&hl.to_le_bytes());
    hasher.update(&head);
    hasher.update(&body);
    let mut blob = try_vec(10 + head.len() + body.len())?;
    blob.extend_from_slice(MAGIC_V3);
    blob.extend_from_slice(&hasher.finalize().to_le_bytes());
    blob.extend_from_slice(&hl.to_le_bytes());
    blob.extend_from_slice(&head);
    blob.extend_from_slice(&body);
    Ok(blob)
}

/// delta.pack_delta for a decoded record (NORMAL effort: predictors for ADD).
pub fn pack_record(d: &RecRef, predict: bool, out: &mut Vec<u8>) -> Result<(), StepErr> {
    let key = d.key.as_bytes();
    let klen = u16::try_from(key.len()).map_err(|_| val(format!("pack_delta {}: key too long", d.key)))?;
    let flags = d.exists.0 as u8 | (d.exists.1 as u8) << 1 | (d.add as u8) << 2;
    let hdr = |out: &mut Vec<u8>, code: u8, ilen: usize| -> Result<(), StepErr> {
        out.extend_from_slice(b"HE");
        out.extend_from_slice(&[flags, d.isz as u8, d.w as u8, code]);
        out.extend_from_slice(&klen.to_le_bytes());
        out.extend_from_slice(&size32(d.k)?);
        out.extend_from_slice(&size32(ilen)?);
        out.extend_from_slice(key);
        Ok(())
    };
    if d.k == 0 {
        return hdr(out, IDX_GAPS, 0);
    }
    let (code, ib) = pack_index(d.idx, d.k).ok_or_else(|| val(format!("pack_delta {}: indices must be sorted and unique", d.key)))?;
    hdr(out, code, ib.len())?;
    out.extend_from_slice(&ib);
    let at = out.len();
    let n = d.w + d.k * d.isz * d.w;
    out.try_reserve(n).map_err(|_| StepErr::Mem)?;
    out.resize(at + n, 0);
    let (isz, k, w) = (d.isz, d.k, d.w);
    by_size!(isz, pack_vals(d.vals, k, w, predict, &mut out[at..]));
    Ok(())
}

pub fn same_deltas(a: &[DDelta], b: &[DDelta]) -> bool {
    a.len() == b.len()
        && a.iter().zip(b).all(|(x, y)| {
            x.key == y.key && x.exists == y.exists && x.add == y.add && x.isz == y.isz && x.w == y.w && x.k == y.k && x.idx == y.idx && x.vals == y.vals
        })
}

pub static FAULT: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

pub fn sect<'a>(d: &'a Dec, r: &Option<Range>) -> Option<&'a [u8]> {
    r.as_ref().map(|r| &d.body[r.clone()])
}

/// Two decoded steps hold the same data (the extras of an older format are not compared: they
/// are written as compact JSON, not copied).
pub fn same_dec(a: &Dec, b: &Dec) -> bool {
    a.seq == b.seq
        && (a.time.to_bits() == b.time.to_bits() || (a.time == 0.0 && b.time == 0.0))
        && a.kind == b.kind
        && a.label.as_bytes()[..a.label.len().min(65535)] == *b.label.as_bytes()
        && a.mode == b.mode
        && a.target == b.target
        && (a.version == 1 || a.extra == b.extra)
        && same_deltas(&a.deltas, &b.deltas)
        && sect(a, &a.before) == sect(b, &b.before)
        && sect(a, &a.after) == sect(b, &b.after)
        && sect(a, &a.records) == sect(b, &b.records)
        && a.snaps.as_ref().map(|v| v.len()) == b.snaps.as_ref().map(|v| v.len())
        && a.snaps.iter().flatten().zip(b.snaps.iter().flatten()).all(|((u, r), (v, q))| u == v && a.body[r.clone()] == b.body[q.clone()])
}

/// step.recompress: a smaller blob for the same step, or None. Steps from older formats and steps
/// written quickly are re-packed in full; every step gets the strong codec setting. The new blob is
/// read back and must hold exactly the same data.
pub fn recompress_core(b: &[u8]) -> Result<Option<Vec<u8>>, StepErr> {
    let magic = b.get(..4);
    if magic != Some(MAGIC_V3) && magic != Some(MAGIC_V1) {
        return Ok(None);
    }
    if magic == Some(MAGIC_V3) {
        // nothing to gain, told from the header alone (the body is not read); an unknown step is never re-packed
        let h = match parse_head(b) {
            Err(StepErr::Unknown(_)) => return Ok(None),
            h => h?,
        };
        let id = *h.payload.first().ok_or_else(|| StepErr::Corrupt("step blob: empty body".into()))?;
        if codec::is_strong(id) && !h.quick {
            return Ok(None);
        }
    }
    reencode(b, None, true)
}

/// #175 phase 3: a strong step of encoding 3 or 4 that holds snapshots, not written quickly (what the packer left
/// before encoding 5), told from its header alone. `recompress_core` leaves such a step; a save re-packs it.
pub fn old_strong(b: &[u8]) -> bool {
    if b.get(..4) != Some(MAGIC_V3) {
        return false;
    }
    match parse_head(b) {
        Ok(h) => h.ver < ENC5 && !h.quick && (h.before.is_some() || h.after.is_some() || h.snaps.is_some())
            && h.payload.first().is_some_and(|id| codec::is_strong(*id)),
        Err(_) => false,
    }
}

/// #175 phase 3: an `old_strong` step re-packed (encoding 5 where it codes smaller, the strong codec setting,
/// read back and compared as `recompress_core`), or None: any other step, or nothing gained.
pub fn repack_core(b: &[u8]) -> Result<Option<Vec<u8>>, StepErr> {
    if !old_strong(b) {
        return Ok(None);
    }
    reencode(b, None, true)
}

/// #175 phase 4: what a save before #175 wrote for the newest raw steps, told from the header alone: a step written
/// quickly (delta values as they are), or one of encoding 3 or 4 that holds snapshots with a codec setting neither
/// strong nor none (a save writes those in encoding 5 today).
pub fn old_quick(b: &[u8]) -> bool {
    if b.get(..4) != Some(MAGIC_V3) {
        return false;
    }
    match parse_head(b) {
        Ok(h) => h.quick || (h.ver < ENC5 && (h.before.is_some() || h.after.is_some() || h.snaps.is_some())
            && h.payload.first().is_some_and(|id| !codec::is_strong(*id) && *id != codec::NONE)),
        Err(_) => false,
    }
}

/// #175 phase 4: an `old_quick` step written again as a save writes a raw step today (`codec_id` at its normal
/// setting, not quick: encoding 5 where it codes smaller), read back and compared as `recompress_core`; or None:
/// any other step, or nothing gained.
pub fn refresh_core(b: &[u8], codec_id: u8) -> Result<Option<Vec<u8>>, StepErr> {
    if !old_quick(b) || codec_id == codec::NONE {
        return Ok(None);
    }
    reencode(b, Some(codec_id), false)
}

fn reencode(b: &[u8], codec_id: Option<u8>, strong: bool) -> Result<Option<Vec<u8>>, StepErr> {
    let d = decode(b)?;
    let codec_id = codec_id.unwrap_or_else(|| {
        if d.version == 3 { codec::id_of(codec::name_of(d.codec)).unwrap_or(codec::ZLIB) } else { codec::ZSTD }
    });
    let mut raw = try_vec(d.body.len() + 64)?;
    for x in &d.deltas {
        pack_record(&x.as_ref(), x.add, &mut raw)?;
    }
    let before = d.before.as_ref().map(|r| r.len());
    let after = d.after.as_ref().map(|r| r.len());
    let records = d.records.as_ref().map(|r| r.len());
    for r in d.before.iter().chain(d.after.iter()).chain(d.snaps.iter().flatten().map(|(_, r)| r)).chain(d.records.iter()) {
        raw.extend_from_slice(&d.body[r.clone()]);
    }
    let snaps = d.snaps.as_ref().map(|v| v.iter().map(|(u, r)| (u.as_str(), r.len())).collect::<Vec<_>>());
    let l = Layout {
        kind: &d.kind, seq: d.seq, time: d.time, label: &d.label, mode: &d.mode, target: &d.target, extra: &d.extra,
        n_deltas: d.deltas.len(), before, after, snaps, records, quick: false,
    };
    let new = assemble(&l, raw, codec_id, strong)?;
    if new.len() >= b.len() {
        return Ok(None);
    }
    let mut back = decode_v3(&new)?;
    if FAULT.load(std::sync::atomic::Ordering::Relaxed) {
        back.seq ^= 1; // tests: the read-back check must notice a step that came back different
    }
    if !same_dec(&d, &back) {
        return Ok(None);
    }
    Ok(Some(new))
}

#[cfg(test)]
mod enc5_tests {
    use super::*;

    fn snap(arrays: &[(&str, &str, Vec<u8>)]) -> Vec<u8> {
        let js: Vec<serde_json::Value> =
            arrays.iter().map(|(k, d, b)| serde_json::json!([k, d, b.len() / dtype_size(d).unwrap()])).collect();
        let head = serde_json::to_vec(&serde_json::json!({"counts": {"verts": 3}, "arrays": js})).unwrap();
        let mut out = SNAP_MAGIC.to_vec();
        out.extend_from_slice(&(head.len() as u32).to_le_bytes());
        out.extend_from_slice(&head);
        arrays.iter().for_each(|a| out.extend_from_slice(&a.2));
        out
    }
    fn f32s(v: impl Iterator<Item = f32>) -> Vec<u8> {
        v.flat_map(|x| x.to_le_bytes()).collect()
    }
    fn i32s(v: impl Iterator<Item = i32>) -> Vec<u8> {
        v.flat_map(|x| x.to_le_bytes()).collect()
    }
    fn noise(n: usize, seed: u64) -> Vec<u8> {
        let mut x = seed;
        (0..n)
            .map(|_| {
                x = x.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
                (x >> 33) as u8
            })
            .collect()
    }
    fn grid(n: usize, lift: f32) -> Vec<u8> {
        snap(&[
            ("P", "<f4", f32s((0..n * 3).map(|i| (i / 3) as f32 * 0.01 + if i % 97 == 0 { lift } else { 0.0 }))),
            ("E", "<i4", i32s((0..n * 2).map(|i| (i / 2 + i % 2) as i32))),
            ("S", "|b1", vec![1u8; n]),
            ("D", "<f8", (0..n).flat_map(|i| (i as f64 * 0.5).to_le_bytes()).collect()),
            ("U", "<u8", (0..n as u64).flat_map(|i| (i * 3 + (1 << 40)).to_le_bytes()).collect()),
        ])
    }
    /// A TOPO step of these sections (and data records); `quick` writes encoding 3 or 4.
    fn step(b: Option<&[u8]>, a: Option<&[u8]>, s: Option<&[u8]>, rec: Option<&[u8]>, quick: bool) -> Vec<u8> {
        let mut raw = Vec::new();
        [b, a, s, rec].iter().flatten().for_each(|x| raw.extend_from_slice(x));
        let l = Layout {
            kind: "TOPO", seq: 7, time: 1.5, label: "Extrude", mode: "EDIT", target: "o", extra: b"", n_deltas: 0,
            before: b.map(|x| x.len()), after: a.map(|x| x.len()), snaps: s.map(|x| vec![("u1", x.len())]),
            records: rec.map(|x| x.len()), quick,
        };
        assemble(&l, raw, codec::ZSTD, false).ok().unwrap()
    }
    fn sections(d: &Dec) -> Vec<Option<Vec<u8>>> {
        let mut v = vec![sect(d, &d.before).map(|x| x.to_vec()), sect(d, &d.after).map(|x| x.to_vec())];
        v.extend(d.snaps.iter().flatten().map(|(_, r)| Some(d.body[r.clone()].to_vec())));
        v.push(sect(d, &d.records).map(|x| x.to_vec()));
        v
    }
    fn reseal(b: &mut [u8]) {
        let c = crc32fast::hash(&b[8..]);
        b[4..8].copy_from_slice(&c.to_le_bytes());
    }

    #[test]
    fn round_trip_and_smaller() {
        let (b, a, s) = (grid(5000, 0.0), grid(5100, 0.25), grid(300, 1.0));
        let rec = br#"[["DATA","o",[["x",1,2]]]]"#;
        let all = (Some(&b[..]), Some(&a[..]), Some(&s[..]), Some(&rec[..]));
        for (bb, aa, ss, rr) in [all, (None, Some(&a[..]), None, None), (Some(&b[..]), None, None, None), (None, None, Some(&s[..]), None)] {
            let (e5, e3) = (step(bb, aa, ss, rr, false), step(bb, aa, ss, rr, true));
            assert_eq!((e5[10], e3[10]), (5, if rr.is_some() { 4 } else { 3 }));
            assert_eq!(encoding(&e5).ok(), Some(5));
            let (d5, d3) = (decode(&e5).ok().unwrap(), decode(&e3).ok().unwrap());
            let mut want = vec![bb.map(|x| x.to_vec()), aa.map(|x| x.to_vec())];
            want.extend(ss.map(|x| Some(x.to_vec())));
            want.push(rr.map(|x| x.to_vec()));
            assert_eq!(sections(&d5), want);
            assert!(same_dec(&d5, &d3));
            assert!(e5.len() < e3.len(), "{} {}", e5.len(), e3.len());
        }
    }

    #[test]
    fn noise_keeps_its_arrays_plain() {
        let b = snap(&[("P", "<f4", noise(40000, 1)), ("E", "<i4", noise(40000, 2)), ("Q", "<i8", noise(800, 3))]);
        let a = snap(&[("P", "<f4", noise(40000, 4)), ("E", "<i4", noise(4000, 5))]);
        let (e5, e3) = (step(Some(&b), Some(&a), None, None, false), step(Some(&b), Some(&a), None, None, true));
        assert_eq!(sections(&decode(&e5).ok().unwrap()), sections(&decode(&e3).ok().unwrap()));
        assert_eq!(e5, e3, "nothing coded: encoding 3 as it was");
        let a = snap(&[("P", "<f4", noise(40000, 4)), ("E", "<i4", i32s(0..10000))]); // one array coded
        let (e5, e3) = (step(Some(&b), Some(&a), None, None, false), step(Some(&b), Some(&a), None, None, true));
        assert_eq!((e5[10], sections(&decode(&e5).ok().unwrap())), (5, sections(&decode(&e3).ok().unwrap())));
    }

    #[test]
    fn coding_wraps_and_undoes_exactly() {
        let x: Vec<u8> = [i32::MIN, i32::MAX, -1, 0, 7, i32::MIN].iter().flat_map(|v| v.to_le_bytes()).collect();
        let y: Vec<u8> = [u64::MAX, 0, 1 << 63, 5].iter().flat_map(|v| v.to_le_bytes()).collect();
        for (v, w) in [(&x, 4), (&y, 8)] {
            for (tag, r) in [(1u8, vec![]), (2, noise(w, 9)), (2, noise(v.len() + 16, 9)), (2, vec![])] {
                let (mut c, mut back) = (vec![0u8; v.len()], vec![0u8; v.len()]);
                code(tag, v, w, &r, &mut c);
                uncode(tag, &c, w, &r, &mut back);
                assert_eq!(&back, v, "tag {tag} w {w}");
            }
        }
    }

    #[test]
    fn recompress_writes_encoding_5() {
        let (b, a) = (grid(3000, 0.0), grid(3000, 0.5));
        let q = step(Some(&b), Some(&a), None, None, true);
        let n = recompress_core(&q).ok().unwrap().unwrap();
        assert_eq!(n[10], 5);
        assert!(recompress_core(&n).ok().unwrap().is_none());
        assert_eq!(sections(&decode(&n).ok().unwrap()), sections(&decode(&q).ok().unwrap()));
    }

    /// #175 phase 3: a strong encoding 3 step with snapshots (the packer's before encoding 5) is re-packed into
    /// encoding 5 with the same sections; every other step is left to `recompress_core`.
    #[test]
    fn repack_rewrites_old_strong_snapshot_steps_only() {
        let (b, a) = (grid(3000, 0.0), grid(3000, 0.5));
        let mut raw = b.clone();
        raw.extend_from_slice(&a);
        let l = Layout {
            kind: "TOPO", seq: 7, time: 1.5, label: "Extrude", mode: "EDIT", target: "o", extra: b"", n_deltas: 0,
            before: Some(b.len()), after: Some(a.len()), snaps: None, records: None, quick: false,
        };
        let old = assemble_as(&l, &raw, codec::ZSTD, true, 3).ok().unwrap();
        assert!(old_strong(&old) && recompress_core(&old).ok().unwrap().is_none());
        let n = repack_core(&old).ok().unwrap().unwrap();
        assert_eq!(n[10], ENC5);
        assert!(n.len() < old.len() && !old_strong(&n));
        assert_eq!(sections(&decode(&n).ok().unwrap()), sections(&decode(&old).ok().unwrap()));
        let q = step(Some(&b), Some(&a), None, None, true);
        assert!(!old_strong(&q) && repack_core(&q).ok().unwrap().is_none());
        assert!(repack_core(&n).ok().unwrap().is_none());
    }

    /// #175 phase 4: a quick encoding 3 step with snapshots (a raw step a save wrote before #175) is written again
    /// at the normal setting in encoding 5 with the same sections; strong and encoding 5 steps are left as they are.
    #[test]
    fn refresh_rewrites_old_quick_snapshot_steps_only() {
        let (b, a) = (grid(3000, 0.0), grid(3000, 0.5));
        let q = step(Some(&b), Some(&a), None, None, true);
        assert_eq!(q[10], 3);
        assert!(old_quick(&q) && !old_strong(&q));
        let n = refresh_core(&q, codec::ZSTD).ok().unwrap().unwrap();
        assert_eq!(n[10], ENC5);
        assert!(n.len() < q.len() && !old_quick(&n) && !old_strong(&n));
        assert_eq!(sections(&decode(&n).ok().unwrap()), sections(&decode(&q).ok().unwrap()));
        assert_eq!(n, step(Some(&b), Some(&a), None, None, false));      // what a save writes for it today
        assert!(refresh_core(&n, codec::ZSTD).ok().unwrap().is_none());
        assert!(refresh_core(&q, codec::NONE).ok().unwrap().is_none());
        let mut raw = b.clone();
        raw.extend_from_slice(&a);
        let l = Layout {
            kind: "TOPO", seq: 7, time: 1.5, label: "Extrude", mode: "EDIT", target: "o", extra: b"", n_deltas: 0,
            before: Some(b.len()), after: Some(a.len()), snaps: None, records: None, quick: false,
        };
        let strong = assemble_as(&l, &raw, codec::ZSTD, true, 3).ok().unwrap();
        assert!(!old_quick(&strong) && refresh_core(&strong, codec::ZSTD).ok().unwrap().is_none());
    }

    /// An encoding 5 blob around a coded section made by hand, as the before snapshot or the one extra snapshot.
    fn crafted(c: &[u8], snaps: bool) -> Vec<u8> {
        let l = Layout {
            kind: "TOPO", seq: 1, time: 0.0, label: "", mode: "", target: "", extra: b"", n_deltas: 0,
            before: (!snaps).then_some(c.len()), after: None, snaps: snaps.then(|| vec![("u", c.len())]), records: None,
            quick: false,
        };
        assemble_as(&l, c, codec::ZSTD, false, ENC5).ok().unwrap()
    }

    #[test]
    fn hostile_sections() {
        let b = grid(2000, 0.0);
        let c = snap5(&b, &Refs::new()).ok().unwrap().unwrap().0;
        assert!(decode(&crafted(&c, false)).is_ok() && decode(&crafted(&c, true)).is_ok());
        let tags: Vec<usize> = parse_snap(&c, true).ok().unwrap().arrays.iter().map(|a| a.2.start - 1).collect();
        assert_eq!(tags.iter().map(|&t| c[t]).collect::<Vec<_>>(), [2, 1, 0, 2, 1]); // P, E coded; S bool; D, U coded
        for (at, v) in [(tags[0], 7u8), (tags[0], 1), (tags[1], 2), (tags[2], 1), (tags[4], 2)] {
            let mut x = c.clone();
            x[at] = v;
            assert!(matches!(decode(&crafted(&x, false)), Err(StepErr::Corrupt(_))), "tag {v} at {at}");
        }
        for cut in [1, 2, 8, c.len() - 1] {
            assert!(matches!(decode(&crafted(&c[..cut], false)), Err(StepErr::Corrupt(_))), "cut {cut}");
        }
        // encoding 5 without a snapshot is damage; a coded body flipped anywhere decodes or is refused, never panics
        let l = Layout { kind: "DELTA", seq: 1, time: 0.0, label: "", mode: "", target: "", extra: b"", n_deltas: 0,
                         before: None, after: None, snaps: None, records: None, quick: false };
        assert!(matches!(decode(&assemble_as(&l, b"", codec::ZSTD, false, ENC5).ok().unwrap()), Err(StepErr::Corrupt(_))));
        let blob = step(Some(&b), Some(&grid(2100, 0.5)), Some(&grid(50, 0.0)), Some(b"[]"), false);
        for i in 0..3000u64 {
            let mut x = if i % 2 == 0 { c.clone() } else { blob.clone() };
            let r = noise(4, i + 11);
            let at = u32::from_le_bytes([r[0], r[1], r[2], 0]) as usize % x.len();
            x[at] ^= 1 << (r[3] % 8);
            if i % 2 == 0 {
                let _ = decode(&crafted(&x, i % 4 == 0));
            } else {
                reseal(&mut x);
                let _ = decode(&x);
            }
        }
        let mut x = blob.clone();
        x[10] = 6;
        reseal(&mut x);
        assert!(matches!(decode(&x), Err(StepErr::Unknown(6))));
    }

    #[test]
    fn records_and_body_have_one_limit() {
        let mib = 1u64 << 20;
        let fits = |records: &[u64], body: u64, held: u64| {
            let mut out = 0;
            records.iter().all(|&n| room(&mut out, n, body, held).is_ok())
        };
        assert!(fits(&[1600 * mib], 400 * mib, 1000)); // a small blob: MAX_OUT for both together
        assert!(!fits(&[1700 * mib], 400 * mib, 1000));
        assert!(!fits(&[1000 * mib, 1000 * mib], 400 * mib, 1000)); // summed over the records
        assert!(fits(&[1700 * mib], 1000 * mib, 100 * mib)); // a big step is big in its blob too
        assert!(!fits(&[MAX_OUT + 1], 0, 100 * mib)); // the records' own limit stays
    }

    /// Over 1 GiB of body, once packed to almost nothing and once stored as is. Needs about 5 GiB of memory:
    /// cargo test -p hindsight_core --release over_a_gib -- --ignored
    #[test]
    #[ignore = "needs about 5 GiB of memory"]
    fn a_step_over_a_gib_reads_back() {
        for codec_id in [codec::ZSTD, codec::NONE] {
            let raw = vec![7u8; (1 << 30) + 4096];
            let l = Layout {
                kind: "TOPO", seq: 7, time: 1.5, label: "Join", mode: "EDIT", target: "o", extra: b"", n_deltas: 0,
                before: None, after: None, snaps: None, records: Some(raw.len()), quick: false,
            };
            let b = assemble_as(&l, &raw, codec_id, false, 4).ok().unwrap();
            let n = raw.len();
            drop(raw);
            let d = decode(&b).unwrap_or_else(|_| panic!("codec {codec_id}: the step just written is refused"));
            let r = sect(&d, &d.records).unwrap();
            assert!(r.len() == n && r.iter().all(|&x| x == 7));
        }
    }

    /// Two big snapshots written and read; its peak memory is measured from outside (dev only).
    #[test]
    #[ignore = "needs about 3 GiB of memory"]
    fn two_big_snapshots_read_back() {
        let (b, a) = (grid(4_000_000, 0.0), grid(4_000_000, 0.25));
        println!("body {} MiB", (b.len() + a.len()) >> 20);
        let blob = step(Some(&b), Some(&a), None, None, false);
        let d = decode(&blob).ok().unwrap();
        assert!(sect(&d, &d.before) == Some(&b[..]) && sect(&d, &d.after) == Some(&a[..]));
    }

    /// One record of `k` changed elements, all by the same value.
    fn flat_record(k: usize, isz: usize, w: usize) -> Vec<u8> {
        let idx: Vec<u8> = (0..k as u32).flat_map(u32::to_le_bytes).collect();
        let vals = vec![0u8; k * isz * w];
        let mut raw = Vec::new();
        pack_record(&RecRef { key: "co", exists: (true, true), add: false, isz, w, k, idx: &idx, vals: &vals }, false, &mut raw).ok().unwrap();
        raw
    }
    fn delta_layout<'a>() -> Layout<'a> {
        Layout {
            kind: "DELTA", seq: 7, time: 1.5, label: "Draw", mode: "SCULPT", target: "o", extra: b"", n_deltas: 1,
            before: None, after: None, snaps: None, records: None, quick: false,
        }
    }

    /// Records and body over MAX_OUT together, packed to almost nothing. Needs about 4 GiB of memory.
    #[test]
    #[ignore = "needs about 4 GiB of memory"]
    fn big_records_that_pack_small_read_back() {
        let k = 78_000_000;
        let raw = flat_record(k, 4, 3);
        let b = assemble_as(&delta_layout(), &raw, codec::ZSTD, false, 3).ok().unwrap();
        drop(raw);
        let d = decode(&b).unwrap_or_else(|_| panic!("the step just written is refused"));
        let r = &d.deltas[0];
        assert!(r.k == k && r.vals.len() == k * 12 && r.vals.iter().all(|&x| x == 0));
        assert!(r.idx.chunks_exact(4).enumerate().all(|(i, x)| x == (i as u32).to_le_bytes()));
    }

    /// Records over MAX_OUT: the reader refuses them however they are stored, so the writer says so instead.
    #[test]
    #[ignore = "needs about 3 GiB of memory"]
    fn a_step_the_reader_refuses_is_not_written() {
        let raw = flat_record(432_000_000, 1, 1);
        for codec_id in [codec::ZSTD, codec::NONE] {
            match assemble_as(&delta_layout(), &raw, codec_id, false, 3) {
                Err(StepErr::Value(e)) => assert!(e.contains("too big"), "{e}"),
                Err(_) => panic!("another error"),
                Ok(_) => panic!("codec {codec_id}: written, and the reader refuses it"),
            }
        }
    }
}
