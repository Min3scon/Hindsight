//! Encoding 6 (#485, #471): up to 256 small steps in one block, and a part of blocks that repairs one damaged stretch
//! of up to 4,096 bytes. Byte layout: dev/FORMAT5_ENCODINGS.md. The engine knows no app fields: a step is text or any
//! bytes. A step is cut into a template (kept once a block) and its values; every value position is a column.

use std::borrow::Cow;
use std::collections::{HashMap, HashSet};
use std::fmt::Write;
use zstd_safe::{CCtx, CParameter};

pub const ENC6: u8 = 6;
/// Steps in a block, at most.
pub const BLOCK: usize = 256;
/// Bytes of a step that may go into a block; a larger one keeps its own form.
pub const MAX_STEP: usize = 64 << 10;
/// Bytes of a part's blocks, at most (the apps aim for 4 MiB).
pub const MAX_BODY: usize = 64 << 20;
/// Check bytes of a part: the longest stretch it repairs.
pub const CHECK: usize = 4096;
pub const PART_MAGIC: &[u8; 4] = b"HSB6";
const LEVEL: i32 = 19;
const MAX_VALUES: usize = 250;
/// Unpacked columns, at most: 256 steps of 64 KiB and room for their bookkeeping.
const MAX_COLUMNS: usize = 32 << 20;
const HEAD: usize = 28;
const ROW: usize = 12;

#[derive(Debug, PartialEq)]
pub enum BlockErr {
    /// A block of a later build.
    Unknown(u8),
    Damaged,
    Mem,
}
use BlockErr::{Damaged, Mem};
type Res<T> = Result<T, BlockErr>;

/// A block's steps, in order.
#[derive(Debug, Default)]
pub struct Steps {
    data: Vec<u8>,
    at: Vec<(usize, usize)>,
}
impl Steps {
    pub fn len(&self) -> usize {
        self.at.len()
    }
    pub fn is_empty(&self) -> bool {
        self.at.is_empty()
    }
    pub fn get(&self, i: usize) -> Option<&[u8]> {
        self.at.get(i).map(|&(a, b)| &self.data[a..b])
    }
    pub fn iter(&self) -> impl Iterator<Item = &[u8]> {
        self.at.iter().map(|&(a, b)| &self.data[a..b])
    }
}

// ---------------------------------------------------------------------------------- bytes
#[derive(Default)]
struct W(Vec<u8>);
impl W {
    fn var(&mut self, mut x: u128) {
        while x > 127 {
            self.0.push(x as u8 | 128);
            x >>= 7;
        }
        self.0.push(x as u8);
    }
    fn bytes(&mut self, b: &[u8]) {
        self.var(b.len() as u128);
        self.0.extend(b);
    }
    /// A column of yes or no: one byte when all are yes, else a bit each.
    fn bits(&mut self, b: &[bool]) {
        let all = b.iter().all(|&x| x);
        self.0.push(all as u8);
        if !all {
            self.0.extend(b.chunks(8).map(|c| c.iter().enumerate().fold(0, |a, (i, &x)| a | (x as u8) << i)));
        }
    }
}
/// What is left to read; every read is checked.
struct R<'a>(&'a [u8]);
impl<'a> R<'a> {
    fn take(&mut self, n: usize) -> Res<&'a [u8]> {
        if n > self.0.len() {
            return Err(Damaged);
        }
        let (a, b) = self.0.split_at(n);
        self.0 = b;
        Ok(a)
    }
    fn u8(&mut self) -> Res<u8> {
        Ok(self.take(1)?[0])
    }
    fn var(&mut self) -> Res<u128> {
        let mut x = 0;
        for s in (0..128).step_by(7) {
            let b = self.u8()?;
            x |= ((b & 127) as u128) << s;
            if b < 128 {
                return Ok(x);
            }
        }
        Err(Damaged)
    }
    /// A count or place of at most `max`.
    fn n(&mut self, max: usize) -> Res<usize> {
        usize::try_from(self.var()?).ok().filter(|&n| n <= max).ok_or(Damaged)
    }
    fn bytes(&mut self) -> Res<&'a [u8]> {
        let n = self.n(self.0.len())?;
        self.take(n)
    }
    fn bits(&mut self, n: usize) -> Res<Vec<bool>> {
        if self.u8()? == 1 {
            return Ok(vec![true; n]);
        }
        let b = self.take(n.div_ceil(8))?;
        Ok((0..n).map(|i| b[i / 8] >> (i % 8) & 1 == 1).collect())
    }
}

