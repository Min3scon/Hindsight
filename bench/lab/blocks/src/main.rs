//! Lab only: one block form for small steps of both apps, and one part form that repairs a damaged stretch.
//!     blocks-lab STEPS.bin...      ([u32 length][content] per step, from dump.py)
//! A step's text is cut into a template (kept once a block) and its values; every value position is a column.
use std::collections::HashMap;
use std::time::Instant;

// ---------------------------------------------------------------- bytes
#[derive(Default)]
struct W(Vec<u8>);
impl W {
    fn var(&mut self, mut x: u128) { while x > 127 { self.0.push(x as u8 | 128); x >>= 7 } self.0.push(x as u8) }
    fn zig(&mut self, x: i64) { self.var(((x << 1) ^ (x >> 63)) as u64 as u128) }
    fn bytes(&mut self, b: &[u8]) { self.var(b.len() as u128); self.0.extend(b) }
}
struct R<'a>(&'a [u8], usize);
impl<'a> R<'a> {
    fn var(&mut self) -> u128 { let (mut x, mut s) = (0, 0); loop { let b = self.0[self.1]; self.1 += 1; x |= ((b & 127) as u128) << s; s += 7; if b < 128 { return x } } }
    fn n(&mut self) -> usize { self.var() as usize }
    fn zig(&mut self) -> i64 { let x = self.var() as u64; (x >> 1) as i64 ^ -((x & 1) as i64) }
    fn take(&mut self, n: usize) -> &'a [u8] { self.1 += n; &self.0[self.1 - n..self.1] }
    fn bytes(&mut self) -> &'a [u8] { let n = self.n(); self.take(n) }
}
fn zip(b: &[u8], lv: i32) -> Vec<u8> { let mut o = Vec::with_capacity(zstd_safe::compress_bound(b.len())); zstd_safe::compress(&mut o, b, lv).unwrap(); o }
fn unzip(b: &[u8], n: usize) -> Vec<u8> { let mut o = Vec::with_capacity(n); zstd_safe::decompress(&mut o, b).unwrap(); o }

