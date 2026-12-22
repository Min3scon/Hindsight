//! Format 5's parts (dev/FORMAT5_LAYOUT.md, dev/FORMAT5_DAMAGE.md): the bytes of the index part and of the
//! step parts that hold a history. The JSON in them (the index part's registry, a step part's metas) stays
//! bytes here: the caller writes and reads it.
//!
//!   index part = b"HSI5" | u32 JSON length | JSON | u32 CRC-32 of everything before it
//!   step part  = step table | u32 CRC-32 of the step table | metas | u32 CRC-32 of the metas | steps
//!   step table = b"HSP5" | u64 first step's number | u32 number of steps n | u32 metas length
//!                | n x (u64 step length, u32 step CRC-32)
//!
//! The JSON in either may be stored compressed (#175): a codec blob of it (`json_pack`), told from JSON by its
//! first byte, a codec id (0 to 5), which no JSON text starts with. `json_unpack` gives the JSON back either way.
//!
//! Little-endian. The steps lie back to back from `begin` (24 + 12 n + metas length + 4, also kept in the index
//! part) to the part's end. A step table whose CRC-32 or lengths don't match the part is damaged as a whole;
//! damaged metas leave the steps readable. A step part that fails its CRC-32 is checked finer by `part_salvage`
//! (#69): its steps are found from the step table, or by their prefix when the step table is damaged.
//! Every read is bounds-checked against the part's bytes: a damaged or hostile part is never read past its end.

pub const INDEX_MAGIC: &[u8; 4] = b"HSI5";
pub const PART_MAGIC: &[u8; 4] = b"HSP5";
pub const TABLE_FIXED: usize = 20;
pub const ROW: usize = 12;

fn u32_le(b: &[u8], o: usize) -> u32 {
    u32::from_le_bytes(b[o..o + 4].try_into().unwrap())
}

fn u64_le(b: &[u8], o: usize) -> u64 {
    u64::from_le_bytes(b[o..o + 8].try_into().unwrap())
}

fn crc(b: &[u8]) -> u32 {
    crc32fast::hash(b)
}

fn len32(n: usize, what: &str) -> Result<u32, String> {
    u32::try_from(n).map_err(|_| format!("format 5: {what} too long"))
}

/// The index part's length for a JSON of `doc_len` bytes.
pub fn index_len(doc_len: usize) -> Result<usize, String> {
    len32(doc_len, "index part")?;
    Ok(doc_len + 12)
}

/// The index part around `doc`, into `out` (`index_len` bytes).
pub fn index_write(doc: &[u8], out: &mut [u8]) {
    out[..4].copy_from_slice(INDEX_MAGIC);
    out[4..8].copy_from_slice(&(doc.len() as u32).to_le_bytes());
    out[8..8 + doc.len()].copy_from_slice(doc);
    let c = crc(&out[..8 + doc.len()]);
    out[8 + doc.len()..].copy_from_slice(&c.to_le_bytes());
}

/// The index part's JSON, or None when it is damaged, cut short or not an index part.
pub fn index_read(b: &[u8]) -> Option<&[u8]> {
    if b.len() < 12 || &b[..4] != INDEX_MAGIC || u32_le(b, 4) as usize != b.len() - 12 {
        return None;
    }
    let end = b.len() - 4;
    (crc(&b[..end]) == u32_le(b, end)).then(|| &b[8..end])
}

/// Where a step part's pieces go: the step table's end, where its steps begin, its whole length.
pub struct Layout {
    pub table: usize,
    pub begin: usize,
    pub total: usize,
}

/// The layout of a step part of steps of these lengths and metas of `metas_len` bytes.
pub fn part_layout(lens: &[usize], metas_len: usize) -> Result<Layout, String> {
    len32(lens.len(), "step part")?;
    len32(metas_len, "metas")?;
    let table = TABLE_FIXED + ROW * lens.len();
    let begin = table + 4 + metas_len + 4;
    let total = lens.iter().try_fold(begin, |t, l| t.checked_add(*l)).ok_or("format 5: step part too long")?;
    Ok(Layout { table, begin, total })
}

