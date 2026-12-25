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
    /// <summary>#305: one id type for every Unity 6 version, whose ids are ints up to 6000.3 and 8 bytes from 6000.4.</summary>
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

        /// <summary>From 6000.4 half of an id can be the same for a deleted object and the one that took its place.</summary>
        [Test]
        public void IdsThatDifferInOneBitAreTwoIds()
        {
            Assert.IsTrue(SessionId.TryParse("0", out SessionId none));
            Assert.IsTrue(none.IsNone);
            Assert.IsTrue(SessionId.TryParse("1", out SessionId one));
            int bits = 1;
            for (; bits < 64 && SessionId.TryParse((1UL << bits).ToString(), out SessionId bit)
                   && SessionId.TryParse((1UL + (1UL << bits)).ToString(), out SessionId both); bits++)
            {
                Assert.IsFalse(bit.IsNone, "bit " + bits);
                Assert.IsTrue(one != both, "bit " + bits);
                Assert.IsFalse(one == both, "bit " + bits);
                Assert.IsFalse(one.Equals(both), "bit " + bits);
            }
            Assert.GreaterOrEqual(bits, 31, "an id has at least the bits of an int");
        }

        [Test]
        public void AReferenceToSomethingDeletedIsMissingNotNone()
        {
            var renderer = a.AddComponent<MeshRenderer>();
            var material = new Material(Shader.Find("Sprites/Default"));
            renderer.sharedMaterial = material;
            Object.DestroyImmediate(material);
            using (var serialized = new SerializedObject(renderer))
            {
                SessionId id = SessionId.OfReference(serialized.FindProperty("m_Materials.Array.data[0]"));
                Assert.IsFalse(id.IsNone);
                Assert.AreEqual("missing", HindsightPropertyValues.ForHistory("ref:" + id, _ => string.Empty));
                Assert.AreEqual("null", HindsightPropertyValues.ForHistory("ref:" + default(SessionId), _ => string.Empty));
            }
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
