use super::*;

/// 3,000 small strokes on 500 vertices, and a property step every tenth.
fn steps() -> Vec<Dec> {
    let mut x = 7;
    (0..3000usize).map(|i| {
        let idx: Vec<u32> = (0..500).filter(|_| rng(&mut x) % 40 == 0).chain([500]).collect();
        let vals: Vec<u8> = (0..idx.len() * 12).map(|_| rng(&mut x) as u8).collect();
        let ib: Vec<u8> = idx.iter().flat_map(|v| v.to_le_bytes()).collect();
        let (mut raw, data) = (Vec::new(), i % 10 == 9);
        if data {
            raw.extend_from_slice(format!("[[\"a\",\"b\",[[\"x\",{i},1]]]]").as_bytes());
        } else {
            let r = step::RecRef { key: "co", exists: (true, true), add: true, isz: 4, w: 3, k: idx.len(), idx: &ib, vals: &vals };
            step::pack_record(&r, true, &mut raw).ok().unwrap();
        }
        let l = step::Layout { kind: if data { "DATA" } else { "DELTA" }, seq: i as u64, time: 1.5, label: "s", mode: "SCULPT", target: "t", extra: b"",
            n_deltas: !data as usize, before: None, after: None, snaps: None, records: data.then_some(raw.len()), quick: false };
        step::decode(&step::assemble(&l, &raw, codec::ZSTD, false).ok().unwrap()).ok().unwrap()
    }).collect()
}

fn filled(mut e: Champion, s: &[Dec]) -> Champion {
    s.iter().for_each(|d| e.push(d).ok().unwrap());
    e
}

#[test]
fn the_champion_passes_new_settled_and_reopened() {
    let s = steps();
    let mut e = filled(Champion::default(), &s);
    assert!(wrong(&e, &s).is_empty());
    e.settle().ok().unwrap();
    assert!(wrong(&e, &s).is_empty());
    assert!(wrong(&*e.open(&e.save().ok().unwrap()).ok().unwrap(), &s).is_empty());
}

#[test]
fn one_wrong_bit_in_one_step_of_3000_is_refused_in_every_walk() {
    let s = steps();
    assert_eq!(wrong(&filled(Champion { flip: Some(1717), ..Default::default() }, &s), &s), ["forwards", "backwards", "at random"]);
}

#[test]
fn damaged_and_cut_files_never_crash_or_give_a_wrong_step() {
    let s = &steps()[..40];
    let (e, mut x) = (filled(Champion::default(), s), 99);
    let file = e.save().ok().unwrap();
    let (mut refused, mut lost) = (0, 0);
    for round in 0..3000 {
        let (mut f, at) = (file.clone(), rng(&mut x) % file.len());
        match round % 3 {
            0 => f[at] ^= 1 << (rng(&mut x) % 8),
            1 => f.truncate(at),
            _ => f.iter_mut().skip(at).take(1 + rng(&mut x) % 16).for_each(|b| *b = !*b),
        }
        let Ok(o) = e.open(&f) else { refused += 1; continue };
        let good: Vec<bool> = (0..o.len()).map(|i| o.get(i).is_ok_and(|d| { assert!(step::same_dec(&s[i], &d)); true })).collect();
        lost += good.iter().filter(|g| !**g).count();
        assert_eq!(o.jump(&mut State::start(s), 0, o.len()).is_ok(), good.iter().all(|g| *g));
    }
    println!("damage: 3000 files, {refused} refused, {lost} steps lost in the others");
    assert!(refused > 0 && lost > 0);
}
