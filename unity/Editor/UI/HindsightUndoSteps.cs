using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>The Unity Undo group of every step recorded in this Editor session and the position it left its scene at,
    /// so Unity's undo and redo move the scene's position (#178) instead of recording steps. A ScriptableSingleton lives
    /// through domain reloads, as Unity's undo stack does; neither outlives the Editor session.</summary>
    internal sealed class HindsightUndoSteps : ScriptableSingleton<HindsightUndoSteps>
    {
        // shortcut: the oldest groups are forgotten past this many steps (Unity's undo stack is bounded by memory,
        // not by a count); an undo that far back records its changes as a step instead. Raise it if that shows up.
        private const int Limit = 4096;

        [Serializable]
        private struct Entry
        {
            public int group;
            public string sceneId;
            public int step;        // the scene's position just after the step
            public bool undone;
            public int undoneBy;
        }

        [SerializeField] private List<Entry> entries = new List<Entry>();
        // The undone group whose last changes had no step yet (#522): the first that Unity's redo meets, so there is only one.
        [SerializeField] internal int rest = -1;

        /// <summary>The open scene got a new ID (#522): undoing a step from before still moves its cursor.</summary>
        internal void Renamed(string from, string to)
        {
            for (int i = 0; i < entries.Count; i++)
                if (entries[i].sceneId == from) { Entry entry = entries[i]; entry.sceneId = to; entries[i] = entry; }
        }

        /// <summary>A step just written for <paramref name="group"/>, leaving its scene at <paramref name="step"/>. A new
        /// Undo group clears Unity's redo.</summary>
        internal void Recorded(int group, string sceneId, int step)
        {
            entries.RemoveAll(entry => entry.undone);
            rest = -1;
            entries.Add(new Entry { group = group, sceneId = sceneId, step = step });
            if (entries.Count > Limit) entries.RemoveRange(0, entries.Count - Limit);
        }

        /// <summary>Unity undid or redid <paramref name="group"/>: calls <paramref name="move"/> with the scene and the
        /// position of each step that goes with it (its position after it: undo goes one before) and returns how many did.</summary>
        internal int Move(int group, bool redo, Action<string, int> move)
        {
            int moved = 0;
            if (!redo)
            {
                // Undo is last in, first out, and a collapsed group reports its first group number, so every step
                // still applied from that group on belongs to it.
                for (int i = entries.FindLastIndex(entry => !entry.undone); i >= 0 && entries[i].group >= group; i--, moved++)
                {
                    Entry entry = entries[i];
                    entry.undone = true;
                    entry.undoneBy = group;
                    entries[i] = entry;
                    move(entry.sceneId, entry.step);
                }
                return moved;
            }
            for (int i = entries.FindIndex(entry => entry.undone); i >= 0 && i < entries.Count && entries[i].undoneBy == group; i++, moved++)
            {
                Entry entry = entries[i];
                entry.undone = false;
                entries[i] = entry;
                move(entry.sceneId, entry.step);
            }
            return moved;
        }

        /// <summary>The scenes and positions <see cref="Move"/> would go by, without moving anything.</summary>
        internal void Look(int group, bool redo, Action<string, int> look)
        {
            var before = new List<Entry>(entries);
            Move(group, redo, look);
            entries = before;
        }

        /// <summary>The scene's history was cleared: its steps can no longer be undone into.</summary>
        internal void Forget(string sceneId) => entries.RemoveAll(entry => entry.sceneId == sceneId);

        /// <summary>The scene's oldest <paramref name="dropped"/> steps went (#273): the positions move with them, and a step
        /// whose undo would go into the dropped part can no longer be undone into.</summary>
        internal void Shift(string sceneId, int dropped)
        {
            entries.RemoveAll(entry => entry.sceneId == sceneId && entry.step <= dropped);
            for (int i = 0; i < entries.Count; i++)
            {
                if (entries[i].sceneId != sceneId) continue;
                Entry entry = entries[i];
                entry.step -= dropped;
                entries[i] = entry;
            }
        }
    }
}
