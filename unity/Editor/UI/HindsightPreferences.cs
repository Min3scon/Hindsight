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
        [Tooltip("Record changes to your scenes while you edit, not in Play Mode. On by default. Saved in "
                 + "UserSettings/Hindsight/Settings.asset, so updating Hindsight keeps your choice.")]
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
        [Min(16), Tooltip("How much history is applied in each Editor update while you drag. Higher gets there sooner; lower keeps the Editor smoother.")]
        public int previewOperationsPerUpdate = 256;
        [Range(1, 128), Tooltip("How many top-level objects are copied in each Editor update when a preview opens. Higher opens sooner; lower keeps the Editor smoother.")]
        public int previewRootsPerUpdate = 8;
        [Tooltip("The folder in this project where time lapses are saved.")]
        public string timelapseOutputFolder = "Assets/Plugins/Hindsight/Exports";
        /// <summary>#185: 10 minutes at 30 fps; every step of a shorter history is a frame.</summary>
        internal const int MaxTimelapseFrames = 18000;
        [Range(2, MaxTimelapseFrames), Tooltip("Every step gets a frame up to this number. A longer history uses evenly spaced steps, so some steps aren't shown.")]
        public int timelapseFrameCount = MaxTimelapseFrames;
        [Tooltip("The file format of the time lapse.")]
        public HindsightTimelapseFormat timelapseFormat = HindsightTimelapseFormat.MP4;
        [Tooltip("H.264 plays everywhere. H.265 is smaller and AV1 the smallest, but not every player can play them. Both need ffmpeg on PATH; without it the video is H.264.")]
        public HindsightVideoCodec timelapseCodec = HindsightVideoCodec.H264;
        [Tooltip("How many of the newest steps Clear history keeps. -1 deletes them all.")]
        public int keepLastTimelineSteps = -1;
        [Tooltip("Off by default: no steps are deleted, and you get a warning when the history nears the disk size below. On: the oldest steps are deleted to stay under the two limits below. This can't be undone.")]
        public bool limitHistory = false;
        [Min(1), Tooltip("With Limit History on: the most steps kept for each scene, up to 100,000. Beyond that the oldest are deleted; you can still jump to every step that is left.")]
        public int maxStepsPerScene = HindsightHistoryLimits.DefaultMaxSteps;
        [Min(16), Tooltip("The disk space for the whole history, in MB. You get a warning near it. With Limit History on, the oldest steps are deleted once it is full, with the stored asset copies only they used.")]
        public int diskBudgetMB = HindsightHistoryLimits.DefaultDiskBudgetMB;
        [Tooltip("The picture size of the time lapse.")]
        public HindsightTimelapseResolution timelapseResolution = HindsightTimelapseResolution.HD720;
        [Tooltip("Camera view used when rendering the Hindsight timelapse.")]
        public HindsightCaptureCamera captureCamera = HindsightCaptureCamera.SceneView;
        [Tooltip("History object ID of the scene object the timelapse camera should follow. Empty uses the Scene View pivot.")]
        public string timelapseCenterPointId = string.Empty;
        public HindsightColours colours;
        /// <summary>The first-run notice was shown in this project (<see cref="HindsightWelcome"/>); not a setting.</summary>
        [HideInInspector] public bool welcomed;
    }
}
