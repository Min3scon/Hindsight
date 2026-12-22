//! H.264 Main profile, CAVLC, 4x4 transform, no deblocking. Host-neutral: takes I420 planes and a changed-block list.
use crate::cavlc::{block, Bits, Tables};
use std::arch::x86_64::*;
use std::sync::atomic::{AtomicUsize, Ordering::*};
use std::sync::Mutex;

pub const W: usize = 3840;
pub const H: usize = 2160;
pub const MW: usize = W / 16;
pub const MH: usize = H / 16;
pub const YS: usize = W * H;
pub const FS: usize = YS * 3 / 2;

/// Motion in quarter pixels.
#[derive(Clone, Copy, PartialEq, Default, Debug)]
pub struct Mv { pub x: i16, pub y: i16 }

const V: [[i16; 3]; 6] = [[10, 16, 13], [11, 18, 14], [13, 20, 16], [14, 23, 18], [16, 25, 20], [18, 29, 23]];
const MF: [[u32; 3]; 6] = [[13107, 5243, 8066], [11916, 4660, 7490], [10082, 4194, 6554], [9362, 3647, 5825], [8192, 3355, 5243], [7282, 2893, 4559]];
const QPC: [u8; 22] = [29, 30, 31, 32, 32, 33, 34, 34, 35, 35, 36, 36, 37, 37, 37, 38, 38, 38, 39, 39, 39, 39];
const CBP_INTER: [u8; 48] = [0,16,1,2,4,8,32,3,5,10,12,15,47,7,11,13,14,6,9,31,35,37,42,44,33,34,36,40,39,43,45,46,17,18,20,24,19,21,26,28,23,27,29,30,22,25,38,41];
const BLK: [(usize, usize); 16] = [(0,0),(1,0),(0,1),(1,1),(2,0),(3,0),(2,1),(3,1),(0,2),(1,2),(0,3),(1,3),(2,2),(3,2),(2,3),(3,3)];
// scan order -> (horizontal, vertical) frequency
const ZZ: [(u8, u8); 16] = [(0,0),(1,0),(0,1),(0,2),(1,1),(2,0),(3,0),(2,1),(1,2),(0,3),(1,3),(2,2),(3,1),(3,2),(2,3),(3,3)];

#[derive(Clone, Copy)]
struct Quant { qp: i32, mf: [__m256i; 2], v: [__m256i; 2], bias: [[__m256i; 2]; 2], mf0: i64, v0: i32 }
impl Quant {
    fn new(qp: i32) -> Self {
        let (m, s) = ((qp % 6) as usize, qp / 6);
        let lanes = |f: &dyn Fn(usize) -> i16, u: usize| unsafe {
            let a: [i16; 16] = std::array::from_fn(|i| f(match (u, i % 2) { (0, 0) => 0, (1, 1) => 1, _ => 2 }));
            _mm256_loadu_si256(a.as_ptr() as _)
        };
        let mf = |k: usize| ((MF[m][k] * 2) >> s) as i16;
        // rounding of 1/6 of a step for inter blocks, 1/3 for intra
        let bias = |k: usize, d: u32| ((1u32 << (15 + s)) / d / MF[m][k]) as i16;
        Quant { qp, mf: [0, 1].map(|u| lanes(&mf, u)), v: [0, 1].map(|u| lanes(&|k| V[m][k] << s, u)),
            bias: [6, 3].map(|d| [0, 1].map(|u| lanes(&|k| bias(k, d), u))), mf0: MF[m][0] as i64, v0: V[m][0] as i32 * 16 }
    }
    #[inline(always)]
    fn dc(&self, x: i32, intra: bool) -> i16 {
        let qb = 15 + self.qp / 6;
        let l = ((x.unsigned_abs() as i64 * self.mf0 + 2 * ((1i64 << qb) / if intra { 3 } else { 6 })) >> (qb + 1)) as i16;
        if x < 0 { -l } else { l }
    }
}

type R4 = [__m256i; 4];
#[inline(always)]
unsafe fn transpose(r: R4) -> R4 {
    let (a, b) = (_mm256_unpacklo_epi16(r[0], r[1]), _mm256_unpackhi_epi16(r[0], r[1]));
    let (c, d) = (_mm256_unpacklo_epi16(r[2], r[3]), _mm256_unpackhi_epi16(r[2], r[3]));
    let (e, f) = (_mm256_unpacklo_epi32(a, c), _mm256_unpackhi_epi32(a, c));
    let (g, h) = (_mm256_unpacklo_epi32(b, d), _mm256_unpackhi_epi32(b, d));
    [_mm256_unpacklo_epi64(e, g), _mm256_unpackhi_epi64(e, g), _mm256_unpacklo_epi64(f, h), _mm256_unpackhi_epi64(f, h)]
}
#[inline(always)]
unsafe fn fwd1(r: R4) -> R4 {
    let (s, d) = (_mm256_add_epi16(r[0], r[3]), _mm256_sub_epi16(r[0], r[3]));
    let (t, e) = (_mm256_add_epi16(r[1], r[2]), _mm256_sub_epi16(r[1], r[2]));
    [_mm256_add_epi16(s, t), _mm256_add_epi16(_mm256_add_epi16(d, d), e), _mm256_sub_epi16(s, t), _mm256_sub_epi16(d, _mm256_add_epi16(e, e))]
}
#[inline(always)]
unsafe fn inv1(r: R4) -> R4 {
    let (a, b) = (_mm256_add_epi16(r[0], r[2]), _mm256_sub_epi16(r[0], r[2]));
    let c = _mm256_sub_epi16(_mm256_srai_epi16::<1>(r[1]), r[3]);
    let d = _mm256_add_epi16(r[1], _mm256_srai_epi16::<1>(r[3]));
    [_mm256_add_epi16(a, d), _mm256_add_epi16(b, c), _mm256_sub_epi16(b, c), _mm256_sub_epi16(a, d)]
}

