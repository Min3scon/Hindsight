//! The crash journal's file (24.2a, #152): records, the scan that reads them back, the appends and their cut-back
//! after a failed write, and the test-only fault hook. No Python here: the Python class (src/journal.rs) and the C
//! ABI (cabi/) wrap it.
//!
//! Record (little endian): MAGIC(4) | type u8 | header_len u32 | payload_len u64 | header JSON | payload | crc32 of
//! everything before it. Reading stops at the first short or broken record, opening cuts a broken tail off, and a
//! failed write is cut back so the records after it aren't hidden behind a broken one.

use std::fs::{self, File, OpenOptions};
use std::io::{self, BufReader, BufWriter, Read, Write};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};

pub const MAGIC: &[u8; 4] = b"HSJ1";
pub const NAMES: [&str; 8] = ["STEP", "CURSOR", "TRUNC", "DROP", "RESET", "META", "SAVE", "META_EVERYTHING"];
pub const HEAD: usize = 17;
pub const MAX_HEADER: u64 = 64 << 20; // sanity bound for header JSON length
pub const CHUNK: usize = 4 << 20;
pub const READ_BUF: usize = 1 << 20; // R065: a record's parts come from memory, not one read of the file each
pub const WRITE_BUF: usize = 8192; // io.DEFAULT_BUFFER_SIZE, what open(path, "ab") buffered


// ------------------------------------------------------------------------------------ fault hook
pub struct Fault {
    pub op: Option<usize>, // an index of OPS
    pub n: u64,
    pub errno: i32,
    pub short: bool,
    pub then: Option<(usize, i32)>, // armed when `op` fails: its next call of this op fails too, with this errno
    pub calls: [u64; 4],
    pub scans: Vec<u64>,
    pub encoded: u64, // steps the writer thread encoded
}

pub static ON: AtomicBool = AtomicBool::new(false);
pub static FAULT: Mutex<Fault> = Mutex::new(Fault { op: None, n: 0, errno: 0, short: false, then: None, calls: [0; 4], scans: Vec::new(), encoded: 0 });
pub const OPS: [&str; 4] = ["write", "flush", "fsync", "set_len"];

pub fn hook() -> MutexGuard<'static, Fault> {
    FAULT.lock().unwrap_or_else(|e| e.into_inner())
}

/// The armed fault, if this is its call of `op`; counts the call while the hook is on.
pub fn fault(op: usize) -> Option<(i32, bool)> {
    if !ON.load(Ordering::Relaxed) {
        return None;
    }
    let mut f = hook();
    f.calls[op] += 1;
    if f.op == Some(op) {
        f.n -= 1;
        if f.n == 0 {
            let hit = (f.errno, f.short);
            f.op = None;
            if let Some((op, errno)) = f.then.take() {
                (f.op, f.n, f.errno, f.short) = (Some(op), 1, errno, false);
            }
            return Some(hit);
        }
    }
    None
}

#[derive(Debug)]
pub struct Hooked(pub i32);

impl std::fmt::Display for Hooked {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "test fault, errno {}", self.0)
    }
}

impl std::error::Error for Hooked {}

pub fn hooked(e: i32) -> io::Error {
    io::Error::new(io::ErrorKind::Other, Hooked(e))
}

/// The next call of `op` fails with `errno` (the hook is on).
pub fn arm(op: usize, errno: i32) {
    let mut f = hook();
    (f.op, f.n, f.errno, f.short) = (Some(op), 1, errno, false);
}


pub enum Fail {
    Closed,
    Io(io::Error),
    Sync(io::Error),
}

/// The file a journal appends to; a write goes through the fault hook.
pub struct Out(pub File);

