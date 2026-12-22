//! The delta codec: diff, apply, pack and unpack of format 3 records, and the plain-step fast path of
//! History.goto (apply_steps), bit for bit as hindsight/core/delta.py. Moved here from the Python binding (#203).

pub const TAG_RAW: u8 = 255;
pub const MAX_ORDER: u8 = 3;
pub const ORDER_GAIN: f64 = 0.97;
pub const IDX_GAPS: u8 = 0;
pub const IDX_RUNS: u8 = 1;
pub const IDX_BITMAP: u8 = 2;

pub const E_CUT: &str = "delta: index data is cut short";
pub const E_GAP_WIDTH: &str = "delta: bad gap width";
pub const E_RANGE: &str = "delta: index out of range";
pub const E_RUN_HDR: &str = "delta: bad run header";
pub const E_RUN: &str = "delta: bad run";
pub const E_RUN_SUM: &str = "delta: run lengths don't add up";
pub const E_BITMAP: &str = "delta: bitmap doesn't match the element count";
pub const E_CODING: &str = "delta: unknown index coding";
pub const E_TAG: &str = "delta: bad predictor tag";
// ------------------------------------------------------------------------------ elements
#[inline(always)]
pub fn rd<const N: usize>(s: &[u8], i: usize) -> u64 {
    let mut a = [0u8; 8];
    a[..N].copy_from_slice(&s[i * N..i * N + N]);
    u64::from_le_bytes(a)
}

#[inline(always)]
pub fn wr<const N: usize>(s: &mut [u8], i: usize, v: u64) {
    s[i * N..i * N + N].copy_from_slice(&v.to_le_bytes()[..N]);
}

#[inline(always)]
pub const fn mask<const N: usize>() -> u64 {
    if N == 8 {
        u64::MAX
    } else {
        (1u64 << (8 * N)) - 1
    }
}

#[inline(always)]
pub fn zigzag<const N: usize>(x: u64) -> u64 {
    let sign = if (x >> (8 * N - 1)) & 1 == 1 { mask::<N>() } else { 0 };
    ((x << 1) & mask::<N>()) ^ sign
}

#[inline(always)]
pub fn unzigzag<const N: usize>(z: u64) -> u64 {
    ((z >> 1) ^ 0u64.wrapping_sub(z & 1)) & mask::<N>()
}

#[inline(always)]
pub fn idx_at(iv: &[u8], j: usize) -> u32 {
    u32::from_le_bytes([iv[4 * j], iv[4 * j + 1], iv[4 * j + 2], iv[4 * j + 3]])
}

#[macro_export]
macro_rules! by_size {
    ($isz:expr, $f:ident ( $($a:expr),* )) => {
        match $isz {
            1 => $f::<1>($($a),*),
            2 => $f::<2>($($a),*),
            4 => $f::<4>($($a),*),
            _ => $f::<8>($($a),*),
        }
    };
}

// ------------------------------------------------------------------------------------ diff
pub fn sub_rows<const N: usize>(a: &[u8], b: &[u8], idx: &[u32], per: usize, o: &mut [u8]) {
    for (j, &i) in idx.iter().enumerate() {
        let (src, dst) = (i as usize * per, j * per);
        for c in 0..per {
            let v = rd::<N>(b, src + c).wrapping_sub(rd::<N>(a, src + c)) & mask::<N>();
            wr::<N>(o, dst + c, v);
        }
    }
}

/// Indices of the rows (of `w` values of `isz` bytes) whose bits differ, and new - old of those
/// rows (wrapping), as delta.diff; None if nothing differs. Sizes must match (the caller checks).
/// Large arrays are split over threads as `diff` does (R071); the result is the same.
pub fn diff_core(a: &[u8], b: &[u8], isz: usize, w: usize) -> Option<(Vec<u32>, Vec<u8>)> {
    let parts = diff_parts(a, b, isz, w, diff_auto_threads(a.len()));
    if parts.len() == 1 {
        let (idx, v) = parts.into_iter().next().unwrap();
        return if idx.is_empty() { None } else { Some((idx, v)) };
    }
    let k: usize = parts.iter().map(|p| p.0.len()).sum();
    if k == 0 {
        return None;
    }
    let mut idx = Vec::with_capacity(k);
    let mut v = Vec::with_capacity(k * isz * w);
    for (i, x) in parts {
        idx.extend_from_slice(&i);
        v.extend_from_slice(&x);
    }
    Some((idx, v))
}

/// Rows r0..r1 of the diff: the changed rows (global row numbers) and new - old of them.
pub fn diff_rows(a: &[u8], b: &[u8], isz: usize, w: usize, r0: usize, r1: usize) -> (Vec<u32>, Vec<u8>) {
    let row = isz * w;
    const ROWS: usize = 32; // compare blocks of rows first: most of a mesh is unchanged
    let blk = row * ROWS;
    let (sa, sb) = (&a[r0 * row..r1 * row], &b[r0 * row..r1 * row]);
    let mut idx: Vec<u32> = Vec::new();
    for (bi, (ca, cb)) in sa.chunks(blk).zip(sb.chunks(blk)).enumerate() {
        if ca != cb {
            for (j, (ra, rb)) in ca.chunks_exact(row).zip(cb.chunks_exact(row)).enumerate() {
                if ra != rb {
                    idx.push((r0 + bi * ROWS + j) as u32); // as numpy's astype(uint32)
                }
            }
        }
    }
    let mut v = vec![0u8; idx.len() * row];
    by_size!(isz, sub_rows(a, b, &idx, w, &mut v));
    (idx, v)
}

/// R071: the rows split into `threads` runs of consecutive rows, each diffed on its own thread (the
/// calling thread takes the first). The parts, in order, are exactly the one-thread result.
pub fn diff_parts(a: &[u8], b: &[u8], isz: usize, w: usize, threads: usize) -> Vec<(Vec<u32>, Vec<u8>)> {
    let n = a.len() / (isz * w);
    let t = threads.clamp(1, DIFF_MAX_THREADS).min(n.max(1));
    if t == 1 {
        return vec![diff_rows(a, b, isz, w, 0, n)];
    }
    let per = n.div_ceil(t);
    std::thread::scope(|scope| {
        let helpers: Vec<_> = (1..t)
            .map(|i| {
                let (r0, r1) = ((i * per).min(n), ((i + 1) * per).min(n));
                scope.spawn(move || diff_rows(a, b, isz, w, r0, r1))
            })
            .collect();
        let mut parts = vec![diff_rows(a, b, isz, w, 0, per.min(n))];
        for h in helpers {
            // a helper that panicked is a bug: resume it here so guard() reports it
            parts.push(h.join().unwrap_or_else(|e| std::panic::resume_unwind(e)));
        }
        parts
    })
}

