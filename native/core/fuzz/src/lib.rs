//! What each fuzz target does with one input: repair the checksums (or no changed byte ever gets past them), read it
//! as the engine does, and check what came back. Any error is a fine answer; a panic, a hang or over 2 GB is not.
use std::fs::File;
use std::io::{Seek, Write};
use std::sync::OnceLock;

use hindsight_core::{delta, format5, journal, step};

/// With HS_PLANT set, a value that no seed has, seen after decoding, counts as a bug: native.yml's proof that the
/// fuzzer gets behind the checksums and that a panic there is reported.
fn planted(bug: bool) {
    static ON: OnceLock<bool> = OnceLock::new();
    if bug && *ON.get_or_init(|| std::env::var_os("HS_PLANT").is_some()) {
        panic!("the planted bug was found");
    }
}

fn u32_at(b: &[u8], at: usize) -> usize {
    u32::from_le_bytes(b[at..at + 4].try_into().unwrap()) as usize
}

fn u64_at(b: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(b[at..at + 8].try_into().unwrap())
}

/// Writes the CRC-32 of `from..to` at `at`.
fn put_crc(b: &mut [u8], from: usize, to: usize, at: usize) {
    let c = crc32fast::hash(&b[from..to]);
    b[at..at + 4].copy_from_slice(&c.to_le_bytes());
}

/// A step, read both ways: whole, and applied straight to a mesh's arrays (a jump over several steps).
pub fn step_decode(data: &[u8]) {
    let mut b = data.to_vec();
    if b.len() >= 8 && &b[..4] == step::MAGIC_V3 {
        put_crc(&mut b, 8, data.len(), 4);
    }
    let Ok(d) = step::decode(&b) else { return };
    planted(d.seq > u32::MAX as u64 && !d.deltas.is_empty());
    for s in [&d.before, &d.after] {
        let _ = step::sect(&d, s).map(step::parse_snapshot);
    }
    let mut state: Vec<Vec<u8>> = Vec::new();
    let mut arrs: Vec<delta::Arr> = Vec::new();
    for r in d.deltas.iter().filter(|r| r.exists == (true, true)) {
        let rows = r.idx.chunks_exact(4).last().map_or(1, |i| u32_at(i, 0) + 1);
        let len = rows * r.isz * r.w;
        if len > 16 << 20 {
            return; // a mesh that large only costs time here
        }
        let mut a = vec![0u8; len];
        arrs.push(delta::Arr { key: r.key.clone().into_bytes(), ptr: a.as_mut_ptr() as usize, len, isz: r.isz });
        state.push(a);
    }
    let mut touched = vec![false; arrs.len()];
    for forward in [true, false] {
        delta::run_steps(&[&b], &arrs, &mut touched, forward, 0);
    }
}

/// Repairs what `what` asks for: 1 the steps' own checksums, 2 the table's rows (and the last length, so that a part
/// that grew or shrank still adds up), 4 the metas, 8 the table. The rest stays damaged: `part_salvage`'s work.
fn repair_part(b: &mut [u8], what: u8) {
    let len = b.len();
    if len < format5::TABLE_FIXED + 4 || &b[..4] != format5::PART_MAGIC {
        return;
    }
    let table = format5::TABLE_FIXED + format5::ROW * u32_at(b, 12);
    let begin = table + 4 + u32_at(b, 16) + 4;
    if begin > len {
        return;
    }
    if what & 1 != 0 {
        let mut starts: Vec<usize> = (begin..len.saturating_sub(3)).filter(|&i| &b[i..i + 4] == step::MAGIC_V3).collect();
        starts.push(len);
        for w in starts.windows(2).filter(|w| w[1] - w[0] >= 8) {
            put_crc(b, w[0] + 8, w[1], w[0] + 4);
        }
    }
    if what & 2 != 0 {
        let mut o = begin;
        for r in (format5::TABLE_FIXED..table).step_by(format5::ROW) {
            if r + format5::ROW == table {
                b[r..r + 8].copy_from_slice(&((len - o) as u64).to_le_bytes());
            }
            let Some(e) = o.checked_add(u64_at(b, r) as usize).filter(|&e| e <= len) else { break };
            put_crc(b, o, e, r + 8);
            o = e;
        }
    }
    if what & 4 != 0 {
        put_crc(b, table + 4, begin - 4, begin - 4);
    }
    if what & 8 != 0 {
        put_crc(b, 0, table, table);
    }
}

