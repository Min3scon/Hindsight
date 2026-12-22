//! The C ABI called as a C caller calls it: raw pointers, out-parameters, error codes, handles freed by the caller.
use hindsight::*;
use std::ffi::CString;
use std::ptr::{null, null_mut};

fn tmp(name: &str) -> CString {
    let p = std::env::temp_dir().join(format!("hs-cabi-{}-{name}", std::process::id()));
    let _ = std::fs::remove_file(&p);
    CString::new(p.to_string_lossy().into_owned()).unwrap()
}

fn last_error() -> String {
    let mut b = [0u8; 256];
    let n = unsafe { hs_last_error(b.as_mut_ptr() as *mut _, b.len()) };
    String::from_utf8_lossy(&b[..n.min(255)]).into_owned()
}

unsafe fn records(r: *mut HsRecords) -> Vec<(u8, Vec<u8>, Vec<u8>)> {
    (0..hs_records_count(r))
        .map(|i| {
            let (mut t, mut h, mut hl, mut p, mut pl) = (0u8, null(), 0usize, null(), 0usize);
            assert_eq!(hs_records_get(r, i, &mut t, &mut h, &mut hl, &mut p, &mut pl), HS_OK);
            let s = |p: *const u8, n: usize| if n == 0 { vec![] } else { std::slice::from_raw_parts(p, n).to_vec() };
            (t, s(h, hl), s(p, pl))
        })
        .collect()
}

#[test]
fn journal_appends_survive_a_reopen() {
    let path = tmp("journal");
    unsafe {
        let mut j = null_mut();
        assert_eq!(hs_journal_open(path.as_ptr(), false, &mut j, null_mut()), HS_OK);
        assert_eq!(hs_journal_append(j, 1, b"{\"seq\":1}".as_ptr(), 9, b"step".as_ptr(), 4), HS_OK);
        assert_eq!(hs_journal_append(j, 2, null(), 0, null(), 0), HS_OK); // no header: {}
        assert_eq!(hs_journal_append(j, 9, null(), 0, null(), 0), HS_ERR_ARG); // no record type 9
        assert_eq!(hs_journal_append(j, 1, b"not json".as_ptr(), 8, null(), 0), HS_ERR_ARG);
        assert!(last_error().contains("JSON"), "{}", last_error());
        assert_eq!(hs_journal_close(j), HS_OK);

        let mut r = null_mut();
        let mut j = null_mut();
        assert_eq!(hs_journal_open(path.as_ptr(), false, &mut j, &mut r), HS_OK);
        let want = vec![(1, b"{\"seq\":1}".to_vec(), b"step".to_vec()), (2, b"{}".to_vec(), vec![])];
        assert_eq!(records(r), want);
        hs_records_free(r);
        assert_eq!(hs_journal_flush(j, true), HS_OK);
        let mut r = null_mut();
        assert_eq!(hs_journal_read(j, &mut r), HS_OK);
        assert_eq!(records(r), want);
        hs_records_free(r);
        assert_eq!(hs_journal_close(j), HS_OK);
    }
}

#[test]
fn journal_open_cuts_a_broken_tail() {
    let path = tmp("tail");
    unsafe {
        let mut j = null_mut();
        assert_eq!(hs_journal_open(path.as_ptr(), false, &mut j, null_mut()), HS_OK);
        assert_eq!(hs_journal_append(j, 6, null(), 0, b"keep".as_ptr(), 4), HS_OK);
        assert_eq!(hs_journal_close(j), HS_OK);
        let p = path.to_str().unwrap();
        let good = std::fs::metadata(p).unwrap().len();
        let mut f = std::fs::OpenOptions::new().append(true).open(p).unwrap();
        std::io::Write::write_all(&mut f, b"HSJ1\x01 half a record").unwrap();
        drop(f);
        let mut r = null_mut();
        assert_eq!(hs_journal_open(path.as_ptr(), false, &mut j, &mut r), HS_OK);
        assert_eq!(records(r).len(), 1);
        hs_records_free(r);
        assert_eq!(std::fs::metadata(p).unwrap().len(), good);
        assert_eq!(hs_journal_close(j), HS_OK);
    }
}