// ---------------------------------------------------------------------------------- text <-> template and values
/// Template bytes: 1 a number or 32 hex digits; 2 a string value's pattern, followed by one 3 for each value inside it.
fn values(s: &[u8], t: &mut Vec<u8>, v: &mut Vec<Vec<u8>>) {
    let digit = |i: usize| s.get(i).is_some_and(|c| c.is_ascii_digit());
    let mut i = 0;
    while i < s.len() {
        let hex = s[i..].iter().take(33).take_while(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')).count();
        let mut j = i + 1;
        if hex == 32 {
            j = i + 32;
        } else if digit(i) || s[i] == b'-' && digit(i + 1) {
            while j < s.len()
                && (digit(j)
                    || s[j] == b'.'
                    || matches!(s[j], b'e' | b'E') && (digit(j + 1) || matches!(s.get(j + 1), Some(b'+' | b'-')))
                    || matches!(s[j], b'+' | b'-') && matches!(s[j - 1], b'e' | b'E'))
            {
                j += 1;
            }
        } else {
            t.push(s[i]);
            i = j;
            continue;
        }
        t.push(1);
        v.push(s[i..j].to_vec());
        i = j;
    }
}

fn cut(s: &[u8]) -> (Vec<u8>, Vec<Vec<u8>>) {
    let whole = || (vec![2], vec![s.to_vec()]);
    if s.iter().any(|c| (1..4).contains(c)) {
        return whole(); // the template's own bytes: not a text
    }
    let (mut t, mut v, mut i, mut from) = (vec![], vec![], 0, 0);
    while i < s.len() {
        if s[i] != b'"' {
            i += 1;
            continue;
        }
        let mut j = i + 1;
        while j < s.len() && s[j] != b'"' {
            j += if s[j] == b'\\' { 2 } else { 1 };
        }
        if j >= s.len() {
            break;
        }
        values(&s[from..i], &mut t, &mut v);
        if s.get(j + 1) == Some(&b':') {
            t.extend(&s[i..=j]);
        } else {
            let (mut p, mut q) = (vec![], vec![]);
            values(&s[i + 1..j], &mut p, &mut q);
            t.push(b'"');
            if p == [1] {
                t.push(1);
            } else {
                t.push(2);
                v.push(p);
                t.extend(q.iter().map(|_| 3));
            }
            v.append(&mut q);
            t.push(b'"');
        }
        i = j + 1;
        from = i;
    }
    values(&s[from..], &mut t, &mut v);
    if v.len() > MAX_VALUES { whole() } else { (t, v) }
}

// ---------------------------------------------------------------------------------- one value
/// Classes: 0 whole number, 1 to 4 an f32 as four ways of writing print it, 5 f64, 6 32 hex digits, 7 text.
const TEXT: u8 = 7;
fn is_f32(c: u8) -> bool {
    (1..5).contains(&c)
}
/// The value as class `c`, only when it prints as the same text again.
fn number(c: u8, s: &str) -> Option<u128> {
    // a denormal would print as 0 on a thread that flushes them (#215), so it stays text
    let f = |x: f32| (x == 0.0 && x.to_bits() << 1 == 0 || x.to_bits() >> 23 & 255 != 0).then_some(x.to_bits() as u128);
    let v = match c {
        0 => s.parse::<i64>().ok()? as u64 as u128,
        1 | 2 => f(s.parse().ok()?)?,
        3 | 4 => f(s.parse::<f64>().ok()? as f32)?,
        5 => {
            let b = s.parse::<f64>().ok()?.to_bits();
            if b << 1 != 0 && b >> 52 & 2047 == 0 {
                return None;
            }
            b as u128
        }
        _ if s.len() == 32 => u128::from_str_radix(s, 16).ok()?,
        _ => return None,
    };
    let mut o = vec![];
    print(c, v, &mut o);
    (o == s.as_bytes()).then_some(v)
}
struct Out<'a>(&'a mut Vec<u8>);
impl Write for Out<'_> {
    fn write_str(&mut self, s: &str) -> std::fmt::Result {
        self.0.extend(s.as_bytes());
        Ok(())
    }
}
fn print(c: u8, v: u128, o: &mut Vec<u8>) {
    let (f, mut o) = (f32::from_bits(v as u32), Out(o));
    let _ = match c {
        0 => write!(o, "{}", v as u64 as i64),
        1 => write!(o, "{f}"),
        2 => write!(o, "{f:?}"),
        3 => write!(o, "{}", f as f64),
        4 => write!(o, "{:?}", f as f64),
        5 => write!(o, "{:?}", f64::from_bits(v as u64)),
        _ => write!(o, "{v:032x}"),
    };
}
fn two_decimals(v: u128, o: &mut Vec<u8>) {
    let _ = write!(Out(o), "{:.2}", f32::from_bits(v as u32));
}

