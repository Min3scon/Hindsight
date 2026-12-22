using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Hindsight.Data;
using Hindsight.Editor;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;

/// <summary>Attacks on a project's files between and during sessions. Each case edits a real scene with the real recorder
/// (edits 1-3, save, 4-5, save), attacks, opens a new session, and compares the history with the edits made and with
/// the scene file's own YAML. Then edit 6, a save and one more session. One line per check: BRK|case|verdict|...</summary>
public class BrkUnityFilesTests
{
    private const string Root = "Assets/BrkCases";

    private sealed class Ctx
    {
        public string Dir, Scene, Journal, Old;
        public string Hist => HistOf(Scene);
        public byte[] OlderScene, OlderHist, NewScene, NewHist;
        public bool FilesOff;
        public Action Release;
        public string Expect = "1-5";
        public readonly List<KeyValuePair<string, string>> Also = new List<KeyValuePair<string, string>>();
    }

    private readonly List<string> told = new List<string>();
    private readonly List<string> bad = new List<string>();
    private EngineStepWriter own;

    private static string HistOf(string scene) => Path.ChangeExtension(scene, "hindsight");
    private void Hear(string text, string stack, LogType type)
    {
        if (type != LogType.Log && !text.StartsWith("BRK|") && (text + stack).IndexOf("hindsight", StringComparison.OrdinalIgnoreCase) >= 0)
            told.Add(type + ": " + text.Split('\n')[0]);
    }

    [SetUp]
    public void SetUp()
    {
        LogAssert.ignoreFailingMessages = true;
        told.Clear();
        bad.Clear();
        Application.logMessageReceived += Hear;
    }

    [TearDown]
    public void TearDown()
    {
        Application.logMessageReceived -= Hear;
        EndSession();
        if (Directory.Exists(Root)) Icacls("/reset /T /C");
        if (Directory.Exists(Root)) foreach (string f in Directory.GetFiles(Root, "*", SearchOption.AllDirectories)) File.SetAttributes(f, FileAttributes.Normal);
        AssetDatabase.DeleteAsset(Root);
    }

    private static void Icacls(string arguments, string path = Root)
    {
        using (Process p = Process.Start(new ProcessStartInfo("icacls", "\"" + Path.GetFullPath(path) + "\" " + arguments) { UseShellExecute = false, CreateNoWindow = true })) p.WaitForExit();
    }

    // ---- Sessions

    private void StartSession(Ctx c) => HindsightSceneCapture.StepWriter = own = new EngineStepWriter(c.Journal, null, c.Old, c.FilesOff ? _ => null : (Func<string, string>)null);

    private void EndSession()
    {
        EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        HindsightSceneCapture.StepWriter = null;
        own?.Dispose();
        own = null;
    }