/// Where the 16 pixels of a transform row live: one luma row, or a Cb row beside a Cr row.
#[derive(Clone, Copy)]
enum Px { Luma, Chroma }
#[inline(always)]
unsafe fn load(p: *const u8, k: Px) -> __m256i {
    _mm256_cvtepu8_epi16(match k { Px::Luma => _mm_loadu_si128(p as _), Px::Chroma => _mm_unpacklo_epi64(_mm_loadl_epi64(p as _), _mm_loadl_epi64(p.add(YS / 4) as _)) })
}
#[inline(always)]
unsafe fn store(p: *mut u8, v: __m256i, k: Px) {
    let b = _mm256_castsi256_si128(_mm256_permute4x64_epi64::<0b1000>(_mm256_packus_epi16(v, v)));
    match k { Px::Luma => _mm_storeu_si128(p as _, b), Px::Chroma => { _mm_storel_epi64(p as _, b); _mm_storel_epi64(p.add(YS / 4) as _, _mm_unpackhi_epi64(b, b)) } }
}
/// Source minus prediction, transformed. Register u holds horizontal frequency u of four blocks side by side.
#[inline(always)]
unsafe fn fwd(s: *const u8, r: *const u8, st: usize, k: Px) -> R4 {
    let d = |i: usize| _mm256_sub_epi16(load(s.add(i * st), k), load(r.add(i * st), k));
    fwd1(transpose(fwd1([d(0), d(1), d(2), d(3)])))
}
#[inline(always)]
unsafe fn quant(c: R4, q: &Quant, intra: bool, out: *mut i16) -> [u32; 4] {
    let mut l = c;
    for u in 0..4 {
        let a = _mm256_adds_epu16(_mm256_abs_epi16(c[u]), q.bias[intra as usize][u & 1]);
        l[u] = _mm256_sign_epi16(_mm256_mulhi_epu16(a, q.mf[u & 1]), c[u]);
        _mm256_store_si256(out.add(u * 16) as _, l[u]);
    }
    let all = _mm256_or_si256(_mm256_or_si256(l[0], l[1]), _mm256_or_si256(l[2], l[3]));
    if _mm256_testz_si256(all, all) != 0 { return [0; 4]; }
    let p = _mm256_shuffle_epi32::<0b11011000>(_mm256_packs_epi16(l[0], l[1]));
    let r = _mm256_shuffle_epi32::<0b11011000>(_mm256_packs_epi16(l[2], l[3]));
    // byte u*4+v of each block -> scan order
    let z = _mm256_broadcastsi128_si256(_mm_setr_epi8(0, 4, 1, 2, 5, 8, 12, 9, 6, 3, 7, 10, 13, 14, 11, 15));
    let nz = |x| !(_mm256_movemask_epi8(_mm256_cmpeq_epi8(_mm256_shuffle_epi8(x, z), _mm256_setzero_si256())) as u32);
    let (a, b) = (nz(_mm256_unpacklo_epi64(p, r)), nz(_mm256_unpackhi_epi64(p, r)));
    [a & 0xffff, b & 0xffff, a >> 16, b >> 16]
}
/// Levels back to pixels, added to the prediction in place. `dc` replaces the first coefficient of each block.
#[inline(always)]
unsafe fn recon(l: *const i16, q: &Quant, dc: Option<[i16; 4]>, r: *mut u8, st: usize, k: Px) {
    let mut c: R4 = std::array::from_fn(|u| _mm256_mullo_epi16(_mm256_load_si256(l.add(u * 16) as _), q.v[u & 1]));
    if let Some(d) = dc {
        c[0] = _mm256_blend_epi16::<0b00010001>(c[0], _mm256_setr_epi64x(d[0] as u16 as i64, d[1] as u16 as i64, d[2] as u16 as i64, d[3] as u16 as i64));
    }
    let c = inv1(transpose(inv1(c)));
    for i in 0..4 {
        let x = _mm256_srai_epi16::<6>(_mm256_add_epi16(c[i], _mm256_set1_epi16(32)));
        store(r.add(i * st), _mm256_add_epi16(load(r.add(i * st), k), x), k);
    }
}

#[repr(align(32))]
struct Coef { y: [i16; 256], c: [i16; 128] }
struct Mb { cbp: u32, my: [[u32; 4]; 4], mc: [[u32; 4]; 2], ydc: [i16; 16], cdc: [[i16; 4]; 2] }

pub struct Strip { row0: usize, rows: usize, nnz: Vec<[u8; 24]>, mv: Vec<(Mv, bool)>, touched: Vec<usize>, pub bytes: Vec<u8>, pub ends: Vec<usize>, rbsp: Vec<u8> }

