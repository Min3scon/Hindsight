using System;
using System.Collections.Generic;
using System.Reflection;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools.Constraints;
using Is = UnityEngine.TestTools.Constraints.Is;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>#305: one id type for every Unity 6 version, whose ids are ints up to 6000.3 and 8 bytes from 6000.5.</summary>
    public class SessionIdTests
    {
        private GameObject a, b;

        [SetUp] public void SetUp() { a = new GameObject("HS_IdA"); b = new GameObject("HS_IdB"); }
        [TearDown] public void TearDown() { Object.DestroyImmediate(a); Object.DestroyImmediate(b); }

        [Test]
        public void AnIdFindsItsObjectAlsoThroughText()
        {
            SessionId id = SessionId.Of(a);
            Assert.IsFalse(id.IsNone);
            Assert.IsTrue(id != SessionId.Of(b));
            Assert.AreSame(a, SessionId.Find(id));
            Assert.IsTrue(SessionId.TryParse(id.ToString(), out SessionId read), id.ToString());
            Assert.IsTrue(read == id);
            Assert.AreSame(a, SessionId.Find(read), "no part of the id may be lost in text");
            Assert.IsFalse(SessionId.TryParse(string.Empty, out _));
        }

        [Test]
        public void AReferenceHasItsTargetsId()
        {
            var light = a.AddComponent<Light>();
            using (var serialized = new SerializedObject(light))
            {
                SerializedProperty cookie = serialized.FindProperty("m_Cookie");
                Assert.IsTrue(SessionId.OfReference(cookie).IsNone);
                cookie.objectReferenceValue = Texture2D.whiteTexture;
                Assert.IsTrue(SessionId.OfReference(cookie) == SessionId.Of(Texture2D.whiteTexture));
            }
        }

        [Test]
        public void OpenScenesHaveTheirOwnIds()
        {
            Scene first = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            Scene preview = EditorSceneManager.NewPreviewScene();
            try { Assert.IsTrue(SessionId.Of(first) != SessionId.Of(preview)); }
            finally { EditorSceneManager.ClosePreviewScene(preview); }
        }

        [Test]
        public void IdsAllocateNothingAsKeys()
        {
            var map = new Dictionary<SessionId, int> { [SessionId.Of(a)] = 1, [SessionId.Of(b)] = 2 };
            int sum = 0;
            Action look = () => { map.TryGetValue(SessionId.Of(a), out int one); map[SessionId.Of(b)] = one; sum += one; };
            look();
            Assert.That(() => look(), Is.Not.AllocatingGCMemory());
            Assert.AreEqual(2, sum);
        }

        /// <summary>Internal Unity methods, so a rename would stop lighting changes being recorded without an error.</summary>
        [TestCase("renderSettings"), TestCase("lightmapSettings")]
        public void ThisUnityStillHasTheSceneSettingsGetters(string field)
        {
            var get = (Func<Object>)typeof(HindsightSceneCapture).GetField(field, BindingFlags.NonPublic | BindingFlags.Static).GetValue(null);
            Assert.IsTrue(get() != null, "Unity " + Application.unityVersion + " has moved the getter behind " + field + ": lighting changes are not recorded");
        }

        [Test]
        public void AMissingSceneSettingsGetterIsNotedAndSwitchesOnlyThatOff()
        {
            UnityEngine.TestTools.LogAssert.Expect(LogType.Warning, new System.Text.RegularExpressions.Regex("can't record scene lighting changes"));
            var get = (Func<Object>)typeof(HindsightSceneCapture).GetMethod("SettingsGetter", BindingFlags.NonPublic | BindingFlags.Static)
                .Invoke(null, new object[] { typeof(RenderSettings), "GetNoSuchThing" });
            Assert.IsTrue(get() == null);
        }
    }
}
