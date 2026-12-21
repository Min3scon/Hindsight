using System;
using System.IO;
using System.Linq;
using System.Text;
using Hindsight.Data;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEngine;

namespace Hindsight.Editor.Tests
{
    /// <summary>The binary step payload, step format 3 (#199, U037), and the JSON steps written before it.</summary>
    public class StepPayloadTests
    {
        private string folder;

        [SetUp] public void SetUp() => Directory.CreateDirectory(folder = Path.Combine(Path.GetTempPath(), "hs199e-" + Guid.NewGuid().ToString("N")));
        [TearDown] public void TearDown() => Directory.Delete(folder, true);

        private static SceneStep Everything()
        {
            var step = new SceneStep { SceneId = "s", Name = "Wörld \"a\"", UtcTicks = 638000000000000000L };
            SceneObjectState State(string name, float x) => new SceneObjectState
            {
                name = name, parentId = null, siblingIndex = -1, active = true, localPosition = new Vector3(x, 0.1f, -1e-20f),
                localRotation = Quaternion.Euler(10, 20, 30), localScale = Vector3.one / 3, componentTypes = new[] { "UnityEngine.Transform" }
            };
            var changed = new ObjectChange { ObjectId = "a", Type = ObjectChangeType.Changed, Before = State("a", 1), After = State("日本 😀", 2), AssetGuids = new string[0] };
            changed.ComponentsAdded.Add("UnityEngine.BoxCollider#0");
            changed.ComponentsRemoved.Add("UnityEngine.Light#1");
            foreach (string value in new[] { "1", "", null, "é", new string('x', 127), new string('x', 128), new string('ü', 100), new string('y', 70000) })
                changed.Properties.Add(new PropertyChange { Component = "UnityEngine.Transform#0", Path = "p" + changed.Properties.Count, Before = value, After = "2" });
            changed.Properties.Add(new PropertyChange { Component = "UnityEngine.BoxCollider#0", Path = "m_Size.x", Before = null, After = "3" });
            changed.Properties.Add(new PropertyChange { Component = "UnityEngine.Transform#0", Path = "again", Before = "0", After = "1" });
            step.Objects.Add(changed);
            step.Objects.Add(new ObjectChange { ObjectId = "b", Type = ObjectChangeType.Created, After = State("b", 0), AssetGuids = new string[0] });
            step.Objects.Add(new ObjectChange { ObjectId = "c", Type = ObjectChangeType.Deleted, Before = State("c", 0), AssetGuids = new string[0] });
            step.Assets.Add(new AssetChange { guid = "0123456789abcdef0123456789abcdef", path = "Assets/é.mat", before = "", after = "00", metaBefore = "", metaAfter = "01" });
            return step;
        }

        private static byte[] Stored(string journal, int index)
        {
            using (var read = new EngineJournal(journal)) return read.Read().Where(r => r.Type == EngineJournal.StepRecord).ElementAt(index).Payload;
        }

        [Test]
        public void AStepIsStoredInBinaryAndReadAsTheJsonItWas()
        {
            string path = Path.Combine(folder, "e.journal"), json = Encoding.UTF8.GetString(JournalStepWriter.Json(Everything()));
            HistoryRecord told = null;
            using (var writer = new EngineStepWriter(path, r => told = r, null, id => null))
            {
                writer.Write(Everything());
                foreach (HistoryRecord record in new[] { told, writer.RecordAt("s", 0), JournalStepWriter.ToRecord(Everything()) })
                {
                    Assert.AreEqual(json, Encoding.UTF8.GetString(record.CopyPayload()));
                    Assert.AreEqual(2, record.PayloadVersion, "the JSON's schema, as before");
                }
            }
            byte[] stored = Stored(path, 0);
            Assert.AreEqual(3, stored[0], "the step format");
            Assert.AreEqual(json, Encoding.UTF8.GetString(JournalStepWriter.Json(StepPayload.Read(stored))));
        }