/// R071: threads in all (the calling one included). Measured on a shared 4-core VM (one array of
/// float32 rows, unchanged or with 2% of it changed): from 4 MB two threads took 0.46 to 0.77 of one
/// thread's time in 18 of 20 samples, below 4 MB 0.83 to 1.65; three or four beat two only in 4 of
/// 20 samples, by 1 to 11% (the compare is bound by memory). `threads` can ask for up to four (tests).
pub const DIFF_MAX_THREADS: usize = 4;
pub const DIFF_AUTO_THREADS: usize = 2;
pub const DIFF_MIN_BYTES: usize = 4 << 20;

pub fn diff_auto_threads(len: usize) -> usize {
    if len < DIFF_MIN_BYTES {
        return 1;
    }
    std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1).min(DIFF_AUTO_THREADS)
}
// ----------------------------------------------------------------------------------- apply
/// The general case of apply: any indices (all in range). Rows are gathered first, so a repeated
/// index is applied once to the original row, and the last occurrence wins, as numpy's
/// `b[ii] = combine(b.take(ii), v)`.
pub fn apply_scatter<const N: usize>(dst: &mut [u8], iv: &[u8], v: &[u8], w: usize, xor: bool, forward: bool) {
    let row = N * w;
    let k = iv.len() / 4;
    let mut tmp: Vec<u64> = Vec::with_capacity(k * w);
    for j in 0..k {
        let at = idx_at(iv, j) as usize * row;
        for c in 0..w {
            let x = rd::<N>(dst, at / N + c);
            let d = rd::<N>(v, j * w + c);
            tmp.push(if xor { x ^ d } else if forward { x.wrapping_add(d) & mask::<N>() } else { x.wrapping_sub(d) & mask::<N>() });
        }
    }
    for j in 0..k {
        let at = idx_at(iv, j) as usize * row;
        for c in 0..w {
            wr::<N>(dst, at / N + c, tmp[j * w + c]);
        }
    }
}

/// OP 0: x ^ d, 1: x + d, 2: x - d (wrapping), on each value of the rows named by the indices.
pub fn apply_op<const N: usize, const OP: u8>(dst: &mut [u8], iv: &[u8], v: &[u8], w: usize) {
    let row = N * w;
    for (j, vr) in v.chunks_exact(row).enumerate() {
        let at = idx_at(iv, j) as usize * row;
        for (dc, vc) in dst[at..at + row].chunks_exact_mut(N).zip(vr.chunks_exact(N)) {
            let (x, d) = (rd::<N>(dc, 0), rd::<N>(vc, 0));
            let y = match OP {
                0 => x ^ d,
                1 => x.wrapping_add(d),
                _ => x.wrapping_sub(d),
            };
            wr::<N>(dc, 0, y & mask::<N>());
        }
    }
}

pub fn apply_rows<const N: usize>(dst: &mut [u8], iv: &[u8], v: &[u8], w: usize, xor: bool, forward: bool) {
    match (xor, forward) {
        (true, _) => apply_op::<N, 0>(dst, iv, v, w),
        (false, true) => apply_op::<N, 1>(dst, iv, v, w),
        (false, false) => apply_op::<N, 2>(dst, iv, v, w),
    }
}

/// apply_op on buffers aligned to their types (numpy's are): no byte shuffling per value.
pub fn apply_t<L: Lane, const OP: u8, const W: usize>(dst: &mut [L], idx: &[u32], v: &[L], w: usize) {
    let w = if W > 0 { W } else { w };
    for (&i, vr) in idx.iter().zip(v.chunks_exact(w)) {
        let at = i as usize * w;
        for (x, &d) in dst[at..at + w].iter_mut().zip(vr) {
            *x = match OP {
                0 => x.xor(d),
                1 => x.wadd(d),
                _ => x.wsub(d),
            };
        }
    }
}

/// The typed apply_op, when every buffer is aligned; false (nothing done) otherwise.
pub fn apply_lane<L: Lane>(dst: &mut [u8], iv: &[u8], v: &[u8], w: usize, op: u8) -> bool {
    // SAFETY: any bit pattern is a valid unsigned integer; align_to only hands out the aligned
    // middle part, and each whole buffer must be that part.
    let (p0, d, q0) = unsafe { dst.align_to_mut::<L>() };
    let (p1, ix, q1) = unsafe { iv.align_to::<u32>() };
    let (p2, vv, q2) = unsafe { v.align_to::<L>() };
    if !(p0.is_empty() && q0.is_empty() && p1.is_empty() && q1.is_empty() && p2.is_empty() && q2.is_empty()) {
        return false;
    }
    macro_rules! by_w {
        ($op:expr) => {
            match w {
                1 => apply_t::<L, $op, 1>(d, ix, vv, w),
                2 => apply_t::<L, $op, 2>(d, ix, vv, w),
                3 => apply_t::<L, $op, 3>(d, ix, vv, w),
                4 => apply_t::<L, $op, 4>(d, ix, vv, w),
                _ => apply_t::<L, $op, 0>(d, ix, vv, w),
            }
        };
    }
    match op {
        0 => by_w!(0),
        1 => by_w!(1),
        _ => by_w!(2),
    }
    true
}
// ------------------------------------------------------------------------------------ pack
pub fn width_code(m: u64) -> usize {
    if m <= 0xFF {
        1
    } else if m <= 0xFFFF {
        2
    } else {
        4
    }
}

/// Gaps between the sorted indices, minus one, as N-byte values.
pub fn put_gaps<const N: usize>(iv: &[u8], out: &mut [u8]) {
    let k = iv.len() / 4;
    for j in 1..k {
        wr::<N>(out, j - 1, (idx_at(iv, j) - idx_at(iv, j - 1) - 1) as u64);
    }
}

/// idx[0] = first, idx[j] = idx[j - 1] + gap + 1 (wrapping, as numpy's uint32 sums).
pub fn get_gaps<const N: usize>(g: &[u8], first: u32, out: &mut [u8]) {
    let mut cur = first;
    let Some((o0, rest)) = out.split_first_chunk_mut::<4>() else { return };
    *o0 = cur.to_le_bytes();
    for (o, gb) in rest.chunks_exact_mut(4).zip(g.chunks_exact(N)) {
        let mut a = [0u8; 8];
        a[..N].copy_from_slice(gb);
        cur = cur.wrapping_add(u64::from_le_bytes(a) as u32).wrapping_add(1);
        o.copy_from_slice(&cur.to_le_bytes());
    }
}