    private static HashSet<int> Range(string text)
    {
        var set = new HashSet<int>();
        foreach (string part in text.Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries))
        {
            int[] ends = part.Split('-').Select(int.Parse).ToArray();
            for (int i = ends[0]; i <= ends[ends.Length - 1]; i++) set.Add(i);
        }
        return set;
    }

    private static int MarkerIn(EngineStepWriter writer, string id, int step)
    {
        string text = Encoding.UTF8.GetString(writer.StateAt(id, step, out _).ToBytes()).Replace("\0", "");
        Match m = Regex.Match(text, @"brk_s(\d{4})");
        return m.Success ? int.Parse(m.Groups[1].Value) : -1;
    }

    private void Check(string name, EngineStepWriter writer, string scene, string expect)
    {
        string id = AssetDatabase.AssetPathToGUID(scene);
        var found = new HashSet<int>();
        var broken = new List<string>();
        int count = 0, at = -1, newest = -1, disk = Blind.OnDisk(scene);
        string threw = "";
        try
        {
            count = writer.StepCount(id);
            for (int k = 0; k <= count; k++)
            {
                try { newest = MarkerIn(writer, id, k); found.Add(newest); }
                catch (Exception e) { broken.Add(k + " " + e.GetType().Name); newest = -1; }
            }
            at = MarkerIn(writer, id, writer.Position(id));
        }
        catch (Exception e) { threw = e.GetType().Name + ": " + e.Message.Split('\n')[0]; }
        List<int> missing = Range(expect).Where(k => !found.Contains(k)).OrderBy(k => k).ToList();
        var asset = AssetDatabase.LoadAssetAtPath<HindsightHistoryAsset>(HistOf(scene));
        if (asset != null && !string.IsNullOrEmpty(asset.error)) told.Add("importer: " + asset.error);
        bool wrong = missing.Count > 0 || at != disk || threw != "";
        string verdict = !wrong ? "OK" : (told.Count > 0 ? "TOLD-" : "SILENT-") + (threw != "" ? "THREW" : missing.Count > 0 ? "LOST" : "POSITION");
        string line = "BRK|" + name + "|" + verdict + "|expected=" + expect + "|missing=" + string.Join(",", missing) + "|steps=" + count + "|disk=" + disk + "|at=" + at + "|newest=" + newest
            + "|broken=" + string.Join(",", broken) + "|threw=" + threw + "|histfile=" + (File.Exists(HistOf(scene)) ? new FileInfo(HistOf(scene)).Length : -1) + "|told=" + string.Join(" // ", told.Distinct().Take(4));
        Debug.Log(line);
        File.AppendAllText(Blind.Env("BRK_CASES_LOG") is string log && log != "" ? log : "brk-cases.log", line + "\n");
        if (verdict != "OK") bad.Add(line);
    }

    /// <summary>One case: record, attack (each attack is followed by a session), check, edit, check again.</summary>
    private IEnumerator Case(string name, Action<Ctx> live, params Action<Ctx>[] attacks)
    {
        yield return Blind.Wait(0.5);
        Assert.IsTrue(HindsightSceneCapture.IsRecording, "not recording: " + HindsightSceneCapture.LastError);
        string journal = Path.Combine(Path.GetTempPath(), "brk-" + Guid.NewGuid().ToString("N") + ".journal");
        var c = new Ctx { Dir = Root + "/" + name, Journal = journal };
        c.Scene = c.Dir + "/Level.unity";
        c.FilesOff = name.StartsWith("format-");
        StartSession(c);
        if (name.Contains("over-other"))
        {
            Blind.OpenOrMake(c.Dir + "/Other.unity");
            yield return Blind.Wait(1);
            yield return Blind.Edits(11, 13);
            Save();
        }
        Blind.OpenOrMake(c.Scene);
        yield return Blind.Wait(1);
        yield return Blind.Edits(1, 3);
        Save();
        c.OlderScene = File.ReadAllBytes(c.Scene);
        c.OlderHist = File.Exists(c.Hist) ? File.ReadAllBytes(c.Hist) : null;
        yield return Blind.Edits(4, 5);
        Save();
        c.NewScene = File.ReadAllBytes(c.Scene);
        c.NewHist = File.Exists(c.Hist) ? File.ReadAllBytes(c.Hist) : null;
        Check(name + ":before", own, c.Scene, "1-5");
        if (live != null)
        {
            live(c);
            yield return Blind.Wait(StepWait);
        }
        if (name == "format-hnd-baseline") WriteOldJournal(c);
        EndSession();
        if (name == "format-hnd-baseline") File.Delete(c.Journal);
        c.FilesOff = false;
        told.Clear();
        foreach (Action<Ctx> attack in attacks)
        {
            attack(c);
            AssetDatabase.Refresh();
            StartSession(c);
            if (File.Exists(c.Scene)) EditorSceneManager.OpenScene(c.Scene, OpenSceneMode.Single);
            yield return Blind.Wait(StepWait);
            if (attack != attacks[attacks.Length - 1]) EndSession();
        }
        if (attacks.Length == 0)
        {
            StartSession(c);
            EditorSceneManager.OpenScene(c.Scene, OpenSceneMode.Single);
            yield return Blind.Wait(StepWait);
        }
        Check(name, own, c.Scene, c.Expect);
        foreach (KeyValuePair<string, string> also in c.Also) Check(name + ":" + Path.GetFileNameWithoutExtension(also.Key), own, also.Key, also.Value);
        // Working on after it: the next save must neither fail unseen nor overwrite what was still there.
        if (Blind.OnDisk(c.Scene) >= 0 && SceneManager.GetActiveScene().path == c.Scene)
        {
            told.Clear();
            yield return Blind.Edits(6, 6);
            Save();
            c.Release?.Invoke();
            EndSession();
            AssetDatabase.Refresh();
            StartSession(c);
            EditorSceneManager.OpenScene(c.Scene, OpenSceneMode.Single);
            yield return Blind.Wait(StepWait);
            Check(name + ":after-edit-6", own, c.Scene, c.Expect + ",6");
        }
        else c.Release?.Invoke();
        EndSession();
        if (File.Exists(journal)) File.Delete(journal);
        if (bad.Count > 0) Assert.Fail(string.Join("\n", bad));
    }

    private const double StepWait = 1.5;

    /// <summary>A save Unity itself refuses is not Hindsight's loss; the check then sees the older scene file.</summary>
    private static void Save()
    {
        if (!EditorSceneManager.SaveScene(SceneManager.GetActiveScene())) Debug.Log("BRK: Unity refused the save");
    }

    /// <summary>The session's steps as the first package version kept them (history.hnd).</summary>
    private void WriteOldJournal(Ctx c)
    {
        string id = AssetDatabase.AssetPathToGUID(c.Scene);
        c.Old = c.Journal + ".hnd";
        using (var old = new HistoryJournal(c.Old))
            for (int i = 0; i < own.StepCount(id); i++) old.Append(own.RecordAt(id, i));
    }

    // ---- Cases

    private static void Flip(string path, double where, int bytes = 1)
    {
        byte[] b = File.ReadAllBytes(path);
        for (int i = 0; i < bytes; i++) b[Math.Min(b.Length - 1, (int)(b.Length * where) + i)] ^= 0x10;
        File.WriteAllBytes(path, b);
    }

    private static void Cut(string path, Func<long, long> keep)
    {
        using (var f = new FileStream(path, FileMode.Open)) f.SetLength(keep(f.Length));
    }

    private static void Move(string from, string to)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(to));
        File.Move(from, to);
        if (File.Exists(from + ".meta")) File.Move(from + ".meta", to + ".meta");
    }

    private static void MoveOutside(Ctx c, string to, bool withHistory)
    {
        string hist = c.Hist;
        Move(c.Scene, to);
        if (withHistory) Move(hist, HistOf(to));
        c.Scene = to;
    }

    private static byte[] Conflict(byte[] mine, byte[] theirs) => Encoding.UTF8.GetBytes("<<<<<<< HEAD\n").Concat(mine).Concat(Encoding.UTF8.GetBytes("\n=======\n")).Concat(theirs).Concat(Encoding.UTF8.GetBytes("\n>>>>>>> theirs\n")).ToArray();

    private static readonly Dictionary<string, Action<Ctx>[]> Between = new Dictionary<string, Action<Ctx>[]>
    {
        ["control"] = new Action<Ctx>[0],
        ["format-journal-only"] = new Action<Ctx>[0],
        ["format-hnd-baseline"] = new Action<Ctx>[0],
        ["file-newer-version"] = new Action<Ctx>[] { c => { byte[] b = File.ReadAllBytes(c.Hist); b[4] = 2; File.WriteAllBytes(c.Hist, b); } },
        ["git-older-both"] = new Action<Ctx>[] { c => { File.WriteAllBytes(c.Scene, c.OlderScene); File.WriteAllBytes(c.Hist, c.OlderHist); c.Expect = "1-3"; } },
        ["git-older-scene"] = new Action<Ctx>[] { c => File.WriteAllBytes(c.Scene, c.OlderScene) },
        ["git-older-history"] = new Action<Ctx>[] { c => { File.WriteAllBytes(c.Hist, c.OlderHist); c.Expect = "1-3,5"; } },
        ["git-newer-both"] = new Action<Ctx>[] { c => { File.WriteAllBytes(c.Scene, c.OlderScene); File.WriteAllBytes(c.Hist, c.OlderHist); }, c => { File.WriteAllBytes(c.Scene, c.NewScene); File.WriteAllBytes(c.Hist, c.NewHist); } },
        ["git-conflict-history"] = new Action<Ctx>[] { c => File.WriteAllBytes(c.Hist, Conflict(c.OlderHist, c.NewHist)) },
        ["git-conflict-scene-then-fixed"] = new Action<Ctx>[] { c => File.WriteAllBytes(c.Scene, Conflict(c.OlderScene, c.NewScene)), c => File.WriteAllBytes(c.Scene, c.NewScene) },
        ["git-history-missing"] = new Action<Ctx>[] { c => File.Delete(c.Hist) },
        ["git-history-missing-then-back"] = new Action<Ctx>[] { c => File.Delete(c.Hist), c => File.WriteAllBytes(c.Hist, c.NewHist) },
        ["git-scene-missing-then-back"] = new Action<Ctx>[] { c => { File.Copy(c.Scene + ".meta", c.Journal + ".meta"); File.Delete(c.Scene); File.Delete(c.Scene + ".meta"); }, c => { File.WriteAllBytes(c.Scene, c.NewScene); File.Move(c.Journal + ".meta", c.Scene + ".meta"); } },
        ["meta-missing-scene"] = new Action<Ctx>[] { c => File.Delete(c.Scene + ".meta") },
        ["meta-missing-history"] = new Action<Ctx>[] { c => File.Delete(c.Hist + ".meta") },
        ["meta-new-guid"] = new Action<Ctx>[] { c => File.WriteAllText(c.Scene + ".meta", Regex.Replace(File.ReadAllText(c.Scene + ".meta"), "guid: [0-9a-f]{32}", "guid: " + Guid.NewGuid().ToString("N"))) },
        ["outside-move-both"] = new Action<Ctx>[] { c => MoveOutside(c, c.Dir + "/Sub/Level.unity", true) },
        ["outside-move-scene-only"] = new Action<Ctx>[] { c => MoveOutside(c, c.Dir + "/Sub/Level.unity", false) },
        ["outside-rename-both"] = new Action<Ctx>[] { c => MoveOutside(c, c.Dir + "/Renamed.unity", true) },
        ["outside-rename-scene-only"] = new Action<Ctx>[] { c => MoveOutside(c, c.Dir + "/Renamed.unity", false) },
        ["outside-duplicate"] = new Action<Ctx>[] { c => { File.Copy(c.Scene, c.Dir + "/Copy.unity"); File.Copy(c.Hist, c.Dir + "/Copy.hindsight"); c.Also.Add(new KeyValuePair<string, string>(c.Dir + "/Copy.unity", "1-5")); } },
        ["damage-cut-half"] = new Action<Ctx>[] { c => Cut(c.Hist, n => n / 2) },
        ["damage-cut-last-byte"] = new Action<Ctx>[] { c => Cut(c.Hist, n => n - 1) },
        ["damage-empty"] = new Action<Ctx>[] { c => Cut(c.Hist, n => 0) },
        ["damage-flip-header"] = new Action<Ctx>[] { c => Flip(c.Hist, 0) },
        ["damage-flip-index"] = new Action<Ctx>[] { c => Flip(c.Hist, 0.1) },
        ["damage-flip-middle"] = new Action<Ctx>[] { c => Flip(c.Hist, 0.5) },
        ["damage-flip-end"] = new Action<Ctx>[] { c => Flip(c.Hist, 0.98) },
        ["damage-zeroed"] = new Action<Ctx>[] { c => File.WriteAllBytes(c.Hist, new byte[c.NewHist.Length]) },
        ["damage-then-restored"] = new Action<Ctx>[] { c => Cut(c.Hist, n => n / 2), c => File.WriteAllBytes(c.Hist, c.NewHist) },
        ["readonly-history"] = new Action<Ctx>[] { c => { File.SetAttributes(c.Hist, FileAttributes.ReadOnly); c.Release = () => File.SetAttributes(c.Hist, FileAttributes.Normal); } },
        ["readonly-scene-and-history"] = new Action<Ctx>[] { c => { File.SetAttributes(c.Hist, FileAttributes.ReadOnly); File.SetAttributes(c.Scene, FileAttributes.ReadOnly); c.Release = () => { File.SetAttributes(c.Hist, FileAttributes.Normal); File.SetAttributes(c.Scene, FileAttributes.Normal); }; } },
        ["readonly-folder"] = new Action<Ctx>[] { c => { Icacls("/deny *S-1-1-0:(WD,AD,DC)", c.Dir); c.Release = () => Icacls("/reset /T /C", c.Dir); } },
        // A real full disk needs an administrator's small volume: here the copy the save writes first cannot be made.
        ["full-disk-stand-in"] = new Action<Ctx>[] { c => { Directory.CreateDirectory(c.Hist + ".tmp"); c.Release = () => Directory.Delete(c.Hist + ".tmp"); } },
        ["locked-no-sharing"] = new Action<Ctx>[] { c => { var f = new FileStream(c.Hist, FileMode.Open, FileAccess.Read, FileShare.None); c.Release = f.Dispose; } },
        ["locked-others-may-read"] = new Action<Ctx>[] { c => { var f = new FileStream(c.Hist, FileMode.Open, FileAccess.Read, FileShare.Read); c.Release = f.Dispose; } },
        ["journal-deleted"] = new Action<Ctx>[] { c => File.Delete(c.Journal) },
        ["journal-cut-half"] = new Action<Ctx>[] { c => Cut(c.Journal, n => n / 2) },
        ["path 🎮 spaces äö (1)"] = new Action<Ctx>[0],
    };
    private static IEnumerable<string> BetweenNames => Between.Keys;

    [UnityTest, Timeout(300000)]
    public IEnumerator FilesChangedBetweenSessions([ValueSource(nameof(BetweenNames))] string name)
    {
        if (Blind.Env("BRK_PHASE") != "cases") Assert.Ignore("not the cases phase");
        yield return Case(name, null, Between[name]);
    }

    [UnityTest, Timeout(300000)]
    public IEnumerator SceneFilesHandledInTheEditor([Values("saveas-new", "saveas-over-other", "savecopy-new", "savecopy-over-other", "editor-move", "editor-rename", "editor-duplicate", "editor-duplicate-over-other",
        "live-history-deleted", "live-scene-reverted", "live-unsaved-journal-cut")] string name)
    {
        if (Blind.Env("BRK_PHASE") != "cases") Assert.Ignore("not the cases phase");
        Action<Ctx> attack = null;
        yield return Case(name, c =>
        {
            string first = c.Scene, other = c.Dir + "/Other.unity", sub = c.Dir + "/Sub";
            Scene scene = SceneManager.GetActiveScene();
            if (name.StartsWith("save"))
            {
                bool copy = name.StartsWith("savecopy");
                Assert.IsTrue(EditorSceneManager.SaveScene(scene, other, copy));
                if (!copy) c.Scene = other;
                c.Also.Add(new KeyValuePair<string, string>(copy ? other : first, name.EndsWith("over-other") && copy ? "11-13,5" : "5"));
                if (!copy) c.Expect = name.EndsWith("over-other") ? "11-13,5" : "5"; // 1-5 for the new file would be better; :Level says whether the first scene kept them
                if (!copy) c.Also[0] = new KeyValuePair<string, string>(first, "1-5");
            }
            else if (name == "editor-move")
            {
                AssetDatabase.CreateFolder(c.Dir, "Sub");
                Assert.IsEmpty(AssetDatabase.MoveAsset(first, sub + "/Level.unity"));
                c.Scene = sub + "/Level.unity";
            }
            else if (name == "editor-rename")
            {
                Assert.IsEmpty(AssetDatabase.RenameAsset(first, "Renamed"));
                c.Scene = c.Dir + "/Renamed.unity";
            }
            else if (name.StartsWith("editor-duplicate"))
            {
                Assert.IsTrue(AssetDatabase.CopyAsset(first, other));
                c.Also.Add(new KeyValuePair<string, string>(other, name.EndsWith("over-other") ? "11-13,5" : "5"));
            }
            else if (name == "live-history-deleted") File.Delete(c.Hist);
            else if (name == "live-scene-reverted") File.WriteAllBytes(c.Scene, c.OlderScene);
            else if (name == "live-unsaved-journal-cut") Blind.Edit(9); // recorded, never saved; its record is then torn
        }, name == "live-unsaved-journal-cut" ? new Action<Ctx>[] { c => Cut(c.Journal, n => n - 7) } : new Action<Ctx>[0]);
    }

    /// <summary>After another process worked on (or was killed in) this project: BRK_CHECK = case;scene;expected|...</summary>
    [UnityTest, Timeout(900000)]
    public IEnumerator OtherProcess()
    {
        if (Blind.Env("BRK_PHASE") != "check") Assert.Ignore("not the check phase");
        foreach (string one in Blind.Env("BRK_CHECK").Split('|'))
        {
            string[] p = one.Split(';');
            yield return Blind.Wait(2);
            told.AddRange(ToldAtStart());
            if (File.Exists(p[1])) EditorSceneManager.OpenScene(p[1], OpenSceneMode.Single);
            yield return Blind.Wait(2);
            var writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            if (writer == null)
            {
                string line = "BRK|" + p[0] + "|SILENT-NOT-RECORDING|" + HindsightSceneCapture.LastError;
                File.AppendAllText(Blind.Env("BRK_CASES_LOG"), line + "\n");
                bad.Add(line);
                continue;
            }
            Check(p[0], writer, p[1], p[2]);
            told.Clear();
        }
        if (bad.Count > 0) Assert.Fail(string.Join("\n", bad));
    }

    /// <summary>What the editor log said about Hindsight before the test could listen (the journal is opened at load).</summary>
    private static IEnumerable<string> ToldAtStart()
    {
        if (!File.Exists(Application.consoleLogPath)) return new string[0];
        using (var f = new FileStream(Application.consoleLogPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
        using (var r = new StreamReader(f))
            return Regex.Matches(r.ReadToEnd(), @"^Hindsight[: ].*(could not|damaged|kept|not |changed).*$", RegexOptions.Multiline).Cast<Match>().Select(m => "log: " + m.Value.Trim()).Distinct().Take(3).ToArray();
    }
}