        [Test]
        public void AStepOfANewerFormatIsRefusedByName()
        {
            byte[] payload = StepPayload.Write(Everything());
            payload[0] = 4;
            var refused = Assert.Throws<InvalidDataException>(() => new SceneState().Apply(payload));
            StringAssert.Contains("newer Hindsight (step format 4)", refused.Message);
        }

        [Test]
        public void AFileOfBinaryStepsIsRefusedByOlderVersionsByName()
        {
            // They read file version 1 only and name any higher one as a newer Hindsight's.
            var contents = new HindsightFileContents { SceneId = "s" };
            Assert.AreEqual(2, HindsightFile.Build(contents)[4]);
        }

        [Test]
        public void ADamagedStepIsRefusedWhereverItIsCut()
        {
            SceneStep step = Everything();
            step.Objects[0].Properties.RemoveRange(4, 4); // the long texts: every cut is tried
            byte[] payload = StepPayload.Write(step);
            for (int length = 1; length < payload.Length; length++)
                Assert.Throws<InvalidDataException>(() => new SceneState().Apply(payload.Take(length).ToArray()), "cut to " + length);
            Assert.Throws<InvalidDataException>(() => new SceneState().Apply(payload.Append((byte)0).ToArray()), "a byte too many");
        }

        [Test]
        public void ADamagedStepNeverDoesMoreThanRefuse()
        {
            byte[] payload = StepPayload.Write(Everything());
            var random = new System.Random(199);
            for (int i = 0; i < 20000; i++)
            {
                byte[] bytes = (byte[])payload.Clone();
                for (int n = random.Next(1, 4); n > 0; n--) bytes[1 + random.Next(random.Next(2) == 0 ? 400 : bytes.Length - 1)] = (byte)random.Next(256);
                try { StepPayload.Read(bytes); }
                catch (InvalidDataException) { }
            }
        }

        [Test]
        public void AJsonHistoryGoesOnInBinaryAndEveryReaderTakesBoth()
        {
            string journal = Path.Combine(folder, "e.journal"), file = Path.Combine(folder, "S.hindsight"), jsonDigest;
            Func<string, string> fileOf = id => id == "s" ? file : null;
            var steps = Enumerable.Range(1, 4).Select(i => JournalTests.Move("s", "o1", i)).ToList();
            using (var old = new HistoryJournal(Path.Combine(folder, "old.hnd")))
                foreach (SceneStep step in steps) old.Append(JournalStepWriter.ToRecord(step)); // JSON, as every .hnd journal
            var expected = new SceneState();
            foreach (SceneStep step in steps) expected.Apply(step);
            jsonDigest = expected.Digest();
            SceneStep last = JournalTests.Move("s", "o1", 9);
            expected.Apply(last);
            using (var writer = new EngineStepWriter(journal, null, Path.Combine(folder, "old.hnd"), fileOf))
            {
                writer.Write(last);
                writer.Saved("s");
            }
            using (var writer = new EngineStepWriter(journal, null, null, fileOf))
            {
                Assert.AreEqual(5, writer.StepCount("s"));
                HindsightFileContents kept = HindsightFile.Read(file);
                byte[] json = kept.Steps[3], binary = kept.Steps[4];
                Assert.AreEqual((byte)'{', json[0], "an old step stays as it was written");
                Assert.AreEqual(3, binary[0]);
                Assert.AreEqual(jsonDigest, writer.StateAt("s", 4, out _).Digest());
                Assert.AreEqual(expected.Digest(), writer.StateAt("s", 5, out _).Digest());
                CollectionAssert.AreEqual(new[] { "o1" }, SceneState.ObjectIds(json));
                CollectionAssert.AreEqual(new[] { "o1" }, SceneState.ObjectIds(binary));
                Assert.AreEqual(SceneHistorySource.Label(writer.RecordAt("s", 3)), SceneHistorySource.Label(writer.RecordAt("s", 4)));
            }
        }
    }
}
