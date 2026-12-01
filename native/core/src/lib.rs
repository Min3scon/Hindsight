//! Hindsight's engine core: the data structures and algorithms with no Python in them (#203). The Python module
//! `hindsight_native` (native/src) and the C ABI for Unity (native/cabi) are thin wrappers over it.

pub mod format5;
pub mod history;
pub mod journal;
