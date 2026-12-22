//! Reads one byte past a buffer, on purpose. native.yml runs these by name under Miri and the address sanitizer and
//! fails unless the tool reports them; ignored, so a plain `cargo test` never does.
use std::hint::black_box;

#[test]
#[ignore = "an overread on purpose"]
fn overread_in_rust() {
    let v = vec![7u8; 64];
    let p = black_box(v.as_ptr());
    black_box(unsafe { *p.add(64) });
}

/// The same inside a C library: only seen when the C code is built with the sanitizer too.
#[test]
#[ignore = "an overread on purpose"]
fn overread_in_c() {
    let v = vec![7u8; 64];
    black_box(unsafe { libz_sys::crc32(0, black_box(v.as_ptr()), 65) });
}