pub fn push_le(out: &mut Vec<u8>, v: u64, n: usize) {
    out.extend_from_slice(&v.to_le_bytes()[..n]);
}

#[inline(always)]
pub fn exp_bits(x: u64) -> i64 {
    // (value as float32) bits >> 23: the biased exponent (values are never negative)
    ((x as f32).to_bits() >> 23) as i64
}

/// The value differenced 0 to 3 times along the record (wrapping); `p` holds each order's value
/// at the element before (the first element is kept as it is at every order).
#[inline(always)]
pub fn orders<const N: usize>(x: u64, first: bool, p: &mut [u64; 3]) -> [u64; 4] {
    let mut z = [x; 4];
    if !first {
        for o in 1..4 {
            z[o] = z[o - 1].wrapping_sub(p[o - 1]) & mask::<N>();
        }
    }
    p.copy_from_slice(&z[..3]);
    z
}

#[inline(always)]
pub fn put_plane_bytes<const N: usize>(planes: &mut [u8], c: usize, k: usize, i: usize, x: u64) {
    for b in 0..N {
        planes[(c * N + b) * k + i] = (x >> (8 * b)) as u8;
    }
}

pub fn pack_vals<const N: usize>(v: &[u8], k: usize, w: usize, predict: bool, o: &mut [u8]) {
    let (tags, planes) = o.split_at_mut(w);
    if !predict || k < 2 {
        for c in 0..w {
            tags[c] = if predict { 0 } else { TAG_RAW };     // one element: order 0, zigzag only
            for i in 0..k {
                let x = rd::<N>(v, i * w + c);
                put_plane_bytes::<N>(planes, c, k, i, if predict { zigzag::<N>(x) } else { x });
            }
        }
        return;
    }
    // per component: the values differenced 0 to 3 times, zigzagged; the order with the fewest
    // estimated bits wins, a higher one only for a clear gain (as delta.pack_delta). Two passes
    // over the values (estimate, then write the chosen order) instead of a copy of every order.
    let n_ord = (MAX_ORDER as usize).min(k - 1) + 1;
    for c in 0..w {
        let mut est = [0i64; 4];
        let mut p = [0u64; 3];
        for i in 0..k {
            let z = orders::<N>(rd::<N>(v, i * w + c), i == 0, &mut p);
            for ord in 0..n_ord {
                let zz = zigzag::<N>(z[ord]);
                est[ord] += exp_bits(zz) - 126 * (zz != 0) as i64;
            }
        }
        let mut best = 0usize;
        for ord in 1..n_ord {
            if (est[ord] as f64) < (est[best] as f64) * ORDER_GAIN {
                best = ord;
            }
        }
        tags[c] = best as u8;
        let mut p = [0u64; 3];
        for i in 0..k {
            let z = orders::<N>(rd::<N>(v, i * w + c), i == 0, &mut p);
            put_plane_bytes::<N>(planes, c, k, i, zigzag::<N>(z[best]));
        }
    }
}

/// Index coding of a record (k >= 1): None if the indices aren't sorted and unique, else
/// (coding, bytes): one run when contiguous, else first index and gaps.
pub fn pack_index(iv: &[u8], k: usize) -> Option<(u8, Vec<u8>)> {
    let mut gmax: u64 = 0;
    for j in 1..k {
        let (a, b) = (idx_at(iv, j - 1), idx_at(iv, j));
        if b <= a {
            return None;
        }
        gmax = gmax.max((b - a - 1) as u64);
    }
    let first = idx_at(iv, 0) as u64;
    let last = idx_at(iv, k - 1) as u64;
    let mut ibytes = Vec::new();
    let code = if k > 1 && last - first + 1 == k as u64 {
        let lw = width_code(k as u64 - 1);
        ibytes.push((1 | (lw << 4)) as u8);
        push_le(&mut ibytes, 1, 4);
        push_le(&mut ibytes, first, 4);
        push_le(&mut ibytes, k as u64 - 1, lw);
        IDX_RUNS
    } else {
        let wc = width_code(gmax);
        ibytes.reserve(5 + (k - 1) * wc);
        ibytes.push(wc as u8);
        push_le(&mut ibytes, first, 4);
        let at = ibytes.len();
        ibytes.resize(at + (k - 1) * wc, 0);
        by_size!(wc, put_gaps(iv, &mut ibytes[at..]));
        IDX_GAPS
    };
    Some((code, ibytes))
}
// ---------------------------------------------------------------------------------- unpack
/// `n` bytes at `off` of the index data, or "cut short" (sizes in u128: they come from the data).
pub fn take(iv: &[u8], off: u128, n: u128) -> Result<&[u8], &'static str> {
    if off + n > iv.len() as u128 {
        return Err(E_CUT);
    }
    Ok(&iv[off as usize..(off + n) as usize])
}

pub fn le(b: &[u8], i: usize, n: usize) -> u64 {
    let mut a = [0u8; 8];
    a[..n].copy_from_slice(&b[i * n..i * n + n]);
    u64::from_le_bytes(a)
}

pub fn put_idx(out: &mut [u8], j: usize, v: u32) {
    out[4 * j..4 * j + 4].copy_from_slice(&v.to_le_bytes());
}

pub const LIM: u128 = 0xFFFF_FFFF;

