//! The delta codec, the codec and the step container through the C ABI (#203 stage 2), as a C caller calls them.
use hindsight::*;
use hindsight_core::step::{assemble, pack_record, Layout, RecRef};
use std::ptr::null;

fn last_error() -> String {
    let mut b = [0u8; 256];
    let n = unsafe { hs_last_error(b.as_mut_ptr() as *mut _, b.len()) };
    String::from_utf8_lossy(&b[..n.min(255)]).into_owned()
}

fn empty() -> HsBuf {
    HsBuf { data: std::ptr::null_mut(), len: 0 }
}

/// The bytes of an HsBuf, given back.
fn take(b: HsBuf) -> Vec<u8> {
    let v = if b.len == 0 { vec![] } else { unsafe { std::slice::from_raw_parts(b.data, b.len) }.to_vec() };
    unsafe { hs_buf_free(b) };
    v
}

fn u32s(v: &[u32]) -> Vec<u8> {
    v.iter().flat_map(|x| x.to_le_bytes()).collect()
}

// 4 rows of 3 u32 values; rows 1 and 3 change (one of them wraps)
fn old_new() -> (Vec<u8>, Vec<u8>) {
    let old: Vec<u32> = (0..12).collect();
    let mut new = old.clone();
    new[4] = 40;
    new[9] = 0;
    new[11] = u32::MAX;
    (u32s(&old), u32s(&new))
}

/// The rows old_new changes and new - old of their values.
fn changes() -> (Vec<u8>, Vec<u8>) {
    (u32s(&[1, 3]), u32s(&[0, 36, 0, 0u32.wrapping_sub(9), 0, u32::MAX - 11]))
}

#[test]
fn delta_diff_apply_pack_unpack_round_trip() {
    let (old, new) = old_new();
    unsafe {
        let (mut ib, mut vb) = (empty(), empty());
        assert_eq!(hs_delta_diff(old.as_ptr(), new.as_ptr(), old.len(), 4, 3, &mut ib, &mut vb), HS_OK);
        let (idx, vals) = (take(ib), take(vb));
        assert_eq!((idx.clone(), vals.clone()), changes());

        let mut arr = old.clone();
        let ap = |arr: &mut Vec<u8>, fw: bool| {
            hs_delta_apply(arr.as_mut_ptr(), arr.len(), idx.as_ptr(), idx.len(), vals.as_ptr(), vals.len(), 4, 3, false, fw)
        };
        assert_eq!(ap(&mut arr, true), HS_OK);
        assert_eq!(arr, new);
        assert_eq!(ap(&mut arr, false), HS_OK);
        assert_eq!(arr, old);

        let (mut code, mut pi, mut pv) = (0u8, empty(), empty());
        assert_eq!(hs_delta_pack(idx.as_ptr(), idx.len(), vals.as_ptr(), vals.len(), 4, 3, true, &mut code, &mut pi, &mut pv), HS_OK);
        let (pi, pv) = (take(pi), take(pv));
        assert_eq!(pv.len(), 3 + vals.len()); // a predictor tag per column, then the byte planes
        let (mut io, mut vo) = (vec![0u8; idx.len()], vec![0u8; vals.len()]);
        let up = |pv: &[u8], io: &mut Vec<u8>, vo: &mut Vec<u8>| {
            hs_delta_unpack(pi.as_ptr(), pi.len(), code, 2, pv.as_ptr(), pv.len(), 4, 3, true, io.as_mut_ptr(), io.len(), vo.as_mut_ptr(), vo.len())
        };
        assert_eq!(up(&pv, &mut io, &mut vo), HS_OK);
        assert_eq!((io.clone(), vo.clone()), (idx.clone(), vals.clone()));

        // damaged data is HS_ERR_DAMAGED with delta.py's words, a bad tag included
        let mut bad = pv.clone();
        bad[0] = 9;
        assert_eq!(up(&bad, &mut io, &mut vo), HS_ERR_DAMAGED);
        assert_eq!(last_error(), "delta: bad predictor tag");
    }
}

#[test]
fn delta_bad_arguments_are_errors_and_leave_the_array_alone() {
    let (old, _) = old_new();
    unsafe {
        let (mut ib, mut vb) = (empty(), empty());
        assert_eq!(hs_delta_diff(old.as_ptr(), old.as_ptr(), old.len(), 3, 1, &mut ib, &mut vb), HS_ERR_ARG); // item size 3
        assert_eq!(hs_delta_diff(old.as_ptr(), old.as_ptr(), old.len(), 4, 3, &mut ib, &mut vb), HS_OK);
        assert_eq!((ib.len, vb.len), (0, 0)); // nothing changed
        assert_eq!(hs_delta_diff(null(), old.as_ptr(), old.len(), 4, 3, &mut ib, &mut vb), HS_ERR_ARG);

        let mut arr = old.clone();
        let (idx, vals) = (u32s(&[1, 4]), u32s(&[1; 6]));
        let r = hs_delta_apply(arr.as_mut_ptr(), arr.len(), idx.as_ptr(), idx.len(), vals.as_ptr(), vals.len(), 4, 3, false, true);
        assert_eq!(r, HS_ERR_ARG);
        assert_eq!(last_error(), "index 4 out of range (4)");
        assert_eq!(arr, old);
        let r = hs_delta_apply(arr.as_mut_ptr(), arr.len(), idx.as_ptr(), idx.len(), vals.as_ptr(), 8, 4, 3, false, true);
        assert_eq!(r, HS_ERR_ARG); // a value count that doesn't match
        // the values may be the array itself: read from a copy
        let r = hs_delta_apply(arr.as_mut_ptr(), arr.len(), idx.as_ptr(), 4, arr.as_ptr(), 12, 4, 3, false, true);
        assert_eq!(r, HS_OK);
        assert_eq!(&arr[12..24], &u32s(&[3, 5, 7]));

        let (mut code, mut pi, mut pv) = (0u8, empty(), empty());
        let unsorted = u32s(&[2, 1]);
        let r = hs_delta_pack(unsorted.as_ptr(), 8, vals.as_ptr(), vals.len(), 4, 3, true, &mut code, &mut pi, &mut pv);
        assert_eq!(r, HS_ERR_ARG);
    }
}

