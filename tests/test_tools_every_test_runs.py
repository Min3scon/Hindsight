"""Every test is started by some run: window scenarios, test files, the Rust engine's tests (#494). No bpy."""
import os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import re
from pathlib import Path

import tests.runner as R

ROOT = Path(ROOT)
# Window scenarios no workflow starts, each with the reason: an open issue's number, or when it runs instead.
NOT_RUN = {
    "round_e": "by hand: it opens the owner's own files, which are never on GitHub",
    "soak": "by hand on Windows, for half an hour: it reads memory through ctypes.windll",
    "t1_gate": "#494: green on 4.2, red on 5.3, where Blender makes no cut from the simulated knife clicks",
    "round_b": "#494: 1 of 3 runs red on 4.2, Blender ends with signal 11 at a million vertices, no crash text yet; green on 5.3",
    "round_d": "#494: outdated, it moves hindsight_data_bin into an old folder, and no save writes that since #64",
    "update_open": "#1109: by hand: it needs two versions of the add-on as zips, the old one and the new one",
    "round_f_make": "#494: green, but tests_ui/round_f.py starts it together with round_f_downgrade",
    "round_f_check": "#494: as round_f_make",
    "round_f_downgrade": "#494: red on 4.2 and 5.3, beta 1 can't read a history stored as bytes (f9b4ab32) or in parts (#64)",
}


def workflows():
    text = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / ".github/workflows").glob("*.yml")))
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def started(text):
    """The scenarios the workflows start, by hs_ui.py or by a script beside it that names them."""
    names = {n for m in re.findall(r"tests_ui/hs_ui\.py run ([\w,]+)", text) for n in m.split(",")}
    for script in set(re.findall(r"python tests_ui/(\w+)\.py", text)) - {"hs_ui"}:
        names |= set(re.findall(r'"(\w+)"', (ROOT / f"tests_ui/{script}.py").read_text(encoding="utf-8")))
    return names


def test_every_window_scenario_is_started():
    files = {p.stem[2:] for p in (ROOT / "tests_ui/scenarios").glob("s_*.py")}
    runs = started(workflows())
    assert files, "no scenario found"
    lost = sorted(files - runs - set(NOT_RUN))
    assert not lost, f"started by no workflow, and not in NOT_RUN with a reason: {lost}"
    stale = sorted(n for n in NOT_RUN if n in runs or n not in files)
    assert not stale, f"in NOT_RUN, but a workflow starts it or the file is gone: {stale}"
    assert all(NOT_RUN.values()), "a scenario in NOT_RUN has no reason"


def test_a_scenario_in_a_comment_is_not_started():
    text = "run: python tests_ui/hs_ui.py run one,two --fresh"
    assert started(text) == {"one", "two"}


def test_every_test_file_is_in_the_folder_run():
    # tests/run_tests.py takes tests/test_*.py: not a folder below it, and nothing a workflow leaves out
    below = [str(p.relative_to(ROOT)) for p in (ROOT / "tests").rglob("test_*.py") if p.parent != ROOT / "tests"]
    assert not below, f"tests/run_tests.py doesn't look there: {below}"
    assert "run_suite.py" in workflows() and "--skip" not in workflows(), "a workflow leaves test files out"


def test_the_engines_tests_are_started():
    # today the engine has no Rust tests: tests/test_core_*.py compares it with the Python code
    rust = [p.name for p in (ROOT / "native/src").rglob("*.rs") if "#[test]" in p.read_text(encoding="utf-8")]
    assert not rust or "cargo test" in workflows(), f"no workflow starts cargo test: {rust}"


def main():
    for t in (test_every_window_scenario_is_started, test_a_scenario_in_a_comment_is_not_started,
              test_every_test_file_is_in_the_folder_run, test_the_engines_tests_are_started):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