/// (true, a value of its column's class) or (false, the number of a text).
type Cell = (bool, u128);
/// how: 0 stored, 1 = value j of this step, 2 = value j of the last step with the same value k (ANY: the last step),
/// 3 = value j with two decimals.
#[derive(Clone, Copy, Default)]
struct Col {
    class: u8,
    how: u8,
    j: usize,
    k: usize,
}
const ANY: usize = 255;
fn alike(a: Col, b: Col) -> bool {
    a.class == b.class || is_f32(a.class) && is_f32(b.class)
}

// ---------------------------------------------------------------------------------- write
/// A block of 1 to 256 steps. None when they don't fit (count, a step over 64 KiB, or not the same bytes back):
/// they keep their own form. The block is opened and compared here, so what is returned is proven.
pub fn seal(steps: &[&[u8]]) -> Option<Vec<u8>> {
    if steps.is_empty() || steps.len() > BLOCK || steps.iter().any(|s| s.len() > MAX_STEP) {
        return None;
    }
    let raw = columns(steps);
    let mut z = Vec::with_capacity(zstd_safe::compress_bound(raw.len()));
    let mut c = CCtx::try_create()?;
    c.set_parameter(CParameter::CompressionLevel(LEVEL)).ok()?;
    c.set_parameter(CParameter::ChecksumFlag(true)).ok()?; // xxHash: not of CRC-32's family, so it can judge a repair
    c.compress2(&mut z, &raw).ok()?;
    let out = [&[ENC6][..], &(raw.len() as u32).to_le_bytes(), &z].concat();
    open(&out).ok().filter(|o| o.iter().eq(steps.iter().copied())).map(|_| out)
}

