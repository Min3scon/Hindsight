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
        private TimelineMessageAction pending;

        [MenuItem(MenuPath)]
        public static void Open()
        {
            var w = GetWindow<HindsightTimelineWindow>();
            w.titleContent = new GUIContent(TimelineTexts.WindowTitle);
            w.minSize = new Vector2(240, 120);
            w.Show();
        }

        internal void CreateGUI()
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
            // Blender's History Menu (#274).
            if (vm != null)
                foreach (TimelineMenuItem item in vm.MenuItems())
                {
                    var content = new GUIContent(item.Text);
                    TimelineMessageAction action = item.Action;
                    if (item.Enabled) menu.AddItem(content, item.On, () => RunAction(action));
                    else menu.AddDisabledItem(content, item.On);
                }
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
            vm = new TimelineViewModel(TimelineSources.Current)
            {
                UseGlobal = prefs != null && prefs.globalHistory,
                RecordingEnabled = prefs == null || prefs.recordingEnabled,
                Confirm = (title, question) => EditorUtility.DisplayDialog(title, question, title, "Cancel")
            };
            OnSelectionChanged();
            view = new TimelineView(vm, prefs != null ? prefs.colours : null);
            view.ActionRequested += RunAction;
            vm.Changed += () =>
            {
                if (prefs == null || prefs.globalHistory == vm.UseGlobal) return;
                prefs.globalHistory = vm.UseGlobal;
                HindsightSettingsStore.Save(prefs, HindsightSettings.StorePath);   // not HindsightSettings.Save: nothing but this window reads it
            };
            rootVisualElement.Add(view);
            size = HindsightHistoryLimits.ReadoutLabel();   // #273: the scene's steps and the history's size, and the warning near the budget
            rootVisualElement.Add(size);
            if (pending == TimelineMessageAction.None) return;
            TimelineMessageAction action = pending;
            pending = TimelineMessageAction.None;
            RunAction(action);
        }

        internal TimelineView View => view;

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

        /// <summary>A message's button or a History Menu item: the view model's own, else carried out here.</summary>
        internal void RunAction(TimelineMessageAction action)
        {
            if (vm == null)
            {
                pending = action;   // opened from Tools > Hindsight: runs once the window has built its view
                return;
            }
            if (vm.Run(action)) return;
            foreach (TimelineMenuItem item in vm.MenuItems())
                if (item.Action == action && !item.Enabled) return;   // Tools > Hindsight isn't greyed out
            switch (action)
            {
                case TimelineMessageAction.GoToStep:
                    view.ShowGoTo();
                    break;
                case TimelineMessageAction.CopyDiagnostics:
                    EditorGUIUtility.systemCopyBuffer = vm.Diagnostics();
                    ShowNotification(new GUIContent(TimelineTexts.DiagnosticsCopied));
                    break;
                default:
                    HindsightHelp.Run(action);
                    break;
            }
        }

        /// <summary>Tools > Hindsight's History Menu items act on the timeline window, opening it if needed.</summary>
        internal static void RunFromTools(TimelineMessageAction action)
        {
            Open();
            GetWindow<HindsightTimelineWindow>().RunAction(action);
        }

        [MenuItem(HindsightHelp.ToolsMenu + TimelineTexts.GlobalToggle, false, 1)]
        private static void ToolsGlobal()
        {
            if (!Array.Exists(Resources.FindObjectsOfTypeAll<HindsightTimelineWindow>(), w => w.view != null))
                HindsightSettings.Preferences.globalHistory = false;   // no window shows the tick, so the item turns it on, never off
            RunFromTools(TimelineMessageAction.UseGlobal);
        }

        [MenuItem(HindsightHelp.ToolsMenu + TimelineTexts.GoToStep, false, 2)]
        private static void ToolsGoTo() => RunFromTools(TimelineMessageAction.GoToStep);

        [MenuItem(HindsightHelp.ToolsMenu + TimelineTexts.DeleteEarlierSteps, false, 20)]
        private static void ToolsDeleteEarlier() => RunFromTools(TimelineMessageAction.DeleteEarlierSteps);

        [MenuItem(HindsightHelp.ToolsMenu + TimelineTexts.ClearHistory, false, 21)]
        private static void ToolsClear() => RunFromTools(TimelineMessageAction.ClearHistory);
    }
}
