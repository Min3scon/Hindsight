using Hindsight.Editor.Preferences;
using UnityEditor;

namespace Hindsight.Editor
{
    /// <summary>Edit > Preferences > Hindsight: every setting, where Unity users look for them (#176), drawn by
    /// <see cref="HindsightPreferencesPage"/> (#186). It edits the same settings as Window > Hindsight Settings, kept for
    /// this project in <see cref="HindsightSettings.StorePath"/>.</summary>
    public static class HindsightSettingsProvider
    {
        [SettingsProvider]
        public static SettingsProvider Create()
        {
            return new SettingsProvider("Preferences/Hindsight", SettingsScope.User,
                new[] { "Hindsight", "Record Everything", "Record", "History", "Timeline", "Timelapse", "Time-lapse",
                    "Preview", "Colours", "Scrub" })
            {
                activateHandler = (_, root) => root.Add(HindsightPreferencesPage.Build(HindsightSettings.Preferences))
            };
        }
    }
}