fn columns(steps: &[&[u8]]) -> Vec<u8> {
    let (mut tids, mut texts, mut which) = (HashMap::new(), W::default(), W::default());
    let mut groups: Vec<Vec<Vec<Vec<u8>>>> = vec![];
    for s in steps {
        let (t, v) = cut(s);
        let n = tids.len();
        let id = *tids.entry(t).or_insert_with_key(|t| {
            texts.bytes(t);
            groups.push(vec![]);
            n
        });
        which.var(id as u128);
        groups[id].push(v);
    }
    let (mut sid, mut strs) = (HashMap::<&[u8], u128>::new(), W::default());
    let (mut ctl, mut flags, mut ints, mut ids) = (W::default(), W::default(), W::default(), W::default());
    let (mut f32s, mut hexes) = (vec![], vec![]);
    for g in &groups {
        let (n, m) = (g.len(), g[0].len());
        ctl.var(m as u128);
        let mut cols = vec![Col::default(); m];
        let mut cells: Vec<Vec<Cell>> = vec![];
        for s in 0..m {
            let (mut class, mut most, mut found) = (TEXT, 0, vec![None; n]);
            for c in 0..TEXT {
                let v: Vec<_> = g.iter().map(|r| std::str::from_utf8(&r[s]).ok().and_then(|x| number(c, x))).collect();
                let ok = v.iter().flatten().count();
                if ok * 2 > n && ok > most {
                    (class, most, found) = (c, ok, v);
                }
                if most == n {
                    break;
                }
            }
            cols[s].class = class;
            cells.push(found.into_iter().zip(g).map(|(v, r)| v.map_or_else(|| {
                let k = sid.len() as u128;
                (false, *sid.entry(&r[s]).or_insert_with(|| {
                    strs.bytes(&r[s]);
                    k
                }))
            }, |v| (true, v))).collect());
        }
        // The values worth asking "the last step with the same ...": those that repeat, most different ones first.
        let mut keys: Vec<(usize, usize)> = (0..m)
            .filter(|&s| matches!(cols[s].class, 0 | 6 | TEXT))
            .map(|s| (cells[s].iter().collect::<HashSet<_>>().len(), s))
            .filter(|x| x.0 > 1 && x.0 < n)
            .collect();
        keys.sort_by(|a, b| b.cmp(a));
        keys.truncate(6);
        let mut prev: Vec<(usize, Vec<Option<usize>>)> = vec![(ANY, (0..n).map(|r| r.checked_sub(1)).collect())];
        prev.extend(keys.iter().map(|&(_, k)| {
            let mut last = HashMap::new();
            (k, (0..n).map(|r| last.insert(cells[k][r], r)).collect())
        }));
        let near = |r: usize, s: usize, j: usize| {
            let mut o = vec![];
            two_decimals(cells[j][r].1, &mut o);
            cells[j][r].0 && o == g[r][s]
        };
        for s in 0..m {
            if is_f32(cols[s].class) {
                let j = (0..m).find(|&j| j != s && is_f32(cols[j].class) && cols[j].how != 3 && near(0, s, j)
                    && (0..n).filter(|&r| near(r, s, j)).count() * 10 > n * 9 && cells[s] != cells[j]);
                if let Some(j) = j {
                    (cols[s].how, cols[s].j) = (3, j);
                }
            }
        }
        for s in 0..m {
            if cols[s].how == 3 && cols[cols[s].j].how == 3 {
                cols[s].how = 0; // what others are rounded from isn't rounded itself
            }
        }
        let same = |r: usize, s: usize, c: Col| match c.how {
            1 => cells[s][r] == cells[c.j][r],
            2 => prev.iter().find(|p| p.0 == c.k).and_then(|p| p.1[r]).is_some_and(|q| cells[s][r] == cells[c.j][q]),
            3 => near(r, s, c.j),
            _ => false,
        };
        for s in 0..m {
            if cols[s].how == 3 {
                continue;
            }
            let (mut most, class) = (n / 8, cols[s].class);
            for j in 0..m {
                if cols[j].how == 3 || !alike(cols[j], cols[s]) {
                    continue;
                }
                let ways = (j < s).then_some((1, 0)).into_iter().chain(prev.iter().filter(|p| p.0 == ANY || p.0 < s).map(|p| (2, p.0)));
                for (how, k) in ways {
                    let c = Col { class, how, j, k };
                    let hits = (0..n).filter(|&r| same(r, s, c)).count();
                    if hits > most {
                        most = hits;
                        cols[s] = c;
                    }
                }
            }
        }
        for c in &cols {
            ctl.0.push(c.class | c.how << 4);
            ctl.0.extend((c.how > 0).then_some(c.j as u8));
            ctl.0.extend((c.how == 2).then_some(c.k as u8));
        }
        for (s, &c) in cols.iter().enumerate() {
            let hit: Vec<bool> = (0..n).map(|r| same(r, s, c)).collect();
            if c.how > 0 {
                flags.bits(&hit);
            }
            let miss: Vec<Cell> = (0..n).filter(|&r| !hit[r]).map(|r| cells[s][r]).collect();
            if c.class != TEXT {
                flags.bits(&miss.iter().map(|x| x.0).collect::<Vec<_>>());
            }
            let mut last = 0i64;
            for (ok, x) in miss {
                match c.class {
                    _ if !ok => ids.var(x),
                    0 | 5 => {
                        let d = (x as i64).wrapping_sub(last);
                        ints.var(((d << 1) ^ (d >> 63)) as u64 as u128);
                        last = x as i64;
                    }
                    6 => hexes.extend(x.to_be_bytes()),
                    _ => f32s.push(x as u32),
                }
            }
        }
    }
    let planes: Vec<u8> = (0..4).rev().flat_map(|b| f32s.iter().map(move |v| (v >> (8 * b)) as u8)).collect();
    let mut all = W::default();
    for n in [steps.len(), groups.len(), sid.len()] {
        all.var(n as u128);
    }
    for p in [&which.0, &ctl.0, &texts.0, &strs.0, &flags.0, &ids.0, &ints.0, &planes, &hexes] {
        all.bytes(p);
    }
    all.0
}

