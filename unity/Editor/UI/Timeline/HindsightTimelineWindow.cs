using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor.Timeline
{
    /// <summary>Where the timeline reads its history: the active Scene's (<see cref="SceneHistorySource"/>) unless
    /// <see cref="Use"/> swaps in another.</summary>
    public static class TimelineSources
    {
        private static ITimelineSource current;

        public static ITimelineSource Current => current ?? (current = new SceneHistorySource());

        /// <summary>Raised after <see cref="Use"/> swaps the source; open timeline windows rebind to it.</summary>
        public static event Action CurrentChanged;

        public static void Use(ITimelineSource source)
        {
            if (current != source) (current as IDisposable)?.Dispose();
            current = source;
            CurrentChanged?.Invoke();
        }
    }

    /// <summary>Window > Hindsight > Timeline: the dockable history slider and step list.</summary>
    public sealed class HindsightTimelineWindow : EditorWindow, IHasCustomMenu
    {
        public const string MenuPath = "Window/Hindsight/Timeline";

        private TimelineViewModel vm;
        private TimelineView view;
        private UnityEngine.UIElements.Label size;

        [MenuItem(MenuPath)]
        public static void Open()
        {
            var w = GetWindow<HindsightTimelineWindow>();
            w.titleContent = new GUIContent(TimelineTexts.WindowTitle);
            w.minSize = new Vector2(240, 120);
            w.Show();
        }

        private void CreateGUI()
        {
            titleContent = new GUIContent(TimelineTexts.WindowTitle);
            Bind();
            TimelineSources.CurrentChanged += Bind;
            Selection.selectionChanged += OnSelectionChanged;
            HindsightSettings.Changed += OnSettingsChanged;
        }

        private void OnDisable()
        {
            TimelineSources.CurrentChanged -= Bind;
            Selection.selectionChanged -= OnSelectionChanged;
            HindsightSettings.Changed -= OnSettingsChanged;
            Unbind();
        }

        public void AddItemsToMenu(GenericMenu menu)
        {
            menu.AddItem(new GUIContent("Hindsight preferences"), false,
                () => SettingsService.OpenUserPreferences("Preferences/Hindsight"));
            // Editing after a jump back starts a branch (#197): each one can be restored from here.
            ITimelineSource source = TimelineSources.Current;
            IReadOnlyList<string> branches = source.Branches(out string current);
            for (int i = 0; i < branches.Count; i++)
            {
                string branch = branches[i];
                menu.AddItem(new GUIContent(TimelineTexts.BranchItem(i, branch)), branch == current, () => source.JumpToBranch(branch));
            }
        }

        private void Bind()
        {
            Unbind();
            var prefs = HindsightSettings.Preferences;
            vm = new TimelineViewModel(TimelineSources.Current) { RecordingEnabled = prefs == null || prefs.recordingEnabled };
            OnSelectionChanged();
            view = new TimelineView(vm, prefs != null ? prefs.colours : null);
            view.ActionRequested += OnAction;
            rootVisualElement.Add(view);
            size = HindsightHistoryLimits.ReadoutLabel();   // #273: the scene's steps and the history's size, and the warning near the budget
            rootVisualElement.Add(size);
        }

        private void Unbind()
        {
            if (view != null)
            {
                view.Dispose();
                view.RemoveFromHierarchy();
                view = null;
            }
            vm?.Dispose();
            vm = null;
            size?.RemoveFromHierarchy();
            size = null;
        }

        private void OnSelectionChanged()
        {
            if (vm == null) return;
            var go = Selection.activeGameObject;
            if (go == null || EditorUtility.IsPersistent(go))
            {
                vm.SelectObject(null, null);
                return;
            }
            vm.SelectObject(HindsightSceneCapture.GetObjectIdForHistory(go), go.name);
        }

        private void OnSettingsChanged()
        {
            var prefs = HindsightSettings.Preferences;
            if (vm != null) vm.RecordingEnabled = prefs == null || prefs.recordingEnabled;
        }

        private void OnAction(TimelineMessageAction action)
        {
            switch (action)
            {
                case TimelineMessageAction.CopyDiagnostics:
                    EditorGUIUtility.systemCopyBuffer = vm.Diagnostics();
                    ShowNotification(new GUIContent("Diagnostics copied"));
                    break;
                case TimelineMessageAction.TurnOnRecording:
                    var prefs = HindsightSettings.Preferences;
                    if (prefs == null) return;
                    Undo.RecordObject(prefs, "Turn on Hindsight recording");
                    prefs.recordingEnabled = true;
                    EditorUtility.SetDirty(prefs);
                    HindsightSettings.Save();
                    break;
            }
        }
    }
}
