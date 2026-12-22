//! H.264 variable-length codes (ITU-T H.264 tables 9-5, 9-7, 9-8, 9-9, 9-10) and the bit writer.

pub struct Bits { pub buf: Vec<u8>, acc: u64, n: u32 }
impl Bits {
    pub fn new(buf: Vec<u8>) -> Self { Bits { buf, acc: 0, n: 0 } }
    #[inline(always)]
    pub fn put(&mut self, v: u32, n: u32) {
        debug_assert!(n <= 32 && (n == 32 || v >> n == 0));
        self.acc = (self.acc << n) | v as u64;
        self.n += n;
        if self.n >= 32 {
            self.n -= 32;
            self.buf.extend_from_slice(&((self.acc >> self.n) as u32).to_be_bytes());
        }
    }
    #[inline(always)]
    pub fn ue(&mut self, v: u32) {
        let v = v + 1;
        let l = 32 - v.leading_zeros();
        self.put(0, l - 1);
        self.put(v, l);
    }
    #[inline(always)]
    pub fn se(&mut self, v: i32) { self.ue(if v > 0 { 2 * v as u32 - 1 } else { (-2 * v) as u32 }) }
    pub fn stop(&mut self) {
        self.put(1, 1);
        let pad = (8 - self.n % 8) % 8;
        self.put(0, pad);
        while self.n > 0 { self.n -= 8; self.buf.push((self.acc >> self.n) as u8); }
    }
}

const CT_LEN: [[u8; 68]; 4] = [
 [1,0,0,0, 6,2,0,0, 8,6,3,0, 9,8,7,5, 10,9,8,6, 11,10,9,7, 13,11,10,8, 13,13,11,9, 13,13,13,10, 14,14,13,11, 14,14,14,13, 15,15,14,14, 15,15,15,14, 16,15,15,15, 16,16,16,15, 16,16,16,16, 16,16,16,16],
 [2,0,0,0, 6,2,0,0, 6,5,3,0, 7,6,6,4, 8,6,6,4, 8,7,7,5, 9,8,8,6, 11,9,9,6, 11,11,11,7, 12,11,11,9, 12,12,12,11, 12,12,12,11, 13,13,13,12, 13,13,13,13, 13,14,13,13, 14,14,14,13, 14,14,14,14],
 [4,0,0,0, 6,4,0,0, 6,5,4,0, 6,5,5,4, 7,5,5,4, 7,5,5,4, 7,6,6,4, 7,6,6,4, 8,7,7,5, 8,8,7,6, 9,8,8,7, 9,9,8,8, 9,9,9,8, 10,9,9,9, 10,10,10,10, 10,10,10,10, 10,10,10,10],
 [6,0,0,0, 6,6,0,0, 6,6,6,0, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6, 6,6,6,6]];
const CT_BITS: [[u8; 68]; 4] = [
 [1,0,0,0, 5,1,0,0, 7,4,1,0, 7,6,5,3, 7,6,5,3, 7,6,5,4, 15,6,5,4, 11,14,5,4, 8,10,13,4, 15,14,9,4, 11,10,13,12, 15,14,9,12, 11,10,13,8, 15,1,9,12, 11,14,13,8, 7,10,9,12, 4,6,5,8],
 [3,0,0,0, 11,2,0,0, 7,7,3,0, 7,10,9,5, 7,6,5,4, 4,6,5,6, 7,6,5,8, 15,6,5,4, 11,14,13,4, 15,10,9,4, 11,14,13,12, 8,10,9,8, 15,14,13,12, 11,10,9,12, 7,11,6,8, 9,8,10,1, 7,6,5,4],
 [15,0,0,0, 15,14,0,0, 11,15,13,0, 8,12,14,12, 15,10,11,11, 11,8,9,10, 9,14,13,9, 8,10,9,8, 15,14,13,13, 11,14,10,12, 15,10,13,12, 11,14,9,12, 8,10,13,8, 13,7,9,12, 9,12,11,10, 5,8,7,6, 1,4,3,2],
 [3,0,0,0, 0,1,0,0, 4,5,6,0, 8,9,10,11, 12,13,14,15, 16,17,18,19, 20,21,22,23, 24,25,26,27, 28,29,30,31, 32,33,34,35, 36,37,38,39, 40,41,42,43, 44,45,46,47, 48,49,50,51, 52,53,54,55, 56,57,58,59, 60,61,62,63]];