pub fn decode_idx(code: u8, iv: &[u8], k: usize, out: &mut [u8]) -> Result<(), &'static str> {
    let k1 = k as u128;
    match code {
        IDX_GAPS => {
            let h = take(iv, 0, 5)?;
            let wc = h[0] as usize;
            let first = le(&h[1..5], 0, 4);
            if !matches!(wc, 1 | 2 | 4) {
                return Err(E_GAP_WIDTH);
            }
            let g = take(iv, 5, (k1 - 1) * wc as u128)?;
            if first as u128 + (k1 - 1) * (1u128 << (8 * wc)) > LIM {
                let s: u128 = (0..k - 1).map(|j| le(g, j, wc) as u128).sum();
                if first as u128 + s + k1 - 1 > LIM {
                    return Err(E_RANGE);
                }
            }
            by_size!(wc, get_gaps(g, first as u32, out));
            Ok(())
        }
        IDX_RUNS => {
            let h = take(iv, 0, 9)?;
            let widths = h[0] as usize;
            let nr = le(&h[1..5], 0, 4) as usize;
            let first = le(&h[5..9], 0, 4) as u128;
            let (gw, lw) = (widths & 15, widths >> 4);
            let ok = |x: usize| matches!(x, 1 | 2 | 4);
            if !ok(gw) || !ok(lw) || nr < 1 || nr > k {
                return Err(E_RUN_HDR);
            }
            let nr1 = nr as u128;
            if nr == 1 {
                let b = take(iv, 9, lw as u128)?;
                let ln1 = le(b, 0, lw) as u128;
                if ln1 + 1 != k1 || first + k1 - 1 > LIM {
                    return Err(E_RUN);
                }
                for j in 0..k {
                    put_idx(out, j, (first + j as u128) as u32);
                }
                return Ok(());
            }
            let gaps = take(iv, 9, (nr1 - 1) * gw as u128)?;
            let lens = take(iv, 9 + (nr1 - 1) * gw as u128, nr1 * lw as u128)?;
            let total: u128 = (0..nr).map(|j| le(lens, j, lw) as u128 + 1).sum();
            if total != k1 {
                return Err(E_RUN_SUM);
            }
            let last_off: u128 = first + (0..nr - 1).map(|j| le(gaps, j, gw) as u128 + 1).sum::<u128>();
            if last_off + k1 - 1 > LIM {
                return Err(E_RANGE);
            }
            let (mut pos, mut offs) = (0usize, first);
            for j in 0..nr {
                if j > 0 {
                    offs += le(gaps, j - 1, gw) as u128 + 1;
                }
                for _ in 0..le(lens, j, lw) + 1 {
                    put_idx(out, pos, (offs + pos as u128) as u32);
                    pos += 1;
                }
            }
            Ok(())
        }
        IDX_BITMAP => {
            let h = take(iv, 0, 8)?;
            let lo = le(h, 0, 4) as u128;
            let span = le(&h[4..8], 0, 4) as usize;
            let bits = take(iv, 8, (span as u128).div_ceil(8))?;
            let bit = |p: usize| (bits[p >> 3] >> (p & 7)) & 1 == 1;
            let full = span / 8;
            let mut count: usize = bits[..full].iter().map(|b| b.count_ones() as usize).sum();
            count += (full * 8..span).filter(|&p| bit(p)).count();
            if count != k {
                return Err(E_BITMAP);
            }
            let last = (0..span).rev().find(|&p| bit(p)).unwrap_or(0) as u128;
            if k > 0 && lo + last > LIM {
                return Err(E_RANGE);
            }
            let mut j = 0;
            for p in 0..span {
                if bit(p) {
                    put_idx(out, j, (lo + p as u128) as u32);
                    j += 1;
                }
            }
            Ok(())
        }
        _ => Err(E_CODING),
    }
}

/// Elements decoded at a time (a small buffer on the stack instead of a whole column).
pub const CHUNK: usize = 1024;

/// Undo the zigzag, then T running sums in one pass (the sums of the sums of ... the values),
/// carrying the sums from the chunk before in `acc`.
pub fn undo<const N: usize, const T: usize>(col: &mut [u64], acc: &mut [u64; 3]) {
    for x in col.iter_mut() {
        let mut y = unzigzag::<N>(*x);
        for a in acc[..T].iter_mut() {
            *a = a.wrapping_add(y) & mask::<N>();
            y = *a;
        }
        *x = y;
    }
}

/// The predictor tags of a record are valid (as delta.unpack_at checks them).
pub fn check_tags(tags: &[u8], add: bool) -> Result<(), &'static str> {
    let w = tags.len();
    let hi = *tags.iter().max().unwrap_or(&0);
    let n_raw = tags.iter().filter(|&&t| t == TAG_RAW).count();
    if hi <= MAX_ORDER {
        if !add {
            return Err(E_TAG);
        }
    } else if n_raw != w
        && (!add || hi != TAG_RAW || tags.iter().any(|&t| t > MAX_ORDER && t != TAG_RAW))
    {
        return Err(E_TAG);
    }
    Ok(())
}

pub fn decode_vals<const N: usize>(vin: &[u8], k: usize, w: usize, add: bool, out: &mut [u8]) -> Result<(), &'static str> {
    check_tags(&vin[..w], add)?;
    decode_cols::<N>(vin, k, w, |e, c, x| wr::<N>(out, e * w + c, x));
    Ok(())
}

/// The values of a record (tags checked), column by column: `sink(element, component, value)`.
#[inline(always)]
pub fn decode_cols<const N: usize>(vin: &[u8], k: usize, w: usize, mut sink: impl FnMut(usize, usize, u64)) {
    let (tags, planes) = vin.split_at(w);
    let mut buf = [0u64; CHUNK];
    for c in 0..w {
        let mut acc = [0u64; 3];
        let mut s = 0;
        while s < k {
            let n = CHUNK.min(k - s);
            let col = &mut buf[..n];
            col.fill(0);
            for b in 0..N {
                let at = (c * N + b) * k + s;
                for (x, &p) in col.iter_mut().zip(&planes[at..at + n]) {
                    *x |= (p as u64) << (8 * b);
                }
            }
            match tags[c] {
                0 => undo::<N, 0>(col, &mut acc),
                1 => undo::<N, 1>(col, &mut acc),
                2 => undo::<N, 2>(col, &mut acc),
                3 => undo::<N, 3>(col, &mut acc),
                _ => {} // stored as is (checked above)
            }
            for (i, &x) in col.iter().enumerate() {
                sink(s + i, c, x);
            }
            s += n;
        }
    }
}
// ------------------------------------------------------------------------------ apply_steps
// A run of packed steps crossed in one call (history.History.goto). Only the plain case is taken:
// a format 3 DELTA step (no snapshots, data records or JSON extras), zstd or uncompressed, whose
// records are format 3, change channels that exist on both sides and are already in the state's
// arrays with the right item size. Anything else, and any damage at all, stops the run before
// that step with the arrays untouched by it; Python then crosses that step itself, so every
// exception and every unusual case keeps exactly its Python behaviour.

pub const STEP_MAGIC: &[u8; 4] = b"HSS3";
pub const REC_MAGIC: &[u8; 2] = b"HE";
pub const REC_HDR: usize = 16; // <2sBBBBHII
pub const STEP_FIXED: usize = 24; // <BBBBQdI
pub const QUICK_FLAG: u8 = 8;
pub const MAX_RAW: u64 = 1 << 30; // codec.MAX_RAW
pub const MAX_WIDTH: usize = 16;

/// One channel array of the state: a writable byte buffer and its numpy item size.
pub struct Arr {
    pub key: Vec<u8>,
    pub ptr: usize,
    pub len: usize,
    pub isz: usize,
}