impl Write for Out {
    fn write(&mut self, b: &[u8]) -> io::Result<usize> {
        if let Some((e, short)) = fault(0) {
            if short && b.len() > 1 {
                // a full disk: this write is short (and says so, or the buffer writes its bytes again), the next fails
                arm(0, e);
                return self.0.write(&b[..b.len() / 2]);
            }
            return Err(hooked(e));
        }
        self.0.write(b)
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

pub fn open_append(path: &str) -> io::Result<BufWriter<Out>> {
    Ok(BufWriter::with_capacity(WRITE_BUF, Out(OpenOptions::new().append(true).create(true).open(path)?)))
}

pub fn set_len(path: &str, n: u64) -> io::Result<()> {
    if let Some((e, _)) = fault(3) {
        return Err(hooked(e));
    }
    OpenOptions::new().write(true).open(path)?.set_len(n)
}

pub struct Inner {
    pub size: u64,
    pub good: u64, // size up to which every record was written out whole
    pub torn: bool, // part of a record is still in the file after `size`: it goes before the next append
    pub fh: Option<BufWriter<Out>>,
    pub closed: Arc<AtomicBool>, // fh is None; Journal.closed reads it without the lock the writer holds as it writes
}

impl Inner {
    /// After a failed write (disk full, I/O error): drop whatever part of a record reached the file. `size` is where
    /// the failed record started; if what was buffered before it can't be written out either, the file goes back
    /// to the last good flush.
    pub fn cut_back(&mut self, path: &str, mut size: u64) -> Result<(), Fail> {
        if let Some(mut w) = self.fh.take() {
            if w.flush().is_err() {
                size = self.good;
            }
            drop(w.into_parts()); // closed without writing again
        }
        self.torn = set_len(path, size).is_err();
        self.size = size;
        self.good = self.good.min(size);
        self.reopen(path)
    }

    /// Open the file again to append to it; if that fails the journal is closed.
    pub fn reopen(&mut self, path: &str) -> Result<(), Fail> {
        let r = open_append(path).map_err(Fail::Io);
        self.closed.store(r.is_err(), Ordering::Relaxed);
        self.fh = Some(r?);
        Ok(())
    }

    pub fn append(&mut self, path: &str, prefix: &[u8], payload: &[u8], crc: u32) -> Result<u64, Fail> {
        let start = self.size;
        if self.torn && self.fh.is_some() {
            set_len(path, start).map_err(Fail::Io)?; // a record written after the torn one could never be read back
            self.torn = false;
        }
        let w = self.fh.as_mut().ok_or(Fail::Closed)?;
        let r = w
            .write_all(prefix)
            .and_then(|_| if payload.is_empty() { Ok(()) } else { w.write_all(payload) })
            .and_then(|_| w.write_all(&crc.to_le_bytes()));
        if let Err(e) = r {
            self.cut_back(path, start)?;
            return Err(Fail::Io(e));
        }
        self.size = start + (prefix.len() + payload.len() + 4) as u64;
        Ok(start)
    }

    pub fn flush(&mut self, path: &str, fsync: bool) -> Result<(), Fail> {
        let Some(w) = self.fh.as_mut() else { return Ok(()) };
        let r = match fault(1) {
            Some((e, short)) => {
                if short {
                    let half = w.buffer()[..w.buffer().len() / 2].to_vec();
                    let _ = w.get_mut().0.write_all(&half);
                }
                Err(hooked(e))
            }
            None => w.flush(),
        };
        if let Err(e) = r {
            let good = self.good;
            self.cut_back(path, good)?;
            return Err(Fail::Io(e));
        }
        self.good = self.size;
        if fsync {
            let f = &self.fh.as_ref().expect("flushed above").get_ref().0;
            match fault(2) {
                Some((e, _)) => return Err(Fail::Sync(hooked(e))),
                None => f.sync_all().map_err(Fail::Sync)?,
            }
        }
        Ok(())
    }
}

/// MAGIC | type | header length | payload length | header JSON: what a record's checksum starts with.
pub fn record_prefix(code: u8, hb: &[u8], n: usize) -> Vec<u8> {
    let mut prefix = Vec::with_capacity(HEAD + hb.len());
    prefix.extend_from_slice(MAGIC);
    prefix.push(code);
    prefix.extend_from_slice(&(hb.len() as u32).to_le_bytes());
    prefix.extend_from_slice(&(n as u64).to_le_bytes());
    prefix.extend_from_slice(hb);
    prefix
}

pub fn record_crc(prefix: &[u8], data: &[u8]) -> u32 {
    let mut h = crc32fast::Hasher::new();
    h.update(prefix);
    h.update(data);
    h.finalize()
}

/// What a scan does with the records it reads back: the caller's payload buffers (Python bytes, or plain vectors in
/// the C ABI) and each whole record.
pub trait Records {
    type Payload;
    type Err;
    /// A payload buffer of `n` bytes, filled by `fill`.
    fn payload(&mut self, n: usize, fill: &mut dyn FnMut(&mut [u8])) -> Result<Self::Payload, Self::Err>;
    fn bytes(p: &Self::Payload) -> &[u8];
    /// A whole record: its type code (1 to 8, `NAMES[code - 1]`), header JSON and payload.
    fn record(&mut self, code: u8, header: &[u8], payload: Self::Payload) -> Result<(), Self::Err>;
}

/// The records of `f` up to `limit`, stopping at the first short or broken one; with `out`, each goes into it. Where
/// the last good record ends, and the read error that stopped it, if one did.
pub fn scan<R: Records>(f: File, limit: u64, mut out: Option<&mut R>) -> Result<(u64, Option<io::Error>), R::Err> {
    if ON.load(Ordering::Relaxed) {
        hook().scans.push(limit);
    }
    let mut r = BufReader::with_capacity(READ_BUF, f);
    let mut pos = 0u64;
    let mut chunk = Vec::new();
    macro_rules! get {
        ($e:expr) => {
            match $e {
                Ok(v) => v,
                Err(e) if e.kind() == io::ErrorKind::UnexpectedEof => return Ok((pos, None)),
                Err(e) => return Ok((pos, Some(e))),
            }
        };
    }
    loop {
        if pos + HEAD as u64 > limit {
            return Ok((pos, None));
        }
        let mut head = [0u8; HEAD];
        get!(r.read_exact(&mut head));
        let code = head[4];
        let hlen = u32::from_le_bytes(head[5..9].try_into().unwrap()) as u64;
        let plen = u64::from_le_bytes(head[9..17].try_into().unwrap());
        if &head[..4] != MAGIC || !(1..=8).contains(&code) || hlen > MAX_HEADER {
            return Ok((pos, None));
        }
        let end = pos as u128 + HEAD as u128 + hlen as u128 + plen as u128 + 4;
        if end > limit as u128 {
            return Ok((pos, None)); // so every length below is within the file
        }
        let mut hb = vec![0u8; hlen as usize];
        get!(r.read_exact(&mut hb));
        let mut h = crc32fast::Hasher::new();
        h.update(&head);
        h.update(&hb);
        let payload = match out.as_deref_mut() {
            Some(o) => {
                let mut failed = None;
                let p = o.payload(plen as usize, &mut |b| failed = r.read_exact(b).err())?;
                if let Some(e) = failed {
                    get!(Err::<(), _>(e));
                }
                h.update(R::bytes(&p));
                Some(p)
            }
            None => {
                let mut left = plen;
                while left > 0 {
                    let n = (left as usize).min(CHUNK);
                    chunk.resize(n, 0);
                    get!(r.read_exact(&mut chunk));
                    h.update(&chunk);
                    left -= n as u64;
                }
                None
            }
        };
        let mut tail = [0u8; 4];
        get!(r.read_exact(&mut tail));
        if u32::from_le_bytes(tail) != h.finalize() {
            return Ok((pos, None));
        }
        if let (Some(o), Some(p)) = (out.as_deref_mut(), payload) {
            o.record(code, &hb, p)?;
        }
        pos = end as u64;
    }
}

/// Open the journal at `path` (absolute) to append to it. A discarded file starts empty; otherwise its records are
/// read back (into `recs`, when given) and a broken tail is cut off. Also whether the file was there and read.
pub fn open<R: Records>(path: &str, discard: bool, recs: Option<&mut R>) -> Result<io::Result<(Inner, bool)>, R::Err> {
    let mut size = 0u64;
    let mut read = false;
    let exists = Path::new(path).exists();
    if discard && exists {
        if let Err(e) = set_len(path, 0) {
            return Ok(Err(e));
        }
    } else if exists {
        let r = fs::metadata(path).and_then(|m| Ok((m.len(), File::open(path)?)));
        let (file_size, f) = match r {
            Ok(v) => v,
            Err(e) => return Ok(Err(e)),
        };
        let (end, err) = scan(f, file_size, recs)?;
        if let Some(e) = err {
            return Ok(Err(e));
        }
        size = end;
        if file_size > size {
            if let Err(e) = set_len(path, size) {
                return Ok(Err(e));
            }
        }
        read = true;
    }
    Ok(open_append(path).map(|fh| {
        let closed = Arc::new(AtomicBool::new(false));
        (Inner { size, good: size, torn: false, fh: Some(fh), closed }, read)
    }))
}

/// Sets the test-only fault hook: the nth `op` (an index of OPS) from now fails with `errno`; None turns it off.
pub fn set_fault(op: Option<usize>, n: u64, errno: i32, short: bool) {
    let mut f = hook();
    (f.op, f.n, f.errno, f.short, f.then) = (op, n, errno, short, None);
    ON.store(op.is_some(), Ordering::Relaxed);
}

/// A record as one buffer: what `Inner::append` writes for it.
pub fn encode(code: u8, header: &[u8], payload: &[u8]) -> Vec<u8> {
    let mut v = record_prefix(code, header, payload.len());
    let c = record_crc(&v, payload);
    v.extend_from_slice(payload);
    v.extend_from_slice(&c.to_le_bytes());
    v
}

/// Records collected as plain vectors: (type code, header JSON, payload).
#[derive(Default)]
pub struct VecRecords(pub Vec<(u8, Vec<u8>, Vec<u8>)>);

impl Records for VecRecords {
    type Payload = Vec<u8>;
    type Err = std::convert::Infallible;
    fn payload(&mut self, n: usize, fill: &mut dyn FnMut(&mut [u8])) -> Result<Vec<u8>, Self::Err> {
        let mut v = vec![0u8; n];
        fill(&mut v);
        Ok(v)
    }
    fn bytes(p: &Vec<u8>) -> &[u8] {
        p
    }
    fn record(&mut self, code: u8, header: &[u8], payload: Vec<u8>) -> Result<(), Self::Err> {
        self.0.push((code, header.to_vec(), payload));
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // the fault hook is global: a test that arms it would fail another test's write
    static SERIAL: Mutex<()> = Mutex::new(());

    fn tmp(name: &str) -> (String, MutexGuard<'static, ()>) {
        let g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
        let d = std::env::temp_dir().join(format!("hs-core-journal-{}-{name}", std::process::id()));
        let _ = fs::remove_file(&d);
        (d.to_string_lossy().into_owned(), g)
    }

    fn read_all(p: &str) -> (u64, Vec<(u8, Vec<u8>, Vec<u8>)>) {
        let mut v = VecRecords::default();
        let (end, err) = scan(File::open(p).unwrap(), fs::metadata(p).unwrap().len(), Some(&mut v)).unwrap();
        assert!(err.is_none());
        (end, v.0)
    }

    #[test]
    fn appends_read_back_in_order() {
        let (p, _g) = tmp("order");
        let (mut j, read) = open::<VecRecords>(&p, false, None).unwrap().unwrap();
        assert!(!read);
        for (code, h, d) in [(1u8, &b"{\"a\":1}"[..], &b"xyz"[..]), (2, b"{}", b"")] {
            let pre = record_prefix(code, h, d.len());
            j.append(&p, &pre, d, record_crc(&pre, d)).ok().unwrap();
        }
        j.flush(&p, true).ok().unwrap();
        let (end, recs) = read_all(&p);
        assert_eq!(end, j.size);
        assert_eq!(recs, vec![(1, b"{\"a\":1}".to_vec(), b"xyz".to_vec()), (2, b"{}".to_vec(), vec![])]);
        assert_eq!(fs::read(&p).unwrap()[..end as usize], [encode(1, b"{\"a\":1}", b"xyz"), encode(2, b"{}", b"")].concat());
    }

    #[test]
    fn open_cuts_a_broken_tail_and_keeps_the_good_records() {
        let (p, _g) = tmp("tail");
        let good = encode(6, b"{}", b"payload");
        let mut broken = encode(1, b"{}", b"lost");
        let n = broken.len();
        broken[n - 1] ^= 0xFF; // its CRC-32 no longer matches
        fs::write(&p, [good.clone(), broken].concat()).unwrap();
        let mut recs = VecRecords::default();
        let (j, read) = open(&p, false, Some(&mut recs)).unwrap().unwrap();
        assert!(read);
        assert_eq!(j.size, good.len() as u64);
        assert_eq!(fs::metadata(&p).unwrap().len(), good.len() as u64);
        assert_eq!(recs.0, vec![(6, b"{}".to_vec(), b"payload".to_vec())]);
    }

    #[test]
    fn a_short_or_unknown_record_ends_the_scan() {
        let (p, _g) = tmp("short");
        let a = encode(3, b"{}", b"");
        let bad = encode(9, b"{}", b""); // type 9 doesn't exist
        fs::write(&p, [a.clone(), bad, encode(1, b"{}", b"")].concat()).unwrap();
        assert_eq!(read_all(&p).0, a.len() as u64);
        fs::write(&p, &a[..a.len() - 1]).unwrap();
        assert_eq!(read_all(&p), (0, vec![]));
    }

    #[test]
    fn discard_empties_the_file() {
        let (p, _g) = tmp("discard");
        fs::write(&p, encode(1, b"{}", b"x")).unwrap();
        let (j, read) = open::<VecRecords>(&p, true, None).unwrap().unwrap();
        assert!(!read);
        assert_eq!((j.size, fs::metadata(&p).unwrap().len()), (0, 0));
    }

    #[test]
    fn a_failed_write_is_cut_back() {
        let (p, _g) = tmp("fault");
        let (mut j, _) = open::<VecRecords>(&p, false, None).unwrap().unwrap();
        let pre = record_prefix(1, b"{}", 3);
        j.append(&p, &pre, b"abc", record_crc(&pre, b"abc")).ok().unwrap();
        j.flush(&p, false).ok().unwrap();
        let first = j.size;
        set_fault(Some(1), 1, 28, true); // the next flush writes half of the buffer, then fails
        let big = vec![7u8; 100];
        let pre = record_prefix(1, b"{}", big.len());
        j.append(&p, &pre, &big, record_crc(&pre, &big)).ok().unwrap();
        assert!(matches!(j.flush(&p, false), Err(Fail::Io(_))));
        set_fault(None, 1, 0, false);
        assert_eq!((j.size, fs::metadata(&p).unwrap().len()), (first, first));
        assert_eq!(read_all(&p).1.len(), 1);
    }

    #[test]
    fn a_failed_cut_back_never_hides_later_records() {
        let (p, _g) = tmp("cut");
        let (mut j, _) = open::<VecRecords>(&p, false, None).unwrap().unwrap();
        let put = |j: &mut Inner, b: &[u8]| {
            let pre = record_prefix(1, b"{}", b.len());
            j.append(&p, &pre, b, record_crc(&pre, b)).and_then(|_| j.flush(&p, false)).is_ok()
        };
        assert!(put(&mut j, b"first"));
        set_fault(Some(1), 1, 28, true); // half a record reaches the file
        hook().then = Some((3, 5)); // and can't be cut off
        assert!(!put(&mut j, &[7u8; 100]));
        hook().op = Some(3); // still not at the next append: it says so
        hook().n = 1;
        assert!(!put(&mut j, b"refused"));
        assert!(put(&mut j, b"later"));
        set_fault(None, 1, 0, false);
        let got: Vec<_> = read_all(&p).1.into_iter().map(|r| r.2).collect();
        assert_eq!(got, vec![b"first".to_vec(), b"later".to_vec()]);
    }
}
