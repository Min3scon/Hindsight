using System.Collections.Generic;
using Hindsight.Data;
using UnityEditor;
using UnityEditor.Overlays;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UIElements;

namespace Hindsight.Editor
{
    [Overlay(typeof(SceneView), "Hindsight.Timeline", "Hindsight", true,
        defaultDockZone = DockZone.BottomToolbar, defaultDockPosition = DockPosition.Top,
        defaultLayout = Layout.HorizontalToolbar)]
    public sealed class HindsightTimelineOverlay : Overlay, ICreateHorizontalToolbar
    {
        private const float MaximumToolbarWidth = 1080f;
        private const float ToolbarRightInset = 8f;
        private const float MinimumTrackWidthForDividers = 96f;
        private const int MaximumVisibleSegments = 50;
        private IMGUIContainer content;

        public override void OnCreated()
        {
            HindsightSettings.Changed += Refresh;
            HindsightSceneCapture.HistoryChanged += RefreshHistory;
            // Asset loading and overlay layout have settled by the next editor update.
            EditorApplication.delayCall += Refresh;
        }

        public override void OnWillBeDestroyed()
        {
            HindsightSettings.Changed -= Refresh;
            HindsightSceneCapture.HistoryChanged -= RefreshHistory;
            EditorApplication.delayCall -= Refresh;
        }

        public override VisualElement CreatePanelContent() => CreateContent();
        public OverlayToolbar CreateHorizontalToolbarContent()
        {
            var toolbar = new OverlayToolbar();
            toolbar.style.minWidth = 0;
            toolbar.style.maxWidth = MaximumToolbarWidth;
            toolbar.style.flexGrow = 0;
            toolbar.style.flexShrink = 0;
            toolbar.Add(CreateContent());
            return toolbar;
        }

        private VisualElement CreateContent()
        {
            content = new IMGUIContainer(Draw);
            content.style.height = 24;
            content.style.width = MaximumToolbarWidth;
            content.style.minWidth = 0;
            content.style.maxWidth = MaximumToolbarWidth;
            content.style.flexGrow = 0;
            content.style.flexShrink = 0;
            content.RegisterCallback<GeometryChangedEvent>(OnContentGeometryChanged);
            return content;
        }

        private void OnContentGeometryChanged(GeometryChangedEvent evt)
        {
            // The IMGUI track uses the resolved width, so repaint when Unity reallocates
            // toolbar space after a dock resize or another overlay is added/removed.
            content?.MarkDirtyRepaint();
        }

        private void Refresh()
        {
            var prefs = HindsightSettings.Preferences;
            if (prefs != null) displayed = prefs.showTimeline;
            content?.MarkDirtyRepaint();
        }

        private void RefreshHistory() => content?.MarkDirtyRepaint();

