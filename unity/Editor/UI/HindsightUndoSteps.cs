using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>The Unity Undo group of every step recorded in this Editor session, so Unity's undo and redo
    /// move the Hindsight cursor instead of recording steps. A ScriptableSingleton lives through domain reloads,
    /// as Unity's undo stack does; neither outlives the Editor session.</summary>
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
            public bool undone;
            public int undoneBy;
        }

        [SerializeField] private List<Entry> entries = new List<Entry>();

        /// <summary>Steps just written for one Undo group, one per scene. A new Undo group clears Unity's redo.</summary>
        internal void Recorded(int group, IEnumerable<string> sceneIds)
        {
            entries.RemoveAll(entry => entry.undone);
            foreach (string sceneId in sceneIds) entries.Add(new Entry { group = group, sceneId = sceneId });
            if (entries.Count > Limit) entries.RemoveRange(0, entries.Count - Limit);
        }

        /// <summary>Unity undid or redid <paramref name="group"/>: calls <paramref name="move"/> with the scene of
        /// each step that goes with it and returns how many did.</summary>
        internal int Move(int group, bool redo, Action<string> move)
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
                    move(entry.sceneId);
                }
                return moved;
            }
            for (int i = entries.FindIndex(entry => entry.undone); i >= 0 && i < entries.Count && entries[i].undoneBy == group; i++, moved++)
            {
                Entry entry = entries[i];
                entry.undone = false;
                entries[i] = entry;
                move(entry.sceneId);
            }
            return moved;
        }

        /// <summary>The scene's history was cleared: its steps can no longer be undone into.</summary>
        internal void Forget(string sceneId) => entries.RemoveAll(entry => entry.sceneId == sceneId);
    }
}
