use super::*;
use std::time::Instant;

struct Rng(u64);
impl Rng {
    fn n(&mut self, m: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 >> 11) as usize % m
    }
}

/// Steps as both apps write them: repeated texts, times, ids, floats, labels with rounded values.
fn steps(n: usize, g: &mut Rng) -> Vec<Vec<u8>> {
    (0..n)
        .map(|i| {
            let (x, o) = (g.n(1 << 20) as f32 / 977.0 - 300.0, g.n(7));
            match g.n(3) {
                0 => format!("[{i},'Move']\n{{\"label\": \"Move\", \"time\": {:?}, \"loc\": [{:?}, -0.0, 1e-05], \"target\": \"Cube.{o:03}\"}}", 1.7e9 + i as f64 * 0.37, x as f64),
                1 => format!("{{\"id\":\"{:032x}\",\"name\":\"Set Position X of Cube {o} to {x:.2}\"}}\n{{\"v\":{x},\"seq\":{}}}", g.n(1 << 50), i * 3),
                _ => format!("{{\"id\":\"{:032x}\",\"obj\":{o},\"on\":{}}}", g.n(1 << 50), i % 2 == 0),
            }
            .into_bytes()
        })
        .collect()
}
fn block(s: &[Vec<u8>]) -> Vec<u8> {
    seal(&s.iter().map(|x| &x[..]).collect::<Vec<_>>()).expect("fits")
}
fn part(blocks: &[Vec<u8>], n: usize) -> Vec<u8> {
    part_build(7, &blocks.iter().map(|b| (&b[..], n)).collect::<Vec<_>>()).unwrap()
}
/// Every block a part gives out is the one that went in; how many are lost.
fn lost(b: &[u8], blocks: &[Vec<u8>]) -> usize {
    let Some(p) = part_open(b) else { return blocks.len() };
    assert_eq!((p.first, p.rows.len()), (7, blocks.len()));
    (0..blocks.len()).filter(|&i| p.block(i).map(|x| assert!(x == blocks[i], "a wrong block was given out")).is_none()).count()
}

#[test]
fn every_step_comes_back_byte_for_byte() {
    let mut g = Rng(88172645463325252);
    let mut s = steps(200, &mut g);
    for odd in ["", "\"", "\"a\\\"b\": \"c\\", "[-0.0, 1e-05, NaN, inf, -inf, 1E5, 01, 1., -]", "1e-45 1.4e-45 5e-324 2.2e-308 1e-40 3.4028235e38 9223372036854775808 1e999",
        "\"inf\" \"NaN\" \"1.50 of 2\" \"é🎨\"", "\u{1}\u{2}\u{3}", "\u{2}"] {
        s.push(odd.into());
    }
    s.push((0..400).map(|i| format!("{i},")).collect::<String>().into()); // more values than columns
    s.push((0..3000).map(|_| g.n(256) as u8).collect()); // a step's own bytes, not text
    s.push(vec![0xff; MAX_STEP]);
    assert!(open(&block(&s)).unwrap().iter().eq(s.iter().map(|x| &x[..])));
    for x in &s {
        assert_eq!(open(&block(std::slice::from_ref(x))).unwrap().get(0), Some(&x[..]));
    }
}

#[test]
fn a_denormal_is_kept_as_text() {
    for c in 1..5 {
        assert!(["1e-45", "1e-40", "1.401298464324817e-45"].iter().all(|s| number(c, s).is_none()), "class {c}");
    }
    assert!(number(5, "5e-324").is_none() && number(1, "0").is_some() && number(5, "-0.0").is_some());
}

#[test]
fn what_does_not_fit_is_refused() {
    let big = vec![b'x'; MAX_STEP + 1];
    assert_eq!((seal(&[]), seal(&[&big]), seal(&[&b"a"[..]; BLOCK + 1])), (None, None, None));
    let mut later = block(&[b"a".to_vec()]);
    later[0] = 7;
    assert_eq!(open(&later).unwrap_err(), BlockErr::Unknown(7));
    assert!(part_build(0, &[]).is_err() && part_build(0, &[(b"x", 0)]).is_err());
}

#[test]
fn one_stretch_is_repaired_anywhere_and_more_is_never_read_wrong() {
    let mut g = Rng(424242);
    let blocks: Vec<_> = (0..12).map(|_| block(&steps(64, &mut g))).collect();
    let whole = part(&blocks, 64);
    assert_eq!(lost(&whole, &blocks), 0);
    let body: usize = blocks.iter().map(|b| b.len()).sum();
    let front = HEAD + 12 * ROW;
    let edges = [0, HEAD, front, front + body, front + body + CHECK, whole.len() - HEAD, whole.len()];
    for len in [1, 512, CHECK] {
        let mut places = edges.iter().flat_map(|&e| [e.saturating_sub(len), e.saturating_sub(len / 2), e]).collect::<Vec<_>>();
        places.extend((0..200).map(|_| g.n(whole.len())));
        for at in places {
            let mut x = whole.clone();
            let at = at.min(x.len() - len);
            x[at..at + len].iter_mut().for_each(|b| *b ^= 1 + g.n(255) as u8);
            assert_eq!(lost(&x, &blocks), 0, "{len} bytes at {at}");
        }
    }
    let mut most = 0;
    for _ in 0..300 {
        let mut x = whole.clone();
        let (len, a, b) = (CHECK + 1 + g.n(2000), g.n(front + body), g.n(front + body));
        let end = (a + len).min(x.len());
        x[a..end].iter_mut().for_each(|b| *b ^= 1 + g.n(255) as u8);
        x[b] ^= 1; // and a second place
        most = most.max(lost(&x, &blocks));
    }
    assert!(most > 0, "damage beyond the check bytes must be reported");
}