        private void Draw()
        {
            var prefs = HindsightSettings.Preferences;
            if (prefs == null || !prefs.showTimeline) return;
            float availableWidth = GetAvailableToolbarWidth();
            SetToolbarWidth(availableWidth);
            var rect = GUILayoutUtility.GetRect(availableWidth, 24, GUILayout.ExpandWidth(false));
            bool compact = rect.width < 240;
            float padding = Mathf.Min(5, rect.width * 0.05f);
            float labelWidth = Mathf.Min(HindsightTimelineReplay.IsPreviewing ? 76 : 66, rect.width * 0.28f);
            float labelGap = Mathf.Min(8, rect.width * 0.04f);
            float countGap = Mathf.Min(6, rect.width * 0.03f);
            float rightInset = Mathf.Min(15, rect.width * 0.06f);
            var label = new Rect(rect.x + padding, rect.y + 3, labelWidth, 18);
            string buttonText = HindsightTimelineReplay.IsPreviewing
                ? compact ? "Exit" : "Exit Preview"
                : compact ? "H" : "Hindsight";
            if (GUI.Button(label, new GUIContent(buttonText,
                HindsightTimelineReplay.IsPreviewing ? "Return to the live scene" : "Open Hindsight Settings"), EditorStyles.toolbarButton))
            {
                if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
                else HindsightSettingsWindow.Open();
            }

            Scene activeScene = EditorSceneManager.GetActiveScene();
            HindsightSceneHistory records = HindsightTimelineReplay.GetHistory(activeScene, out _);
            int recordCount = records.Count;
            int selectedStep = HindsightTimelineReplay.IsPreviewing ? HindsightTimelineReplay.SelectedStep : HindsightTimelineReplay.Position(HindsightSceneCapture.GetSceneIdForHistory(activeScene), recordCount);
            float countWidth = Mathf.Min(prefs.showPosition ? 94 : 74, rect.width * 0.3f);
            float trackWidth = Mathf.Max(0, rect.width - padding - label.width - labelGap - countGap - rightInset - countWidth);
            var track = new Rect(label.xMax + labelGap, rect.y + 7, trackWidth, 10);
            var countLabel = new Rect(track.xMax + countGap, rect.y + 3, countWidth, 18);
            var grab = new Rect(label.xMax, track.y - 1, countLabel.x - label.xMax, track.height + 2);   // the gaps beside the track too (#651)
            int visibleSegments = GetVisibleSegmentCount(recordCount, track.width);
            int changesPerSegment = visibleSegments > 0
                ? Mathf.Max(1, Mathf.CeilToInt(recordCount / (float)visibleSegments))
                : 0;

            int controlId = GUIUtility.GetControlID(FocusType.Passive, track);
            Event currentEvent = Event.current;
            if (recordCount > 0 && currentEvent.type == EventType.MouseDown
                && currentEvent.button == 0 && grab.Contains(currentEvent.mousePosition))
            {
                int step = StepAtPosition(track, recordCount, currentEvent.mousePosition.x);
                if (HindsightTimelineReplay.IsPreviewing)
                    HindsightTimelineReplay.SetSelectedStep(step);
                else
                    HindsightTimelineReplay.BeginPreview(activeScene, step);
                GUIUtility.hotControl = controlId;
                currentEvent.Use();
            }
            else if (currentEvent.type == EventType.MouseDrag && GUIUtility.hotControl == controlId)
            {
                HindsightTimelineReplay.SetSelectedStep(StepAtPosition(track, recordCount, currentEvent.mousePosition.x));
                currentEvent.Use();
            }
            else if (currentEvent.type == EventType.MouseUp && GUIUtility.hotControl == controlId)
            {
                GUIUtility.hotControl = 0;
                currentEvent.Use();
            }
            else if (currentEvent.type == EventType.KeyDown && currentEvent.keyCode == KeyCode.Escape
                && HindsightTimelineReplay.IsPreviewing)
            {
                HindsightTimelineReplay.EndPreview();
                currentEvent.Use();
            }

            if (Event.current.type == EventType.Repaint)
            {
                var colours = prefs.colours;
                Color elapsed = colours != null ? colours.elapsed : new Color(1, 0.53f, 0);
                Color remaining = colours != null ? colours.remaining : new Color(0.36f, 0.30f, 0.28f);
                Color head = colours != null ? colours.playhead : new Color(1, 0.85f, 0.65f);
                Color divider = remaining;
                divider.a = 0.9f;
                float progress = recordCount > 0 ? Mathf.Clamp01(selectedStep / (float)recordCount) : 0;
                if (track.width > 0)
                {
                    GUI.DrawTexture(track, Texture2D.whiteTexture, ScaleMode.StretchToFill, true,
                        0, remaining, 0, 3);
                    float elapsedWidth = track.width * progress;
                    if (elapsedWidth > 0)
                    {
                        var elapsedTrack = new Rect(track.x, track.y, elapsedWidth, track.height);
                        GUI.DrawTexture(elapsedTrack, Texture2D.whiteTexture, ScaleMode.StretchToFill, true,
                            0, elapsed, 0, 3);
                    }
                }
                if (visibleSegments > 1)
                {
                    for (int segment = 1; segment < visibleSegments; segment++)
                    {
                        int step = (int)((long)recordCount * segment / visibleSegments);
                        float x = track.x + track.width * step / recordCount;
                        EditorGUI.DrawRect(new Rect(x, track.y + 1, 1, track.height - 2), divider);
                    }
                }
                if (track.width >= 2)
                {
                    EditorGUI.DrawRect(new Rect(Mathf.Clamp(track.x + track.width * progress - 1,
                        track.x, track.xMax - 2), track.y - 1, 2, track.height + 2), head);
                }
            }
            string countText = prefs.showPosition
                ? compact ? selectedStep.ToString("N0") + "/" + recordCount.ToString("N0") : selectedStep.ToString("N0") + " / " + recordCount.ToString("N0")
                : compact ? recordCount.ToString("N0") : recordCount.ToString("N0") + " steps";
            string granularity = visibleSegments > 0
                ? "Timeline dividers group about " + changesPerSegment.ToString("N0") + " changes per segment. "
                : track.width < MinimumTrackWidthForDividers
                    ? "Timeline dividers are hidden at this width. "
                    : string.Empty;
            GUI.Label(countLabel, new GUIContent(countText,
                "Recorded scene changes. Drag to preview any exact step. " + granularity
                + "Press Escape or Exit Preview to return."), EditorStyles.miniLabel);
        }

        private static int GetVisibleSegmentCount(int recordCount, float trackWidth)
        {
            if (recordCount <= 0 || trackWidth < MinimumTrackWidthForDividers) return 0;

            return Mathf.Min(MaximumVisibleSegments,
                Mathf.Min(Mathf.FloorToInt(trackWidth / 3f), recordCount));
        }

        private float GetAvailableToolbarWidth()
        {
            SceneView view = SceneView.currentDrawingSceneView ?? SceneView.lastActiveSceneView;
            if (view == null) return MaximumToolbarWidth;

            Rect viewBounds = view.rootVisualElement.worldBound;
            Rect contentBounds = content != null ? content.worldBound : default;
            float available = viewBounds.width > 0 && contentBounds.x >= viewBounds.x && contentBounds.x < viewBounds.xMax
                ? viewBounds.xMax - contentBounds.x - ToolbarRightInset
                : view.position.width - 100f;
            return Mathf.Clamp(available, 0, MaximumToolbarWidth);
        }

        private void SetToolbarWidth(float width)
        {
            if (content != null && Mathf.Abs(content.resolvedStyle.width - width) > 1f)
                content.style.width = width;

            VisualElement toolbar = content != null ? content.parent : null;
            if (toolbar is OverlayToolbar && Mathf.Abs(toolbar.resolvedStyle.width - width) > 1f)
                toolbar.style.width = width;
        }

        private static int StepAtPosition(Rect track, int count, float x)
            => Mathf.Clamp(Mathf.RoundToInt(Mathf.InverseLerp(track.x, track.xMax, x) * count), 0, count);
    }
}