/// The step part of `steps` (from number `first` on), their CRC-32s and the metas JSON, into `out` (`lay.total`
/// bytes, `lay` from `part_layout`); the CRC-32 of the whole part. The steps are copied, never decoded.
pub fn part_write(first: u64, steps: &[&[u8]], crcs: &[u32], metas: &[u8], lay: &Layout, out: &mut [u8]) -> u32 {
    let Layout { table, begin, .. } = *lay;
    out[..4].copy_from_slice(PART_MAGIC);
    out[4..12].copy_from_slice(&first.to_le_bytes());
    out[12..16].copy_from_slice(&(steps.len() as u32).to_le_bytes());
    out[16..20].copy_from_slice(&(metas.len() as u32).to_le_bytes());
    let mut o = begin;
    for (i, (b, c)) in steps.iter().zip(crcs).enumerate() {
        let r = TABLE_FIXED + ROW * i;
        out[r..r + 8].copy_from_slice(&(b.len() as u64).to_le_bytes());
        out[r + 8..r + 12].copy_from_slice(&c.to_le_bytes());
        out[o..o + b.len()].copy_from_slice(b);
        o += b.len();
    }
    let tc = crc(&out[..table]);
    out[table..table + 4].copy_from_slice(&tc.to_le_bytes());
    out[table + 4..table + 4 + metas.len()].copy_from_slice(metas);
    out[begin - 4..begin].copy_from_slice(&crc(metas).to_le_bytes());
    crc(out)
}

/// A step part read back.
#[derive(Debug, PartialEq)]
pub struct Part<'a> {
    pub first: u64,
    pub offs: Vec<usize>,
    pub lens: Vec<u64>,
    pub crcs: Vec<u32>,
    /// None when the metas are damaged
    pub metas: Option<&'a [u8]>,
}

/// A step part's table, or None when the step table is damaged or doesn't fit the part.
pub fn part_read(b: &[u8]) -> Option<Part<'_>> {
    if b.len() < TABLE_FIXED + 4 || &b[..4] != PART_MAGIC {
        return None;
    }
    let (n, ml) = (u32_le(b, 12) as u128, u32_le(b, 16) as u128);
    let table = TABLE_FIXED as u128 + ROW as u128 * n;
    let begin = table + 4 + ml + 4;
    if begin > b.len() as u128 {
        return None;
    }
    let (table, begin) = (table as usize, begin as usize);
    if crc(&b[..table]) != u32_le(b, table) {
        return None;
    }
    let n = n as usize;
    let (mut offs, mut lens, mut crcs) = (Vec::with_capacity(n), Vec::with_capacity(n), Vec::with_capacity(n));
    let mut o = begin as u128;
    for i in 0..n {
        let r = TABLE_FIXED + ROW * i;
        let l = u64_le(b, r);
        offs.push(o as usize);
        lens.push(l);
        crcs.push(u32_le(b, r + 8));
        o += l as u128;
    }
    if o != b.len() as u128 {
        return None;
    }
    let metas = &b[table + 4..begin - 4];
    let metas = (crc(metas) == u32_le(b, begin - 4)).then_some(metas);
    Some(Part { first: u64_le(b, 4), offs, lens, crcs, metas })
}

/// A step found by `part_salvage`: (slot, (offset, length, CRC-32)).
pub type Found = (usize, (usize, u64, u32));

/// CRC-32 of a step table's rows (each step's length and CRC-32). The index part lists it as "steps": it tells a step
/// part from every other one, also when one of the two is damaged.
pub fn steps_crc(rows: impl IntoIterator<Item = (u64, u32)>) -> u32 {
    let mut h = crc32fast::Hasher::new();
    for (l, c) in rows {
        h.update(&l.to_le_bytes());
        h.update(&c.to_le_bytes());
    }
    h.finalize()
}

/// Whether `b`, which isn't the step part the index part lists (`n` steps from `begin`, `len` bytes, `steps` as
/// steps_crc: None in an older build's file), is a different one and not that one damaged: its step table is sound and
/// another, or nothing in it is damaged. Its steps are sound, but another object's or another moment's.
pub fn is_another(b: &[u8], n: usize, begin: usize, len: usize, steps: Option<u32>) -> bool {
    if b.len() < TABLE_FIXED {
        return false;
    }
    let k = u32_le(b, 12) as u128;
    let table = TABLE_FIXED as u128 + ROW as u128 * k;
    if table + 4 > b.len() as u128 || crc(&b[..table as usize]) != u32_le(b, table as usize) {
        return false;
    }
    let table = table as usize;
    if let Some(s) = steps {
        return crc(&b[TABLE_FIXED..table]) != s;
    }
    let sound = |from: u128, to: u128, c: u32| to <= b.len() as u128 && crc(&b[from as usize..to as usize]) == c;
    let metas = table as u128 + 4 + u32_le(b, 16) as u128;
    let first = metas + 4;
    let mut whole = first <= b.len() as u128 && sound(table as u128 + 4, metas, u32_le(b, metas as usize));
    let mut at = first;
    for r in (TABLE_FIXED..table).step_by(ROW) {
        let to = at + u64_le(b, r) as u128;
        whole = whole && sound(at, to, u32_le(b, r + 8));
        at = to;
    }
    (k, first, at) != (n as u128, begin as u128, len as u128) || whole
}