// ---------------------------------------------------------------------------------- read
/// A block's columns, unpacked; its xxHash is checked by zstd.
fn unzip(b: &[u8]) -> Res<Vec<u8>> {
    let n = match b {
        [ENC6, a, b, c, d, ..] => u32::from_le_bytes([*a, *b, *c, *d]) as usize,
        [e, ..] if *e > ENC6 => return Err(BlockErr::Unknown(*e)),
        _ => return Err(Damaged),
    };
    if n > MAX_COLUMNS {
        return Err(Damaged);
    }
    let mut o = Vec::new();
    o.try_reserve_exact(n).map_err(|_| Mem)?;
    zstd_safe::decompress(&mut o, &b[5..]).map_err(|_| Damaged)?;
    if o.len() == n { Ok(o) } else { Err(Damaged) }
}

/// A block's steps. Any bytes may be given: never a panic, at most 32 MiB unpacked and 256 steps of 64 KiB made.
pub fn open(b: &[u8]) -> Res<Steps> {
    rows(&unzip(b)?)
}

fn rows(all: &[u8]) -> Res<Steps> {
    let mut r = R(all);
    let n = r.n(BLOCK)?;
    let (nt, ns) = (r.n(n)?, r.n(BLOCK * MAX_VALUES)?);
    let mut part = || r.bytes().map(R);
    let (mut which, mut ctl, mut texts, mut strs) = (part()?, part()?, part()?, part()?);
    let (mut flags, mut ids, mut ints, planes, mut hexes) = (part()?, part()?, part()?, part()?.0, part()?);
    let mut groups = vec![vec![]; nt];
    for i in 0..n {
        groups.get_mut(which.n(nt)?).ok_or(Damaged)?.push(i);
    }
    let strs = (0..ns).map(|_| strs.bytes()).collect::<Res<Vec<_>>>()?;
    let (nf, mut f) = (planes.len() / 4, 0);
    let mut out = Steps { data: vec![], at: vec![(0, 0); n] };
    let mut pattern = vec![];
    for g in &groups {
        let t = texts.bytes()?;
        if t.len() > MAX_STEP + MAX_VALUES {
            return Err(Damaged);
        }
        let m = ctl.n(MAX_VALUES)?;
        let mut cols = vec![Col::default(); m];
        for c in &mut cols {
            let b = ctl.u8()?;
            (c.class, c.how) = (b & 15, b >> 4);
            c.j = if c.how > 0 { ctl.u8()? as usize } else { 0 };
            c.k = if c.how == 2 { ctl.u8()? as usize } else { 0 };
        }
        let mut hits = vec![];
        let mut miss = vec![];
        for (s, &c) in cols.iter().enumerate() {
            let from = *cols.get(c.j).filter(|j| c.how == 0 || j.how != 3).unwrap_or(&Col { class: 99, ..c });
            let fits = c.class <= TEXT && match c.how {
                0 => true,
                1 => c.j < s && alike(c, from),
                2 => alike(c, from) && (c.k == ANY || c.k < s && cols[c.k].how != 3),
                3 => is_f32(c.class) && is_f32(from.class),
                _ => false,
            };
            if !fits {
                return Err(Damaged);
            }
            let hit = if c.how > 0 { flags.bits(g.len())? } else { vec![false; g.len()] };
            let left = hit.iter().filter(|h| !**h).count();
            let ok = if c.class != TEXT { flags.bits(left)? } else { vec![false; left] };
            let mut last = 0i64;
            let cells = ok.into_iter().map(|ok| Ok((ok, match c.class {
                _ if !ok => ids.n(ns)? as u128,
                0 | 5 => {
                    let x = ints.var()? as u64;
                    last = last.wrapping_add((x >> 1) as i64 ^ -((x & 1) as i64));
                    last as u64 as u128
                }
                6 => hexes.take(16)?.iter().fold(0, |a, &b| a << 8 | b as u128),
                _ if f < nf => {
                    f += 1;
                    (0..4).fold(0, |a, b| a << 8 | planes[b * nf + f - 1] as u128)
                }
                _ => return Err(Damaged),
            }))).collect::<Res<Vec<Cell>>>()?;
            miss.push(cells.into_iter());
            hits.push(hit);
        }
        let mut keys: Vec<usize> = cols.iter().filter(|c| c.how == 2 && c.k != ANY).map(|c| c.k).collect();
        keys.sort();
        keys.dedup();
        let mut last: HashMap<(usize, Cell), usize> = HashMap::new();
        let mut cells: Vec<Vec<Cell>> = Vec::with_capacity(g.len());
        for (r, &i) in g.iter().enumerate() {
            cells.push(vec![(false, 0); m]);
            for (s, c) in cols.iter().enumerate() {
                cells[r][s] = match c.how {
                    _ if !hits[s][r] => miss[s].next().ok_or(Damaged)?,
                    1 => cells[r][c.j],
                    2 if c.k == ANY => cells[r.checked_sub(1).ok_or(Damaged)?][c.j],
                    2 => cells[*last.get(&(c.k, cells[r][c.k])).ok_or(Damaged)?][c.j],
                    _ => continue,
                };
            }
            for &k in &keys {
                last.insert((k, cells[r][k]), r);
            }
            let row = &cells[r];
            let put = |s: usize, o: &mut Vec<u8>| {
                let (c, x) = (cols.get(s).ok_or(Damaged)?, row[s]);
                if c.how == 3 && hits[s][r] {
                    if !row[c.j].0 {
                        return Err(Damaged);
                    }
                    two_decimals(row[c.j].1, o);
                } else if x.0 {
                    print(c.class, x.1, o);
                } else {
                    o.extend(*strs.get(x.1 as usize).ok_or(Damaged)?);
                }
                Ok(())
            };
            let (start, mut k, d) = (out.data.len(), 0, &mut out.data);
            let mut next = || {
                k += 1;
                k - 1
            };
            if t == [2] {
                put(0, d)?;
            } else {
                for &c in t {
                    match c {
                        1 => put(next(), d)?,
                        2 => {
                            pattern.clear();
                            put(next(), &mut pattern)?;
                            for &c in &pattern {
                                if c == 1 { put(next(), d)? } else { d.push(c) }
                                if d.len() - start > MAX_STEP {
                                    return Err(Damaged);
                                }
                            }
                        }
                        3 => {}
                        c => d.push(c),
                    }
                    if d.len() - start > MAX_STEP {
                        return Err(Damaged);
                    }
                }
            }
            if d.len() - start > MAX_STEP {
                return Err(Damaged);
            }
            out.at[i] = (start, d.len());
        }
    }
    Ok(out)
}