/// One record of a decoded step, checked against its array and ready to apply.
pub struct Rec {
    arr: usize,
    isz: usize,
    w: usize,
    k: usize,
    vals: (usize, usize), // tags + planes, a range of the body
    idx: usize,           // where its k indices start in the step's index scratch
    xor: bool,
}

#[inline]
pub fn u16_at(b: &[u8], o: usize) -> Option<usize> {
    Some(u16::from_le_bytes(b.get(o..o + 2)?.try_into().ok()?) as usize)
}

#[inline]
pub fn u32_at(b: &[u8], o: usize) -> Option<usize> {
    Some(u32::from_le_bytes(b.get(o..o + 4)?.try_into().ok()?) as usize)
}

/// The step's header: Some((record count, raw body length, payload)) for a plain DELTA step.
pub fn step_header(blob: &[u8]) -> Option<(usize, usize, &[u8])> {
    if blob.len() < 10 || &blob[..4] != STEP_MAGIC {
        return None;
    }
    if crc32fast::hash(&blob[8..]) as usize != u32_at(blob, 4)? {
        return None;
    }
    let hl = u16_at(blob, 8)?;
    let h = blob.get(10..10 + hl)?;
    if hl < STEP_FIXED {
        return None;
    }
    // version 3 (4 has data records), kind DELTA, no flag but "written quickly"
    if h[0] != 3 || h[1] != 0 || h[2] & !QUICK_FLAG != 0 {
        return None;
    }
    let raw = u32_at(h, 20)?;
    let mut off = STEP_FIXED;
    let n = u16_at(h, off)?; // label
    std::str::from_utf8(h.get(off + 2..off + 2 + n)?).ok()?;
    off += 2 + n;
    for _ in 0..2 {
        // mode, target
        let n = *h.get(off)? as usize;
        std::str::from_utf8(h.get(off + 1..off + 1 + n)?).ok()?;
        off += 1 + n;
    }
    if u32_at(h, off)? != 0 {
        return None; // extra JSON: Python reads it
    }
    off += 4;
    let nd = u16_at(h, off)?;
    off += 2;
    if off != hl {
        return None;
    }
    Some((nd, raw, &blob[10 + hl..]))
}

/// Where the raw body of a step is, as codec.decompress(payload, raw) would return it: the
/// payload itself when stored as is (Some(true)), or one zstd frame of exactly `raw` bytes,
/// decompressed into `buf` (Some(false)).
pub fn step_body(payload: &[u8], raw: usize, dctx: &mut zstd_safe::DCtx<'static>, buf: &mut Vec<u8>) -> Option<bool> {
    let (&cid, data) = payload.split_first()?;
    let raw64 = raw as u64;
    if raw64 > MAX_RAW || raw64 > 65536 * data.len() as u64 + 65536 {
        return None;
    }
    match cid {
        0 => (data.len() == raw).then_some(true),
        3 | 4 => {
            if zstd_safe::get_frame_content_size(data).ok()?? != raw64 {
                return None;
            }
            if zstd_safe::find_frame_compressed_size(data).ok()? != data.len() {
                return None; // more than one frame, or trailing bytes: Python decides
            }
            buf.clear();
            buf.try_reserve_exact(raw).ok()?;
            let n = dctx.decompress(buf, data).ok()?;
            (n == raw && buf.len() == raw).then_some(false)
        }
        _ => None, // zlib, lz4: Python
    }
}

/// One step decoded and checked, ready to apply (buffers are reused from step to step).
#[derive(Default)]
pub struct Decoded {
    ok: bool,
    stored: bool, // the body is the blob's payload (stored as is), not `buf`
    buf: Vec<u8>,
    recs: Vec<Rec>,
    idx: Vec<u32>,
}

impl Decoded {
    fn body<'a>(&'a self, blob: &'a [u8]) -> &'a [u8] {
        if self.stored {
            let hl = u16::from_le_bytes([blob[8], blob[9]]) as usize;
            &blob[10 + hl + 1..]
        } else {
            &self.buf
        }
    }
}

/// Header, body and records of one step, all checked (d.ok false: not taken).
pub fn decode_step(blob: &[u8], arrs: &[Arr], dctx: &mut zstd_safe::DCtx<'static>, d: &mut Decoded) {
    d.ok = false;
    let Some((nd, raw, payload)) = step_header(blob) else { return };
    let Some(stored) = step_body(payload, raw, dctx, &mut d.buf) else { return };
    d.stored = stored;
    let body = if stored { &payload[1..] } else { &d.buf[..] };
    d.ok = step_records(body, nd, arrs, &mut d.recs, &mut d.idx).is_some();
}

/// Parses and checks every record of the body against the arrays; indices are decoded into
/// `idx`. None if any record isn't one this path takes, or is damaged.
pub fn step_records(body: &[u8], nd: usize, arrs: &[Arr], recs: &mut Vec<Rec>, idx: &mut Vec<u32>) -> Option<()> {
    recs.clear();
    idx.clear();
    let mut off = 0usize;
    for _ in 0..nd {
        let hdr = body.get(off..off + REC_HDR)?;
        if &hdr[..2] != REC_MAGIC {
            return None;
        }
        let (flags, isz, w, code) = (hdr[2], hdr[3] as usize, hdr[4] as usize, hdr[5]);
        let klen = u16_at(hdr, 6)?;
        let k = u32_at(hdr, 8)?;
        let ilen = u32_at(hdr, 12)?;
        // exists on both sides (the array stays); any other flag, size or width: Python
        if flags & !7 != 0 || flags & 3 != 3 || !matches!(isz, 1 | 2 | 4 | 8) || w == 0 || w > MAX_WIDTH {
            return None;
        }
        off += REC_HDR;
        let key = body.get(off..off + klen)?;
        std::str::from_utf8(key).ok()?;
        off += klen;
        let a = arrs.iter().position(|a| a.key == key)?;
        if k == 0 {
            recs.push(Rec { arr: a, isz, w, k: 0, vals: (0, 0), idx: 0, xor: false });
            continue;
        }
        let row = isz * w;
        let nx = (k as u128) * row as u128;
        let stop = off as u128 + ilen as u128 + w as u128 + nx;
        if stop > body.len() as u128 {
            return None;
        }
        let stop = stop as usize;
        let arr = &arrs[a];
        if arr.isz != isz || arr.len % row != 0 {
            return None;
        }
        let add = flags & 4 != 0;
        let vin = &body[off + ilen..stop];
        check_tags(&vin[..w], add).ok()?;
        let at = idx.len();
        idx.try_reserve(k).ok()?;
        idx.resize(at + k, 0);
        let out = &mut idx[at..];
        // SAFETY: the same memory as bytes (u8 has no alignment; the target is little-endian)
        let ob = unsafe { std::slice::from_raw_parts_mut(out.as_mut_ptr() as *mut u8, k * 4) };
        decode_idx(code, &body[off..off + ilen], k, ob).ok()?;
        // decoded indices always increase: the last one is the largest
        if out[k - 1] as usize >= arr.len / row {
            return None;
        }
        recs.push(Rec { arr: a, isz, w, k, vals: (off + ilen, stop), idx: at, xor: !add });
        off = stop;
    }
    (off == body.len()).then_some(())
}