const CDC_LEN: [u8; 20] = [2,0,0,0, 6,1,0,0, 6,6,3,0, 6,7,7,6, 6,8,8,7];
const CDC_BITS: [u8; 20] = [1,0,0,0, 7,1,0,0, 4,6,1,0, 3,3,2,5, 2,3,2,0];
const TZ_LEN: [&[u8]; 15] = [&[1,3,3,4,4,5,5,6,6,7,7,8,8,9,9,9], &[3,3,3,3,3,4,4,4,4,5,5,6,6,6,6], &[4,3,3,3,4,4,3,3,4,5,5,6,5,6],
 &[5,3,4,4,3,3,3,4,3,4,5,5,5], &[4,4,4,3,3,3,3,3,4,5,4,5], &[6,5,3,3,3,3,3,3,4,3,6], &[6,5,3,3,3,2,3,4,3,6], &[6,4,5,3,2,2,3,3,6],
 &[6,6,4,2,2,3,2,5], &[5,5,3,2,2,2,4], &[4,4,3,3,1,3], &[4,4,2,1,3], &[3,3,1,2], &[2,2,1], &[1,1]];
const TZ_BITS: [&[u8]; 15] = [&[1,3,2,3,2,3,2,3,2,3,2,3,2,3,2,1], &[7,6,5,4,3,5,4,3,2,3,2,3,2,1,0], &[5,7,6,5,4,3,4,3,2,3,2,1,1,0],
 &[3,7,5,4,6,5,4,3,3,2,2,1,0], &[5,4,3,7,6,5,4,3,2,1,1,0], &[1,1,7,6,5,4,3,2,1,1,0], &[1,1,5,4,3,3,2,1,1,0], &[1,1,1,3,3,2,2,1,0],
 &[1,0,1,3,2,1,1,1], &[1,0,1,3,2,1,1], &[0,1,1,2,1,3], &[0,1,1,1,1], &[0,1,1,1], &[0,1,1], &[0,1]];
const CTZ_LEN: [&[u8]; 3] = [&[1,2,3,3], &[1,2,2], &[1,1]];
const CTZ_BITS: [&[u8]; 3] = [&[1,1,1,0], &[1,1,0], &[1,0]];
const RUN_LEN: [&[u8]; 7] = [&[1,1], &[1,2,2], &[2,2,2,2], &[2,2,2,3,3], &[2,2,3,3,3,3], &[2,3,3,3,3,3,3], &[3,3,3,3,3,3,3,4,5,6,7,8,9,10,11]];
const RUN_BITS: [&[u8]; 7] = [&[1,0], &[1,1,0], &[3,2,1,0], &[3,2,1,1,0], &[3,2,3,2,1,0], &[3,0,1,3,2,5,4], &[7,6,5,4,3,2,1,1,1,1,1,1,1,1,1]];

