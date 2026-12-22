using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>A step's payload in binary, step format 3 (#199, U037). Steps written before are UTF-8 JSON (schema 1 and 2,
    /// first byte <c>{</c>), as scene events still are; every reader takes both. Little endian, a text is its UTF-8 length
    /// as a varint and its bytes: format byte (3), name, the assets as JSON (empty when none), object count, then per
    /// object its ID, its change type with bits 2 and 3 for a before and an after state, those states, the components
    /// added and removed, the property count, the properties' length in bytes, and per property its component (0 and a
    /// text the first time, afterwards its number), path, before and after.</summary>
    internal static class StepPayload
    {
        public const int Format = 3;
        private const int HasBefore = 4, HasAfter = 8;

        /// <summary>Whether <paramref name="payload"/> is binary and not JSON; <see cref="InvalidDataException"/> for a format
        /// newer than this Hindsight's.</summary>
        public static bool IsBinary(byte[] payload)
        {
            if (payload.Length == 0 || payload[0] == Format) return payload.Length > 0;
            if (payload[0] > Format && payload[0] < ' ' && payload[0] != '\t' && payload[0] != '\n' && payload[0] != '\r')
                throw new InvalidDataException("a step was written by a newer Hindsight (step format " + payload[0] + ")");
            return false;
        }

        /// <summary>A stored payload as the UTF-8 JSON a record's payload is.</summary>
        public static byte[] Json(byte[] stored) => IsBinary(stored) ? JournalStepWriter.Json(Read(stored)) : stored;

        [Serializable] private sealed class AssetList { public AssetChange[] assets; }

        public static byte[] Write(SceneStep step)
        {
            int values = 0;
            foreach (ObjectChange change in step.Objects) values += change.Properties.Count;
            var w = new Writer(256 + 256 * step.Objects.Count + 48 * values);
            var components = new Dictionary<string, int>(StringComparer.Ordinal);
            w.Byte(Format);
            w.Text(step.Name);
            w.Text(step.Assets.Count == 0 ? null : JsonUtility.ToJson(new AssetList { assets = step.Assets.ToArray() }));
            w.Int(step.Objects.Count);
            foreach (ObjectChange change in step.Objects)
            {
                w.Text(change.ObjectId);
                w.Byte((int)change.Type | (change.Before != null ? HasBefore : 0) | (change.After != null ? HasAfter : 0));
                if (change.Before != null) w.State(change.Before);
                if (change.After != null) w.State(change.After);
                w.Texts(change.ComponentsAdded);
                w.Texts(change.ComponentsRemoved);
                w.Int(change.Properties.Count);
                int length = w.Reserve();
                string last = null;
                int number = 0;
                foreach (PropertyChange property in change.Properties)
                {
                    string component = property.Component ?? string.Empty;
                    // One component's values come together and share its string, so most are found without a lookup.
                    if (ReferenceEquals(component, last) || components.TryGetValue(component, out number)) w.Int(number);
                    else
                    {
                        components.Add(component, number = components.Count + 1);
                        w.Int(0);
                        w.Text(component);
                    }
                    last = component;
                    w.Text(property.Path);
                    w.Text(property.Before);
                    w.Text(property.After);
                }
                w.Fill(length);
            }
            return w.ToArray();
        }

        /// <summary>The step <see cref="Write"/> wrote, with its scene, time and asset manifest left out (the record's metadata
        /// has them). As from JSON, a text or state that was null comes back empty. Without <paramref name="values"/> the
        /// properties are passed over. <see cref="InvalidDataException"/> when the bytes are not a step.</summary>
        public static SceneStep Read(byte[] payload, bool values = true)
        {
            var r = new Reader(payload);
            if (r.Byte() != Format) throw new InvalidDataException("a step's payload is not step format " + Format);
            var step = new SceneStep { Name = r.Text() };
            string assets = r.Text();
            if (assets.Length > 0)
            {
                try { step.Assets.AddRange(HindsightJson.FromJson<AssetList>(assets)?.assets ?? new AssetChange[0]); }
                catch (ArgumentException e) { throw new InvalidDataException("a step's assets are not JSON", e); }
            }
            var components = new List<string>();
            for (int objects = r.Count(9); objects > 0; objects--)
            {
                var change = new ObjectChange { ObjectId = r.Text() };
                int type = r.Byte();
                if ((type & 3) > (int)ObjectChangeType.Changed || type > (HasBefore | HasAfter | 3)) throw new InvalidDataException("a step's change type " + type + " is unknown");
                change.Type = (ObjectChangeType)(type & 3);
                change.Before = (type & HasBefore) != 0 ? r.State() : NoState();
                change.After = (type & HasAfter) != 0 ? r.State() : NoState();
                r.Texts(change.ComponentsAdded);
                r.Texts(change.ComponentsRemoved);
                int properties = r.Count(4), end = r.End();
                if (!values) r.At = end;
                else
                {
                    change.Properties.Capacity = properties;
                    for (; properties > 0; properties--)
                    {
                        int number = r.Int();
                        if (number == 0) { components.Add(r.Text()); number = components.Count; }
                        else if (number > components.Count) throw new InvalidDataException("a step's value names no component");
                        change.Properties.Add(new PropertyChange { Component = components[number - 1], Path = r.Text(), Before = r.Text(), After = r.Text() });
                    }
                    if (r.At != end) throw new InvalidDataException("a step's values do not end where they should");
                }
                step.Objects.Add(change);
            }
            if (r.At != payload.Length) throw new InvalidDataException("bytes left after a step");
            if (step.Objects.Count + step.Assets.Count == 0) throw new InvalidDataException("a step changes nothing");
            return step;
        }

        private static SceneObjectState NoState() => new SceneObjectState { name = string.Empty, parentId = string.Empty, componentTypes = new string[0] };

        private sealed class Writer
        {
            private byte[] bytes;
            private int at;

            public Writer(int capacity) => bytes = new byte[capacity];

            public byte[] ToArray() { Array.Resize(ref bytes, at); return bytes; }

            private void Need(int count) { if (count > bytes.Length - at) Array.Resize(ref bytes, Math.Max(bytes.Length * 2, at + count)); }

            public void Byte(int value) { Need(1); bytes[at++] = (byte)value; }

            public void Int(int value)
            {
                Need(5);
                uint v = (uint)value;
                for (; v > 0x7F; v >>= 7) bytes[at++] = (byte)(v | 0x80);
                bytes[at++] = (byte)v;
            }

            public int Reserve() { Need(4); at += 4; return at; }

            /// <summary>Puts the length written since <paramref name="from"/> in the 4 bytes reserved before it.</summary>
            public void Fill(int from)
            {
                int length = at - from;
                for (int i = 0; i < 4; i++) bytes[from - 4 + i] = (byte)(length >> 8 * i);
            }

            public void Text(string s)
            {
                int n = s == null ? 0 : s.Length;
                if (n < 0x80)
                {
                    // Nearly every text is short ASCII: its length is one byte and each character is one more.
                    Need(n + 1);
                    byte[] to = bytes;
                    int start = at + 1, i = 0;
                    for (; i < n; i++)
                    {
                        char c = s[i];
                        if (c > 0x7F) break;
                        to[start + i] = (byte)c;
                    }
                    if (i == n) { to[at] = (byte)n; at = start + n; return; }
                }
                int size = Encoding.UTF8.GetByteCount(s);
                Int(size);
                Need(size);
                at += Encoding.UTF8.GetBytes(s, 0, n, bytes, at);
            }

            public void Texts(List<string> texts)
            {
                Int(texts.Count);
                foreach (string text in texts) Text(text);
            }

            private void Float(float value)
            {
                byte[] b = BitConverter.GetBytes(value);
                Need(4);
                for (int i = 0; i < 4; i++) bytes[at++] = b[i];
            }

            public void State(SceneObjectState s)
            {
                Text(s.name);
                Text(s.parentId);
                Int(s.siblingIndex);
                Byte(s.active ? 1 : 0);
                for (int i = 0; i < 3; i++) Float(s.localPosition[i]);
                for (int i = 0; i < 4; i++) Float(s.localRotation[i]);
                for (int i = 0; i < 3; i++) Float(s.localScale[i]);
                string[] types = s.componentTypes ?? new string[0];
                Int(types.Length);
                foreach (string type in types) Text(type);
            }
        }

        private sealed class Reader
        {
            private readonly byte[] bytes;
            public int At;

            public Reader(byte[] bytes) => this.bytes = bytes;

            private void Need(int count) { if (count < 0 || count > bytes.Length - At) throw new InvalidDataException("a step is cut short"); }

            public int Byte() { Need(1); return bytes[At++]; }

            public int Int()
            {
                uint value = 0;
                for (int shift = 0; shift < 35; shift += 7)
                {
                    int b = Byte();
                    value |= (uint)(b & 0x7F) << shift;
                    if ((b & 0x80) == 0) return (int)value;
                }
                throw new InvalidDataException("a number in a step is damaged");
            }

            /// <summary>A count of things of at least <paramref name="size"/> bytes each, checked against the bytes left.</summary>
            public int Count(int size)
            {
                int count = Int();
                if (count < 0 || count > (bytes.Length - At) / size) throw new InvalidDataException("a count in a step is out of range");
                return count;
            }

            /// <summary>Where the next length's bytes end.</summary>
            public int End()
            {
                Need(4);
                int length = BitConverter.ToInt32(bytes, At);
                At += 4;
                Need(length);
                return At + length;
            }

            public string Text()
            {
                int length = Int();
                Need(length);
                string text = length == 0 ? string.Empty : Encoding.UTF8.GetString(bytes, At, length);
                At += length;
                return text;
            }

            public void Texts(List<string> into) { for (int count = Count(1); count > 0; count--) into.Add(Text()); }

            private float Float() { Need(4); float value = BitConverter.ToSingle(bytes, At); At += 4; return value; }

            public SceneObjectState State()
            {
                var s = new SceneObjectState { name = Text(), parentId = Text(), siblingIndex = Int(), active = Byte() != 0 };
                s.localPosition = new Vector3(Float(), Float(), Float());
                s.localRotation = new Quaternion(Float(), Float(), Float(), Float());
                s.localScale = new Vector3(Float(), Float(), Float());
                s.componentTypes = new string[Count(1)];
                for (int i = 0; i < s.componentTypes.Length; i++) s.componentTypes[i] = Text();
                return s;
            }
        }
    }
}
