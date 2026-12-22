//! The engine lab's arena: one small interface, today's engine behind it (native/core, called, not copied), and the
//! check every challenger must pass: every step and every jump bit for bit, forwards, backwards and at random.
use hindsight_core::{codec, delta, format5, history, step};
use std::collections::BTreeMap;
use step::{Dec, StepErr};

pub type Res<T> = Result<T, StepErr>;

/// What a challenger implements, for one history.
pub trait Engine {
    /// Pack a step: what the person's click waits for.
    fn push(&mut self, s: &Dec) -> Res<()>;
    /// The strongest packing, where nobody waits.
    fn settle(&mut self) -> Res<()>;
    fn len(&self) -> usize;
    /// Unpack step `i`.
    fn get(&self, i: usize) -> Res<Dec>;
    /// Take `st` from position `a` to position `b` (position p: the first p steps are done).
    fn jump(&self, st: &mut State, a: usize, b: usize) -> Res<()>;
    fn save(&self) -> Res<Vec<u8>>;
    fn open(&self, file: &[u8]) -> Res<Box<dyn Engine>>;
    /// Bytes of history kept in memory.
    fn held(&self) -> usize;
}

/// The scene as the lab sees it: each target's arrays (from zeros, as differences wrap), its last mesh snapshots,
/// and the property records a jump crossed, in order.
#[derive(Default, PartialEq)]
pub struct State {
    pub arrays: BTreeMap<String, BTreeMap<String, Vec<u8>>>,
    pub snaps: BTreeMap<String, Vec<u8>>,
    pub records: Vec<(usize, Vec<u8>)>,
}

impl State {
    /// Position 0 of a history: arrays at the length its steps need, and the snapshots its first mesh steps start from.
    pub fn start(steps: &[Dec]) -> State {
        let mut st = State::default();
        for s in steps {
            for d in &s.deltas {
                let last = d.idx.chunks_exact(4).last().map_or(0, |c| u32::from_le_bytes(c.try_into().unwrap()) as usize + 1);
                let a = st.arrays.entry(s.target.clone()).or_default().entry(d.key.clone()).or_default();
                a.resize(a.len().max(last * d.isz * d.w), 0);
            }
            if let Some(b) = step::sect(s, &s.before) {
                st.snaps.entry(s.target.clone()).or_insert_with(|| b.to_vec());
            }
        }
        st
    }

    /// One step crossed. The arena's own steps go through this, so it is also the reference.
    pub fn cross(&mut self, i: usize, s: &Dec, forward: bool) -> Res<()> {
        for d in &s.deltas {
            let a = self.arrays.get_mut(&s.target).and_then(|t| t.get_mut(&d.key));
            let a = a.ok_or_else(|| StepErr::Corrupt("no such array".into()))?;
            if !delta::apply_into(a, &d.idx, &d.vals, d.isz, d.w, !d.add, forward).map_err(StepErr::Corrupt)? {
                return step::corrupt("array sizes don't match");
            }
        }
        if let Some(b) = step::sect(s, if forward { &s.after } else { &s.before }) {
            self.snaps.insert(s.target.clone(), b.to_vec());
        }
        if let Some(b) = step::sect(s, &s.records) {
            self.records.push((i, b.to_vec()));
        }
        Ok(())
    }
}

/// Today's engine. `quick`: a zstd level for new steps instead of the core's own (0). `flip`: the step in which one
/// bit is changed, a planted fault the arena must refuse.
#[derive(Default)]
pub struct Champion {
    pub quick: i32,
    pub flip: Option<usize>,
    steps: Vec<Vec<u8>>,
}

