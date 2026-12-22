"""Plants 40 small bugs in unity/Editor behind one switch, PlantedBug.On (0 = none). Throwaway branch only.
python plant.py on | off | list | check     (on: edits the sources; off: git puts them back; check: self-test)"""
import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE)); UI = ROOT + '/unity/Editor/UI/'
EXTRA = {'PlantedBug.cs.txt': ROOT + '/unity/Editor/PlantedBug.cs', 'PlantedBugRun.cs.txt': ROOT + '/unity/Tests/Editor/PlantedBugRun.cs'}
JOURNAL = 'JournalTests HindsightFileTests HostileInputTests SceneHistorySourceTests HistoryMenuTests'
FILE = 'HindsightFileTests HostileInputTests'
LIMITS = 'HistoryLimitsTests'
UNDO = 'UndoRedoTests HistoryLimitsTests'
RESTORE = 'RestoreTests ObjectRestoreTests UndoRedoTests SceneHistorySourceTests'
STATE = 'CheckpointTests StepApplyTests RestoreTests HindsightFileTests'
RECORD = 'ChangeDetectionTests RecordEverythingTests BaselineRecordingTests SceneEventsTests RecordFilterTests'
ASSET = 'AssetHistoryTests PrefabHistoryTests'
EXPORT = 'TimelapseVideoTests TimelapseCamrigTests'
# area, own classes, file, line at 5468511, what is there, what goes there (BUG = this bug is on), kind
BUGS = [
 ('recording', RECORD, 'HindsightSceneCapture', 310, 'if (Active)', 'if (Active && !BUG)', 'missing call'),
 ('recording', RECORD, 'HindsightSceneCapture', 811, 'adoptedCounts.Clear();', 'if (!BUG) adoptedCounts.Clear();', 'not restored'),
 ('recording', RECORD, 'HindsightSceneCapture', 961, 'known == transforms', '(BUG ? known >= transforms : known == transforms)', 'condition'),
 ('recording', RECORD, 'HindsightSceneCapture', 1004, 'if (StartsNewOperation())', 'if (StartsNewOperation() && !BUG)', 'missing call'),
 ('recording', RECORD, 'HindsightSceneCapture', 1137, 'if (settingsDirty)', 'if (settingsDirty && !BUG)', 'missing call'),
 ('undo', UNDO, 'HindsightSceneCapture', 932, 'pendingSerial == undoSerial', '(BUG ? pendingSerial != undoSerial : pendingSerial == undoSerial)', 'condition'),
 ('undo', UNDO, 'HindsightUndoSteps', 35, 'RemoveRange(0,', 'RemoveRange(BUG ? Limit : 0,', 'wrong default'),
 ('undo', UNDO, 'HindsightUndoSteps', 47, 'entries[i].group >= group', '(BUG ? entries[i].group > group : entries[i].group >= group)', 'off by one'),
 ('undo', UNDO, 'HindsightUndoSteps', 51, 'entry.undoneBy = group;', 'if (!BUG) entry.undoneBy = group;', 'missing call'),
 ('apply and restore', RESTORE, 'HindsightRestore', 69, 'if (Hind', 'if (!BUG && Hind', 'missing call'),
 ('apply and restore', RESTORE, 'HindsightRestore', 70, 'if (RecordUnwatchedEdits)', 'if (RecordUnwatchedEdits && !BUG)', 'missing call'),
 ('apply and restore', RESTORE, 'HindsightRestore', 110, 'HindsightSceneCapture.Suspended = false;', 'if (!BUG) HindsightSceneCapture.Suspended = false;', 'not restored'),
 ('apply and restore', RESTORE, 'HindsightRestore', 177, 'HindsightSceneCapture.Suspended = false;', 'if (!BUG) HindsightSceneCapture.Suspended = false;', 'not restored'),
 ('apply and restore', RESTORE, 'HindsightRestore', 268, 'if (!target', 'if (!BUG && !target', 'condition'),
 ('apply and restore', RESTORE, 'HindsightRestore', 342, 'RemoveRange(0,', 'RemoveRange(BUG ? JumpsKept : 0,', 'wrong default'),
 ('apply and restore', STATE, 'HindsightCheckpoints', 188, 'entry.change == "deleted"', '!BUG && entry.change == "deleted"', 'condition'),
 ('apply and restore', STATE, 'HindsightCheckpoints', 366, 'pair.Value.Count > 0', 'pair.Value.Count > (BUG ? 1 : 0)', 'off by one'),
 ('apply and restore', STATE, 'HindsightCheckpoints', 1178, 'h.Position < h.Steps.Count', '(BUG ? h.Position <= h.Steps.Count : h.Position < h.Steps.Count)', 'off by one'),
 ('save and load', FILE, 'HindsightCheckpoints', 1216, '&& moved)', '&& moved && !BUG)', 'missing call'),
 ('save and load', FILE, 'HindsightFile', 180, 'if (previous != null', 'if (!BUG && previous != null', 'swallowed error'),
 ('save and load', FILE, 'HindsightFile', 186, 'if (!same)', 'if (!same && !BUG)', 'swallowed error'),
 ('save and load', FILE, 'HindsightFile', 254, 'if (HindsightEngine', 'if (!BUG && HindsightEngine', 'swallowed error'),
 ('save and load', FILE, 'HindsightFile', 273, 'checkpoint.step > contents.Steps.Count', '(BUG ? checkpoint.step >= contents.Steps.Count : checkpoint.step > contents.Steps.Count)', 'off by one'),
 ('save and load', FILE, 'HindsightFile', 279, 'if (at != bytes.Length)', 'if (at != bytes.Length && !BUG)', 'swallowed error'),
 ('save and load', JOURNAL, 'HindsightJournalStore', 319, 'if (contents.SceneId != sceneId)', 'if (contents.SceneId != sceneId && !BUG)', 'condition'),
 ('save and load', JOURNAL, 'HindsightJournalStore', 344, 'h.FileDamaged', '(h.FileDamaged && !BUG)', 'condition'),
 ('crash journal', JOURNAL, 'HindsightJournalStore', 73, 'have.Contains(record.Id)', '(!BUG && have.Contains(record.Id))', 'condition'),
 ('crash journal', JOURNAL, 'HindsightJournalStore', 100, 'File.Delete(oldJournal);', 'if (!BUG) File.Delete(oldJournal);', 'missing call'),
 ('crash journal', JOURNAL, 'HindsightJournalStore', 230, 'HindsightEngine.Crc32(c.Blob) == (uint)c.Crc', '(BUG || HindsightEngine.Crc32(c.Blob) == (uint)c.Crc)', 'swallowed error'),
 ('crash journal', JOURNAL, 'HindsightJournalStore', 252, 'of == null', '(of == null && !BUG)', 'condition'),
 ('crash journal', JOURNAL, 'HindsightJournalStore', 292, 'h.Cursor >= 0', '(BUG ? h.Cursor > 0 : h.Cursor >= 0)', 'off by one'),
 ('crash journal', JOURNAL, 'HindsightJournalStore', 296, 'if (h.SavedStep >= 0', 'if ((BUG ? h.SavedStep > 0 : h.SavedStep >= 0)', 'off by one'),
 ('limits', LIMITS, 'HindsightHistoryLimits', 53, 'over > 0', 'over > (BUG ? 1 : 0)', 'off by one'),
 ('limits', LIMITS, 'HindsightHistoryLimits', 99, 'h.FileDamaged', '(h.FileDamaged && !BUG)', 'condition'),
 ('limits', LIMITS, 'HindsightHistoryLimits', 125, 'if (shares)', 'if (shares && !BUG)', 'missing call'),
 ('limits', LIMITS, 'HindsightHistoryLimits', 302, 'if (held != null)', 'if (held != null && !BUG)', 'missing call'),
 ('scenes and prefabs', ASSET, 'HindsightAssetHistory', 290, 'if (busy', 'if ((busy && !BUG)', 'condition'),
 ('export clean-up', EXPORT, 'HindsightTimelapseExport', 187, '= wasPreviewing ?', '= wasPreviewing && !BUG ?', 'not restored'),
 ('export clean-up', EXPORT, 'HindsightTimelapseExport', 519, 'RenderTexture.active = previousTarget;', 'if (!BUG) RenderTexture.active = previousTarget;', 'not restored'),
 ('export clean-up', EXPORT, 'HindsightTimelapseExport', 585, 'if (File.Exists(partialVideoPath))', 'if (File.Exists(partialVideoPath) && !BUG)', 'missing call'),
]