// ---------------------------------------------------------------------------------- the part
#[derive(Debug, Clone, PartialEq)]
pub struct Row {
    pub off: usize,
    pub len: usize,
    pub crc: u32,
    /// How many steps the block holds: known, and lost, also when the block is not good.
    pub steps: usize,
    pub good: bool,
}
/// A part of blocks, read back. Only a `good` row's block is what was written.
#[derive(Debug)]
pub struct Part<'a> {
    pub first: u64,
    pub rows: Vec<Row>,
    /// A damaged stretch was found and put right (in memory; the caller's bytes are as they were).
    pub repaired: bool,
    body: Cow<'a, [u8]>,
}
impl Part<'_> {
    pub fn block(&self, i: usize) -> Option<&[u8]> {
        self.rows.get(i).filter(|r| r.good).map(|r| &self.body[r.off..r.off + r.len])
    }
    /// The steps of block `i`.
    pub fn open(&self, i: usize) -> Res<Steps> {
        open(self.block(i).ok_or(Damaged)?).and_then(|s| if s.len() == self.rows[i].steps { Ok(s) } else { Err(Damaged) })
    }
}

/// Front (head, table), the blocks, their check bytes, end (table, head). A stretch of up to 4,096 bytes can't reach
/// both copies of the table, nor a block's byte and the check byte that repairs it.
pub fn part_build(first: u64, blocks: &[(&[u8], usize)]) -> Result<Vec<u8>, String> {
    let n: usize = blocks.iter().map(|b| b.0.len()).sum();
    if blocks.is_empty() || n > MAX_BODY || blocks.iter().any(|b| b.0.is_empty() || b.1 == 0 || b.1 > BLOCK) {
        return Err("blocks: a part holds 1 or more blocks of 1 to 256 steps, 64 MiB in all".into());
    }
    let table: Vec<u8> = blocks
        .iter()
        .flat_map(|b| [b.0.len() as u32, crc32fast::hash(b.0), b.1 as u32])
        .flat_map(u32::to_le_bytes)
        .collect();
    let body = blocks.iter().map(|b| b.0).collect::<Vec<_>>().concat();
    let mut head = [&PART_MAGIC[..], &first.to_le_bytes(), &(blocks.len() as u32).to_le_bytes()].concat();
    head.extend(crc32fast::hash(&body).to_le_bytes());
    head.extend(crc32fast::hash(&table).to_le_bytes());
    head.extend(crc32fast::hash(&head).to_le_bytes());
    Ok([&head[..], &table, &body, &parity(&body), &table, &head].concat())
}

