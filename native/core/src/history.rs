//! A history's entries and cursor, by the rules of the Blender add-on's History (src/history.rs, #132): `push` cuts
//! the future then appends, `drop_oldest` shifts the cursor, `goto` clamps to what the cursor can reach and says
//! which steps it crosses, in order. Blender's History keeps its entries as Python objects and only shares
//! `crossing` with this one; the C ABI's history holds step blobs here. Applying a step is the caller's.

/// The steps crossed going from cursor `c` to `p`, in the order they are crossed: forward c..p, backward p..c reversed.
pub fn crossing(c: usize, p: usize) -> Vec<usize> {
    if p > c { (c..p).collect() } else { (p..c).rev().collect() }
}

pub struct History<E> {
    pub entries: Vec<E>,
    pub cursor: usize,
}

impl<E> Default for History<E> {
    fn default() -> Self {
        History { entries: Vec::new(), cursor: 0 }
    }
}

impl<E> History<E> {
    /// The entries after the cursor go; they are returned.
    pub fn truncate_future(&mut self) -> Vec<E> {
        self.entries.split_off(self.cursor.min(self.entries.len()))
    }

    /// A new step at the cursor: the future goes (and is returned), the cursor moves past the step.
    pub fn push(&mut self, e: E) -> Vec<E> {
        let dropped = self.truncate_future();
        self.entries.push(e);
        self.cursor = self.entries.len();
        dropped
    }

    /// The oldest `n` entries go (at most all of them); the cursor moves with the entries. How many went.
    pub fn drop_oldest(&mut self, n: usize) -> usize {
        let n = n.min(self.entries.len());
        self.entries.drain(..n);
        self.cursor = self.cursor.saturating_sub(n);
        n
    }

    /// The cursor goes to `pos`, clamped to `lo..=hi` (`reach`: lo after the last step that can't be crossed before
    /// the cursor, hi at the first after it, or the end). The steps crossed, in order, and the direction.
    pub fn goto(&mut self, pos: usize, reach: (usize, usize)) -> (Vec<usize>, bool) {
        let pos = pos.min(reach.1).max(reach.0);
        let c = self.cursor;
        self.cursor = pos;
        (crossing(c, pos), pos > c)
    }

    /// (first, last) position the cursor can reach: it can't cross an entry `blocked` says no to.
    pub fn reach(&self, blocked: impl Fn(&E) -> bool) -> (usize, usize) {
        let mut lo = 0;
        for (i, e) in self.entries.iter().enumerate() {
            if blocked(e) {
                if i >= self.cursor {
                    return (lo, i);
                }
                lo = i + 1;
            }
        }
        (lo, self.entries.len())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn hist(n: u32) -> History<u32> {
        let mut h = History::default();
        for i in 0..n {
            h.push(i);
        }
        h
    }

    #[test]
    fn push_cuts_the_future() {
        let mut h = hist(5);
        assert_eq!(h.goto(2, h.reach(|_| false)), (vec![4, 3, 2], false));
        assert_eq!(h.push(9), vec![2, 3, 4]);
        assert_eq!((h.entries.clone(), h.cursor), (vec![0, 1, 9], 3));
    }

    #[test]
    fn goto_crosses_in_order_and_clamps() {
        let mut h = hist(4);
        h.cursor = 1;
        assert_eq!(h.goto(99, (0, 4)), (vec![1, 2, 3], true));
        assert_eq!(h.cursor, 4);
        assert_eq!(h.goto(4, (0, 4)), (vec![], false));
        assert_eq!(h.goto(0, (2, 4)), (vec![3, 2], false));
        assert_eq!(crossing(3, 0), vec![2, 1, 0]);
    }

    #[test]
    fn reach_stops_at_blocked_steps() {
        let mut h = hist(6);
        h.cursor = 3;
        assert_eq!(h.reach(|e| *e == 1 || *e == 4), (2, 4));
        assert_eq!(h.reach(|_| false), (0, 6));
    }

    #[test]
    fn drop_oldest_moves_the_cursor() {
        let mut h = hist(5);
        h.cursor = 2;
        assert_eq!(h.drop_oldest(3), 3);
        assert_eq!((h.entries.clone(), h.cursor), (vec![3, 4], 0));
        assert_eq!(h.drop_oldest(10), 2);
        assert_eq!(h.truncate_future(), Vec::<u32>::new());
    }
}
