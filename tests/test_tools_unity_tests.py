import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Tests for tools/unity_tests.py (the Unity test runner: tiers, NUnit result parsing, editor and
project selection, the CI report). No bpy and no Unity: everything runs on sample files.
"""
import io
import json
import re
import shutil
import tempfile
import traceback
from contextlib import redirect_stdout

from tools import unity_smoke as us
from tools import unity_tests as ut

XML = """<?xml version="1.0" encoding="utf-8"?>
<test-run id="2" testcasecount="5" result="Failed" total="5" passed="2" failed="2" inconclusive="0" skipped="1">
  <test-suite type="Assembly" name="Hindsight.Editor.Tests.dll" result="Failed">
    <test-suite type="TestFixture" name="BaselineRecordingTests" result="Failed">
      <test-case name="Moves" fullname="Hindsight.Editor.Tests.BaselineRecordingTests.Moves"
                 result="Passed" duration="0.250" />
      <test-case name="Creates" fullname="Hindsight.Editor.Tests.BaselineRecordingTests.Creates"
                 result="Passed" duration="1.5" />
      <test-case name="Deletes" fullname="Hindsight.Editor.Tests.BaselineRecordingTests.Deletes"
                 result="Failed" duration="0.1">
        <failure><message><![CDATA[  Expected: 2
  But was:  1
]]></message><stack-trace><![CDATA[at Deletes () [0x0] in Tests.cs:70]]></stack-trace></failure>
      </test-case>
      <test-case name="Later" fullname="Hindsight.Editor.Tests.BaselineRecordingTests.Later"
                 result="Skipped" label="Ignored" duration="0" />
      <test-case name="Unsure" fullname="Hindsight.Editor.Tests.BaselineRecordingTests.Unsure"
                 result="Inconclusive" duration="0.01" />
    </test-suite>
  </test-suite>
