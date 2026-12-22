using System;
using System.Globalization;
using System.IO;
using UnityEditor;
using UnityEditor.TestTools.TestRunner.Api;

namespace Hindsight.Editor.Tests
{
    /// <summary>Writes every test's start and end to the file tools/unity_tests.py names, so it can stop a test that hangs
    /// and keep the results so far.</summary>
    [InitializeOnLoad]
    internal sealed class TestProgress : ICallbacks
    {
        private static readonly string File = Environment.GetEnvironmentVariable("HINDSIGHT_TEST_PROGRESS");

        static TestProgress()
        {
            if (!string.IsNullOrEmpty(File)) TestRunnerApi.RegisterTestCallback(new TestProgress());
        }

        public void RunStarted(ITestAdaptor tests) { }
        public void RunFinished(ITestResultAdaptor result) { }
        public void TestStarted(ITestAdaptor test) => Write("started", test.FullName);
        public void TestFinished(ITestResultAdaptor result) => Write("finished", result.FullName, result.HasChildren ? "suite" : "case",
            result.TestStatus.ToString(), result.Duration.ToString(CultureInfo.InvariantCulture), result.Message ?? "");

        private static void Write(params string[] fields)
        {
            for (int i = 0; i < fields.Length; i++) fields[i] = fields[i].Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ');
            System.IO.File.AppendAllText(File, string.Join("\t", fields) + "\n");
        }
    }
}