/// The steps of a step part that failed its CRC-32 (dev/FORMAT5_DAMAGE.md), told `n` and `begin` by the index
/// part: the metas JSON (None when damaged) and the steps found, each with its slot of the n. An intact step table
/// says where each step is, and each step is checked against its CRC-32. A damaged one is replaced by the steps'
/// prefix: a step starts at "HSS3" with the CRC-32 of its bytes from 8 to the next such start (or the part's end),
/// found forward from `begin` to the first gap and backward from the end to the last; every step between is lost.
/// Encoding 1 has no prefix CRC: never found so. Only the steps found are held, never an allocation sized by `n`.
pub fn part_salvage(b: &[u8], n: usize, begin: usize) -> (Option<&[u8]>, Vec<Found>) {
    let end = b.len();
    let mut rows: Vec<Found> = Vec::new();
    let table = TABLE_FIXED as u128 + ROW as u128 * n as u128;
    let intact = end >= TABLE_FIXED + 4
        && &b[..4] == PART_MAGIC
        && u32_le(b, 12) as usize == n
        && table + 4 <= end as u128
        && crc(&b[..table as usize]) == u32_le(b, table as usize);
    let begin = if intact { table as usize + 4 + u32_le(b, 16) as usize + 4 } else { begin };
    let metas = (begin as u128 >= table + 8 && begin <= end)
        .then(|| (&b[table as usize + 4..begin - 4], u32_le(b, begin - 4)))
        .filter(|(m, c)| crc(m) == *c)
        .map(|(m, _)| m);
    if intact {
        let mut o = begin as u128;
        for i in 0..n {     // n rows fit in the part: `intact` checked it
            let r = TABLE_FIXED + ROW * i;
            let (l, c) = (u64_le(b, r), u32_le(b, r + 8));
            if o + l as u128 <= end as u128 && crc(&b[o as usize..(o + l as u128) as usize]) == c {
                rows.push((i, (o as usize, l, c)));
            }
            o += l as u128;
        }
        return (metas, rows);
    }
    const STEP: &[u8; 4] = b"HSS3";
    let starts: Vec<usize> = if begin < end {
        b[begin..].windows(4).enumerate().filter(|(_, w)| *w == STEP).map(|(i, _)| begin + i).collect()
    } else {
        Vec::new()
    };
    let row = |s: usize, e: usize| (s, (e - s) as u64, crc(&b[s..e]));
    // forward: each step ends at the first later start (or the end) where its prefix CRC matches
    let (mut at, mut found) = (begin, 0);
    while found < n && end.saturating_sub(at) >= 8 && &b[at..at + 4] == STEP {
        let want = u32_le(b, at + 4);
        let mut h = crc32fast::Hasher::new();
        let mut done = at + 8;
        let later = &starts[starts.partition_point(|&q| q < at + 8)..];     // never searched again from the first
        let next = later.iter().copied().chain(std::iter::once(end)).find(|&q| {
            h.update(&b[done..q]);
            done = q;
            h.clone().finalize() == want
        });
        let Some(q) = next else { break };
        rows.push((found, row(at, q)));
        found += 1;
        at = q;
    }
    // backward from the end: the CRC of [c + 8, hi) grows one piece at a time towards the front
    let (lo, mut hi, mut back) = (at, end, n);
    while back > found {
        let mut acc = crc32fast::Hasher::new();
        let mut from = hi;
        let left = &starts[..starts.partition_point(|&c| c + 8 <= hi)];
        let hit = left.iter().rev().copied().take_while(|&c| c >= lo).find(|&c| {
            let mut piece = crc32fast::Hasher::new();
            piece.update(&b[c + 8..from]);
            piece.combine(&acc);
            acc = piece;
            from = c + 8;
            acc.clone().finalize() == u32_le(b, c + 4)
        });
        let Some(c) = hit else { break };
        back -= 1;
        rows.push((back, row(c, hi)));
        hi = c;
    }
    (metas, rows)
}