</test-run>
"""

EMPTY_XML = '<?xml version="1.0"?><test-run id="2" testcasecount="0" result="Passed" total="0"></test-run>'
PASS_XML = XML.split('<test-case name="Deletes"')[0] + "</test-suite></test-suite></test-run>"


def _tmp():
    d = tempfile.mkdtemp(prefix="hs-unity-tests-")
    return d


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def test_parse_results_reads_every_case():
    cases = ut.parse_results(XML)
    assert [c["name"] for c in cases] == [
        "Hindsight.Editor.Tests.BaselineRecordingTests." + n for n in ("Moves", "Creates", "Deletes", "Later", "Unsure")]
    assert [c["status"] for c in cases] == ["pass", "pass", "fail", "skip", "fail"], cases
    assert cases[0]["seconds"] == 0.25 and cases[1]["seconds"] == 1.5
    assert "Expected: 2" in cases[2]["message"] and "But was:  1" in cases[2]["message"]
    assert "Tests.cs:70" in cases[2]["message"]
    print("PASS test_parse_results_reads_every_case")


def test_inconclusive_is_never_a_pass():
    unsure = [c for c in ut.parse_results(XML) if c["name"].endswith("Unsure")][0]
    assert unsure["status"] == "fail"
    print("PASS test_inconclusive_is_never_a_pass")


def test_case_lines_look_like_the_blender_runner():
    lines = ut.case_lines(ut.parse_results(XML))
    assert lines[0] == "PASS Hindsight.Editor.Tests.BaselineRecordingTests.Moves 0.2s" or \
        lines[0] == "PASS Hindsight.Editor.Tests.BaselineRecordingTests.Moves 0.3s", lines[0]
    assert lines[2].startswith("FAIL Hindsight.Editor.Tests.BaselineRecordingTests.Deletes")
    assert any(line.startswith("    ") and "Expected: 2" in line for line in lines)
    assert any(line.startswith("SKIP Hindsight.Editor.Tests.BaselineRecordingTests.Later") for line in lines)
    print("PASS test_case_lines_look_like_the_blender_runner")


def test_tiers():
    assert ut.TIERS["fast"] == ["editmode"]
    assert ut.TIERS["full"] == ["editmode", "playmode", "corpus"]
    for part in ("editmode", "playmode", "corpus"):
        assert ut.TIERS[part] == [part]
    print("PASS test_tiers")


def test_command_for_the_fast_edit_mode_part():
    cmd = ut.build_command("Unity.exe", "proj", "editmode", "r.xml", "r.log", fast=True)
    assert cmd[0] == "Unity.exe"
    for flag in ("-batchmode", "-nographics", "-runTests"):
        assert flag in cmd, cmd
    assert "-quit" not in cmd                       # -runTests exits by itself; -quit cuts it short
    assert cmd[cmd.index("-projectPath") + 1] == "proj"
    assert cmd[cmd.index("-testPlatform") + 1] == "EditMode"
    assert cmd[cmd.index("-testResults") + 1] == "r.xml"
    assert cmd[cmd.index("-logFile") + 1] == "r.log"
    assert cmd[cmd.index("-testCategory") + 1] == "!Slow"
    print("PASS test_command_for_the_fast_edit_mode_part")


def test_command_for_the_full_play_mode_part_with_a_filter_and_graphics():
    cmd = ut.build_command("Unity", "p", "playmode", "x.xml", "x.log", fast=False, filt="Baseline", graphics=True)
    assert cmd[cmd.index("-testPlatform") + 1] == "PlayMode"
    assert "-testCategory" not in cmd
    assert "-nographics" not in cmd
    assert cmd[cmd.index("-testFilter") + 1] == "Baseline"
    print("PASS test_command_for_the_full_play_mode_part_with_a_filter_and_graphics")


def test_the_full_tier_renders_so_the_time_lapse_clips_run():
    # The review on #173, problem 9: -nographics on every run left each rendered time-lapse clip Ignored.
    assert "-nographics" not in ut.build_command("Unity", "p", "editmode", "x.xml", "x.log", fast=False)
    assert "-nographics" in ut.build_command("Unity", "p", "editmode", "x.xml", "x.log", fast=False, graphics=False)
    assert "-nographics" in ut.build_command("Unity", "p", "editmode", "x.xml", "x.log", fast=True)
    print("PASS test_the_full_tier_renders_so_the_time_lapse_clips_run")


def test_project_version():
    text = "m_EditorVersion: 6000.0.56f1\nm_EditorVersionWithRevision: 6000.0.56f1 (abc)\n"
    assert ut.project_version_from_text(text) == "6000.0.56f1"
    assert ut.project_version(ut.TEST_PROJECT) == "6000.0.56f1"
    print("PASS test_project_version")


def test_all_picks_installed_editors_of_supported_series_only():
    installed = {"2021.3.39f1": "a", "2022.3.9f1": "b", "6000.0.56f1": "c", "6000.0.60f1": "d", "6000.1.2f1": "e"}
    got = ut.select_editors(installed, ["6000.0.56f1"])
    assert got == [("6000.0.56f1", "c"), ("6000.0.60f1", "d")], got
    assert ut.select_editors(installed, ["6000.0.56f1", "2022.3.62f1"])[0] == ("2022.3.9f1", "b")
    print("PASS test_all_picks_installed_editors_of_supported_series_only")


def test_supported_versions_file():
    versions = ut.supported_versions()
    assert versions and versions[0] == ut.project_version(ut.TEST_PROJECT), versions
    out = io.StringIO()
    with redirect_stdout(out):
        rc = ut.main(["versions", "--json"])
    assert rc == 0 and json.loads(out.getvalue()) == versions
    print("PASS test_supported_versions_file")


def test_test_assemblies_by_platform():
    d = _tmp()
    try:
        _write(os.path.join(d, "Tests", "Editor", "A.Tests.asmdef"), json.dumps({
            "name": "A.Tests", "references": ["UnityEngine.TestRunner", "UnityEditor.TestRunner"],
            "includePlatforms": ["Editor"]}))
        _write(os.path.join(d, "Tests", "Runtime", "B.Tests.asmdef"), json.dumps({
            "name": "B.Tests", "references": ["UnityEngine.TestRunner"], "includePlatforms": []}))
        _write(os.path.join(d, "Runtime", "C.asmdef"), json.dumps({"name": "C", "references": []}))
        _write(os.path.join(d, ".TestProject", "Library", "PackageCache", "x", "D.Tests.asmdef"), json.dumps({
            "name": "D.Tests", "references": ["UnityEngine.TestRunner"], "includePlatforms": []}))
        got = ut.test_assemblies([d])
        assert got == {"editmode": ["A.Tests"], "playmode": ["B.Tests"]}, got
        real = ut.test_assemblies(ut.ASMDEF_ROOTS)
        assert "Hindsight.Editor.Tests" in real["editmode"], real
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("PASS test_test_assemblies_by_platform")


def test_outcome_of_a_part():
    cases = ut.parse_results(PASS_XML)
    assert ut.outcome(0, cases, expected=1, filtered=False) == "ok"
    assert ut.outcome(2, ut.parse_results(XML), expected=1, filtered=False) == "FAIL"
    assert ut.outcome(3, None, expected=1, filtered=False) == "FAIL"      # no results: compile error, crash
    assert ut.outcome(1, cases, expected=1, filtered=False) == "FAIL"     # results but Unity itself failed
    assert ut.outcome(0, [], expected=1, filtered=False) == "FAIL"        # test assemblies exist, nothing ran
    assert ut.outcome(0, [], expected=0, filtered=False) == "none"        # no tests of this kind yet
    assert ut.outcome(0, [], expected=1, filtered=True) == "none"         # the filter matched nothing
    skipped_only = [c for c in ut.parse_results(XML) if c["status"] == "skip"]
    assert ut.outcome(0, skipped_only, expected=1, filtered=False) == "FAIL"   # nothing passed
    print("PASS test_outcome_of_a_part")


def test_summary_line():
    cases = ut.parse_results(XML)
    line = ut.summary_line("FAIL", "6000.0.56f1", "editmode", cases, 2, 41.26)
    assert line == "FAIL [6000.0.56f1] EditMode  pass=2 fail=2 skip=1 rc=2 41.3s", line
    assert ut.summary_line("ok", "6000.0.56f1", "playmode", [], 0, 3).startswith("ok   [6000.0.56f1] PlayMode ")
    print("PASS test_summary_line")


def test_corpus_replay_is_a_stub_until_the_bridge():
    out = io.StringIO()
    with redirect_stdout(out):
        status = ut.run_corpus("6000.0.56f1")
    assert status == "skip"
    text = out.getvalue()
    assert text.startswith("skip [6000.0.56f1] corpus") and "#189" in text, text
    assert "corpus files" in text
    # CI runs the corpus tier on a host without Unity: it needs no editor, only the version to name.
    saved, ut.installed_editors = ut.installed_editors, lambda: {}
    try:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = ut.main(["corpus", "--label", "6000.0.99f1"])
    finally:
        ut.installed_editors = saved
    assert rc == 0 and "skip [6000.0.99f1] corpus" in out.getvalue(), out.getvalue()
    print("PASS test_corpus_replay_is_a_stub_until_the_bridge")


def test_a_part_never_reports_the_previous_runs_results():
    saved = ut.RESULTS, ut.TEST_PROJECT
    d = _tmp()
    try:
        ut.RESULTS = d
        out_dir = os.path.join(d, "6000.0.56f1")
        for ext in ("xml", "log", "json"):
            _write(os.path.join(out_dir, "editmode." + ext), PASS_XML if ext == "xml" else "{}")
        missing_exe = os.path.join(d, "no-such-unity.exe")
        with redirect_stdout(io.StringIO()):
            try:
                status = ut.run_part(missing_exe, "6000.0.56f1", ut.TEST_PROJECT, "editmode")
            except OSError:
                status = "FAIL"
        assert status == "FAIL"
        for ext in ("xml", "json"):
            assert not os.path.exists(os.path.join(out_dir, "editmode." + ext)), ext
    finally:
        ut.RESULTS, ut.TEST_PROJECT = saved
        shutil.rmtree(d, ignore_errors=True)
    print("PASS test_a_part_never_reports_the_previous_runs_results")


def test_a_part_with_no_test_assemblies_never_starts_unity():
    # Unity in batchmode with -testPlatform PlayMode and no play-mode test assembly hung for 55 minutes.
    saved = ut.RESULTS, ut.ASMDEF_ROOTS, ut.subprocess.Popen
    d = _tmp()
    started = []
    try:
        ut.RESULTS = os.path.join(d, "results")
        ut.ASMDEF_ROOTS = [os.path.join(d, "pkg")]
        _write(os.path.join(d, "pkg", "Tests", "Editor", "A.Tests.asmdef"), json.dumps({
            "name": "A.Tests", "references": ["UnityEditor.TestRunner"], "includePlatforms": ["Editor"]}))
        def fake_run(cmd, **kw):
            started.append(cmd)
            raise AssertionError("Unity was started")
        ut.subprocess.Popen = fake_run
        for filt in (None, "Baseline"):
            out = io.StringIO()
            with redirect_stdout(out):
                status = ut.run_part("unity.exe", "6000.0.56f1", ut.TEST_PROJECT, "playmode", filt=filt)
            assert status == "none", (status, out.getvalue())
            assert out.getvalue().startswith("none [6000.0.56f1] PlayMode  no PlayMode test assemblies"), out.getvalue()
        assert not started, started
    finally:
        ut.RESULTS, ut.ASMDEF_ROOTS, ut.subprocess.Popen = saved
        shutil.rmtree(d, ignore_errors=True)
    print("PASS test_a_part_with_no_test_assemblies_never_starts_unity")


FAKE_UNITY = """
import os, sys, time
results, filt = sys.argv[1:]
if filt:
    open(results, "w").write('<test-run><test-case fullname="N.F.T3" result="Passed" duration="1"/></test-run>')
    open(results + ".filter", "w").write(filt)
    sys.exit(0)