/// An unsigned value of 1, 2, 4 or 8 bytes, for the typed path of apply_steps.
pub trait Lane: Copy + Default {
    const N: usize;
    fn or_byte(self, p: u8, b: usize) -> Self;
    fn unzz(self) -> Self;
    fn wadd(self, o: Self) -> Self;
    fn wsub(self, o: Self) -> Self;
    fn xor(self, o: Self) -> Self;
}

macro_rules! lane {
    ($t:ty, $n:expr) => {
        impl Lane for $t {
            const N: usize = $n;
            #[inline(always)]
            fn or_byte(self, p: u8, b: usize) -> Self {
                self | ((p as $t) << (8 * b))
            }
            #[inline(always)]
            fn unzz(self) -> Self {
                (self >> 1) ^ (0 as $t).wrapping_sub(self & 1)
            }
            #[inline(always)]
            fn wadd(self, o: Self) -> Self {
                self.wrapping_add(o)
            }
            #[inline(always)]
            fn wsub(self, o: Self) -> Self {
                self.wrapping_sub(o)
            }
            #[inline(always)]
            fn xor(self, o: Self) -> Self {
                self ^ o
            }
        }
    };
}
lane!(u8, 1);
lane!(u16, 2);
lane!(u32, 4);
lane!(u64, 8);

#[inline(always)]
pub fn undo_t<L: Lane, const T: usize>(col: &mut [L], acc: &mut [L; 3]) {
    for x in col.iter_mut() {
        let mut y = x.unzz();
        for a in acc[..T].iter_mut() {
            *a = a.wadd(y);
            y = *a;
        }
        *x = y;
    }
}

/// decode_apply on an aligned array: a chunk of every component is decoded, then the chunk's
/// rows are updated in one pass (OP 0 xor, 1 add, 2 subtract, wrapping).
/// W: the width when it is 1 to 4 (the compiler unrolls the rows), 0 for any other.
pub fn decode_apply_t<L: Lane, const OP: u8, const W: usize>(vin: &[u8], k: usize, w: usize, idx: &[u32], dst: &mut [L], tmp: &mut Vec<L>) {
    let w = if W > 0 { W } else { w };
    let (tags, planes) = vin.split_at(w);
    tmp.clear();
    tmp.resize(w * CHUNK, L::default());
    let mut acc = [[L::default(); 3]; MAX_WIDTH];
    let mut s = 0;
    while s < k {
        let n = CHUNK.min(k - s);
        for c in 0..w {
            let col = &mut tmp[c * CHUNK..c * CHUNK + n];
            let pl = |b: usize| {
                let at = (c * L::N + b) * k + s;
                &planes[at..at + n]
            };
            // the bytes of each value from its planes (zipped: no index checks, vectorised)
            match L::N {
                1 => {
                    for (x, &a) in col.iter_mut().zip(pl(0)) {
                        *x = L::default().or_byte(a, 0);
                    }
                }
                2 => {
                    for ((x, &a), &b) in col.iter_mut().zip(pl(0)).zip(pl(1)) {
                        *x = L::default().or_byte(a, 0).or_byte(b, 1);
                    }
                }
                4 => {
                    for ((((x, &a), &b), &c2), &d) in col.iter_mut().zip(pl(0)).zip(pl(1)).zip(pl(2)).zip(pl(3)) {
                        *x = L::default().or_byte(a, 0).or_byte(b, 1).or_byte(c2, 2).or_byte(d, 3);
                    }
                }
                _ => {
                    col.fill(L::default());
                    for b in 0..L::N {
                        for (x, &p) in col.iter_mut().zip(pl(b)) {
                            *x = x.or_byte(p, b);
                        }
                    }
                }
            }
            let a = &mut acc[c];
            match tags[c] {
                0 => undo_t::<L, 0>(col, a),
                1 => undo_t::<L, 1>(col, a),
                2 => undo_t::<L, 2>(col, a),
                3 => undo_t::<L, 3>(col, a),
                _ => {}
            }
        }
        for (i, &r) in idx[s..s + n].iter().enumerate() {
            let row = &mut dst[r as usize * w..r as usize * w + w];
            for (c, x) in row.iter_mut().enumerate() {
                let d = tmp[c * CHUNK + i];
                *x = match OP {
                    0 => x.xor(d),
                    1 => x.wadd(d),
                    _ => x.wsub(d),
                };
            }
        }
        s += n;
    }
}

pub fn decode_apply_lane<L: Lane>(vin: &[u8], k: usize, w: usize, idx: &[u32], dst: &mut [u8], op: u8, tmp: &mut Vec<L>) -> bool {
    // SAFETY: any bit pattern is a valid unsigned integer; align_to_mut only hands out the
    // aligned middle part, and the whole buffer must be that part.
    let (pre, mid, post) = unsafe { dst.align_to_mut::<L>() };
    if !pre.is_empty() || !post.is_empty() {
        return false;
    }
    macro_rules! by_w {
        ($op:expr) => {
            match w {
                1 => decode_apply_t::<L, $op, 1>(vin, k, w, idx, mid, tmp),
                2 => decode_apply_t::<L, $op, 2>(vin, k, w, idx, mid, tmp),
                3 => decode_apply_t::<L, $op, 3>(vin, k, w, idx, mid, tmp),
                4 => decode_apply_t::<L, $op, 4>(vin, k, w, idx, mid, tmp),
                _ => decode_apply_t::<L, $op, 0>(vin, k, w, idx, mid, tmp),
            }
        };
    }
    match op {
        0 => by_w!(0),
        1 => by_w!(1),
        _ => by_w!(2),
    }
    true
}

#[derive(Default)]
pub struct Scratch {
    t1: Vec<u8>,
    t2: Vec<u16>,
    t4: Vec<u32>,
    t8: Vec<u64>,
}

