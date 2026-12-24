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
            public string branch;   // the line the step is on: a change after an undo starts another one
            public int step;        // the scene's position just after the step
            public bool undone;
            public int undoneBy;
        }

        [SerializeField] private List<Entry> entries = new List<Entry>();
        // The undone group whose last changes had no step yet (#522): the first that Unity's redo meets, so there is only one.
        [SerializeField] internal int rest = -1;
        // Objects a script made without Undo whose step an undo went past (#522): Unity leaves them in the scene.
        [SerializeField] internal List<string> stays = new List<string>();

        /// <summary>The open scene got a new ID (#522): undoing a step from before still moves its cursor.</summary>
        internal void Renamed(string from, string to)
        {
            for (int i = 0; i < entries.Count; i++)
                if (entries[i].sceneId == from) { Entry entry = entries[i]; entry.sceneId = to; entries[i] = entry; }
        }

        /// <summary>A step just written for <paramref name="group"/>, leaving its scene at <paramref name="step"/>. What was
        /// undone stays known: a script's change without Undo leaves Unity's redo as it was (#522).</summary>
        internal void Recorded(int group, string sceneId, string branch, int step)
        {
            Parted(sceneId);
            entries.Add(new Entry { group = group, sceneId = sceneId, branch = branch, step = step });
            if (entries.Count > Limit) entries.RemoveRange(0, entries.Count - Limit);
        }

        /// <summary>A step was written after an undo: the group that comes back with a rest gets its step after that one.</summary>
        internal void Parted(string sceneId)
        {
            if (rest >= 0) entries.RemoveAll(entry => entry.undone && entry.undoneBy == rest && entry.sceneId == sceneId);
        }

        /// <summary>Unity undid or redid <paramref name="group"/>: calls <paramref name="move"/> with the scene, the line and the
        /// position of each step that goes with it (its position after it: undo goes one before) and returns how many did.</summary>
        internal int Move(int group, bool redo, Action<string, string, int> move)
        {
            int moved = 0;
            if (!redo)
            {
                // Undo is last in, first out, and a collapsed group reports its first group number, so every step
                // still applied from that group on belongs to it.
                for (int i = entries.Count - 1; i >= 0; i--)
                {
                    Entry entry = entries[i];
                    if (entry.undone) continue;
                    if (entry.group < group) break;
                    moved++;
                    entry.undone = true;
                    entry.undoneBy = group;
                    entries[i] = entry;
                    move(entry.sceneId, entry.branch, entry.step);
                }
                return moved;
            }
            // Last again, also after a script's step written since the undo: the next undo takes it first.
            List<Entry> back = entries.FindAll(entry => entry.undone && entry.undoneBy == group);
            entries.RemoveAll(entry => entry.undone && entry.undoneBy == group);
            foreach (Entry undone in back)
            {
                Entry entry = undone;
                entry.undone = false;
                entries.Add(entry);
                move(entry.sceneId, entry.branch, entry.step);
            }
            return back.Count;
        }

        /// <summary>The scenes and positions <see cref="Move"/> would go by, without moving anything.</summary>
        internal void Look(int group, bool redo, Action<string, string, int> look)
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