/// A whole step part as one vector (the C ABI's and the tests' way; the Python side writes into its own bytes).
pub fn part_build(first: u64, steps: &[&[u8]], crcs: &[u32], metas: &[u8]) -> Result<(Vec<u8>, usize, u32), String> {
    if crcs.len() != steps.len() {
        return Err("format 5: one CRC-32 per step".into());
    }
    let lens: Vec<usize> = steps.iter().map(|s| s.len()).collect();
    let lay = part_layout(&lens, metas.len())?;
    let mut out = vec![0u8; lay.total];
    let whole = part_write(first, steps, crcs, metas, &lay, &mut out);
    Ok((out, lay.begin, whole))
}

/// A step part's metas as stored: through zstd level 3 when that is smaller (#175). The index part's JSON stays plain:
/// older builds must read its format number.
pub fn json_pack(json: &[u8]) -> Result<Vec<u8>, String> {
    let z = crate::codec::compress(json, crate::codec::ZSTD, false).map_err(|_| "format 5: JSON too large to compress".to_string())?;
    Ok(if z.len() < json.len() { z } else { json.to_vec() })
}

/// `json_pack` undone: the JSON, or None when the stored bytes start as a codec blob that doesn't decode.
pub fn json_unpack(b: &[u8]) -> Option<std::borrow::Cow<'_, [u8]>> {
    match b.first() {
        Some(&id) if id <= crate::codec::ZLIB_MAX => crate::codec::decompress(b, None).ok().map(std::borrow::Cow::Owned),
        _ => Some(std::borrow::Cow::Borrowed(b)),
    }
}