pub struct Tab { t: Tables, off: [u8; 17], dcoff: [u8; 16], cbp: [u8; 48], qy: Quant, qc: Quant }

fn had4(m: &mut [i32; 16]) {
    for (s, t) in [(1, 4), (4, 1)] { for i in 0..4 {
        let [a, b, c, d] = [0, 1, 2, 3].map(|k| m[i * t + k * s]);
        for (k, v) in [a + b + c + d, a + b - c - d, a - b - c + d, a - b + c - d].into_iter().enumerate() { m[i * t + k * s] = v; }
    } }
}

#[derive(Clone, Copy)]
pub struct P(pub *mut u8);
unsafe impl Send for P {}
unsafe impl Sync for P {}

pub struct Enc { pub rec: [Vec<u8>; 2], pub cur: usize, pub n: usize, pub rows: usize, pub tab: Tab, pub qp: i32 }

/// What changed since the frame before.
pub enum Change<'a> { Key, Blocks(&'a [u32]), Moved(&'a [Mv]) }

fn slice_head(b: &mut Bits, tab: &Tab, first: usize, n: usize, key: bool) {
    b.ue(first as u32);
    b.ue(if key { 7 } else { 5 });
    b.ue(0);
    b.put((n & 15) as u32, 4);
    if key { b.ue(0); b.put(0, 2); } else { b.put(0, 3); }
    b.se(tab.qy.qp - 26);
    b.ue(1); // no deblocking
}
fn nal(head: u8, rbsp: &[u8], out: &mut Vec<u8>) {
    out.extend_from_slice(&[0, 0, 0, 1, head]);
    // 00 00 0x must not appear inside a unit: put a 03 before the third byte
    let (mut from, mut i) = (0, 2);
    while i < rbsp.len() {
        if rbsp[i] > 3 { i += 3; continue; }
        if rbsp[i - 1] == 0 && rbsp[i - 2] == 0 && i - from >= 2 { out.extend_from_slice(&rbsp[from..i]); out.push(3); from = i; i += 2; } else { i += 1; }
    }
    out.extend_from_slice(&rbsp[from..]);
}
fn headers(out: &mut Vec<u8>) {
    let mut b = Bits::new(vec![]);
    b.put(77, 8); b.put(0, 8); b.put(51, 8); // Main, level 5.1
    b.ue(0); b.ue(0); b.ue(2); b.ue(1); b.put(0, 1); // id, 4-bit frame number, output in coding order, 1 reference
    b.ue(MW as u32 - 1); b.ue(MH as u32 - 1);
    b.put(0b110, 3); // whole frames, direct 8x8, no crop
    b.put(1, 1); b.put(0b00, 2); // vui; no aspect, no overscan
    b.put(1, 1); b.put(5, 3); b.put(0, 1); b.put(1, 1); b.put(1, 8); b.put(1, 8); b.put(1, 8); // limited range, bt709
    b.put(0, 1); b.put(1, 1); b.put(0, 16); b.put(1, 16); b.put(0, 16); b.put(60, 16); b.put(1, 1); // 30 fps
    b.put(0b000, 3);
    b.put(1, 1); b.put(1, 1); for v in [0, 0, 13, 13, 0, 1] { b.ue(v); }
    b.stop();
    nal(0x67, &b.buf, out);
    let mut b = Bits::new(vec![]);
    b.ue(0); b.ue(0); b.put(0, 2); b.ue(0); b.ue(0); b.ue(0); b.put(0, 3); b.se(0); b.se(0); b.se(0); b.put(0b100, 3);
    b.stop();
    nal(0x68, &b.buf, out);
}

impl Enc {
    pub fn new(qp: i32, rows: usize) -> Self {
        let mut off = [0u8; 17];
        for (i, &(u, v)) in ZZ.iter().enumerate() { off[i] = u * 16 + v; }
        let mut cbp = [0; 48];
        for (i, &c) in CBP_INTER.iter().enumerate() { cbp[c as usize] = i as u8; }
        let t = Tables::new();
        t.check();
        let qc = if qp < 30 { qp } else { QPC[qp as usize - 30] as i32 };
        let tab = Tab { t, off, dcoff: std::array::from_fn(|i| ZZ[i].1 * 4 + ZZ[i].0), cbp, qy: Quant::new(qp), qc: Quant::new(qc) };
        Enc { rec: [vec![0; FS], vec![0; FS]], cur: 0, n: 0, rows, tab, qp }
    }

    /// Encodes a run of frames; appends Annex B bytes to `out`.
    /// Still camera: a strip only needs its own past, so one thread takes a strip through every frame (`lockstep` false).
    /// Moving camera: a strip waits for the strips around it in the frame before.
    pub fn run(&mut self, frames: &[&[u8]], change: &[Change], threads: usize, lockstep: bool, out: &mut Vec<u8>) {
        let ns = MH.div_ceil(self.rows);
        let strips: Vec<Mutex<Strip>> = (0..ns).map(|s| {
            let (row0, rows) = (s * self.rows, self.rows.min(MH - s * self.rows));
            Mutex::new(Strip { row0, rows, nnz: vec![[0; 24]; rows * MW], mv: vec![Default::default(); rows * MW], touched: vec![], bytes: vec![], ends: vec![], rbsp: vec![] })
        }).collect();
        let moving = change.iter().any(|c| matches!(c, Change::Moved(_)));
        let done: Vec<AtomicUsize> = (0..ns).map(|_| AtomicUsize::new(0)).collect();
        let next = AtomicUsize::new(0);
        let rec = [P(self.rec[0].as_mut_ptr()), P(self.rec[1].as_mut_ptr())];
        let reach = if moving { 1 + MAX_MV / (16 * self.rows) + 1 } else { 0 };
        let (tab, cur, n0) = (&self.tab, self.cur, self.n);
        let one = |f: usize, s: usize| {
            let mut st = strips[s].lock().unwrap();
            let (a, b) = if moving { (rec[(cur + f) % 2], rec[(cur + f + 1) % 2]) } else { (rec[cur], rec[cur]) };
            unsafe { strip(&mut st, tab, frames[f], a, b, &change[f], n0 + f) };
        };
        std::thread::scope(|sc| for _ in 0..threads { sc.spawn(|| loop {
            let j = next.fetch_add(1, Relaxed);
            if !moving && !lockstep {
                if j >= ns { break; }
                for f in 0..frames.len() { one(f, j); }
            } else {
                let (f, s) = (j / ns, j % ns);
                if f >= frames.len() { break; }
                for t in s.saturating_sub(reach)..(s + reach + 1).min(ns) {
                    let mut spin = 0;
                    while done[t].load(Acquire) < f { spin += 1; if spin > 2000 { std::thread::yield_now() } else { std::hint::spin_loop() } }
                }
                one(f, s);
                done[s].store(f + 1, Release);
            }
        }); });
        let strips: Vec<Strip> = strips.into_iter().map(|s| s.into_inner().unwrap()).collect();
        for f in 0..frames.len() {
            let key = matches!(change[f], Change::Key);
            if key { headers(out); }
            let mut same: Option<(usize, usize)> = None; // neighbouring unchanged strips become one tiny slice
            let flush = |same: &mut Option<(usize, usize)>, out: &mut Vec<u8>| if let Some((first, count)) = same.take() {
                let mut b = Bits::new(Vec::with_capacity(32));
                slice_head(&mut b, tab, first, n0 + f, false);
                b.ue(count as u32); b.stop();
                nal(0x41, &b.buf, out);
            };
            for s in &strips {
                let part = &s.bytes[if f == 0 { 0 } else { s.ends[f - 1] }..s.ends[f]];
                if part.is_empty() { same.get_or_insert((s.row0 * MW, 0)).1 += s.rows * MW; } else { flush(&mut same, out); out.extend_from_slice(part); }
            }
            flush(&mut same, out);
        }
        self.n += frames.len();
        if moving { self.cur = (cur + frames.len()) % 2; }
    }
}
pub const MAX_MV: usize = 256;

unsafe fn sad(s: *const u8, r: *const u8) -> u32 {
    let mut a = _mm_setzero_si128();
    for i in 0..16 { a = _mm_add_epi64(a, _mm_sad_epu8(_mm_loadu_si128(s.add(i * W) as _), _mm_loadu_si128(r.add(i * W) as _))); }
    (_mm_cvtsi128_si64(a) + _mm_extract_epi64::<1>(a)) as u32
}
unsafe fn flatness(s: *const u8) -> u32 {
    let z = _mm_setzero_si128();
    let mut a = z;
    for i in 0..16 { a = _mm_add_epi64(a, _mm_sad_epu8(_mm_loadu_si128(s.add(i * W) as _), z)); }
    let m = _mm_set1_epi8((((_mm_cvtsi128_si64(a) + _mm_extract_epi64::<1>(a)) + 128) >> 8) as i8);
    let mut a = z;
    for i in 0..16 { a = _mm_add_epi64(a, _mm_sad_epu8(_mm_loadu_si128(s.add(i * W) as _), m)); }
    (_mm_cvtsi128_si64(a) + _mm_extract_epi64::<1>(a)) as u32
}

unsafe fn strip(st: &mut Strip, tab: &Tab, src: &[u8], refp: P, rec: P, change: &Change, n: usize) {
    let mut b = Bits::new(std::mem::take(&mut st.rbsp));
    b.buf.clear();
    let key = matches!(change, Change::Key);
    let (first, end) = (st.row0 * MW, (st.row0 + st.rows) * MW);
    let mut last = first; // next block not yet described
    let mut co = Coef { y: [0; 256], c: [0; 128] };
    let mut any = false;
    let mut one = |st: &mut Strip, b: &mut Bits, mb: usize, mv: Option<Mv>| {
        if !any && key { slice_head(b, tab, first, n, true); any = true; }
        let (x, y) = (mb % MW, mb / MW);
        let i = mb - first;
        let (yo, co_) = (y * 16 * W + x * 16, YS + y * 8 * (W / 2) + x * 8);
        let (sy, sc, ry, rc) = (src.as_ptr().add(yo), src.as_ptr().add(co_), rec.0.add(yo), rec.0.add(co_));
        let mut mvd = (0, 0);
        let mut pskip = true;
        if let Some(mv) = mv {
            let mv = predict_into(refp.0, rec.0, x, y, mv);
            let (skip, pred) = mv_guess(&st.mv, x, i / MW, i);
            st.mv[i] = (mv, true);
            pskip = mv == skip;
            mvd = (mv.x as i32 - pred.x as i32, mv.y as i32 - pred.y as i32);
        }
        let mut intra = key;
        if !key {
            let e = sad(sy, ry);
            intra = e > 3000 && flatness(sy) + 1000 < e;
        }
        let m = if intra { None } else { Some(residual(tab, sy, sc, ry, rc, &mut co)) };
        if let Some(m) = &m { if m.cbp == 0 && pskip { return; } }
        if !any { slice_head(b, tab, first, n, false); any = true; }
        if !key { b.ue((mb - last) as u32); }
        last = mb + 1;
        // counts of the blocks to the left and above steer the code tables; 0x80 = outside this slice
        let left = if x > 0 { Some(st.nnz[i - 1]) } else { None };
        let top = if i >= MW { Some(st.nnz[i - MW]) } else { None };
        let mut nz = [0u8; 24];
        let ctx = |nz: &[u8; 24], bx: usize, by: usize| {
            let l = if bx > 0 { nz[by * 4 + bx - 1] } else { left.map_or(0x80, |t| t[by * 4 + 3]) } as u32;
            let t = if by > 0 { nz[by * 4 + bx - 4] } else { top.map_or(0x80, |t| t[12 + bx]) } as u32;
            let s = l + t;
            CTX[(if s < 0x80 { (s + 1) >> 1 } else { s & 0x7f }) as usize]
        };
        let cctx = |nz: &[u8; 24], p: usize, bx: usize, by: usize| {
            let o = 16 + p * 4;
            let l = if bx > 0 { nz[o + by * 2] } else { left.map_or(0x80, |t| t[o + by * 2 + 1]) } as u32;
            let t = if by > 0 { nz[o + bx] } else { top.map_or(0x80, |t| t[o + 2 + bx]) } as u32;
            let s = l + t;
            CTX[(if s < 0x80 { (s + 1) >> 1 } else { s & 0x7f }) as usize]
        };
        let m = match m {
            Some(m) => {
                b.ue(0); // one 16x16 block from the frame before
                b.se(mvd.0); b.se(mvd.1);
                b.ue(tab.cbp[m.cbp as usize] as u32);
                if m.cbp == 0 { st.nnz[i] = nz; st.touched.push(i); return; }
                b.se(0);
                for (k, &(bx, by)) in BLK.iter().enumerate() {
                    if m.cbp >> (k / 4) & 1 == 0 { continue; }
                    let mask = m.my[by][bx];
                    block(b, &tab.t, co.y.as_ptr().add(by * 64 + bx * 4), tab.off.as_ptr(), mask, ctx(&nz, bx, by), 16);
                    nz[by * 4 + bx] = mask.count_ones() as u8;
                }
                m
            }
            None => {
                st.mv[i] = (Mv::default(), false);
                let (mode, cmode) = intra_pred(sy, sc, ry, rc, x > 0, i >= MW);
                let m = residual_intra(tab, sy, sc, ry, rc, &mut co);
                b.ue(if key { 0 } else { 5 } + 1 + mode + 4 * (m.cbp >> 4) + if m.cbp & 15 != 0 { 12 } else { 0 });
                b.ue(cmode);
                b.se(0);
                let mask = (0..16).fold(0, |a, k| a | ((m.ydc[tab.dcoff[k] as usize] != 0) as u32) << k);
                block(b, &tab.t, m.ydc.as_ptr(), tab.dcoff.as_ptr(), mask, ctx(&nz, 0, 0), 16);
                if m.cbp & 15 != 0 { for &(bx, by) in &BLK {
                    let mask = m.my[by][bx] >> 1;
                    block(b, &tab.t, co.y.as_ptr().add(by * 64 + bx * 4), tab.off.as_ptr().add(1), mask, ctx(&nz, bx, by), 15);
                    nz[by * 4 + bx] = mask.count_ones() as u8;
                } }
                m
            }
        };
        if m.cbp >> 4 != 0 { for p in 0..2 {
            let mask = (0..4).fold(0, |a, k| a | ((m.cdc[p][k] != 0) as u32) << k);
            block(b, &tab.t, m.cdc[p].as_ptr(), [0u8, 1, 2, 3].as_ptr(), mask, 4, 4);
        } }
        if m.cbp >> 4 == 2 { for p in 0..2 { for k in 0..4 {
            let (bx, by) = (k & 1, k >> 1);
            let mask = m.mc[by][p * 2 + bx] >> 1;
            block(b, &tab.t, co.c.as_ptr().add(by * 64 + (p * 2 + bx) * 4), tab.off.as_ptr().add(1), mask, cctx(&nz, p, bx, by), 15);
            nz[16 + p * 4 + k] = mask.count_ones() as u8;
        } } }
        st.nnz[i] = nz;
        st.touched.push(i);
    };
    match change {
        Change::Key => for mb in first..end { one(st, &mut b, mb, None); },
        Change::Blocks(l) => {
            let from = l.partition_point(|&m| (m as usize) < first);
            for &m in l[from..].iter().take_while(|&&m| (m as usize) < end) { one(st, &mut b, m as usize, None); }
        }
        Change::Moved(mv) => for mb in first..end { one(st, &mut b, mb, Some(mv[mb])); },
    }
    drop(one);
    for i in st.touched.drain(..) { st.nnz[i] = [0; 24]; }
    if any {
        if !key && last < end { b.ue((end - last) as u32); }
        b.stop();
        nal(if key { 0x65 } else { 0x41 }, &b.buf, &mut st.bytes);
    }
    st.ends.push(st.bytes.len());
    st.rbsp = b.buf;
}
const CTX: [usize; 17] = [0, 0, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 3, 3, 3];

#[inline(always)]
unsafe fn chroma(tab: &Tab, sc: *const u8, rc: *mut u8, co: &mut Coef, intra: bool) -> ([[u32; 4]; 2], [[i16; 4]; 2], u32) {
    let st = W / 2;
    let q = &tab.qc;
    let mut mc = [[0; 4]; 2];
    let mut dc = [[0i32; 4]; 2];
    for r in 0..2 {
        let c = fwd(sc.add(r * 4 * st), rc.add(r * 4 * st), st, Px::Chroma);
        let mut t = [0i16; 16];
        _mm256_storeu_si256(t.as_mut_ptr() as _, c[0]);
        for p in 0..2 { for b in 0..2 { dc[p][r * 2 + b] = t[(p * 2 + b) * 4] as i32; } }
        mc[r] = quant(c, q, intra, co.c.as_mut_ptr().add(r * 64)).map(|m| m & !1);
    }
    let had = |[a, b, c, d]: [i32; 4]| [a + b + c + d, a - b + c - d, a + b - c - d, a - b - c + d];
    let lv = dc.map(|d| had(d).map(|x| q.dc(x, intra)));
    let ac = mc.iter().flatten().any(|&m| m != 0);
    let has_dc = lv.iter().flatten().any(|&l| l != 0);
    if ac || has_dc {
        let d = lv.map(|l| had(l.map(|x| x as i32)).map(|f| (((f * q.v0) << (q.qp / 6)) >> 5) as i16));
        for r in 0..2 { recon(co.c.as_ptr().add(r * 64), q, Some([d[0][r * 2], d[0][r * 2 + 1], d[1][r * 2], d[1][r * 2 + 1]]), rc.add(r * 4 * st), st, Px::Chroma); }
    }
    (mc, lv, if ac { 2 } else { has_dc as u32 })
}
unsafe fn residual(tab: &Tab, sy: *const u8, sc: *const u8, ry: *mut u8, rc: *mut u8, co: &mut Coef) -> Mb {
    let mut my = [[0; 4]; 4];
    let mut cbp = 0;
    for r in 0..4 {
        let l = co.y.as_mut_ptr().add(r * 64);
        my[r] = quant(fwd(sy.add(r * 4 * W), ry.add(r * 4 * W), W, Px::Luma), &tab.qy, false, l);
        let h = [my[r][0] | my[r][1], my[r][2] | my[r][3]];
        cbp |= ((h[0] != 0) as u32 | ((h[1] != 0) as u32) << 1) << (r / 2 * 2);
        if h != [0, 0] { recon(l, &tab.qy, None, ry.add(r * 4 * W), W, Px::Luma); }
    }
    let (mc, cdc, cc) = chroma(tab, sc, rc, co, false);
    Mb { cbp: cbp | cc << 4, my, mc, ydc: [0; 16], cdc }
}
unsafe fn residual_intra(tab: &Tab, sy: *const u8, sc: *const u8, ry: *mut u8, rc: *mut u8, co: &mut Coef) -> Mb {
    let q = &tab.qy;
    let mut my = [[0; 4]; 4];
    let mut dc = [0i32; 16];
    for r in 0..4 {
        let c = fwd(sy.add(r * 4 * W), ry.add(r * 4 * W), W, Px::Luma);
        let mut t = [0i16; 16];
        _mm256_storeu_si256(t.as_mut_ptr() as _, c[0]);
        for b in 0..4 { dc[r * 4 + b] = t[b * 4] as i32; }
        my[r] = quant(c, q, true, co.y.as_mut_ptr().add(r * 64)).map(|m| m & !1);
    }
    had4(&mut dc);
    let ydc = dc.map(|x| q.dc((x + 1) >> 1, true));
    let mut d = ydc.map(|x| x as i32);
    had4(&mut d);
    let s = q.qp / 6;
    let d = d.map(|f| (if s >= 6 { (f * q.v0) << (s - 6) } else { (f * q.v0 + (1 << (5 - s))) >> (6 - s) }) as i16);
    let ac = my.iter().flatten().any(|&m| m != 0);
    for r in 0..4 { recon(co.y.as_ptr().add(r * 64), q, Some([d[r * 4], d[r * 4 + 1], d[r * 4 + 2], d[r * 4 + 3]]), ry.add(r * 4 * W), W, Px::Luma); }
    let (mc, cdc, cc) = chroma(tab, sc, rc, co, true);
    Mb { cbp: if ac { 15 } else { 0 } | cc << 4, my, mc, ydc, cdc }
}

/// Fills the block from its already coded neighbours; returns the luma and chroma mode numbers.
unsafe fn intra_pred(sy: *const u8, sc: *const u8, ry: *mut u8, rc: *mut u8, left: bool, top: bool) -> (u32, u32) {
    let cs = W / 2;
    let sum = |p: *const u8, st: usize, n: usize| (0..n).map(|i| *p.add(i * st) as u32).sum::<u32>();
    let dc = match (left, top) {
        (true, true) => (sum(ry.sub(1), W, 16) + sum(ry.sub(W), 1, 16) + 16) >> 5,
        (true, false) => (sum(ry.sub(1), W, 16) + 8) >> 4,
        (false, true) => (sum(ry.sub(W), 1, 16) + 8) >> 4,
        _ => 128,
    } as u8;
    let (mut edt, mut edl, mut edd) = (0u32, 0u32, 0u32);
    for y in 0..16 { for x in 0..16 {
        let s = *sy.add(y * W + x);
        if top { edt += s.abs_diff(*ry.sub(W).add(x)) as u32; }
        if left { edl += s.abs_diff(*ry.add(y * W).sub(1)) as u32; }
        edd += s.abs_diff(dc) as u32;
    } }
    let mode = if top && edt < edd && (!left || edt <= edl) { 0 } else if left && edl < edd { 1 } else { 2 };
    for y in 0..16 { for x in 0..16 {
        *ry.add(y * W + x) = match mode { 0 => *ry.sub(W).add(x), 1 => *ry.add(y * W).sub(1), _ => dc };
    } }
    let cmode = match mode { 0 => 2, 1 => 1, _ => 0 };
    let _ = sc;
    for p in 0..2 {
        let r = rc.add(p * YS / 4);
        if cmode == 0 {
            for (bx, by) in [(0, 0), (1, 0), (0, 1), (1, 1)] {
                let t = if top { Some(sum(r.sub(cs).add(bx * 4), 1, 4)) } else { None };
                let l = if left { Some(sum(r.add(by * 4 * cs).sub(1), cs, 4)) } else { None };
                let v = match (t, l) {
                    (Some(t), Some(l)) if bx == by => (t + l + 4) >> 3,
                    (Some(t), _) if (bx, by) != (0, 1) || l.is_none() => (t + 2) >> 2,
                    (_, Some(l)) => (l + 2) >> 2,
                    _ => 128,
                } as u8;
                for y in 0..4 { for x in 0..4 { *r.add((by * 4 + y) * cs + bx * 4 + x) = v; } }
            }
        } else {
            for y in 0..8 { for x in 0..8 { *r.add(y * cs + x) = if cmode == 2 { *r.sub(cs).add(x) } else { *r.add(y * cs).sub(1) }; } }
        }
    }
    (mode, cmode)
}

/// (motion a skipped block would get, motion guess the difference is coded against)
fn mv_guess(m: &[(Mv, bool)], x: usize, row: usize, i: usize) -> (Mv, Mv) {
    let a = if x > 0 { Some(m[i - 1]) } else { None };
    let b = if row > 0 { Some(m[i - MW]) } else { None };
    let c = if row == 0 { None } else if x + 1 < MW { Some(m[i - MW + 1]) } else if x > 0 { Some(m[i - MW - 1]) } else { None };
    let zero = Mv::default();
    let pred = if b.is_none() && c.is_none() && a.is_some() { a.unwrap().0 } else {
        let v = [a, b, c].map(|n| n.filter(|n| n.1).map(|n| n.0));
        if v.iter().flatten().count() == 1 { v.into_iter().flatten().next().unwrap() } else {
            let v = v.map(|n| n.unwrap_or(zero));
            let med = |p: i16, q: i16, r: i16| p.max(q).min(p.min(q).max(r));
            Mv { x: med(v[0].x, v[1].x, v[2].x), y: med(v[0].y, v[1].y, v[2].y) }
        }
    };
    let skip = if a.is_none() || b.is_none() || a == Some((zero, true)) || b == Some((zero, true)) { zero } else { pred };
    (skip, pred)
}

/// Copies the block `mv` away in the frame before into place, with the standard's sub-pixel filters.
unsafe fn predict_into(refp: *const u8, rec: *mut u8, x: usize, y: usize, mv: Mv) -> Mv {
    let fit = |p: usize, v: i16, size: usize| {
        let lo = 4 * (2 - p as i32); let hi = 4 * (size as i32 - 16 - 3 - p as i32);
        if (v as i32) < lo || v as i32 > hi { ((v as i32).clamp(-4 * p as i32, 4 * (size as i32 - 16 - p as i32)) & !3) as i16 } else { v }
    };
    // near an edge only whole-pixel moves that stay inside the picture; 2 rows lost at the very edge is fine for a prototype
    let mv = Mv { x: fit(x * 16, mv.x, W), y: fit(y * 16, mv.y, H) };
    let edge = |p: usize, v: i16, size: usize| { let q = p as i32 + (v >> 2) as i32; q < 2 || q > size as i32 - 19 };
    let mv = if edge(x * 16, mv.x, W) || edge(y * 16, mv.y, H) { Mv { x: mv.x & !3, y: mv.y & !3 } } else { mv };
    let at = |p: usize, v: i16| (p as isize + (v >> 2) as isize) as usize;
    let s = refp.add(at(y * 16, mv.y) * W + at(x * 16, mv.x));
    let d = rec.add(y * 16 * W + x * 16);
    let (dx, dy) = (mv.x & 3, mv.y & 3);
    let copy = |s: *const u8, d: *mut u8, st: usize| for r in 0..16 { _mm_storeu_si128(d.add(r * st) as _, _mm_loadu_si128(s.add(r * W) as _)); };
    if dx == 0 && dy == 0 { copy(s, d, W); } else {
        let (mut p, mut q) = ([0u8; 256], [0u8; 256]);
        let (o3x, o3y) = ((dx == 3) as usize, (dy == 3) as usize);
        let mut two = true;
        match (dx, dy) {
            (_, 0) => { hpel(s, 1, &mut p); if dx == 2 { two = false } else { copy(s.add(o3x), q.as_mut_ptr(), 16) } }
            (0, _) => { hpel(s, W, &mut p); if dy == 2 { two = false } else { copy(s.add(o3y * W), q.as_mut_ptr(), 16) } }
            (2, 2) => { centre(s, &mut p); two = false }
            (2, _) => { centre(s, &mut p); hpel(s.add(o3y * W), 1, &mut q) }
            (_, 2) => { centre(s, &mut p); hpel(s.add(o3x), W, &mut q) }
            _ => { hpel(s.add(o3y * W), 1, &mut p); hpel(s.add(o3x), W, &mut q) }
        }
        for r in 0..16 {
            let a = _mm_loadu_si128(p.as_ptr().add(r * 16) as _);
            _mm_storeu_si128(d.add(r * W) as _, if two { _mm_avg_epu8(a, _mm_loadu_si128(q.as_ptr().add(r * 16) as _)) } else { a });
        }
    }
    let cs = W / 2;
    let (fx, fy) = ((mv.x & 7) as u16, (mv.y & 7) as u16);
    let cat = |p: usize, v: i16| (p as isize + (v >> 3) as isize) as usize;
    for p in 0..2 {
        let base = YS + p * YS / 4;
        let s = refp.add(base + cat(y * 8, mv.y) * cs + cat(x * 8, mv.x));
        let d = rec.add(base + y * 8 * cs + x * 8);
        if fx == 0 && fy == 0 { for r in 0..8 { _mm_storel_epi64(d.add(r * cs) as _, _mm_loadl_epi64(s.add(r * cs) as _)); } continue; }
        let w = [(8 - fx) * (8 - fy), fx * (8 - fy), (8 - fx) * fy, fx * fy].map(|v| _mm_set1_epi16(v as i16));
        let ld = |p: *const u8| _mm_cvtepu8_epi16(_mm_loadl_epi64(p as _));
        for r in 0..8 {
            let q = s.add(r * cs);
            // the extra row or column is only read when its weight is not zero
            let mut v = _mm_mullo_epi16(ld(q), w[0]);
            if fx > 0 { v = _mm_add_epi16(v, _mm_mullo_epi16(ld(q.add(1)), w[1])); }
            if fy > 0 { v = _mm_add_epi16(v, _mm_mullo_epi16(ld(q.add(cs)), w[2])); }
            if fx > 0 && fy > 0 { v = _mm_add_epi16(v, _mm_mullo_epi16(ld(q.add(cs + 1)), w[3])); }
            let v = _mm_srli_epi16::<6>(_mm_add_epi16(v, _mm_set1_epi16(32)));
            _mm_storel_epi64(d.add(r * cs) as _, _mm_packus_epi16(v, v));
        }
    }
    mv
}
#[inline(always)]
unsafe fn six(s: *const u8, st: usize) -> __m256i {
    let l = |k: isize| _mm256_cvtepu8_epi16(_mm_loadu_si128(s.offset(k * st as isize) as _));
    tap(l(-2), l(-1), l(0), l(1), l(2), l(3))
}
#[inline(always)]
unsafe fn tap(a: __m256i, b: __m256i, c: __m256i, d: __m256i, e: __m256i, f: __m256i) -> __m256i {
    let m = _mm256_mullo_epi16(_mm256_add_epi16(c, d), _mm256_set1_epi16(20));
    let n = _mm256_mullo_epi16(_mm256_add_epi16(b, e), _mm256_set1_epi16(5));
    _mm256_add_epi16(_mm256_sub_epi16(m, n), _mm256_add_epi16(a, f))
}
#[inline(always)]
unsafe fn pack(v: __m256i, d: *mut u8) { _mm_storeu_si128(d as _, _mm256_castsi256_si128(_mm256_permute4x64_epi64::<0b1000>(_mm256_packus_epi16(v, v)))); }
unsafe fn hpel(s: *const u8, st: usize, d: &mut [u8; 256]) {
    for r in 0..16 { pack(_mm256_srai_epi16::<5>(_mm256_add_epi16(six(s.add(r * W), st), _mm256_set1_epi16(16))), d.as_mut_ptr().add(r * 16)); }
}
unsafe fn centre(s: *const u8, d: &mut [u8; 256]) {
    let mut t = [[0i16; 16]; 21];
    for r in 0..21 { _mm256_storeu_si256(t[r].as_mut_ptr() as _, six(s.add(r * W).sub(2 * W), 1)); }
    for r in 0..16 { for x in 0..16 {
        let v = |k: usize| t[r + k][x] as i32;
        d[r * 16 + x] = ((v(0) + v(5) - 5 * (v(1) + v(4)) + 20 * (v(2) + v(3)) + 512) >> 10).clamp(0, 255) as u8;
    } }
}
