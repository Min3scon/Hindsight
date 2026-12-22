//! PROTOTYPE, throwaway. Can we write H.264 ourselves at 1,000 4K frames a second by coding only the changed blocks?
//!   proto bench  SOURCE [--qp 22] [--rows 1] [--threads 1,2,4,12] [--runs 5] [--chunk 24] [--max N] [--lockstep] [--out x.h264]
//!   proto verify SOURCE --out x.h264 [--max N]      (decodes with ffmpeg, compares with the source and with our own picture)
//!   SOURCE = clip@FILE@STEP[@START]  or  synth@PERCENT[@FRAMES]  |  add --mv pan | --mv FILE | --mv search
mod cavlc;
mod enc;
use enc::*;
use std::io::{Read, Write};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

fn arg(k: &str) -> Option<String> { let a: Vec<_> = std::env::args().collect(); a.iter().position(|x| x == k).and_then(|i| a.get(i + 1).cloned()) }
fn num<T: std::str::FromStr>(k: &str, d: T) -> T { arg(k).and_then(|v| v.parse().ok()).unwrap_or(d) }
const MODEL: &str = "WORKDIR/out/model.yuv"; // one real frame with the model in it

enum Src { Clip(Child), Synth { base: Vec<u8>, cur: Vec<u8>, pct: f64, f: usize, frames: usize } }
impl Src {
    fn open(s: &str) -> Src {
        let p: Vec<&str> = s.split('@').collect();
        if p[0] == "clip" {
            let (step, start) = (p[2].parse::<usize>().unwrap(), p.get(3).map_or(0, |v| v.parse::<usize>().unwrap()));
            let vf = format!("trim=start_frame={start},select=not(mod(n\\,{step})),format=yuv420p");
            Src::Clip(Command::new("ffmpeg").args(["-v", "error", "-i", p[1], "-vf", &vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-"]).stdout(Stdio::piped()).spawn().unwrap())
        } else {
            let base = std::fs::read(MODEL).unwrap();
            assert_eq!(base.len(), FS);
            Src::Synth { base, cur: vec![0; FS], pct: p[1].parse().unwrap(), f: 0, frames: p.get(2).map_or(120, |v| v.parse().unwrap()) }
        }
    }
    fn next(&mut self, out: &mut Vec<u8>) -> bool {
        out.resize(FS, 0);
        match self {
            Src::Clip(c) => c.stdout.as_mut().unwrap().read_exact(out).is_ok(),
            Src::Synth { base, cur, pct, f, frames } => {
                if f == frames { return false; }
                // a window of the busy part of a real frame, tiled, sliding 4 px right and 2 px down each frame
                let k = if *f == 0 { 1.0 } else { (*pct / 100.0).sqrt() };
                let (w, h) = ((MW as f64 * k).round() as usize, (MH as f64 * k).round() as usize);
                let (x0, y0) = (*f * 2 % (MW - w + 1), *f % (MH - h + 1));
                for by in y0..y0 + h { for bx in x0..x0 + w { for (off, st, n, cw, ch, cx, cy) in
                    [(0, W, 16, 384, 512, 2512, 832), (YS, W / 2, 8, 192, 256, 1256, 416), (YS * 5 / 4, W / 2, 8, 192, 256, 1256, 416)] {
                    let sh = n / 8; // 2 for luma, 1 for chroma
                    for y in by * n..by * n + n { for x in bx * n..bx * n + n {
                        cur[off + y * st + x] = base[off + (cy + (y + *f * sh) % ch) * st + cx + (x + *f * 2 * sh) % cw];
                    } }
                } } }
                out.copy_from_slice(cur);
                *f += 1;
                true
            }
        }
    }
}

/// The renderer would hand this list over; here it is worked out by comparing whole frames.
fn changed(a: &[u8], b: &[u8], threads: usize) -> Vec<u32> {
    let per = MH.div_ceil(threads);
    std::thread::scope(|s| {
        let hs: Vec<_> = (0..threads).map(|t| s.spawn(move || {
            let mut l = vec![];
            for by in t * per..((t + 1) * per).min(MH) { for bx in 0..MW {
                let same = (0..16).all(|r| { let o = (by * 16 + r) * W + bx * 16; a[o..o + 16] == b[o..o + 16] })
                    && [YS, YS * 5 / 4].iter().all(|p| (0..8).all(|r| { let o = p + (by * 8 + r) * W / 2 + bx * 8; a[o..o + 8] == b[o..o + 8] }));
                if !same { l.push((by * MW + bx) as u32); }
            } }
            l
        })).collect();
        hs.into_iter().flat_map(|h| h.join().unwrap()).collect()
    })
}

/// Best motion near the neighbours' by trying it out: what a perfect guess from the camera could reach. Not timed.
fn search(prev: &[u8], cur: &[u8]) -> Vec<Mv> {
    let cost = |mb: usize, dx: i32, dy: i32| -> u32 {
        let (x, y) = ((mb % MW * 16) as i32, (mb / MW * 16) as i32);
        if x + dx < 0 || y + dy < 0 || x + dx + 16 > W as i32 || y + dy + 16 > H as i32 { return u32::MAX / 2; }
        (0..16).map(|r| { let a = ((y + r) as usize) * W + x as usize; let b = ((y + dy + r) as usize) * W + (x + dx) as usize;
            cur[a..a + 16].iter().zip(&prev[b..b + 16]).map(|(p, q)| p.abs_diff(*q) as u32).sum::<u32>() }).sum()
    };
    let rows: Vec<usize> = (0..MH).collect();
    std::thread::scope(|s| {
        let hs: Vec<_> = rows.chunks(MH.div_ceil(12)).map(|rs| s.spawn(move || {
            let mut out = vec![];
            for &by in rs { let mut left = (0i32, 0i32); for bx in 0..MW {
                let mb = by * MW + bx;
                let mut best = [(0, 0), left].into_iter().map(|m| (cost(mb, m.0, m.1), m)).min().unwrap();
                if best.0 > 64 { for r in [32, 16, 8, 4, 2, 1] { loop {
                    let c = [(r, 0), (-r, 0), (0, r), (0, -r), (r, r), (-r, -r), (r, -r), (-r, r)].into_iter()
                        .map(|d| (best.1 .0 + d.0, best.1 .1 + d.1)).filter(|m| m.0.abs() <= 120 && m.1.abs() <= 120).map(|m| (cost(mb, m.0, m.1) + 4, m)).min().unwrap();
                    if c.0 < best.0 { best = c } else { break }
                } } }
                left = best.1;
                out.push(Mv { x: best.1 .0 as i16 * 4, y: best.1 .1 as i16 * 4 });
            } }
            out
        })).collect();
        hs.into_iter().flat_map(|h| h.join().unwrap()).collect()
    })
}

fn main() {
    let a: Vec<String> = std::env::args().collect();
    match a[1].as_str() { "bench" => bench(&a[2]), "verify" => verify(&a[2]), _ => panic!("bench or verify") }
}

fn bench(source: &str) {
    let threads: Vec<usize> = arg("--threads").unwrap_or("12".into()).split(',').map(|v| v.parse().unwrap()).collect();
    let (qp, rows, runs, chunk, max) = (num("--qp", 22), num("--rows", 1), num("--runs", 5), num("--chunk", 24), num("--max", usize::MAX));
    let lock = std::env::args().any(|x| x == "--lockstep");
    let mvsrc = arg("--mv");
    let mvfile = mvsrc.as_ref().filter(|m| *m != "pan" && *m != "search").map(|f| std::fs::read(f).unwrap());
    let mut src = Src::open(source);
    let mut e = Enc::new(qp, rows);
    let mut out: Vec<u8> = vec![];
    let mut prev = vec![];
    assert!(src.next(&mut prev));
    let t = Instant::now();
    e.run(&[&prev], &[Change::Key], *threads.last().unwrap(), true, &mut out);
    let (key_ms, key_bytes) = (t.elapsed().as_secs_f64() * 1e3, out.len());
    let mut times = vec![vec![0f64; runs]; threads.len()];
    let (mut n, mut nchanged, mut ndiff, mut tdiff, mut worst) = (0usize, 0usize, 0usize, 0f64, 0usize);
    let mut bufs: Vec<Vec<u8>> = vec![vec![]; chunk];
    loop {
        let mut k = 0;
        while k < chunk && n + k + 1 < max && src.next(&mut bufs[k]) { k += 1; }
        if k == 0 { break; }
        std::thread::sleep(Duration::from_millis(120)); // let ffmpeg fill its pipe and go quiet
        let td = Instant::now();
        let lists: Vec<Vec<u32>> = (0..k).map(|i| changed(if i == 0 { &prev } else { &bufs[i - 1] }, &bufs[i], 12)).collect();
        tdiff += td.elapsed().as_secs_f64();
        let mvs: Vec<Vec<Mv>> = match mvsrc.as_deref() {
            None => vec![],
            Some("pan") => (0..k).map(|_| vec![Mv { x: 16, y: 8 }; MW * MH]).collect(),
            Some("search") => (0..k).map(|i| search(if i == 0 { &prev } else { &bufs[i - 1] }, &bufs[i])).collect(),
            Some(_) => { let f = mvfile.as_ref().unwrap(); (0..k).map(|i| (0..MW * MH).map(|m| { let o = ((n + i) * MW * MH + m) * 4;
                Mv { x: i16::from_le_bytes([f[o], f[o + 1]]), y: i16::from_le_bytes([f[o + 2], f[o + 3]]) } }).collect()).collect() }
        };
        let ch: Vec<Change> = if mvsrc.is_some() { mvs.iter().map(|m| Change::Moved(m)).collect() } else { lists.iter().map(|l| Change::Blocks(l)).collect() };
        let fr: Vec<&[u8]> = bufs[..k].iter().map(|b| &b[..]).collect();
        let (rec, cur, n0) = (e.rec.clone(), e.cur, e.n);
        let mut want: Option<Vec<u8>> = None;
        for r in 0..runs { for (ti, &t) in threads.iter().enumerate() {
            e.rec[0].copy_from_slice(&rec[0]); e.rec[1].copy_from_slice(&rec[1]); e.cur = cur; e.n = n0;
            let mut o = Vec::with_capacity(1 << 20);
            let t0 = Instant::now();
            e.run(&fr, &ch, t, lock, &mut o);
            times[ti][r] += t0.elapsed().as_secs_f64();
            if let Some(w) = &want { assert!(*w == o, "threads changed the output"); } else { want = Some(o); }
        } }
        out.extend_from_slice(&want.unwrap());
        n += k;
        for l in &lists { nchanged += l.len(); ndiff += !l.is_empty() as usize; worst = worst.max(l.len()); }
        prev.copy_from_slice(&bufs[k - 1]);
    }
    if let Src::Clip(c) = &mut src { let _ = c.kill(); let _ = c.wait(); }
    let pc = |x: usize| 100.0 * x as f64 / (MW * MH) as f64;
    println!("{source} qp {qp} rows/slice {rows} mv {mvsrc:?} lockstep {lock}");
    println!("  frames {n}, with a change {ndiff}, blocks changed mean {:.2}% most {:.2}%", pc(nchanged) / n as f64, pc(worst));
    println!("  key frame {key_bytes} bytes {key_ms:.1} ms; later frames {:.0} bytes each; file {:.2} MB; finding changes by comparing {:.2} ms/frame",
        (out.len() - key_bytes) as f64 / n as f64, out.len() as f64 / 1e6, tdiff * 1e3 / n as f64);
    for (ti, t) in threads.iter().enumerate() {
        let mut f: Vec<f64> = times[ti].iter().map(|s| n as f64 / s).collect();
        f.sort_by(f64::total_cmp);
        println!("  {t:2} threads: {:8.0} fps median ({:.0} to {:.0}, {runs} runs)", f[runs / 2], f[0], f[runs - 1]);
    }
    if let Some(o) = arg("--out") {
        std::fs::write(&o, &out).unwrap();
        std::fs::write(o + ".rec", &e.rec[e.cur]).unwrap();
    }
}

fn verify(source: &str) {
    let (o, max) = (arg("--out").unwrap(), num("--max", usize::MAX));
    // strict decode, last picture kept
    let mut c = Command::new("ffmpeg").args(["-v", "warning", "-xerror", "-err_detect", "explode", "-i", &o, "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
    let (mut last, mut buf, mut got) = (vec![0; FS], vec![0; FS], 0);
    let mut p = c.stdout.take().unwrap();
    while p.read_exact(&mut buf).is_ok() { std::mem::swap(&mut last, &mut buf); got += 1; }
    let res = c.wait_with_output().unwrap();
    let rec = std::fs::read(format!("{o}.rec")).unwrap();
    println!("  decode: exit {:?}, {got} frames, messages {:?}; last picture equals ours: {}", res.status.code(), String::from_utf8_lossy(&res.stderr).trim(), last == rec);
    let mut c = Command::new("ffmpeg").args(["-v", "info", "-nostats", "-r", "30", "-i", &o, "-f", "rawvideo", "-s", "3840x2160", "-pix_fmt", "yuv420p", "-r", "30", "-i", "-",
        "-lavfi", &format!("[0][1]ssim=stats_file={}", o.rsplit('/').next().unwrap().to_owned() + ".ssim"), "-f", "null", "-"]).current_dir("WORKDIR/out")
        .stdin(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
    let mut i = c.stdin.take().unwrap();
    let mut err = c.stderr.take().unwrap();
    let h = std::thread::spawn(move || { let mut s = String::new(); let _ = err.read_to_string(&mut s); s });
    let mut src = Src::open(source);
    let (mut b, mut n) = (vec![], 0);
    while n < max && src.next(&mut b) { if i.write_all(&b).is_err() { break; } n += 1; }
    drop(i);
    let s = h.join().unwrap();
    println!("  {}", s.lines().filter(|l| l.contains("SSIM")).last().unwrap_or(&s));
    let st = std::fs::read_to_string(format!("WORKDIR/out/{}.ssim", o.rsplit('/').next().unwrap())).unwrap();
    let ys: Vec<f64> = st.lines().filter_map(|l| l.split("Y:").nth(1)?.split(' ').next()?.parse().ok()).collect();
    println!("  worst frame luma SSIM {:.5}, {} frames compared", ys.iter().cloned().fold(1.0, f64::min), ys.len());
    if let Src::Clip(c) = &mut src { let _ = c.kill(); let _ = c.wait(); }
}