/// A step part. Before it: what the index part says of it (its number of steps, where they begin) and what to repair.
pub fn part_read(data: &[u8]) {
    if data.len() < 17 {
        return;
    }
    let (n, begin) = (u64_at(data, 0) as usize, u64_at(data, 8) as usize);
    let mut b = data[17..].to_vec();
    repair_part(&mut b, data[16]);
    if let Some(p) = format5::part_read(&b) {
        planted(p.first > u32::MAX as u64 && !p.lens.is_empty());
        for (&o, &l) in p.offs.iter().zip(&p.lens) {
            assert!(b.get(o..o + l as usize).is_some(), "a step outside its part");
        }
        p.metas.map(format5::json_unpack);
    }
    for steps in [None, Some(n as u32)] {
        format5::is_another(&b, n, begin, b.len(), steps);
    }
    let (metas, found) = format5::part_salvage(&b, n, begin);
    metas.map(format5::json_unpack);
    for (slot, (o, l, c)) in found {
        assert!(slot < n && b.get(o..o + l as usize).map(crc32fast::hash) == Some(c), "salvage found a step that isn't there");
    }
}

/// An index part and its JSON; the input as it is, too, as a step part's packed metas.
pub fn index_read(data: &[u8]) {
    let json = |j: &[u8]| serde_json::from_slice::<serde_json::Value>(j).ok();
    let mut b = data.to_vec();
    if b.len() >= 12 {
        let end = b.len() - 4;
        b[4..8].copy_from_slice(&((end - 8) as u32).to_le_bytes());
        put_crc(&mut b, 0, end, end);
    }
    if let Some(v) = format5::index_read(&b).and_then(json) {
        planted(v.get("").is_some());
    }
    format5::json_unpack(data).and_then(|j| json(&j));
}

/// A journal: every whole record comes back byte for byte, with and without keeping the payloads.
pub fn journal_scan(data: &[u8]) {
    let mut b = data.to_vec();
    let mut o = 0;
    while o + journal::HEAD <= b.len() && &b[o..o + 4] == journal::MAGIC {
        let at = (o + journal::HEAD + u32_at(&b, o + 5)) as u128 + u64_at(&b, o + 9) as u128;
        if at + 4 > b.len() as u128 {
            break;
        }
        put_crc(&mut b, o, at as usize, at as usize);
        o = at as usize + 4;
    }
    static FILE: OnceLock<File> = OnceLock::new();
    let mut f = FILE.get_or_init(|| {
        let path = std::env::temp_dir().join(format!("hs-fuzz-{}", std::process::id()));
        let f = File::options().read(true).write(true).create(true).truncate(true).open(&path).expect("a temporary file");
        let _ = std::fs::remove_file(&path); // Linux: the open file lives on without its name
        f
    });
    f.set_len(0).and_then(|_| f.rewind()).and_then(|_| f.write_all(&b)).expect("write");
    let mut scan = |out: Option<&mut journal::VecRecords>| {
        f.rewind().expect("rewind");
        let Ok((end, err)) = journal::scan(f.try_clone().expect("clone"), data.len() as u64, out);
        assert!(err.is_none(), "a read failed");
        end as usize
    };
    let mut recs = journal::VecRecords::default();
    let end = scan(Some(&mut recs));
    assert!(end == scan(None), "the two scans differ");
    let back: Vec<u8> = recs.0.iter().flat_map(|(c, h, p)| journal::encode(*c, h, p)).collect();
    assert!(back == b[..end], "the records are not the file's");
    planted(recs.0.windows(2).any(|w| w[0].0 == 5 && w[1].0 == 5)); // two RESETs in a row
}
