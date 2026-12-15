"""tools/check_copy.py scans the public text and nothing else. No bpy.

The website is gone (#5): docs/ now holds the ADRs, which are internal, so nothing under docs/ is scanned.
"""
import os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from pathlib import Path

import tests.runner as R

import check_copy as cc


def test_scans_the_public_text_only():
    scanned = [p.relative_to(cc.ROOT).as_posix() for p in cc.public_files()]
    expected = ["README.md", "CHANGELOG.md"]
    expected += sorted(p.relative_to(cc.ROOT).as_posix() for p in (cc.ROOT / ".github" / "release-notes").glob("*.md"))
    expected += sorted(p.relative_to(cc.ROOT).as_posix() for p in (cc.ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"))
    assert scanned == expected, scanned
    assert not any(p.startswith("docs/") for p in scanned)


def test_no_html_scanner_left():
    assert not hasattr(cc, "check_html") and not hasattr(cc, "_Html")
    assert "html.parser" not in Path(cc.__file__).read_text(encoding="utf-8")


def test_csharp_strings_skip_comments_and_read_every_literal_form():
    src = ('// a comment "not this"\n'
           '/// <summary>"nor this"</summary>\n'
           '/* block "no" */ var a = "Plain text, here.";\n'
           'var b = @"Verbatim ""quoted"" text."; var c = $"Step {n} of {Count("x")} steps.";\n'
           'char q = \'"\'; var d = "esc \\"q\\" end";\n')
    got = cc.csharp_strings(src)
    assert got == [(3, "Plain text, here."), (4, 'Verbatim "quoted" text.'), (4, "Step {} of {} steps."),
                   (5, 'esc "q" end')], got


def test_unity_texts_are_checked():
    """The Unity package's C# strings are checked like the add-on's; its comments are not."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        ui = Path(d) / "unity" / "Editor" / "UI"
        ui.mkdir(parents=True)
        (ui / "Texts.cs").write_text('// Comments may use a dash — like this.\n'
                                     'const string A = "Clear the history — all of it.";\n'
                                     'const string B = "Go to step...";\n', encoding="utf-8")
        before = len(cc.findings)
        cc.check_unity(Path(d))
        new = cc.findings[before:]
        del cc.findings[before:]
    assert len(new) == 1 and "dash" in new[0] and "Texts.cs:2" in new[0], new


def main():
    for t in (test_scans_the_public_text_only, test_no_html_scanner_left,
              test_csharp_strings_skip_comments_and_read_every_literal_form, test_unity_texts_are_checked):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