def git(*a): return subprocess.run(['git', '-C', ROOT, *a], check=True, capture_output=True, text=True).stdout

def off():
    for f in EXTRA.values():
        for p in (f, f + '.meta'):
            if os.path.exists(p): os.remove(p)
    git('checkout', 'HEAD', '--', 'unity/Editor')

def on():
    if git('status', '--porcelain', '--', 'unity/Editor'): sys.exit('unity/Editor is not clean: run "off", or commit first')
    assert len(BUGS) == 40
    texts = {}
    for n, (_, _, name, line, old, new, _) in enumerate(BUGS, 1):
        p = UI + name + '.cs'
        if p not in texts: texts[p] = open(p, encoding='utf-8', newline='').read().split('\n')
        at = texts[p][line - 1]
        assert at.count(old) == 1, (n, name, line, old, at.strip())
        texts[p][line - 1] = at.replace(old, new.replace('BUG', 'global::Hindsight.Data.PlantedBug.Is(%d)' % n))
    for p, t in texts.items(): open(p, 'w', encoding='utf-8', newline='').write('\n'.join(t))
    for src, dst in EXTRA.items(): open(dst, 'w', encoding='utf-8', newline='').write(open(HERE + '/' + src, encoding='utf-8').read())

def verdict(rows, reached):
    """rows: (phase, ran, expected, failed, note) of one bug, in order."""
    red = [r for r in rows if r[0] in ('own', 'rest') and (r[3] or r[4])]
    if any(r[1] < r[2] and not r[4] for r in rows): return 'UNCLEAR: fewer tests ran than asked'
    if red:
        if not reached: return 'UNCLEAR: red, but the planted line never ran (a flaky test)'
        by = ' by its own classes' if red[0][0] == 'own' else ' only by other classes'
        if red[0][4]: return 'CAUGHT' + by + ' (' + red[0][4] + ')'
        check = [r for r in rows if r[0] == 'check']
        if not check: return 'NOT FINISHED'
        return 'UNCLEAR: still red with the bug off' if check[0][3] or check[0][4] else 'CAUGHT' + by
    if [r[0] for r in rows] != ['own', 'rest']: return 'NOT FINISHED'
    return 'MISSED: the line ran, no test noticed' if reached else 'MISSED: no test runs the line'