/// Decodes the values of a record and applies them to the rows `idx` of `dst` in place.
pub fn decode_apply_any(isz: usize, vin: &[u8], k: usize, w: usize, idx: &[u32], dst: &mut [u8], op: u8, sc: &mut Scratch) {
    let typed = match isz {
        1 => decode_apply_lane::<u8>(vin, k, w, idx, dst, op, &mut sc.t1),
        2 => decode_apply_lane::<u16>(vin, k, w, idx, dst, op, &mut sc.t2),
        4 => decode_apply_lane::<u32>(vin, k, w, idx, dst, op, &mut sc.t4),
        _ => decode_apply_lane::<u64>(vin, k, w, idx, dst, op, &mut sc.t8),
    };
    if !typed {
        // an array not aligned to its item size (numpy's are, unless made from an offset buffer)
        // SAFETY: u32 to bytes, same memory
        let iv = unsafe { std::slice::from_raw_parts(idx.as_ptr() as *const u8, idx.len() * 4) };
        by_size!(isz, decode_apply(vin, k, w, iv, dst, op));
    }
}

pub fn decode_apply<const N: usize>(vin: &[u8], k: usize, w: usize, iv: &[u8], dst: &mut [u8], op: u8) {
    decode_cols::<N>(vin, k, w, |e, c, d| {
        let at = idx_at(iv, e) as usize * w + c;
        let x = rd::<N>(dst, at);
        let y = match op {
            0 => x ^ d,
            1 => x.wrapping_add(d),
            _ => x.wrapping_sub(d),
        };
        wr::<N>(dst, at, y & mask::<N>());
    });
}
pub const MAX_THREADS: usize = 3;
/// Helper threads only pay off when each step is a lot of work and there are many of them:
/// measured on a busy 4-core machine, a drag over 50-step jumps and any jump at 100k vertices
/// (about 4 KB a step) got slower with them, a 3,000-step jump at 1M vertices (about 20 KB a
/// step) faster. Below these, the calling thread does everything.
pub const MIN_STEP_BYTES: usize = 16 << 10;
pub const MIN_RUN_BYTES: usize = 4 << 20;

pub fn auto_threads(blobs: &[&[u8]]) -> usize {
    let total: usize = blobs.iter().map(|b| b.len()).sum();
    if blobs.len() < 64 || total < MIN_RUN_BYTES || total / blobs.len() < MIN_STEP_BYTES {
        return 0;
    }
    let cores = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1);
    cores.saturating_sub(1).min(MAX_THREADS)
}

/// Applies one decoded step (checked: nothing here can fail).
pub fn apply_decoded(blob: &[u8], d: &Decoded, arrs: &[Arr], touched: &mut [bool], forward: bool, sc: &mut Scratch) {
    let body = d.body(blob);
    for r in d.recs.iter() {
        touched[r.arr] = true;
        if r.k == 0 {
            continue;
        }
        let a = &arrs[r.arr];
        // SAFETY: `ptr`/`len` describe a writable buffer exported by a live array (the view is
        // held by apply_steps for the whole call) that overlaps no other array's buffer and none
        // of the blobs (bytes objects are immutable, numpy can't export them writable). Only this
        // thread writes to it, one record at a time.
        let dst = unsafe { std::slice::from_raw_parts_mut(a.ptr as *mut u8, a.len) };
        let op = if r.xor { 0 } else if forward { 1 } else { 2 };
        let (vin, iv) = (&body[r.vals.0..r.vals.1], &d.idx[r.idx..r.idx + r.k]);
        decode_apply_any(r.isz, vin, r.k, r.w, iv, dst, op, sc);
    }
}

pub fn run_steps(blobs: &[&[u8]], arrs: &[Arr], touched: &mut [bool], forward: bool, nt: usize) -> usize {
    let mut sc = Scratch::default();
    if nt == 0 || blobs.len() < 2 {
        let mut dctx = zstd_safe::DCtx::create();
        let mut d = Decoded::default();
        for (i, blob) in blobs.iter().enumerate() {
            decode_step(blob, arrs, &mut dctx, &mut d);
            if !d.ok {
                return i;
            }
            apply_decoded(blob, &d, arrs, touched, forward, &mut sc);
        }
        return blobs.len();
    }
    // helper t decodes steps t, t + nt, t + 2 nt, ... into a channel of AHEAD; the decoded steps
    // come back to it for reuse. Memory: at most nt * (AHEAD + 2) decoded steps at a time.
    const AHEAD: usize = 2;
    use std::sync::mpsc::{channel, sync_channel};
    std::thread::scope(|scope| {
        let mut rx = Vec::new();
        let mut back = Vec::new();
        for t in 0..nt {
            let (tx, r) = sync_channel::<Box<Decoded>>(AHEAD);
            let (btx, brx) = channel::<Box<Decoded>>();
            rx.push(r);
            back.push(btx);
            scope.spawn(move || {
                let mut dctx = zstd_safe::DCtx::create();
                for i in (t..blobs.len()).step_by(nt) {
                    let mut d = brx.try_recv().unwrap_or_default();
                    decode_step(blobs[i], arrs, &mut dctx, &mut d);
                    let ok = d.ok;
                    if tx.send(d).is_err() || !ok {
                        return; // the caller stopped, or this step isn't taken: no later step is
                    }
                }
            });
        }
        let mut done = blobs.len();
        for (i, blob) in blobs.iter().enumerate() {
            let Ok(d) = rx[i % nt].recv() else {
                done = i;
                break;
            };
            if !d.ok {
                done = i;
                break;
            }
            apply_decoded(blob, &d, arrs, touched, forward, &mut sc);
            let _ = back[i % nt].send(d);
        }
        drop(rx); // wakes any helper waiting to hand over a step
        done
    })
}

/// The bytes of one row of `w` values of `isz` bytes, or why not.
pub fn row_size(isz: usize, w: usize) -> Result<usize, &'static str> {
    if !matches!(isz, 1 | 2 | 4 | 8) || w == 0 {
        return Err("hindsight_native: item size must be 1, 2, 4 or 8 and width at least 1");
    }
    isz.checked_mul(w).ok_or("hindsight_native: width too large")
}