#[test]
fn a_cut_part_keeps_the_blocks_before_the_cut() {
    let mut g = Rng(99);
    let blocks: Vec<_> = (0..3).map(|_| block(&steps(8, &mut g))).collect();
    let whole = part(&blocks, 8);
    let front = HEAD + 3 * ROW;
    for n in 0..whole.len() {
        let mut end = front;
        let kept = blocks.iter().filter(|b| { end += b.len(); end <= n }).count();
        assert_eq!(lost(&whole[..n], &blocks), 3 - kept, "cut at {n}");
    }
}

/// HS_FUZZ inputs (20,000 without it): never a panic, never a wrong step from a block or part.
#[test]
fn hostile_bytes() {
    let count = std::env::var("HS_FUZZ").ok().and_then(|x| x.parse().ok()).unwrap_or(20_000);
    let mut g = Rng(20261222);
    let s = steps(40, &mut g);
    let refs: Vec<&[u8]> = s.iter().map(|x| &x[..]).collect();
    let blocks = [block(&s), block(&s[..9])];
    let (raw, whole) = (columns(&refs), part(&blocks, 40));
    let mut accepted = 0;
    for i in 0..count {
        let from = [&raw, &raw, &blocks[0], &whole][i % 4];
        let mut x = from.clone();
        for _ in 0..1 + g.n(4) {
            let (at, len) = (g.n(x.len()), g.n(40));
            match g.n(5) {
                0 => x[at] = g.n(256) as u8,
                1 => x[at] ^= 1 << g.n(8),
                2 => { x.drain(at..(at + len).min(x.len() - 1).max(at)); }
                3 => { let c = x[at..(at + len).min(x.len())].to_vec(); x.splice(at..at, c); }
                _ => { let end = (at + len).min(x.len()); x[at..end].fill([0, 255, 128][g.n(3)]); }
            }
        }
        match i % 4 {
            0 | 1 => if let Ok(o) = rows(&x) { accepted += 1; assert!(o.iter().all(|s| s.len() <= MAX_STEP)) },
            2 => if let Ok(o) = open(&x) { assert!(o.iter().eq(refs.iter().copied()), "a wrong step was read") },
            _ => { lost(&x, &blocks); }
        }
    }
    assert!(accepted > count / 100, "the inputs must get past the first checks: {accepted}");
}

/// The nine test sets (HS_BLOCK_SETS: a folder of [u32 length][step] files): every step byte for byte, sizes, times;
/// then the largest set repeated to a million steps. Run alone, in release.
#[test]
#[ignore]
fn sets_and_speed() {
    let dir = std::env::var("HS_BLOCK_SETS").expect("HS_BLOCK_SETS");
    for f in std::fs::read_dir(dir).unwrap().map(|f| f.unwrap().path()) {
        let (raw, mut s, mut i) = (std::fs::read(&f).unwrap(), vec![], 0);
        while i < raw.len() {
            let n = u32::from_le_bytes(raw[i..i + 4].try_into().unwrap()) as usize;
            s.push(&raw[i + 4..i + 4 + n]);
            i += 4 + n;
        }
        let ms = |t: Instant| t.elapsed().as_secs_f64() * 1e3;
        let (mut blocks, mut pack, mut first) = (vec![], vec![], vec![]);
        for c in s.chunks(BLOCK) {
            let t = Instant::now();
            let b = seal(c).expect("every step of the sets fits");
            pack.push(ms(t));
            let t = Instant::now();
            let o = open(&b).unwrap();
            first.push(ms(t));
            assert!(o.iter().eq(c.iter().copied()));
            blocks.push((b, c.len()));
        }
        let p = part_build(0, &blocks.iter().map(|b| (&b.0[..], b.1)).collect::<Vec<_>>()).unwrap();
        for v in [&mut pack, &mut first] { v.sort_by(f64::total_cmp) }
        let at = |v: &[f64], q: usize| v[(v.len() * q / 100).min(v.len() - 1)];
        println!("{:<16} {:6} steps {:7.2} B/step | pack ms {:.1} / {:.1} | open ms {:.2} / {:.2} (median / slowest in 100)", f.file_stem().unwrap().to_string_lossy(),
            s.len(), p.len() as f64 / s.len() as f64, at(&pack, 50), at(&pack, 99), at(&first, 50), at(&first, 99));
        if blocks.len() > 70 {
            let many: Vec<_> = blocks.iter().cycle().take(1000).map(|b| (&b.0[..], b.1)).collect();
            let p = part_build(0, &many).unwrap();
            let t = Instant::now();
            assert!(part_open(&p).unwrap().rows.iter().all(|r| r.good));
            println!("{:<16} 1,000 blocks, {} bytes: opened in {:.2} ms", "", p.len(), ms(t));
        }
    }
}