def check():
    g, r = (5, 5, 0, ''), (5, 5, 1, '')
    assert verdict([('own', *g), ('rest', *g)], True).startswith('MISSED: the line ran')
    assert verdict([('own', *g), ('rest', *g)], False).startswith('MISSED: no test')
    assert verdict([('own', *r), ('check', *g)], True) == 'CAUGHT by its own classes'
    assert verdict([('own', *g), ('rest', *r), ('check', *g)], True) == 'CAUGHT only by other classes'
    assert verdict([('own', *r), ('check', *r)], True).startswith('UNCLEAR')
    assert verdict([('own', *r), ('check', *g)], False).startswith('UNCLEAR')
    assert verdict([('own', 0, 0, 0, 'HANG in X')], True).startswith('CAUGHT')
    assert verdict([('own', 3, 5, 0, '')], True).startswith('UNCLEAR')
    assert verdict([('own', *g)], True) == 'NOT FINISHED'
    print('ok')

if __name__ == '__main__':
    what = sys.argv[1]
    if what == 'list':
        for n, b in enumerate(BUGS, 1): print(n, '|', b[0], '|', b[2] + '.cs:%d' % b[3], '|', b[6], '|', b[4], ' -> ', b[5])
    else: {'on': on, 'off': off, 'check': check}[what]()