/// A whole index part as one vector.
pub fn index_build(doc: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = vec![0u8; index_len(doc.len())?];
    index_write(doc, &mut out);
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A step with the prefix part_salvage finds: "HSS3" | CRC-32 of the bytes after the prefix | the bytes.
    fn step(body: &[u8]) -> Vec<u8> {
        [&b"HSS3"[..], &crc(body).to_le_bytes(), body].concat()
    }

    #[test]
    fn json_packs_smaller_and_unpacks_either_form() {
        let doc = br#"{"format":5,"histories":[{"uid":"a","parts":[]},{"uid":"b","parts":[]},{"uid":"c","parts":[]}]}"#;
        let z = json_pack(doc).unwrap();
        assert!(z.len() < doc.len() && z[0] == crate::codec::ZSTD);
        assert_eq!(json_unpack(&z).as_deref(), Some(&doc[..]));
        for plain in [&b"[]"[..], b"{}", b"", b"[{\"seq\":1}]"] {
            assert_eq!(json_pack(plain).unwrap(), plain); // no smaller: stored as it is
            assert_eq!(json_unpack(plain).as_deref(), Some(plain));
        }
        let mut bad = z.clone();
        bad.truncate(z.len() - 3);
        assert_eq!(json_unpack(&bad), None);
        assert_eq!(json_unpack(&[1, 2, 3]), None);
        assert_eq!(json_unpack(&[0]).as_deref(), Some(&b""[..])); // codec id 0: stored as it is
    }

    #[test]
    fn index_round_trip_and_damage() {
        let p = index_build(b"{\"v\":5}").unwrap();
        assert_eq!(index_read(&p), Some(&b"{\"v\":5}"[..]));
        let mut d = p.clone();
        d[9] ^= 1;
        assert_eq!(index_read(&d), None);
        assert_eq!(index_read(&p[..p.len() - 1]), None);
        assert_eq!(index_read(b"HSI5"), None);
    }

    #[test]
    fn part_round_trip() {
        let (a, b) = (step(b"first"), step(b"second step"));
        let crcs = [crc(&a), crc(&b)];
        let (part, begin, whole) = part_build(7, &[&a, &b], &crcs, b"[{},{}]").unwrap();
        assert_eq!(whole, crc(&part));
        let r = part_read(&part).unwrap();
        assert_eq!((r.first, r.offs.clone(), r.lens.clone(), r.crcs.clone()), (7, vec![begin, begin + a.len()], vec![a.len() as u64, b.len() as u64], crcs.to_vec()));
        assert_eq!(r.metas, Some(&b"[{},{}]"[..]));
        assert_eq!(&part[r.offs[1]..], &b[..]);
        assert!(part_build(0, &[&a], &[], b"").is_err());
    }

    #[test]
    fn damaged_tables_and_metas() {
        let a = step(b"only");
        let (part, begin, _) = part_build(0, &[&a], &[crc(&a)], b"m").unwrap();
        let mut d = part.clone();
        d[begin - 5] ^= 1; // the metas
        assert_eq!(part_read(&d).unwrap().metas, None);
        let mut t = part.clone();
        t[13] ^= 1; // the step count: the table no longer fits
        assert_eq!(part_read(&t), None);
        assert_eq!(part_read(&part[..part.len() - 1]), None);
        // a hostile count never allocates: only the one step there is found
        assert_eq!(part_salvage(&t, usize::MAX / 2, begin).1.len(), 1);
    }

    #[test]
    fn salvage_finds_steps_by_their_prefix() {
        let s: Vec<Vec<u8>> = [&b"one"[..], b"two two", b"three"].iter().map(|b| step(b)).collect();
        let crcs: Vec<u32> = s.iter().map(|x| crc(x)).collect();
        let refs: Vec<&[u8]> = s.iter().map(|x| &x[..]).collect();
        let (mut part, begin, _) = part_build(0, &refs, &crcs, b"").unwrap();
        // an intact table: the damaged middle step is lost, the others are found
        let mid = begin + s[0].len() + 9;
        part[mid] ^= 1;
        let (_, rows) = part_salvage(&part, 3, begin);
        assert_eq!(rows.iter().map(|r| r.0).collect::<Vec<_>>(), vec![0, 2]);
        // a damaged table: found forward to the gap and backward from the end
        part[13] ^= 1;
        let (metas, mut rows) = part_salvage(&part, 3, begin);
        rows.sort();
        assert_eq!(metas, Some(&b""[..])); // the metas have their own CRC-32
        assert_eq!(rows.iter().map(|r| (r.0, (r.1).0)).collect::<Vec<_>>(), vec![(0, begin), (2, begin + s[0].len() + s[1].len())]);
    }

    /// `begin` comes from the index part, a number nobody checked: past the end nothing is found.
    #[test]
    fn another_step_part_is_told_from_the_listed_one_damaged() {
        let part = |bodies: [&[u8]; 2]| {
            let s = bodies.map(step);
            let c = [crc(&s[0]), crc(&s[1])];
            let (p, begin, _) = part_build(0, &[&s[0], &s[1]], &c, b"[]").unwrap();
            (p, begin, steps_crc([(s[0].len() as u64, c[0]), (s[1].len() as u64, c[1])]))
        };
        let (p, begin, steps) = part([b"one", b"two"]);
        let (same_sizes, ..) = part([b"six", b"ten"]);
        let (longer, ..) = part([b"three", b"four"]);
        let flip = |b: &[u8], at: usize| {
            let mut b = b.to_vec();
            b[at] ^= 1;
            b
        };
        let last = p.len() - 1;
        for listed in [Some(steps), None] {
            let is = |b: &[u8]| is_another(b, 2, begin, p.len(), listed);
            assert!(is(&same_sizes) && is(&longer) && is(&flip(&longer, longer.len() - 1)));
            assert!(!is(&flip(&p, last)) && !is(&p[..last]) && !is(&flip(&p, begin - 1)));  // the listed one, damaged
            assert!(!is(&flip(&p, 13)) && !is(&[]) && !is(b"HSP5"));                         // no table to tell by
        }
        assert!(is_another(&flip(&same_sizes, last), 2, begin, p.len(), Some(steps)));  // damaged too: "steps" tells
    }

    #[test]
    fn salvage_from_a_begin_past_the_end_finds_nothing() {
        let s = step(b"one");
        let (mut part, _, _) = part_build(0, &[&s], &[crc(&s)], b"").unwrap();
        part[13] ^= 1; // a damaged table: `begin` is used
        for begin in [part.len() + 1, usize::MAX - 7, usize::MAX] {
            assert_eq!(part_salvage(&part, 1, begin), (None, Vec::new()));
        }
    }

    /// The search takes time in proportion to the part: many small steps, found forward, found backward after a
    /// damaged first one, or not found at all.
    #[test]
    fn salvage_of_many_small_steps_is_linear() {
        const N: usize = 1 << 16;
        let good = step(b"").repeat(N);
        let mut first = good.clone();
        first[4] ^= 1;
        let mut none = good.clone();
        none.iter_mut().skip(4).step_by(8).for_each(|b| *b ^= 1);
        let t = std::time::Instant::now();
        for (part, want) in [(&good, N), (&first, N - 1), (&none, 0)] {
            let mut rows = part_salvage(part, N, 0).1;
            rows.sort();
            assert_eq!(rows.len(), want);
            assert!(rows.iter().all(|&(i, (o, l, _))| (o, l) == (8 * i, 8)));
        }
        assert!(t.elapsed().as_secs() < 10, "{:?}", t.elapsed());
    }
}