#[test]
fn codec_round_trips_and_names_damage() {
    let data: Vec<u8> = (0..5000u32).flat_map(|i| (i % 7).to_le_bytes()).collect();
    unsafe {
        let all = [c"none", c"auto", c"zlib", c"lz4"];
        for name in &all[..if cfg!(miri) { 1 } else { 4 }] {      // the others are C, which Miri can't run
            let mut z = empty();
            assert_eq!(hs_codec_compress(data.as_ptr(), data.len(), name.as_ptr(), false, &mut z), HS_OK, "{name:?}");
            let z = take(z);
            let mut back = empty();
            assert_eq!(hs_codec_decompress(z.as_ptr(), z.len(), data.len() as i64, &mut back), HS_OK);
            assert_eq!(take(back), data);
            let mut back = empty();
            assert_eq!(hs_codec_decompress(z.as_ptr(), z.len(), -1, &mut back), HS_OK); // length not known
            assert_eq!(take(back), data);
        }
        let mut z = empty();
        assert_eq!(hs_codec_compress(data.as_ptr(), data.len(), all[usize::from(!cfg!(miri))].as_ptr(), false, &mut z), HS_OK);
        let mut z = take(z);
        let n = z.len();
        z[n / 2] ^= 0xFF;
        z.truncate(n - 3);
        let mut back = empty();
        assert_eq!(hs_codec_decompress(z.as_ptr(), z.len(), data.len() as i64, &mut back), HS_ERR_DAMAGED);
        assert_eq!(hs_codec_decompress(null(), 0, -1, &mut back), HS_ERR_ARG); // an empty blob
    }
}

/// A format 3 DELTA step of one record changing `key`, as the history writes it.
fn step(key: &str, idx: &[u8], vals: &[u8]) -> Vec<u8> {
    let rec = RecRef { key, exists: (true, true), add: true, isz: 4, w: 3, k: idx.len() / 4, idx, vals };
    let mut raw = Vec::new();
    assert!(pack_record(&rec, true, &mut raw).is_ok());
    let l = Layout {
        kind: "DELTA", seq: 1, time: 0.0, label: "move", mode: "OBJECT", target: "Cube", extra: b"",
        n_deltas: 1, before: None, after: None, snaps: None, records: None, quick: false,
    };
    assemble(&l, &raw, if cfg!(miri) { 0 } else { 3 }, false).ok().expect("a step")
}

#[test]
fn steps_apply_crosses_plain_steps_and_stops_before_the_rest() {
    let (old, new) = old_new();
    let (idx, vals) = changes();
    let s = step("co", &idx, &vals);
    unsafe {
        let mut enc = 0u8;
        assert_eq!(hs_step_encoding(s.as_ptr(), s.len(), &mut enc), HS_OK);
        assert_eq!(enc, 3);
        assert_eq!(hs_step_encoding(b"nope".as_ptr(), 4, &mut enc), HS_ERR_DAMAGED);

        let (mut co, mut other) = (old.clone(), vec![7u8; 8]);
        let mut arrays = [
            HsArray { key: b"co".as_ptr(), key_len: 2, data: co.as_mut_ptr(), len: co.len(), isz: 4, changed: false },
            HsArray { key: b"x".as_ptr(), key_len: 1, data: other.as_mut_ptr(), len: other.len(), isz: 1, changed: false },
        ];
        let junk = b"HSS3 not really a step".to_vec();
        let blobs = [HsSlice { data: s.as_ptr(), len: s.len() }, HsSlice { data: junk.as_ptr(), len: junk.len() }];
        let mut done = 99usize;
        assert_eq!(hs_steps_apply(blobs.as_ptr(), 2, arrays.as_mut_ptr(), 2, true, 0, &mut done), HS_OK);
        assert_eq!(done, 1); // stopped before the junk
        assert!(arrays[0].changed && !arrays[1].changed);
        assert_eq!(co, new);
        assert_eq!(other, vec![7u8; 8]);
        arrays[0].changed = false;
        assert_eq!(hs_steps_apply(blobs.as_ptr(), 1, arrays.as_mut_ptr(), 2, false, 0, &mut done), HS_OK);
        assert_eq!((done, arrays[0].changed), (1, true));
        assert_eq!(co, old);

        // arrays that share bytes, or a bad item size, are refused before anything is touched
        let mut shared = [
            HsArray { key: b"co".as_ptr(), key_len: 2, data: co.as_mut_ptr(), len: co.len(), isz: 4, changed: false },
            HsArray { key: b"y".as_ptr(), key_len: 1, data: co.as_mut_ptr().add(4), len: 4, isz: 4, changed: false },
        ];
        assert_eq!(hs_steps_apply(blobs.as_ptr(), 1, shared.as_mut_ptr(), 2, true, 0, &mut done), HS_ERR_ARG);
        shared[1].data = other.as_mut_ptr();
        shared[1].isz = 3;
        assert_eq!(hs_steps_apply(blobs.as_ptr(), 1, shared.as_mut_ptr(), 2, true, 0, &mut done), HS_ERR_ARG);
        assert_eq!(co, old);
    }
}
