"""Plants the bugs, runs them all in one Unity session (a new one only after a crash, a hang or a mess), writes OUT/summary.txt.
python job.py OUT [LIBRARY to copy if the test project has none]. Run it again to carry on where it stopped."""
import glob, os, shutil, subprocess, sys, time
import plant
OUT = os.path.abspath(sys.argv[1]).replace('\\', '/') + '/'; PROJECT = plant.ROOT.replace('\\', '/') + '/unity/.TestProject'
UNITY = os.environ['ProgramFiles'] + '/Unity/Hub/Editor/6000.0.56f1/Editor/Unity.exe'
QUIET, START, TOTAL = 300, 1500, 5 * 3600  # seconds: one test without news, the first import, the whole job

os.makedirs(OUT, exist_ok=True)

def lines(name): return open(OUT + name, encoding='utf-8', errors='replace').read().splitlines() if os.path.exists(OUT + name) else []

def rows():
    found = {}
    for l in lines('results.tsv'):
        c = l.split('\t')
        found.setdefault(int(c[0]), []).append((c[1], int(c[2]), int(c[3]), int(c[4]), c[6], c[7]))
    return found

def verdicts():
    reached = {int(l) for l in lines('reached.txt')}; found = rows()
    return {n: plant.verdict([r[:5] for r in found.get(n, [])], n in reached) for n in range(1, len(plant.BUGS) + 1)}

def session(plan, name):
    """One editor. Returns its exit code, 'CRASH' or 'HANG'."""
    open(OUT + 'plan.txt', 'w').write(''.join('%d|%s\n' % (n, plant.BUGS[n - 1][1] if n else '') for n in plan))
    if os.path.exists(OUT + 'progress.txt'): os.remove(OUT + 'progress.txt')
    p = subprocess.Popen([UNITY, '-batchmode', '-projectPath', PROJECT, '-logFile', OUT + name + '.log'], env={**os.environ, 'HS_BUG_OUT': OUT, 'HS_BUG': '0'})
    began = time.time()
    while p.poll() is None:
        time.sleep(3)
        news = [os.path.getmtime(OUT + f) for f in ('progress.txt', 'results.tsv') if os.path.exists(OUT + f)]
        fresh = [t for t in news if t >= began]
        if time.time() - (max(fresh) if fresh else began) > (QUIET if fresh else START):
            subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True); p.wait(); return 'HANG'
    return p.returncode if p.returncode in (0, 3) else 'CRASH'

def tidy():
    subprocess.run(['git', '-C', plant.ROOT, 'clean', '-fdq', 'unity/.TestProject/Assets'])
    for d in glob.glob(PROJECT + '/Library/Hindsight*'): shutil.rmtree(d, ignore_errors=True) if os.path.isdir(d) else os.remove(d)

def summary(note):
    v = verdicts(); found = rows(); caught = sum(x.startswith('CAUGHT') for x in v.values()); missed = sum(x.startswith('MISSED') for x in v.values())
    out = ['%s. Caught %d, missed %d, unclear or not finished %d, of %d.' % (note, caught, missed, len(v) - caught - missed, len(v))]
    out += ['Switch at 0: ran %d of %d, red %d %s' % (r[1], r[2], r[3], r[5] or r[4]) for r in found.get(0, [])]
    for n, b in enumerate(plant.BUGS, 1):
        red = next((r[5] for r in found.get(n, []) if r[3]), '')
        out.append('%d | %s | %s.cs:%d | %s | %s%s' % (n, b[0], b[2], b[3], b[6], v[n], ' | ' + red[:200] if red else ''))
    open(OUT + 'summary.txt', 'w', encoding='utf-8').write('\n'.join(out) + '\n'); print(out[0], flush=True)

def main():
    began = time.time(); library = sys.argv[2] if len(sys.argv) > 2 else None; note = 'DONE'
    if library and not os.path.isdir(PROJECT + '/Library'): subprocess.run(['robocopy', library, PROJECT + '/Library', '/E', '/R:0', '/W:0', '/NFL', '/NDL', '/NJH', '/NP'], stdout=subprocess.DEVNULL)
    plant.off(); plant.on()
    try:
        tidy()
        if len(rows().get(0, [])) < 2:  # twice: a test that is red now and then shows
            code = session([0, 0], 'baseline'); base = rows().get(0, [])
            if code != 0 or len(base) < 2 or base[0][1] < 200 or base[0][3] > 20:
                note = 'STOPPED: the run with the switch at 0 ended with %s, see baseline.log' % code; return
        turn = 0
        while time.time() - began < TOTAL:
            todo = [n for n, x in verdicts().items() if x == 'NOT FINISHED']
            if not todo: break
            # half-done bugs start again
            keep = [l for l in lines('results.tsv') if int(l.split('\t')[0]) not in todo]
            open(OUT + 'results.tsv', 'w', encoding='utf-8').write(''.join(l + '\n' for l in keep))
            turn += 1; code = session(todo, 'bugs%d' % turn)
            if code in ('CRASH', 'HANG'):
                at = (lines('progress.txt') or [''])[0].split('\t')
                if len(at) < 3: note = 'STOPPED: the editor ended with %s before any test, see bugs%d.log' % (code, turn); return
                open(OUT + 'results.tsv', 'a', encoding='utf-8').write('\t'.join([at[0], at[1], '0', '0', '0', '0', code + ' in ' + at[2], '']) + '\n')
            tidy()
        else: note = 'STOPPED: out of time, run it again'
        if note == 'DONE': session([0], 'last')
    except Exception as e: note = 'STOPPED: %r' % e; raise
    finally: plant.off(); summary(note)

if __name__ == '__main__': main()