#[test]
fn null_and_bad_arguments_are_errors_not_crashes() {
    unsafe {
        let mut j = null_mut();
        assert_eq!(hs_journal_open(null(), false, &mut j, null_mut()), HS_ERR_ARG);
        assert!(j.is_null());
        assert_eq!(hs_journal_append(null_mut(), 1, null(), 0, null(), 0), HS_ERR_ARG);
        assert_eq!(hs_journal_flush(null_mut(), false), HS_ERR_ARG);
        assert_eq!(hs_journal_close(null_mut()), HS_ERR_ARG);
        let dir = CString::new(std::env::temp_dir().to_string_lossy().into_owned()).unwrap(); // a folder, not a file
        assert_eq!(hs_journal_open(dir.as_ptr(), false, &mut j, null_mut()), HS_ERR_IO);
        assert!(!last_error().is_empty());
        let (mut off, mut len) = (0usize, 0usize);
        assert_eq!(hs_f5_index_read(null(), 4, &mut off, &mut len), HS_ERR_ARG);
        assert_eq!(hs_history_push(null_mut(), null(), 0), HS_ERR_ARG);
        hs_records_free(null_mut());
        hs_part_free(null_mut());
        hs_history_free(null_mut());
        hs_buf_free(HsBuf { data: null_mut(), len: 0 });
    }
}

#[test]
fn format5_index_and_step_parts_round_trip() {
    unsafe {
        let mut b = HsBuf { data: null_mut(), len: 0 };
        assert_eq!(hs_f5_index_build(b"{\"v\":5}".as_ptr(), 7, &mut b), HS_OK);
        let part = std::slice::from_raw_parts(b.data, b.len).to_vec();
        hs_buf_free(b);
        let (mut off, mut len) = (0usize, 0usize);
        assert_eq!(hs_f5_index_read(part.as_ptr(), part.len(), &mut off, &mut len), HS_OK);
        assert_eq!(&part[off..off + len], b"{\"v\":5}");
        assert_eq!(hs_f5_index_read(part.as_ptr(), part.len() - 1, &mut off, &mut len), HS_ERR_DAMAGED);

        let steps = [&b"HSS3first"[..], b"HSS3second"];
        let slices: Vec<HsSlice> = steps.iter().map(|s| HsSlice { data: s.as_ptr(), len: s.len() }).collect();
        let crcs: Vec<u32> = steps.iter().map(|s| crc32(s)).collect();
        let (mut out, mut begin, mut whole) = (HsBuf { data: null_mut(), len: 0 }, 0usize, 0u32);
        assert_eq!(hs_f5_part_build(3, slices.as_ptr(), crcs.as_ptr(), 2, b"[]".as_ptr(), 2, &mut out, &mut begin, &mut whole), HS_OK);
        let bytes = std::slice::from_raw_parts(out.data, out.len).to_vec();
        hs_buf_free(out);
        assert_eq!(whole, crc32(&bytes));

        let mut p = null_mut();
        assert_eq!(hs_f5_part_read(bytes.as_ptr(), bytes.len(), &mut p), HS_OK);
        assert_eq!((hs_part_first(p), hs_part_count(p)), (3, 2));
        let (mut o, mut l, mut c) = (0usize, 0u64, 0u32);
        assert_eq!(hs_part_step(p, 1, &mut o, &mut l, &mut c), HS_OK);
        assert_eq!((&bytes[o..o + l as usize], c), (&b"HSS3second"[..], crcs[1]));
        assert_eq!(hs_part_step(p, 2, &mut o, &mut l, &mut c), HS_ERR_ARG);
        assert_eq!(hs_part_metas(p, &mut off, &mut len), HS_OK);
        assert_eq!(&bytes[off..off + len], b"[]");
        hs_part_free(p);

        let mut cut = bytes.clone();
        cut.pop();
        assert_eq!(hs_f5_part_read(cut.as_ptr(), cut.len(), &mut p), HS_ERR_DAMAGED);
        assert!(p.is_null());
    }
}

