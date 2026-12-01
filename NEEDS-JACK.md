# Needs Jack

Things only the owner can do or decide. Each item says exactly what is needed.

1. **The "history from existing files" brief never arrived.** On 2026-10-15 a clarification called
   "no fake history" referred to an earlier message describing a "history from existing files"
   feature (Find saved versions, importing saved versions from .blend1/.blend2, autosave and git,
   Walk the stack). That earlier message isn't in this session or in any other Claude session on this
   PC. The feature is being built from the clarification alone (it is detailed: dialog texts, rules,
   tests). If the earlier message had more (other sources, other buttons, priorities), please paste it
   again.

2. **Unity CI needs a Unity licence secret (#188).** The "Unity tests" workflow
   (`.github/workflows/unity.yml`, draft PR into `v2/unity-import`) runs the Unity tests through GameCI,
   which needs your Unity licence. Until it is there the workflow skips its test jobs and says why.
   On GitHub: Min3scon/Hindsight > Settings > Secrets and variables > Actions > New repository secret:
   - `UNITY_LICENSE`: open `%ProgramData%\Unity\Unity_lic.ulf` on this PC (Unity Hub signed in, the
     Personal licence active) in Notepad and paste the whole file. With Unity Pro or Plus, skip this one
     and add `UNITY_SERIAL` (your serial key) instead.
   - `UNITY_EMAIL` and `UNITY_PASSWORD`: the Unity account that owns that licence.
   Then Actions > Unity tests > Run workflow. Locally nothing is needed: `python tools/unity_tests.py full`.

   Decision with it: **Unity 2022.3 LTS support.** The package asks for Unity 6 (6000.0) and the tests
   run on 6000.0.56f1. Supporting 2022.3 LTS too means testing on it (add a 2022.3 version to
   `tools/unity_versions.json`; 2022.3.9f1 is installed here, the newest 2022.3 would be better) and
   fixing whatever Unity 6 API the code uses. Say yes or no.