with open(os.environ["HINDSIGHT_TEST_PROGRESS"], "w") as fh:
    fh.write("started\\tN.F\\nstarted\\tN.F.T1\\nfinished\\tN.F.T1\\tcase\\tPassed\\t0.5\\t\\nstarted\\tN.F.T2\\n")
time.sleep(60)
"""


def test_a_hanging_test_is_stopped_named_and_the_rest_still_runs():
    d = _tmp()
    saved = ut.RESULTS, ut.ASMDEF_ROOTS, ut.build_command, ut.POLL_SECONDS
    try:
        ut.RESULTS, ut.ASMDEF_ROOTS, ut.POLL_SECONDS = os.path.join(d, "results"), [os.path.join(d, "pkg")], 0.1
        _write(os.path.join(d, "pkg", "A.Tests.asmdef"), json.dumps({
            "name": "A.Tests", "references": ["UnityEditor.TestRunner"], "includePlatforms": ["Editor"]}))
        _write(os.path.join(d, "fake.py"), FAKE_UNITY)
        def fake_command(exe, project, part, results, log, fast, filt, graphics):
            _write(log, "")
            return [sys.executable, os.path.join(d, "fake.py"), results, filt or ""]
        ut.build_command = fake_command
        out = io.StringIO()
        with redirect_stdout(out):
            status = ut.run_part("unity.exe", "6000.0.56f1", d, "editmode", timeout=30, test_timeout=1)
        text = out.getvalue()
        assert status == "FAIL" and "pass=2 fail=1" in text and "N.F.T2 hung" in text, text
        with open(os.path.join(ut.RESULTS, "6000.0.56f1", "editmode.xml.filter"), encoding="utf-8") as fh:
            left_out = re.compile(fh.read()[1:])
        assert left_out.search("N.F.T1") and left_out.search("N.F.T2(1)") and not left_out.search("N.F.T21"), left_out
    finally:
        ut.RESULTS, ut.ASMDEF_ROOTS, ut.build_command, ut.POLL_SECONDS = saved
        shutil.rmtree(d, ignore_errors=True)
    print("PASS test_a_hanging_test_is_stopped_named_and_the_rest_still_runs")


def test_other_versions_get_their_own_copy_of_the_test_project():
    d = _tmp()
    try:
        src = os.path.join(d, "unity", ".TestProject")
        _write(os.path.join(src, "Packages", "manifest.json"), json.dumps(
            {"dependencies": {"com.hindsight": "file:../..", "com.unity.test-framework": "1.5.1"},
             "testables": ["com.hindsight"]}))
        _write(os.path.join(src, "Packages", "packages-lock.json"), "{}")
        _write(os.path.join(src, "ProjectSettings", "ProjectVersion.txt"), "m_EditorVersion: 6000.0.56f1\n")
        _write(os.path.join(src, "Assets", ".gitkeep"), "")
        _write(os.path.join(src, "Library", "big.bin"), "x")
        own = ut.project_for(src, "6000.0.56f1", os.path.join(d, "copies"))
        assert own == os.path.join(d, "copies", "6000.0.56f1"), own   # in place, the package harness can't run
        copy = ut.project_for(src, "6000.0.60f1", os.path.join(d, "copies"))
        assert copy == os.path.join(d, "copies", "6000.0.60f1"), copy
        with open(os.path.join(copy, "Packages", "manifest.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        pkg = manifest["dependencies"]["com.hindsight"]
        assert pkg.startswith("file:") and os.path.samefile(pkg[5:], os.path.join(d, "unity")), pkg
        assert manifest["testables"] == ["com.hindsight"]
        assert not os.path.exists(os.path.join(copy, "Packages", "packages-lock.json"))
        assert not os.path.exists(os.path.join(copy, "Library"))
        assert os.path.exists(os.path.join(copy, "Assets", ".gitkeep"))
        assert ut.project_version(copy) == "6000.0.56f1"   # Unity upgrades it itself; the copy keeps the source
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("PASS test_other_versions_get_their_own_copy_of_the_test_project")


def test_packages_an_editor_dropped_are_left_out_of_its_project():
    d = _tmp()
    try:
        exe = os.path.join(d, "6000.7.1f1", "Editor", "Unity.exe")
        assert ut.dropped_packages(exe) == set()        # an editor folder without the list
        _write(os.path.join(d, "6000.7.1f1", "Editor", "Data", "Resources", "PackageManager", "Editor", "manifest.json"),
               json.dumps({"packages": {"com.unity.polybrush": {"deprecated": "no longer supported on this editor version"},
                                        "com.unity.splines": {"version": "2.9.2"}}}))
        assert ut.dropped_packages(exe) == {"com.unity.polybrush"}
        src = os.path.join(d, "unity", ".TestProject")
        _write(os.path.join(src, "Packages", "manifest.json"), json.dumps(
            {"dependencies": {"com.unity.polybrush": "1.2.1", "com.unity.splines": "2.9.2"}}))
        _write(os.path.join(src, "ProjectSettings", "ProjectVersion.txt"), "m_EditorVersion: 6000.0.56f1\n")
        out = io.StringIO()
        with redirect_stdout(out):
            copy = ut.project_for(src, "6000.7.1f1", os.path.join(d, "copies"), ut.dropped_packages(exe))
        with open(os.path.join(copy, "Packages", "manifest.json"), encoding="utf-8") as fh:
            assert json.load(fh)["dependencies"] == {"com.unity.splines": "2.9.2"}
        assert "com.unity.polybrush" in out.getvalue()  # never left out silently
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("PASS test_packages_an_editor_dropped_are_left_out_of_its_project")


def test_smoke_reports_compile_errors_and_only_our_warnings():
    ours = os.path.join(ut.UNITY_DIR, "Editor", "A.cs")
    log = "\n".join([f"{ours}(1,2): warning CS0618: 'X' is obsolete", f"{ours}(1,2): warning CS0618: 'X' is obsolete",
                     "Library\\PackageCache\\com.unity.splines@1\\B.cs(3,4): warning CS0618: 'Y' is obsolete",
                     "Library\\PackageCache\\com.unity.splines@1\\B.cs(5,6): error CS0619: 'Z' is obsolete"])
    found = us.problems(log)
    assert len(found) == 2 and any("'X'" in f for f in found) and any("'Z'" in f for f in found), found
    print("PASS test_smoke_reports_compile_errors_and_only_our_warnings")


def test_smoke_takes_the_exact_release():
    body = json.dumps({"results": [{"version": "6000.4.10f1", "downloads": [{"url": "wrong"}]},
                                   {"version": "6000.4.1f1", "downloads": [{"url": "right"}]}]})
    real = us.urllib.request.urlopen
    us.urllib.request.urlopen = lambda url, timeout: io.StringIO(body)
    try:
        assert us.release("6000.4.1f1") == {"url": "right"}
        try:
            us.release("6000.4.2f1")
            raise AssertionError("a version Unity does not list must stop the run")
        except SystemExit:
            pass
    finally:
        us.urllib.request.urlopen = real
    print("PASS test_smoke_takes_the_exact_release")


def test_smoke_never_installs_over_a_folder_it_did_not_make():
    d, real = _tmp(), us.hub_editor_dirs
    us.hub_editor_dirs = lambda: [d]
    try:
        _write(os.path.join(d, "2022.3.9f1", "keep.txt"), "someone else's")
        try:
            us.install("2022.3.9f1")
            raise AssertionError("must refuse: it would be removed again after the run")
        except SystemExit as e:
            assert "already" in str(e), e
    finally:
        us.hub_editor_dirs = real
        shutil.rmtree(d, ignore_errors=True)
    print("PASS test_smoke_never_installs_over_a_folder_it_did_not_make")


def test_report_for_ci():
    d = _tmp()
    saved_summary = None
    try:
        _write(os.path.join(d, "editmode-results.xml"), PASS_XML)
        _write(os.path.join(d, "playmode-results.xml"), EMPTY_XML)
        summary = os.path.join(d, "summary.md")
        saved_summary = os.environ.get("GITHUB_STEP_SUMMARY")      # set when this runs in GitHub Actions
        os.environ["GITHUB_STEP_SUMMARY"] = summary
        out = io.StringIO()
        with redirect_stdout(out):
            rc = ut.main(["report", os.path.join(d, "editmode-results.xml"), os.path.join(d, "playmode-results.xml")])
        assert rc == 0, out.getvalue()
        assert "PASS Hindsight.Editor.Tests.BaselineRecordingTests.Moves" in out.getvalue()
        with open(summary, encoding="utf-8") as fh:
            md = fh.read()
        assert "EditMode" in md and "PlayMode" in md and "| ok" in md, md

        _write(os.path.join(d, "editmode-results.xml"), XML)
        with redirect_stdout(io.StringIO()):
            assert ut.main(["report", os.path.join(d, "editmode-results.xml")]) == 1
        with redirect_stdout(io.StringIO()):
            assert ut.main(["report", os.path.join(d, "missing-editmode-results.xml")]) == 1
    finally:
        if saved_summary is None:
            os.environ.pop("GITHUB_STEP_SUMMARY", None)
        else:
            os.environ["GITHUB_STEP_SUMMARY"] = saved_summary
        shutil.rmtree(d, ignore_errors=True)
    print("PASS test_report_for_ci")


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
        except Exception:
            failed += 1
            print(f"FAIL {t.__name__}")
            traceback.print_exc()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.stdout.flush()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
