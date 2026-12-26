using System.Collections.Generic;
using UnityEngine;

namespace Hindsight.Editor
{
    public enum HindsightTimelapseResolution
    {
        HD720,
        FullHD1080,
        QHD1440,
        UHD4K
    }

    public enum HindsightCaptureCamera
    {
        SceneView,
        Perspective,
        Orthographic,
        TopDown,
        Front,
        Side
    }

    public enum HindsightTimelapseFormat
    {
        MP4,
        GIF
    }

    /// <summary>The MP4's codec (#173, #174): H.264 by default (#283 decision 27), H.265 smaller, AV1 the smallest (not every player has either); H.264 plays
    /// everywhere. Through an ffmpeg on PATH; without one, Unity's MediaEncoder writes H.264.</summary>
    public enum HindsightVideoCodec
    {
        H265,
        AV1,
        H264
    }

    public sealed class HindsightPreferences : ScriptableObject
    {
        [Tooltip("Record everything Hindsight captures in Edit Mode scenes. On by default. The choice is kept for this "
                 + "project in UserSettings/Hindsight/Settings.asset, so package updates keep it.")]
        public bool recordingEnabled = true;
        // #271: what is left out. A left-out object (and everything below it) makes no step and jumps leave it alone.
        [Tooltip("Objects with one of these tags, and everything below them, are not recorded.")]
        public List<string> leaveOutTags = new List<string>();
        [Tooltip("Objects on these layers, and everything below them, are not recorded.")]
        public LayerMask leaveOutLayers;
        [Tooltip("Objects whose name matches one of these (* and ? as wildcards, case ignored), and everything below them, are not recorded.")]
        public List<string> leaveOutNames = new List<string>();
        [Tooltip("Objects with a component of one of these types (a name such as Terrain, or a full name), and everything below them, are not recorded.")]
        public List<string> leaveOutComponents = new List<string>();
        [Tooltip("Assets in these folders (such as Assets/Generated) are not recorded.")]
        public List<string> leaveOutFolders = new List<string>();
        /// <summary>History IDs of the objects switched off in their Inspector's Hindsight panel.</summary>
        [HideInInspector] public List<string> leftOutObjects = new List<string>();
        public bool showTimeline = true;
        public bool showPosition;
        [Min(16), Tooltip("Maximum scene-history operations applied during each Editor update while scrubbing. Lower values keep the Editor more responsive on large histories.")]
        public int previewOperationsPerUpdate = 256;
        [Range(1, 128), Tooltip("Maximum scene root objects cloned during each Editor update when opening a preview.")]
        public int previewRootsPerUpdate = 8;
        [Tooltip("Project-relative folder where Hindsight timelapses are saved.")]
        public string timelapseOutputFolder = "Assets/Plugins/Hindsight/Exports";
        /// <summary>#185: 10 minutes at 30 fps; every step of a shorter history is a frame.</summary>
        internal const int MaxTimelapseFrames = 18000;
        [Range(2, MaxTimelapseFrames), Tooltip("Every step is a frame up to this limit; past it, steps are sampled evenly across the history.")]
        public int timelapseFrameCount = MaxTimelapseFrames;
        [Tooltip("File format used for the captured timelapse.")]
        public HindsightTimelapseFormat timelapseFormat = HindsightTimelapseFormat.MP4;
        [Tooltip("The MP4's codec: H.264 by default (plays everywhere; #283 decision 27), H.265 smaller, AV1 the smallest (not every player has either). It needs an ffmpeg on PATH; without one Unity writes H.264.")]
        public HindsightVideoCodec timelapseCodec = HindsightVideoCodec.H264;
        [Tooltip("Number of newest timeline steps to retain when clearing history. -1 clears all steps.")]
        public int keepLastTimelineSteps = -1;
        [Tooltip("Off (the default, #283 decision 40): no step is ever dropped and the readout only warns when the history nears the disk size below. On: the two limits below drop the oldest steps.")]
        public bool limitHistory = false;
        [Min(1), Tooltip("With the limits on: most steps kept for one scene, up to 100,000 (Blender's Steps per object). Past it the oldest go, from a checkpoint, so every step kept still restores.")]
        public int maxStepsPerScene = HindsightHistoryLimits.DefaultMaxSteps;
        [Min(16), Tooltip("Most disk space the history takes, in MB: the journal, the scenes' .hindsight files and the stored asset versions. Warns near it; with the limits on, past it the oldest steps go, with the asset versions only they used.")]
        public int diskBudgetMB = HindsightHistoryLimits.DefaultDiskBudgetMB;
        [Tooltip("Output dimensions for the Hindsight capture.")]
        public HindsightTimelapseResolution timelapseResolution = HindsightTimelapseResolution.HD720;
        [Tooltip("Camera view used when rendering the Hindsight timelapse.")]
        public HindsightCaptureCamera captureCamera = HindsightCaptureCamera.SceneView;
        [Tooltip("History object ID of the scene object the timelapse camera should follow. Empty uses the Scene View pivot.")]
        public string timelapseCenterPointId = string.Empty;
        public HindsightColours colours;
        /// <summary>The first-run notice was shown in this project (<see cref="HindsightWelcome"/>); not a setting.</summary>
        [HideInInspector] public bool welcomed;
        [HideInInspector] public bool globalHistory;     // the timeline window's Global history tick, as it was left (#652)
    }
}