/// apply's work on the target's bytes (none shared with `iv` or `v`): Ok(false), untouched, when the sizes don't match;
/// an index past the end is an error naming it.
pub fn apply_into(dst: &mut [u8], iv: &[u8], v: &[u8], isz: usize, w: usize, xor: bool, forward: bool) -> Result<bool, String> {
    let row = row_size(isz, w)?;
    let k = iv.len() / 4;
    if iv.len() % 4 != 0 || k.checked_mul(row) != Some(v.len()) || dst.len() % row != 0 {
        return Ok(false);
    }
    let n = dst.len() / row;
    let mut prev: i64 = -1;
    let mut sorted = true;
    for j in 0..k {
        let i = idx_at(iv, j) as i64;
        if i as usize >= n {
            // names the last index when it is out of range too (what delta.apply reported)
            let at = idx_at(iv, k - 1) as usize;
            let shown = if at >= n { at } else { i as usize };
            return Err(format!("index {shown} out of range ({n})"));
        }
        sorted &= i > prev;
        prev = i;
    }
    if !sorted {
        // unsorted or repeated indices: gather the rows, combine, scatter in order (a repeated
        // index keeps the last write, computed from the rows as they were before the call)
        by_size!(isz, apply_scatter(dst, iv, v, w, xor, forward));
        return Ok(true);
    }
    let op = if xor { 0 } else if forward { 1 } else { 2 };
    let typed = match isz {
        1 => apply_lane::<u8>(dst, iv, v, w, op),
        2 => apply_lane::<u16>(dst, iv, v, w, op),
        4 => apply_lane::<u32>(dst, iv, v, w, op),
        _ => apply_lane::<u64>(dst, iv, v, w, op),
    };
    if !typed {
        by_size!(isz, apply_rows(dst, iv, v, w, xor, forward));
    }
    Ok(true)
}

/// unpack's work: a format 3 record body (k >= 1) decoded into `io` (k uint32) and `vo` (k * width values), every
/// size checked first; damage is delta.py's CorruptDelta message.
#[allow(clippy::too_many_arguments)]
pub fn unpack_into(iv: &[u8], code: u8, k: usize, vin: &[u8], isz: usize, w: usize, add: bool, io: &mut [u8], vo: &mut [u8]) -> Result<(), &'static str> {
    let row = row_size(isz, w)?;
    let nx = k.checked_mul(row).ok_or("hindsight_native.unpack: too large")?;
    if k == 0 || io.len() != k * 4 || vo.len() != nx || vin.len() != w + nx {
        return Err("hindsight_native.unpack: sizes don't match");
    }
    decode_idx(code, iv, k, io)?;
    by_size!(isz, decode_vals(vin, k, w, add, vo))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn le(v: &[u16]) -> Vec<u8> {
        v.iter().flat_map(|x| x.to_le_bytes()).collect()
    }

    #[test]
    fn row_size_takes_the_four_item_sizes_and_a_width() {
        assert_eq!(row_size(2, 3), Ok(6));
        assert!(row_size(3, 1).is_err() && row_size(4, 0).is_err() && row_size(8, usize::MAX).is_err());
    }

    #[test]
    fn apply_into_takes_repeated_indices_as_numpy_does_and_names_a_bad_one() {
        let mut a = le(&[10, 20, 30]);
        let (iv, v): (Vec<u8>, Vec<u8>) = ([2u32, 0, 2].iter().flat_map(|i| i.to_le_bytes()).collect(), le(&[1, 2, 3]));
        assert_eq!(apply_into(&mut a, &iv, &v, 2, 1, false, true), Ok(true));
        assert_eq!(a, le(&[12, 20, 33])); // the last write to row 2 wins, from the row as it was
        assert_eq!(apply_into(&mut a, &iv, &v[..4], 2, 1, false, true), Ok(false)); // a value short: untouched
        let far: Vec<u8> = [0u32, 5].iter().flat_map(|i| i.to_le_bytes()).collect();
        assert_eq!(apply_into(&mut a, &far, &v[..4], 2, 1, true, true), Err("index 5 out of range (3)".into()));
        assert_eq!(a, le(&[12, 20, 33]));
    }

    #[test]
    fn apply_into_takes_buffers_that_start_at_an_odd_address() {
        // `bytes` one past an even address: no item in it is where the processor wants it
        fn odd(bytes: &[u8]) -> (Vec<u8>, std::ops::Range<usize>) {
            let mut v = vec![0u8; bytes.len() + 1];
            let at = 1 - (v.as_ptr() as usize & 1);
            v[at..at + bytes.len()].copy_from_slice(bytes);
            (v, at..at + bytes.len())
        }
        for isz in [1usize, 2, 4, 8] {
            for xor in [false, true] {
                let vals: Vec<u8> = (1..=(2 * 2 * isz) as u8).collect();
                let (mut a, ar) = odd(&vec![0u8; 3 * 2 * isz]);
                let (iv, ir) = odd(&[0u32, 2].iter().flat_map(|i| i.to_le_bytes()).collect::<Vec<u8>>());
                let (v, vr) = odd(&vals);
                assert_eq!(apply_into(&mut a[ar.clone()], &iv[ir.clone()], &v[vr.clone()], isz, 2, xor, true), Ok(true));
                let row = 2 * isz;
                assert_eq!(a[ar.clone()], [&vals[..row], &vec![0u8; row][..], &vals[row..]].concat());
                assert_eq!(apply_into(&mut a[ar.clone()], &iv[ir], &v[vr], isz, 2, xor, false), Ok(true));
                assert_eq!(a[ar], vec![0u8; 3 * row]);
            }
        }
    }

    #[test]
    fn unpack_into_reverses_pack_and_checks_every_size() {
        let (iv, v) = ([1u32, 4, 5].iter().flat_map(|i| i.to_le_bytes()).collect::<Vec<u8>>(), le(&[7, 9, 65535]));
        let (code, ib) = pack_index(&iv, 3).expect("sorted");
        let mut tv = vec![0u8; 1 + v.len()];
        pack_vals::<2>(&v, 3, 1, true, &mut tv);
        let (mut io, mut vo) = (vec![0u8; 12], vec![0u8; 6]);
        assert_eq!(unpack_into(&ib, code, 3, &tv, 2, 1, true, &mut io, &mut vo), Ok(()));
        assert_eq!((io.clone(), vo.clone()), (iv, v));
        assert_eq!(unpack_into(&ib, code, 0, &tv, 2, 1, true, &mut io, &mut vo), Err("hindsight_native.unpack: sizes don't match"));
        assert_eq!(unpack_into(&ib, code, 3, &tv, 2, 1, true, &mut io[..8], &mut vo), Err("hindsight_native.unpack: sizes don't match"));
        assert_eq!(unpack_into(&ib[..1], code, 3, &tv, 2, 1, true, &mut io, &mut vo), Err(E_CUT));
    }
}