/// A part read back from exactly its own bytes, or the first bytes of a cut one. None when neither copy of the table
/// is whole. A damaged stretch of up to 4,096 bytes is repaired; beyond that the blocks it touched are not `good`.
pub fn part_open(b: &[u8]) -> Option<Part<'_>> {
    let u = |o: usize| u32::from_le_bytes(b[o..o + 4].try_into().unwrap());
    let head = |at: usize, front: bool| {
        let h = b.get(at..at + HEAD)?;
        if &h[..4] != PART_MAGIC || crc32fast::hash(&h[..24]) != u(at + 24) {
            return None;
        }
        let size = (u(at + 12) as usize).checked_mul(ROW)?;
        let from = if front { HEAD } else { at.checked_sub(size)? };
        let table = b.get(from..from.checked_add(size)?).filter(|t| crc32fast::hash(t) == u(at + 20))?;
        let (mut rows, mut off) = (vec![], 0usize);
        for r in table.chunks(ROW) {
            let x = |i: usize| u32::from_le_bytes(r[i..i + 4].try_into().unwrap());
            rows.push(Row { off, len: x(0) as usize, crc: x(4), steps: x(8) as usize, good: false });
            off = off.checked_add(x(0) as usize).filter(|&n| n <= MAX_BODY)?;
        }
        let whole = 2 * (HEAD + size) + off + CHECK;
        (front || b.len() == whole).then_some((h, rows, HEAD + size, off))
    };
    let (h, mut rows, at, n) = head(0, true).or_else(|| head(b.len().checked_sub(HEAD)?, false))?;
    let crc = u32::from_le_bytes(h[16..20].try_into().unwrap());
    let rest = b.get(at..).unwrap_or(&[]);
    let mut body = Cow::Borrowed(&rest[..n.min(rest.len())]);
    let mut repaired = false;
    if body.len() == n && crc32fast::hash(&body) != crc {
        if let Some(check) = rest.get(n..n + CHECK) {
            repaired = repair(body.to_mut(), check, crc, &rows);
        }
    }
    for r in &mut rows {
        r.good = body.get(r.off..r.off + r.len).is_some_and(|x| crc32fast::hash(x) == r.crc);
    }
    Some(Part { first: u64::from_le_bytes(h[4..12].try_into().unwrap()), rows, repaired, body })
}