/// Every code flattened to (bits, length) so the hot path does one lookup per symbol.
pub struct Tables { ct: [[(u8, u8); 68]; 5], tz: [[(u8, u8); 16]; 16], ctz: [[(u8, u8); 16]; 4], run: [[(u8, u8); 16]; 16] }
impl Tables {
    pub fn new() -> Self {
        let mut t = Tables { ct: [[(0, 0); 68]; 5], tz: [[(0, 0); 16]; 16], ctz: [[(0, 0); 16]; 4], run: [[(0, 0); 16]; 16] };
        for c in 0..4 { for i in 0..68 { t.ct[c][i] = (CT_BITS[c][i], CT_LEN[c][i]); } }
        for i in 0..20 { t.ct[4][i] = (CDC_BITS[i], CDC_LEN[i]); }
        for n in 1..16 { for (i, &l) in TZ_LEN[n - 1].iter().enumerate() { t.tz[n][i] = (TZ_BITS[n - 1][i], l); } }
        for n in 1..4 { for (i, &l) in CTZ_LEN[n - 1].iter().enumerate() { t.ctz[n][i] = (CTZ_BITS[n - 1][i], l); } }
        for z in 1..16 { let k = z.min(7) - 1; for (i, &l) in RUN_LEN[k].iter().enumerate() { t.run[z][i] = (RUN_BITS[k][i], l); } }
        t
    }
    /// No code may be the start of another one: catches a mistyped table entry.
    pub fn check(&self) {
        let rows = self.ct.iter().map(|r| &r[..]).chain(self.tz.iter().map(|r| &r[..])).chain(self.ctz.iter().map(|r| &r[..])).chain(self.run.iter().map(|r| &r[..]));
        for r in rows {
            let c: Vec<_> = r.iter().filter(|c| c.1 > 0).collect();
            for (i, a) in c.iter().enumerate() { for (j, b) in c.iter().enumerate() {
                assert!(i == j || a.1 > b.1 || (b.0 as u32) >> (b.1 - a.1) != a.0 as u32, "code clash {a:?} {b:?}");
            } }
        }
    }
}

/// One residual block. `mask` bit i = coefficient i (scan order) is nonzero; its value is at lv[off[i]].
/// ctx: 0..=3 by neighbour count, 4 = chroma DC. max: 16, 15 or 4.
#[inline(always)]
pub unsafe fn block(b: &mut Bits, t: &Tables, lv: *const i16, off: *const u8, mask: u32, ctx: usize, max: u32) {
    let total = mask.count_ones();
    if total == 0 { let (c, l) = t.ct[ctx][0]; b.put(c as u32, l as u32); return; }
    let mut lvl = [0i32; 16];
    let mut pos = [0u32; 16];
    let (mut m, mut k) = (mask, 0usize);
    while m != 0 {
        let i = 31 - m.leading_zeros();
        lvl[k] = *lv.add(*off.add(i as usize) as usize) as i32;
        pos[k] = i;
        k += 1;
        m ^= 1 << i;
    }
    let mut t1 = 0usize;
    while t1 < 3 && t1 < k && lvl[t1].abs() == 1 { t1 += 1; }
    let (c, l) = t.ct[ctx][total as usize * 4 + t1];
    b.put(c as u32, l as u32);
    for i in 0..t1 { b.put((lvl[i] < 0) as u32, 1); }
    let mut sl = (total > 10 && t1 < 3) as u32;
    for i in t1..k {
        let v = lvl[i];
        let mut code = if v > 0 { 2 * v - 2 } else { -2 * v - 1 } as u32;
        if i == t1 && t1 < 3 { code -= 2; }
        if sl == 0 {
            if code < 14 { b.put(1, code + 1); }
            else if code < 30 { b.put(1, 15); b.put(code - 14, 4); }
            else { debug_assert!(code - 30 < 4096); b.put(1, 16); b.put(code - 30, 12); }
            sl = 1;
        } else if code < 15 << sl { b.put(1, (code >> sl) + 1); b.put(code & ((1 << sl) - 1), sl); }
        else { debug_assert!(code - (15 << sl) < 4096); b.put(1, 16); b.put(code - (15 << sl), 12); }
        if v.unsigned_abs() > 3 << (sl - 1) && sl < 6 { sl += 1; }
    }
    let mut zeros = pos[0] + 1 - total;
    if total < max {
        let (c, l) = if max == 4 { t.ctz[total as usize][zeros as usize] } else { t.tz[total as usize][zeros as usize] };
        b.put(c as u32, l as u32);
    }
    for i in 0..k - 1 {
        if zeros == 0 { break; }
        let run = pos[i] - pos[i + 1] - 1;
        let (c, l) = t.run[zeros as usize][run as usize];
        b.put(c as u32, l as u32);
        zeros -= run;
    }
}