// ---------------------------------------------------------------- text <-> template and values
/// 1 = a number or 32 hex digits; 2 = a string value's pattern, followed by one 3 for each value inside it.
fn values<'a>(s: &'a [u8], t: &mut Vec<u8>, v: &mut Vec<Vec<u8>>, mark: u8) {
    let mut i = 0;
    while i < s.len() {
        let hex = s[i..].iter().take(33).take_while(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')).count();
        let d = s[i] == b'-' && s.get(i + 1).map_or(false, |c| c.is_ascii_digit()) || s[i].is_ascii_digit();
        let mut j = i + 1;
        if hex == 32 { j = i + 32 } else if d {
            while j < s.len() && (matches!(s[j], b'0'..=b'9' | b'.') || matches!(s[j], b'e' | b'E') && s.get(j + 1).map_or(false, |c| matches!(c, b'+' | b'-' | b'0'..=b'9'))
                || matches!(s[j], b'+' | b'-') && matches!(s[j - 1], b'e' | b'E')) { j += 1 }
        } else { t.push(s[i]); i = j; continue }
        t.push(mark); v.push(s[i..j].to_vec()); i = j;
    }
}
fn cut(s: &[u8]) -> (Vec<u8>, Vec<Vec<u8>>) {
    if s.iter().any(|&c| (1..4).contains(&c)) { return (vec![2], vec![s.to_vec()]) }   // not text of ours: kept whole
    let (mut t, mut v, mut i, mut from) = (vec![], vec![], 0, 0);
    while i < s.len() {
        if s[i] != b'"' { i += 1; continue }
        let mut j = i + 1;
        while j < s.len() && s[j] != b'"' { j += if s[j] == b'\\' { 2 } else { 1 } }
        if j >= s.len() { break }
        values(&s[from..i], &mut t, &mut v, 1);
        if s.get(j + 1) == Some(&b':') { t.extend(&s[i..=j]) } else {
            let (mut p, mut q) = (vec![], vec![]);
            values(&s[i + 1..j], &mut p, &mut q, 1);
            t.push(b'"');
            if p == [1] { t.push(1) } else { t.push(2); v.push(p); t.extend(q.iter().map(|_| 3)) }
            v.append(&mut q); t.push(b'"');
        }
        i = j + 1; from = i;
    }
    values(&s[from..], &mut t, &mut v, 1);
    (t, v)
}
fn join(t: &[u8], v: &[Vec<u8>], raw: bool, out: &mut Vec<u8>) {
    if raw { out.extend(&v[0]); return }
    let mut k = 0;
    for &c in t {
        match c { 1 => { out.extend(&v[k]); k += 1 } 3 => {}
            2 => { let p = k; k += 1; for &d in &v[p] { if d == 1 { out.extend(&v[k]); k += 1 } else { out.push(d) } } }
            c => out.push(c) }
    }
}

// ---------------------------------------------------------------- one value as a number: only when it gives the same text
const S: u8 = 7;
fn enc(c: u8, s: &str) -> Option<u128> {
    let v = match c {
        0 => s.parse::<i64>().ok()? as u64 as u128,
        1 | 2 => s.parse::<f32>().ok()?.to_bits() as u128,
        3 | 4 => (s.parse::<f64>().ok()? as f32).to_bits() as u128,
        5 => s.parse::<f64>().ok()?.to_bits() as u128,
        _ => if s.len() == 32 { u128::from_str_radix(s, 16).ok()? } else { return None },
    };
    let mut o = String::new(); dec(c, v, &mut o); (o == s).then_some(v)
}
fn dec(c: u8, v: u128, o: &mut String) {
    use std::fmt::Write;
    match c { 0 => write!(o, "{}", v as u64 as i64), 1 => write!(o, "{}", f32::from_bits(v as u32)), 2 => write!(o, "{:?}", f32::from_bits(v as u32)),
        3 => write!(o, "{}", f32::from_bits(v as u32) as f64), 4 => write!(o, "{:?}", f32::from_bits(v as u32) as f64),
        5 => write!(o, "{:?}", f64::from_bits(v as u64)), _ => write!(o, "{:032x}", v) }.unwrap()
}
fn kind(c: u8) -> u8 { if (1..5).contains(&c) { 1 } else { c } }
/// A cell: Some(value) of its column's class, or None and the text's number.
#[derive(Clone, Copy, PartialEq)]
struct Cell(bool, u128);
#[derive(Clone, Copy, Default)]
struct Col { class: u8, how: u8, j: u8, k: u8 }   // how: 0 as it is, 1 = value j of this step, 2 = value j of the last step with the same k, 3 = j with two decimals
const ANY: u8 = 255;

fn seal(steps: &[&[u8]], lv: i32) -> (Vec<u8>, [usize; 6]) {
    let (mut tids, mut texts, mut sid, mut which) = (HashMap::new(), W::default(), HashMap::<Vec<u8>, u128>::new(), W::default());
    let mut groups: Vec<Vec<Vec<Vec<u8>>>> = vec![];
    for s in steps {
        let (t, v) = cut(s);
        let (t, v) = if v.len() > 250 { (vec![2], vec![s.to_vec()]) } else { (t, v) };
        let n = tids.len();
        let id = *tids.entry(t.clone()).or_insert(n);
        if id == n { texts.bytes(&t); groups.push(vec![]) }
        which.var(id as u128); groups[id].push(v);
    }
    let (mut ctl, mut flags, mut ints, mut f32s, mut ids, mut strs) = (W::default(), W::default(), W::default(), vec![], W::default(), W::default());
    let mut hexes = vec![];
    for g in &groups {
        let (n, m) = (g.len(), g[0].len());
        ctl.var(m as u128);
        let mut cols = vec![Col::default(); m];
        let mut cells: Vec<Vec<Cell>> = vec![];
        for s in 0..m {
            let mut best = (S, 0, vec![]);
            for c in 0..7u8 {
                let v: Vec<_> = g.iter().map(|r| std::str::from_utf8(&r[s]).ok().and_then(|x| enc(c, x))).collect();
                let ok = v.iter().flatten().count();
                if ok * 2 > n && ok > best.1 { best = (c, ok, v) }
                if best.1 == n { break }
            }
            cols[s].class = best.0;
            cells.push((0..n).map(|r| match best.2.get(r).copied().flatten() { Some(v) => Cell(true, v), None => {
                let k = sid.len() as u128; Cell(false, *sid.entry(g[r][s].clone()).or_insert_with(|| { strs.bytes(&g[r][s]); k })) } }).collect());
        }
        // Which values are worth asking "the last step with the same ...": those that repeat, most different ones first.
        let mut keys: Vec<(usize, usize)> = (0..m).filter(|&s| matches!(cols[s].class, 0 | 6 | S)).map(|s| {
            let d = cells[s].iter().map(|c| c.1).collect::<std::collections::HashSet<_>>().len(); (d, s) }).filter(|x| x.0 > 1 && x.0 < n).collect();
        keys.sort_by(|a, b| b.cmp(a)); keys.truncate(6);
        let prev: Vec<(u8, Vec<usize>)> = std::iter::once((ANY, (0..n).map(|r| r.wrapping_sub(1)).collect())).chain(keys.iter().map(|&(_, k)| {
            let mut last = HashMap::new(); (k as u8, (0..n).map(|r| last.insert((cells[k][r].0, cells[k][r].1), r).unwrap_or(usize::MAX)).collect()) })).collect();
        let near = |r: usize, s: usize, j: usize| cells[s][r].0 && cells[j][r].0 && format!("{:.2}", f32::from_bits(cells[j][r].1 as u32)).as_bytes() == &g[r][s][..];
        for s in 0..m { if kind(cols[s].class) == 1 {
            for j in 0..m { if j != s && kind(cols[j].class) == 1 && cols[j].how != 3 && near(0, s, j) && (0..n).filter(|&r| near(r, s, j)).count() * 10 > n * 9
                && (0..n).any(|r| cells[s][r] != cells[j][r]) { cols[s].how = 3; cols[s].j = j as u8; break } }
        } }
        // A column that others are rounded from may not be rounded itself.
        for s in 0..m { if cols[s].how == 3 && cols[cols[s].j as usize].how == 3 { cols[s].how = 0 } }
        for s in 0..m { if cols[s].how == 3 { continue }
            let mut best = (n / 8, 0, 0, 0);
            for j in 0..m { if cols[j].how == 3 || kind(cols[j].class) != kind(cols[s].class) { continue }
                if j < s { let h = (0..n).filter(|&r| cells[s][r] == cells[j][r]).count(); if h > best.0 { best = (h, 1, j, 0) } }
                for (k, p) in &prev { if *k != ANY && *k as usize >= s { continue }
                    let h = (0..n).filter(|&r| p[r] < n && cells[s][r] == cells[j][p[r]]).count(); if h > best.0 { best = (h, 2, j, *k) } }
            }
            (cols[s].how, cols[s].j, cols[s].k) = (best.1, best.2 as u8, best.3);
        }
        for s in 0..m { let c = cols[s]; ctl.0.extend([c.class | c.how << 4]); if c.how > 0 { ctl.0.push(c.j) } if c.how == 2 { ctl.0.push(c.k) } }
        for s in 0..m {
            let c = cols[s];
            let hit: Vec<bool> = (0..n).map(|r| match c.how { 1 => cells[s][r] == cells[c.j as usize][r], 3 => near(r, s, c.j as usize),
                2 => { let p = prev.iter().find(|p| p.0 == c.k).unwrap().1[r]; p < n && cells[s][r] == cells[c.j as usize][p] } _ => false }).collect();
            let bits = |f: &mut W, b: &[bool]| for x in b.chunks(8) { f.0.push(x.iter().enumerate().map(|(i, &b)| (b as u8) << i).sum()) };
            if c.how > 0 { let all = hit.iter().all(|&h| h); flags.0.push(all as u8); if !all { bits(&mut flags, &hit) } }
            let miss: Vec<Cell> = (0..n).filter(|&r| !hit[r]).map(|r| cells[s][r]).collect();
            if c.class != S { let all = miss.iter().all(|c| c.0); flags.0.push(all as u8); if !all { bits(&mut flags, &miss.iter().map(|c| c.0).collect::<Vec<_>>()) } }
            let mut last = 0i64;
            for x in miss { if !x.0 { ids.var(x.1) } else { match c.class { 0 | 5 => { ints.zig((x.1 as i64).wrapping_sub(last)); last = x.1 as i64 }
                6 => hexes.extend(x.1.to_be_bytes()), _ => f32s.push(x.1 as u32) } } }
        }
    }
    let planes: Vec<u8> = (0..4).rev().flat_map(|b| f32s.iter().map(move |v| (v >> (8 * b)) as u8)).collect();
    let mut all = W::default();
    all.var(steps.len() as u128); all.var(tids.len() as u128); all.var(sid.len() as u128);
    let parts = [&which.0, &ctl.0, &texts.0, &strs.0, &flags.0, &ids.0, &ints.0, &planes, &hexes];
    for p in parts { all.bytes(p) }
    let z = |b: &[u8]| zip(b, lv).len();
    let sizes = [z(&[&texts.0[..], &strs.0].concat()), z(&[&which.0[..], &ctl.0, &flags.0, &ids.0].concat()), z(&ints.0), z(&planes), hexes.len(), all.0.len()];
    let mut out = (all.0.len() as u32).to_le_bytes().to_vec(); out.extend(zip(&all.0, lv));
    (out, sizes)
}

fn open(b: &[u8]) -> Vec<Vec<u8>> {
    let all = unzip(&b[4..], u32::from_le_bytes(b[..4].try_into().unwrap()) as usize);
    let mut r = R(&all, 0);
    let (n, nt, ns) = (r.n(), r.n(), r.n());
    let p: Vec<&[u8]> = (0..9).map(|_| r.bytes()).collect();
    let (mut w, mut ctl, mut tx, mut st, mut fl, mut ids, mut ints) = (R(p[0], 0), R(p[1], 0), R(p[2], 0), R(p[3], 0), R(p[4], 0), R(p[5], 0), R(p[6], 0));
    let which: Vec<usize> = (0..n).map(|_| w.n()).collect();
    let tmpl: Vec<&[u8]> = (0..nt).map(|_| tx.bytes()).collect();
    let strs: Vec<&[u8]> = (0..ns).map(|_| st.bytes()).collect();
    let (nf, mut f, mut h) = (p[7].len() / 4, 0, 0);
    let mut done: Vec<std::vec::IntoIter<Vec<u8>>> = vec![];
    for t in 0..nt {
        let n = which.iter().filter(|&&x| x == t).count();
        let m = ctl.n();
        let cols: Vec<Col> = (0..m).map(|_| { let c = ctl.take(1)[0]; let how = c >> 4; let j = if how > 0 { ctl.take(1)[0] } else { 0 }; Col { class: c & 15, how, j, k: if how == 2 { ctl.take(1)[0] } else { 0 } } }).collect();
        let mut hits = vec![];
        let mut miss = vec![];
        for c in &cols {
            let mut bits = |n: usize, on: bool| -> Vec<bool> { if !on { return vec![false; n] } if fl.take(1)[0] == 1 { return vec![true; n] } let b = fl.take((n + 7) / 8); (0..n).map(|i| b[i / 8] >> (i % 8) & 1 == 1).collect() };
            let hit = bits(n, c.how > 0);
            let k = hit.iter().filter(|h| !**h).count();
            let ok = bits(k, c.class != S);
            let mut last = 0i64;
            miss.push(ok.iter().map(|&ok| Cell(ok, if !ok { ids.var() } else { match c.class {
                0 | 5 => { last = last.wrapping_add(ints.zig()); last as u64 as u128 }
                6 => { h += 16; u128::from_be_bytes(p[8][h - 16..h].try_into().unwrap()) }
                _ => { f += 1; (0..4).fold(0u32, |a, b| a << 8 | p[7][b * nf + f - 1] as u32) as u128 } } })).collect::<Vec<_>>().into_iter());
            hits.push(hit);
        }
        let mut cells = vec![vec![Cell(false, 0); m]; n];
        let mut keyed: HashMap<(u8, bool, u128), usize> = HashMap::new();
        let ks: Vec<u8> = { let mut k: Vec<u8> = cols.iter().filter(|c| c.how == 2 && c.k != ANY).map(|c| c.k).collect(); k.sort(); k.dedup(); k };
        let mut out = vec![];
        for r in 0..n {
            for s in 0..m { let c = cols[s];
                cells[r][s] = if !hits[s][r] { miss[s].next().unwrap() } else { match c.how { 1 => cells[r][c.j as usize],
                    2 => { let q = if c.k == ANY { r - 1 } else { let x = cells[r][c.k as usize]; keyed[&(c.k, x.0, x.1)] }; cells[q][c.j as usize] } _ => continue } };
            }
            for &k in &ks { let x = cells[r][k as usize]; keyed.insert((k, x.0, x.1), r); }
            let text: Vec<Vec<u8>> = (0..m).map(|s| { let (c, x) = (cols[s], cells[r][s]);
                if c.how == 3 && hits[s][r] { format!("{:.2}", f32::from_bits(cells[r][c.j as usize].1 as u32)).into_bytes() }
                else if !x.0 { strs[x.1 as usize].to_vec() } else { let mut o = String::with_capacity(24); dec(c.class, x.1, &mut o); o.into_bytes() } }).collect();
            let mut o = Vec::with_capacity(tmpl[t].len() * 2);
            join(tmpl[t], &text, tmpl[t] == [2], &mut o); out.push(o);
        }
        done.push(out.into_iter());
    }
    which.iter().map(|&t| done[t].next().unwrap()).collect()
}

// ---------------------------------------------------------------- the part: blocks and check bytes that repair one stretch
/// xor of all bytes whose place is the same modulo l, laid out so that a stretch across data and check bytes never meets itself.
fn parity(d: &[u8], l: usize) -> Vec<u8> {
    let mut x = vec![0u8; l];
    for c in d.chunks(l) { for (a, b) in x.iter_mut().zip(c) { *a ^= b } }
    x.rotate_left(d.len() % l); x
}
fn step8(t: &[u32; 256], c: u32) -> u32 { t[(c & 255) as usize] ^ c >> 8 }
/// Finds the stretch from the part's CRC-32 alone: O(n), nothing extra stored. `good` settles a chance match.
fn repair(d: &mut Vec<u8>, par: &[u8], crc: u32, good: impl Fn(&[u8]) -> bool) -> bool {
    let (n, l) = (d.len(), par.len());
    let mut e = parity(d, l); for (a, b) in e.iter_mut().zip(par) { *a ^= b }
    e.rotate_right(n % l);   // e[i % l] = what must be changed at place i of the stretch
    let want = crc32fast::hash(d) ^ crc;
    if want == 0 { return true }
    let mut t = [0u32; 256];
    for i in 0..256u32 { t[i as usize] = (0..8).fold(i, |c, _| if c & 1 == 1 { c >> 1 ^ 0xEDB88320 } else { c >> 1 }) }
    // The CRC difference that a byte v makes at place n-1-q is step8 applied q times to t[v]; walk the stretch from the end to the start.
    let mut pow = [0u32; 8]; for b in 0..8 { pow[b] = t[1 << b] }          // for the byte entering at the front
    let mut out = pow; let mut r = 0u32;
    let mul = |p: &[u32; 8], v: u8| (0..8).filter(|b| v >> b & 1 == 1).fold(0, |a, b| a ^ p[b]);
    for q in 0..n + l - 1 {   // the stretch covers places n-1-q ..= n-1-q+l-1, some of them past the end
        if q < n { r ^= mul(&pow, e[(n - 1 - q) % l]); for p in pow.iter_mut() { *p = step8(&t, *p) } }
        if q >= l { r ^= mul(&out, e[(n - 1 - (q - l)) % l]); for p in out.iter_mut() { *p = step8(&t, *p) } }
        if r == want && q < n {
            let from = n - 1 - q; let mut x = d.clone();
            for i in from..(from + l).min(n) { x[i] ^= e[i % l] }
            if crc32fast::hash(&x) == crc && good(&x) { *d = x; return true }
        }
    }
    false
}

struct Rng(u64);
impl Rng { fn n(&mut self, m: usize) -> usize { self.0 ^= self.0 << 13; self.0 ^= self.0 >> 7; self.0 ^= self.0 << 17; (self.0 >> 11) as usize % m } }

fn main() {
    for path in std::env::args().skip(1) {
        let raw = std::fs::read(&path).unwrap();
        let (mut steps, mut i) = (vec![], 0);
        while i < raw.len() { let n = u32::from_le_bytes(raw[i..i + 4].try_into().unwrap()) as usize; steps.push(&raw[i + 4..i + 4 + n]); i += 4 + n }
        let n = steps.len();
        println!("== {} ({} steps)", path.rsplit(['/', '\\']).next().unwrap(), n);
        for size in [16, 64, 128, 256, 512, 1024] {
            if size > 64 && size / 2 >= n { continue }
            let t = Instant::now();
            let (blocks, sizes): (Vec<_>, Vec<_>) = steps.chunks(size).map(|c| seal(c, 19)).unzip();
            let packed = t.elapsed().as_secs_f64() * 1e6 / n as f64;
            let total: usize = blocks.iter().map(|b| b.len() + 8).sum();   // 8: length and CRC-32 in the part's table
            let mut us = vec![];
            for (b, c) in blocks.iter().zip(steps.chunks(size)) {
                let mut best = f64::MAX;
                for _ in 0..3 { let t = Instant::now(); let o = open(b); best = best.min(t.elapsed().as_secs_f64() * 1e3); assert!(o.iter().zip(c).all(|(a, b)| a == b) && o.len() == c.len()); }
                us.push(best);
            }
            us.sort_by(f64::total_cmp);
            let s: Vec<f64> = (0..5).map(|k| sizes.iter().map(|s| s[k]).sum::<usize>() as f64 / n as f64).collect();
            println!("  block {:4}: {:6.2} B/step | texts {:.2} which+flags {:.2} ints {:.2} floats {:.2} ids {:.2} | open ms median {:.3} slowest in 100 {:.3} | pack {:.0} us/step",
                size, total as f64 / n as f64, s[0], s[1], s[2], s[3], s[4], us[us.len() / 2], us[us.len() * 99 / 100], packed);
            if size == 256 && n >= 2000 { damage(&blocks) }
        }
    }
}

/// One part of all blocks with a table (length, CRC-32), then random spots: how many blocks stay lost.
fn damage(blocks: &[Vec<u8>]) {
    let mut d = vec![];
    for b in blocks { d.extend((b.len() as u32).to_le_bytes()); d.extend(crc32fast::hash(b).to_le_bytes()) }
    let ends: Vec<(usize, usize, u32)> = { let mut a = d.len(); blocks.iter().map(|b| { let r = (a, a + b.len(), crc32fast::hash(b)); a += b.len(); r }).collect() };
    for b in blocks { d.extend(b) }
    let bad = |x: &[u8]| ends.iter().filter(|e| crc32fast::hash(&x[e.0..e.1]) != e.2).count();
    let crc = crc32fast::hash(&d);
    let mut g = Rng(88172645463325252);
    for l in [512usize, 4096] {
        let par = parity(&d, l);
        for spot in [1usize, 512, 4096, 6000] {
            let (mut before, mut after, mut worst, mut slow, mut fixed) = (0, 0, 0, 0f64, 0);
            for _ in 0..100 {
                let mut x = [&d[..], &par].concat(); let at = g.n(x.len() - spot + 1);
                for b in &mut x[at..at + spot] { *b = if spot == 1 { *b ^ (1 + g.n(255) as u8) } else { g.n(256) as u8 } }
                let p = x.split_off(d.len()); let b0 = bad(&x); before += b0; worst = worst.max(b0);
                let t = Instant::now(); let ok = repair(&mut x, &p, crc, |x| bad(x) == 0); slow = slow.max(t.elapsed().as_secs_f64() * 1e3);
                fixed += (ok && x == d) as usize; assert!(!ok || x == d); after += bad(&x);
            }
            println!("    part {} B, check bytes {}: spot {:4} B x100: blocks hit {:.2} on average, {} at most; whole again {}/100; blocks lost {:.2}; repair {:.0} ms at most",
                d.len(), l, spot, before as f64 / 100., worst, fixed, after as f64 / 100., slow);
        }
    }
}