impl Engine for Champion {
    fn push(&mut self, s: &Dec) -> Res<()> {
        let mut raw = Vec::new();
        for (n, d) in s.deltas.iter().enumerate() {
            let mut vals = std::borrow::Cow::Borrowed(&d.vals);
            if n == 0 && self.flip == Some(self.steps.len()) {
                vals.to_mut()[0] ^= 1;
            }
            let r = step::RecRef { key: &d.key, exists: d.exists, add: d.add, isz: d.isz, w: d.w, k: d.k, idx: &d.idx, vals: &vals };
            step::pack_record(&r, d.add, &mut raw)?;
        }
        let snaps = s.snaps.iter().flatten().map(|(_, r)| r);
        for r in s.before.iter().chain(&s.after).chain(snaps).chain(&s.records) {
            raw.extend_from_slice(&s.body[r.clone()]);
        }
        let l = step::Layout {
            kind: &s.kind, seq: s.seq, time: s.time, label: &s.label, mode: &s.mode, target: &s.target, extra: &s.extra,
            n_deltas: s.deltas.len(), before: s.before.as_ref().map(|r| r.len()), after: s.after.as_ref().map(|r| r.len()),
            snaps: s.snaps.as_ref().map(|v| v.iter().map(|(u, r)| (u.as_str(), r.len())).collect()),
            records: s.records.as_ref().map(|r| r.len()), quick: false,
        };
        codec::QUICK_NOW.store(self.quick, std::sync::atomic::Ordering::Relaxed);
        self.steps.push(step::assemble(&l, &raw, codec::ZSTD, false)?);
        Ok(())
    }
    fn settle(&mut self) -> Res<()> {
        for b in &mut self.steps {
            if let Some(n) = step::recompress_core(b)? {
                *b = n;
            }
        }
        Ok(())
    }
    fn len(&self) -> usize {
        self.steps.len()
    }
    fn get(&self, i: usize) -> Res<Dec> {
        step::decode(&self.steps[i])
    }
    fn jump(&self, st: &mut State, a: usize, b: usize) -> Res<()> {
        let order = history::crossing(a, b);
        let mut at = 0;
        while at < order.len() {
            // as Unity's engine does: a run of plain steps on one target in one call, any other step by itself
            let target = step::parse_head(&self.steps[order[at]])?.target;
            let same = |i: &&usize| step::parse_head(&self.steps[**i]).is_ok_and(|h| h.target == target);
            let run: Vec<&[u8]> = order[at..].iter().take_while(same).map(|i| &self.steps[*i][..]).collect();
            let mut done = 0;
            if let Some(t) = st.arrays.get_mut(target) {
                let arrs: Vec<delta::Arr> = t.iter_mut().map(|(k, v)| delta::Arr {
                    key: k.as_bytes().to_vec(), ptr: v.as_mut_ptr() as usize, len: v.len(), isz: 4 }).collect();
                done = delta::run_steps(&run, &arrs, &mut vec![false; arrs.len()], b > a, 0);
            }
            at += done;
            if done < run.len() {
                st.cross(order[at], &self.get(order[at])?, b > a)?;
                at += 1;
            }
        }
        Ok(())
    }
    fn save(&self) -> Res<Vec<u8>> {
        let steps: Vec<&[u8]> = self.steps.iter().map(|s| &s[..]).collect();
        let crcs: Vec<u32> = steps.iter().map(|s| crc32fast::hash(s)).collect();
        Ok(format5::part_build(0, &steps, &crcs, b"[]").map_err(StepErr::Value)?.0)
    }
    /// A damaged step is kept as an empty one, so only that step is lost.
    fn open(&self, file: &[u8]) -> Res<Box<dyn Engine>> {
        let p = format5::part_read(file).ok_or_else(|| StepErr::Corrupt("step table damaged".into()))?;
        let one = |i: usize| file.get(p.offs[i]..p.offs[i] + p.lens[i] as usize).filter(|s| crc32fast::hash(s) == p.crcs[i]);
        Ok(Box::new(Champion { steps: (0..p.offs.len()).map(|i| one(i).unwrap_or(&[]).to_vec()).collect(), ..Default::default() }))
    }
    fn held(&self) -> usize {
        self.steps.iter().map(|s| s.len()).sum()
    }
}

/// xorshift64: the same "random" order on every machine.
pub fn rng(x: &mut u64) -> usize {
    *x ^= *x << 13;
    *x ^= *x >> 7;
    *x ^= *x << 17;
    (*x >> 1) as usize
}

/// The walks in which `e` differs from the steps it was given (empty: it holds them bit for bit).
pub fn wrong(e: &dyn Engine, steps: &[Dec]) -> Vec<&'static str> {
    let n = steps.len();
    let mut x = 0x9E37_79B9_7F4A_7C15;
    let random: Vec<usize> = (0..n).map(|_| rng(&mut x) % (n + 1)).chain([0, n]).collect();
    let walks = [("forwards", (1..=n).collect::<Vec<_>>()), ("backwards", (0..n).rev().collect()), ("at random", random)];
    let mut bad = Vec::new();
    for (name, stops) in walks {
        let (mut a, mut b) = (State::start(steps), State::start(steps));
        let mut at = if name == "backwards" { n } else { 0 };
        (0..at).for_each(|i| [&mut a, &mut b].into_iter().for_each(|s| s.cross(i, &steps[i], true).ok().unwrap()));
        let ok = e.len() == n && stops.into_iter().all(|to| {
            a.records.clear();
            b.records.clear();
            history::crossing(at, to).into_iter().for_each(|i| a.cross(i, &steps[i], to > at).ok().unwrap());
            let same = e.jump(&mut b, at, to).is_ok() && a == b;
            at = to;
            same && (to == n || e.get(to).is_ok_and(|d| step::same_dec(&steps[to], &d)))
        });
        if !ok {
            bad.push(name);
        }
    }
    bad
}

#[cfg(test)]
mod tests;
