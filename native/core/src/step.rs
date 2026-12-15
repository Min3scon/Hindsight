//! The step container: the twin of hindsight/core/step.py (now in tests/reference).
//!
//! Step blob, formats 3 and 4:
//!   b"HSS3" | u32 CRC-32 of everything after this field | u16 header length | header | body
//!   header = <BBBBQdI> version (3, or 4 with data records), kind, flags (1 before, 2 after, 4 snaps,
//!   8 written quickly, 16 data records), reserved, seq, time, raw body length; then label (u16 length
//!   + utf-8), mode and target (u8 length + utf-8), extra (u32 length + JSON), deltas (u16 count),
//!   then the sizes the flags announce (before, after, snaps, records).
//!   body = codec blob of: packed deltas, before, after and extra snapshot blobs, data records JSON.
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

pub fn decode_plan(p: &Plan<'_>) -> Result<DDelta, DErr> {
    let (k, isz, w) = (p.k, p.isz, p.w);
    let mut d = DDelta { key: p.key.clone(), exists: p.exists, add: p.add, isz, w, k, idx: Vec::new(), vals: Vec::new() };
    if k == 0 {
        return Ok(d);
    }
    let nvals = (k as u128 * isz as u128 * w as u128).min(u64::MAX as u128) as u64;
    if (k as u64 * 4).saturating_add(nvals) > MAX_OUT {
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
        if n > 4 {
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
    if !matches!(ver, 3 | 4) || kind as usize >= KINDS.len() || flags & !31 != 0 || (ver == 4) != (flags & FLAG_RECORDS != 0) {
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
        kind, seq, time, raw, label, mode, target, extra, n_deltas,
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

pub fn decode_v3(b: &[u8]) -> Result<Dec, StepErr> {
    let h = parse_head(b)?;
    let body = codec::decompress(h.payload, Some(h.raw as u64))?;
    let mut off = 0usize;
    let mut deltas = Vec::new();
    let mut out_bytes = 0u64;
    for _ in 0..h.n_deltas {
        let (p, next) = plan_record(&body, off).map_err(|e| StepErr::Corrupt(format!("step blob: damaged ({e})")))?;
        let d = decode_plan(&p).map_err(in_step)?;
        out_bytes += (d.idx.len() + d.vals.len()) as u64;
        if out_bytes > MAX_OUT {
            return corrupt("step blob: damaged (delta: implausible size)");
        }
        deltas.push(d);
        off = next;
    }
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
        let d = decode_plan(&p).map_err(in_step)?;
        out_bytes += (d.idx.len() + d.vals.len()) as u64;
        if out_bytes > MAX_OUT {
            return corrupt("step blob: damaged (delta: implausible size)");
        }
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
pub const ENCODINGS: [u8; 3] = [1, 3, 4];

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

/// The whole blob for a body (`raw`, uncompressed): header, codec, checksum.
pub fn assemble(l: &Layout, raw: &[u8], codec_id: u8, strong: bool) -> Result<Vec<u8>, StepErr> {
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
    head.push(if l.records.is_some() { 4 } else { 3 });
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
    let body = codec::compress(raw, codec_id, strong)?;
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
    let d = decode(b)?;
    let codec_id = if d.version == 3 { codec::id_of(codec::name_of(d.codec)).unwrap_or(codec::ZLIB) } else { codec::ZSTD };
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
    let new = assemble(&l, &raw, codec_id, true)?;
    drop(raw);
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