#[test]
fn format5_salvage_holds_only_the_steps_it_finds() {
    let a = [&b"HSS3"[..], &crc32(b"one").to_le_bytes(), b"one"].concat();
    let b = [&b"HSS3"[..], &crc32(b"two").to_le_bytes(), b"two"].concat();
    unsafe {
        let slices = [HsSlice { data: a.as_ptr(), len: a.len() }, HsSlice { data: b.as_ptr(), len: b.len() }];
        let crcs = [crc32(&a), crc32(&b)];
        let (mut out, mut begin, mut whole) = (HsBuf { data: null_mut(), len: 0 }, 0usize, 0u32);
        assert_eq!(hs_f5_part_build(0, slices.as_ptr(), crcs.as_ptr(), 2, null(), 0, &mut out, &mut begin, &mut whole), HS_OK);
        let mut bytes = std::slice::from_raw_parts(out.data, out.len).to_vec();
        hs_buf_free(out);
        bytes[13] ^= 1; // the step table is damaged
        let mut p = null_mut();
        // a count from a hostile index part: no allocation sized by it
        assert_eq!(hs_f5_part_salvage(bytes.as_ptr(), bytes.len(), usize::MAX / 2, begin, &mut p), HS_OK);
        assert_eq!(hs_part_count(p), usize::MAX / 2);
        let (mut o, mut l, mut c) = (0usize, 0u64, 0u32);
        assert_eq!(hs_part_step(p, 0, &mut o, &mut l, &mut c), HS_OK);
        assert_eq!(hs_part_step(p, 5, &mut o, &mut l, &mut c), HS_ERR_DAMAGED);
        hs_part_free(p);
    }
}

#[test]
fn history_push_and_goto() {
    unsafe {
        let h = hs_history_new();
        for s in [&b"s0"[..], b"s1", b"s2"] {
            assert_eq!(hs_history_push(h, s.as_ptr(), s.len()), HS_OK);
        }
        assert_eq!((hs_history_len(h), hs_history_cursor(h)), (3, 3));
        let (mut from, mut to) = (0usize, 0usize);
        assert_eq!(hs_history_goto(h, 1, &mut from, &mut to), HS_OK);
        assert_eq!((from, to, hs_history_cursor(h)), (3, 1, 1)); // backward: steps 2 then 1
        assert_eq!(hs_history_goto(h, 99, &mut from, &mut to), HS_OK);
        assert_eq!((from, to), (1, 3)); // clamped to the end
        assert_eq!(hs_history_goto(h, 1, &mut from, &mut to), HS_OK);
        assert_eq!(hs_history_push(h, b"new".as_ptr(), 3), HS_OK); // the future goes
        assert_eq!((hs_history_len(h), hs_history_cursor(h)), (2, 2));
        let (mut d, mut n) = (null(), 0usize);
        assert_eq!(hs_history_step(h, 1, &mut d, &mut n), HS_OK);
        assert_eq!(std::slice::from_raw_parts(d, n), b"new");
        assert_eq!(hs_history_step(h, 2, &mut d, &mut n), HS_ERR_ARG);
        assert_eq!(hs_history_drop_oldest(h, 1), 1);
        assert_eq!((hs_history_len(h), hs_history_cursor(h)), (1, 1));
        hs_history_free(h);
    }
}

fn crc32(b: &[u8]) -> u32 {
    unsafe { hs_crc32(b.as_ptr(), b.len()) }
}

#[test]
fn the_header_declares_every_function() {
    // regenerate with cbindgen (cbindgen.toml) when this fails
    let (src, h) = (include_str!("../src/lib.rs"), include_str!("../include/hindsight.h"));
    let names: Vec<&str> = src.split("extern \"C\" fn ").skip(1).map(|s| &s[..s.find('(').unwrap()]).collect();
    assert!(names.len() >= 30, "{names:?}");
    for n in names {
        assert!(h.contains(&format!("{n}(")), "{n} is not in include/hindsight.h");
    }
}
