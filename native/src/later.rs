//! Work done on a thread of the engine's that never holds a Python state: a Python thread beside Blender's operators
//! crashes Blender 4.2 to 5.0 (#481). One lane is one thread and its queue. What a job reads is made on the main
//! thread, only read by the lane's thread, and let go on the main thread again. No Python and nothing but std in here,
//! so Miri and ThreadSanitizer can run it (native/tests/later.rs).
use std::mem::{replace, ManuallyDrop};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::mpsc::{channel, Sender};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};

fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

/// What a job reads. Dropped anywhere but in `free` it is leaked: its release needs the main thread.
struct Pin<I>(ManuallyDrop<I>);

// SAFETY: other threads only get &I (I is Sync); the I itself comes out of `free` alone, which the main thread calls.
unsafe impl<I: Sync> Send for Pin<I> {}

impl<I> Pin<I> {
    fn free(self) -> I {
        ManuallyDrop::into_inner(self.0)
    }
}

enum St<I, O> {
    Waiting(Pin<I>),
    Running,
    Done(Pin<I>, Option<O>),
    Gone, // taken, or its Handle was dropped
}

struct Job<I, O> {
    st: Mutex<St<I, O>>,
    cv: Condvar,
}

type Queue<I, O> = Sender<Arc<Job<I, O>>>;

pub struct Lane<I: 'static, O: 'static> {
    work: fn(&I) -> O,
    to: Mutex<Option<Queue<I, O>>>,
    left: Mutex<Vec<Pin<I>>>, // of jobs dropped while they ran
}

/// A job as the main thread holds it. Dropped, the job is not made any more, or its result is thrown away.
pub struct Handle<I: 'static, O: 'static> {
    lane: &'static Lane<I, O>,
    job: Arc<Job<I, O>>,
}

impl<I: Sync, O: Send> Lane<I, O> {
    pub const fn new(work: fn(&I) -> O) -> Self {
        Lane {
            work,
            to: Mutex::new(None),
            left: Mutex::new(Vec::new()),
        }
    }

    /// Main thread: hands `i` over; the work starts when the jobs before it are done. Without a thread (none could be
    /// started) it is done here and now.
    pub fn start(&'static self, i: I) -> Handle<I, O> {
        self.sweep();
        let job = Arc::new(Job {
            st: Mutex::new(St::Waiting(Pin(ManuallyDrop::new(i)))),
            cv: Condvar::new(),
        });
        let mut to = lock(&self.to);
        if to.is_none() {
            let (tx, rx) = channel::<Arc<Job<I, O>>>();
            let run = move || rx.into_iter().for_each(|j| self.run(&j));
            *to = std::thread::Builder::new()
                .name("hindsight-engine".into())
                .spawn(run)
                .ok()
                .map(|_| tx);
        }
        if !to.as_ref().is_some_and(|tx| tx.send(job.clone()).is_ok()) {
            *to = None;
            drop(to);
            self.run(&job);
        }
        Handle { lane: self, job }
    }

    /// Main thread: lets go what jobs dropped while they ran have read.
    fn sweep(&self) {
        let v = std::mem::take(&mut *lock(&self.left));
        v.into_iter().for_each(|p| drop(p.free()));
    }

    /// Any thread: does the job, unless somebody else has it or nobody wants it.
    fn run(&self, job: &Job<I, O>) {
        let mut st = lock(&job.st);
        let p = match replace(&mut *st, St::Running) {
            St::Waiting(p) => p,
            other => {
                *st = other;
                return;
            }
        };
        drop(st);
        let r = catch_unwind(AssertUnwindSafe(|| (self.work)(&p.0))).ok();
        let mut st = lock(&job.st);
        if matches!(*st, St::Running) {
            *st = St::Done(p, r);
        } else {
            lock(&self.left).push(p);
        }
        drop(st);
        job.cv.notify_all();
    }
}

impl<I: Sync, O: Send> Handle<I, O> {
    /// Never waits for the work.
    pub fn done(&self) -> bool {
        !matches!(*lock(&self.job.st), St::Waiting(_) | St::Running)
    }

    /// Until it is done: does it here if the lane's thread hasn't begun. Any thread.
    pub fn wait(&self) {
        self.lane.run(&self.job);
        let st = lock(&self.job.st);
        drop(
            self.job
                .cv
                .wait_while(st, |s| matches!(s, St::Running))
                .unwrap_or_else(|e| e.into_inner()),
        );
    }

    /// Main thread: `f` of a done job's result (None: the work panicked). If `f` gives Ok the job is over and what it
    /// read is let go; if not, it can be asked for again. None: not done, or taken already.
    pub fn take<T, E>(&self, f: impl FnOnce(Option<&O>) -> Result<T, E>) -> Option<Result<T, E>> {
        let mut st = lock(&self.job.st);
        let r = match &*st {
            St::Done(_, o) => f(o.as_ref()),
            _ => return None,
        };
        let old = if r.is_ok() {
            replace(&mut *st, St::Gone)
        } else {
            St::Gone
        };
        drop(st);
        free(old);
        self.lane.sweep();
        Some(r)
    }
}

fn free<I, O>(st: St<I, O>) {
    if let St::Waiting(p) | St::Done(p, _) = st {
        drop(p.free());
    }
}

impl<I, O> Drop for Handle<I, O> {
    /// Main thread. Never waits: what a running job reads is let go by the lane's next call.
    fn drop(&mut self) {
        let old = replace(&mut *lock(&self.job.st), St::Gone);
        free(old);
    }
}
