//! The engine's own thread (src/later.rs) by itself: cargo test --test later, also under Miri and ThreadSanitizer.
#[path = "../src/later.rs"]
mod later;

use later::Lane;
use std::sync::atomic::{AtomicUsize, Ordering::SeqCst};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::Mutex;
use std::thread::{current, ThreadId};

/// Read by the lane; only the thread that made it may drop it.
struct In(Vec<u8>, ThreadId, &'static AtomicUsize);

fn input(v: Vec<u8>, freed: &'static AtomicUsize) -> In {
    In(v, current().id(), freed)
}

impl Drop for In {
    fn drop(&mut self) {
        assert_eq!(self.1, current().id(), "let go on another thread");
        self.2.fetch_add(1, SeqCst);
    }
}

fn sum(i: &In) -> usize {
    i.0.iter().map(|&b| b as usize).sum()
}

fn ok(o: Option<&usize>) -> Result<usize, ()> {
    o.copied().ok_or(())
}

#[test]
fn many_jobs_each_its_own_result() {
    static FREED: AtomicUsize = AtomicUsize::new(0);
    static L: Lane<In, usize> = Lane::new(sum);
    let n = if cfg!(miri) { 20 } else { 200 };
    let jobs: Vec<_> = (0..n)
        .map(|k| L.start(input(vec![k as u8; k], &FREED)))
        .collect();
    // the newest first: the main thread helps from the other end
    for (k, j) in jobs.iter().enumerate().rev() {
        j.wait();
        assert!(j.done());
        assert_eq!(j.take(ok), Some(Ok(k * k)));
        assert_eq!(j.take(ok), None, "twice");
    }
    assert_eq!(FREED.load(SeqCst), n);
}

type Gate = (Mutex<Sender<()>>, Mutex<Receiver<()>>);
struct Slow(In, &'static Gate);

/// Says that it began, then waits for the test's word.
fn slow(s: &Slow) -> usize {
    s.1 .0.lock().unwrap().send(()).unwrap();
    s.1 .1.lock().unwrap().recv().unwrap();
    sum(&s.0)
}

#[test]
fn polling_and_dropping_never_wait() {
    static FREED: AtomicUsize = AtomicUsize::new(0);
    static L: Lane<Slow, usize> = Lane::new(slow);
    let ((tx, began), (go, rx)) = (channel(), channel());
    let g: &'static Gate = Box::leak(Box::new((Mutex::new(tx), Mutex::new(rx))));
    let new = || L.start(Slow(input(vec![1; 9], &FREED), g));
    let (a, b, c) = (new(), new(), new());
    began.recv().unwrap(); // a runs, b and c wait
    assert!(!a.done() && !b.done() && a.take(ok).is_none());
    drop(b); // waiting: let go at once
    assert_eq!(FREED.load(SeqCst), 1);
    drop(a); // running: not let go while the thread reads it
    assert_eq!(FREED.load(SeqCst), 1);
    go.send(()).unwrap();
    began.recv().unwrap(); // c runs: a has ended, b never began
    go.send(()).unwrap();
    c.wait();
    assert_eq!(c.take(ok), Some(Ok(9)));
    assert_eq!(FREED.load(SeqCst), 3); // a's went with the lane's next call
}

#[test]
fn a_panic_is_an_error_and_the_lane_lives_on() {
    static FREED: AtomicUsize = AtomicUsize::new(0);
    static L: Lane<In, usize> = Lane::new(|i: &In| {
        if i.0.is_empty() {
            panic!("made up")
        } else {
            sum(i)
        }
    });
    let (a, b) = (
        L.start(input(vec![], &FREED)),
        L.start(input(vec![7], &FREED)),
    );
    b.wait();
    a.wait();
    assert_eq!(a.take(ok), Some(Err(())));
    assert_eq!(
        a.take(|o| Ok::<_, ()>(o.is_none())),
        Some(Ok(true)),
        "a take that failed can be tried again"
    );
    assert_eq!(b.take(ok), Some(Ok(7)));
    let c = L.start(input(vec![3], &FREED));
    while !c.done() {
        std::thread::yield_now();
    }
    assert_eq!(c.take(ok), Some(Ok(3)));
    assert_eq!(FREED.load(SeqCst), 3);
}