/// xor of all bytes whose place is the same modulo CHECK, turned so that a stretch across data and check bytes never
/// meets itself.
fn parity(d: &[u8]) -> Vec<u8> {
    let mut x = vec![0u8; CHECK];
    for c in d.chunks(CHECK) {
        for (a, b) in x.iter_mut().zip(c) {
            *a ^= b;
        }
    }
    x.rotate_left(d.len() % CHECK);
    x
}

/// Finds the damaged stretch from the blocks' CRC-32 alone and puts it right; `d` is as it was when that fails.
fn repair(d: &mut [u8], check: &[u8], crc: u32, rows: &[Row]) -> bool {
    let n = d.len();
    let mut e = parity(d);
    for (a, b) in e.iter_mut().zip(check) {
        *a ^= b;
    }
    e.rotate_right(n % CHECK); // e[i % CHECK]: what must change at place i of the stretch
    let want = crc32fast::hash(d) ^ crc;
    let mut t = [0u32; 256];
    for (i, x) in t.iter_mut().enumerate() {
        *x = (0..8).fold(i as u32, |c, _| if c & 1 == 1 { c >> 1 ^ 0xEDB88320 } else { c >> 1 });
    }
    // pow: the CRC difference each bit makes at the place that enters the stretch, out: at the place that leaves it
    let mut pow: [u32; 8] = std::array::from_fn(|b| t[1 << b]);
    let mut out = pow;
    let further = |p: &mut [u32; 8]| p.iter_mut().for_each(|c| *c = t[(*c & 255) as usize] ^ *c >> 8);
    let mul = |p: &[u32; 8], v: u8| (0..8).filter(|b| v >> b & 1 == 1).fold(0, |a, b| a ^ p[b]);
    let (mut now, mut tries) = (0u32, 0);
    for q in 0..n {
        let from = n - 1 - q;
        now ^= mul(&pow, e[from % CHECK]);
        further(&mut pow);
        if q >= CHECK {
            now ^= mul(&out, e[(from + CHECK) % CHECK]);
            further(&mut out);
        }
        if now != want {
            continue;
        }
        // One place in 4 billion fits by chance, and a block's CRC-32 then fits with it: its xxHash settles it.
        let to = (from + CHECK).min(n);
        let flip = |d: &mut [u8]| (from..to).for_each(|i| d[i] ^= e[i % CHECK]);
        flip(d);
        let mut hit = rows.iter().filter(|r| r.off < to && r.off + r.len > from).map(|r| (r, &d[r.off..r.off + r.len]));
        if hit.all(|(r, x)| crc32fast::hash(x) == r.crc && unzip(x).is_ok()) {
            return true;
        }
        flip(d);
        tries += 1;
        if tries == 16 {
            return false; // made-up bytes that fit everywhere may not cost a minute
        }
    }
    false
}

#[cfg(test)]
#[path = "block_tests.rs"]
mod tests;
