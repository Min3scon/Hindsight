//! Hindsight's engine core: the data structures and algorithms with no Python in them (#203). The Python module
//! `hindsight_native` (native/src) and the C ABI for Unity (native/cabi) are thin wrappers over it.

#[cfg(target_endian = "big")]
compile_error!("hindsight_core assumes a little-endian target");

use lz4_sys as _; // links the C library the codec module calls

#[macro_use]
pub mod delta;
pub mod block;
pub mod codec;
pub mod format5;
pub mod history;
pub mod journal;
pub mod step;
