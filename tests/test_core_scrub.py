import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
"""Copy diagnostics (bl/log.scrub): no folder or file name, user name or PC name, whatever the log holds,
and still what helps to find a bug. Pure Python, no bpy. The Unity package has the same planted lines
(HindsightHelpScrubTests.cs)."""
import importlib.util
import unicodedata
from unittest import mock

_spec = importlib.util.spec_from_file_location(
    "hs_log", os.path.join(os.path.dirname(__file__), "..", "hindsight", "bl", "log.py"))
log = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(log)

# Every word of a planted name; none may be left. (line, what must still be readable)
SECRETS = ("Secret", "Klant", "Müller", "Zoë", "zoë", "Jack", "nas07", "WERKPLEK", "geheim")
PLANTED = [
    (r"cannot open D:\Klant\Secret.blend: No such file", ("cannot open", "No such file")),  # precheck: allow (a made-up path)
    (r"cannot open D:\Klant Müller\Secret car (1).blend: No such file", ("cannot open", "No such file")),  # precheck: allow (a made-up path)
    ("D:/Klant/Secret Car.blend is locked, 12 steps left", ("is locked, 12 steps left",)),  # precheck: allow (a made-up path)
    ("cannot write D:/Klant Müller/Secret map", ("cannot write",)),  # precheck: allow (a made-up path)
    (r"[WinError 32] in use: 'D:\\Klant Müller\\Jack's Secret.blend' -> 'D:\\Klant\\Secret.blend1'", ("[WinError 32] in use",)),
    (r"moved D:\Klant\Secret map to E:\Secret two\geheim", ("moved",)),  # precheck: allow (a made-up path)
    (r"\\nas07\Klant Müller\Secret.blend: access denied", ("access denied",)),
    (r"\\?\UNC\nas07\Klant\Secret map: access denied", ("access denied",)),
    ("//nas07/Klant/Secret.png missing", ("missing",)),
    ("smb://nas07/Klant/Secret map", ("smb",)),
    ("[Errno 13] Permission denied: '/Users/zoë/Klant Müller/Secret.blend'", ("[Errno 13] Permission denied",)),
    ("read /Volumes/Klant Disk/Secret: car/geheim.blend: bad header 0x1f", ("read", "bad header 0x1f")),
    ("read /srv/Klant Müller/Secret map", ("read",)),
    ("read ~/Klant/Secret.exr: 3 of 7 channels", ("3 of 7 channels",)),
    ("image //textures/Klant Müller/Secret.png: 4096 x 4096", ("4096 x 4096",)),
    ("image ../Klant/Secret.png: 4096 x 4096", ("4096 x 4096",)),
    ("KeyError: 'Secret car.blend'", ("KeyError",)),
    ("OSError: could not read Klant Müller Secret.blend, 40 bytes", ("OSError", "40 bytes")),
    ("OSError: Klant Müller/Secret map", ("OSError",)),
    ('  File "D:\\Klant\\Secret\\tool.py", line 88, in execute', ("line 88, in execute",)),
    ("logged in as zoë on WERKPLEK-3 (werkplek-3.local)", ("logged in as",)),
    ("logged in as " + unicodedata.normalize("NFD", "Zoë") + ", 5 steps", ("logged in as", "5 steps")),
]
KEPT = [
    "Hindsight 2.0.0-beta.1", "Blender 5.3.0 (b1946d8e2f0a)", "OS: Windows-10-10.0.19045-SP0",
    "  steps in total: 1200 (longest history: 800)", "  history size: 3.5 MB (in RAM with baselines: 7.0 MB)",
    "12:00:01 ERROR could not restore the pose of Bone.001: 'Object' object has no attribute 'vertices'",
    "TypeError: bpy.data.objects.new(): error with argument 1, 2/5 and/or 40 MB/s",
    "panicked at native/src/codec/lz.rs:12:5", "ValueError: step 3 of 7 is damaged",
]


def scrub(text):
    env = {"USERNAME": "Zoë", "USER": "Zoë", "COMPUTERNAME": "WERKPLEK-3"}
    with mock.patch.dict(os.environ, env):
        return log.scrub(text)


def test_nothing_private_is_left():
    bad = []
    for line, _keep in PLANTED:
        for text in (line, "12:00:01 ERROR " + line, "Hindsight: " + line):
            out = scrub(text)
            flat = unicodedata.normalize("NFC", out).lower()
            bad += [(text, out) for word in SECRETS if word.lower() in flat]
    assert not bad, bad


def test_the_error_stays_readable():
    lost = [(line, scrub(line), k) for line, keep in PLANTED for k in keep if k not in scrub(line)]
    assert not lost, lost


def test_versions_counts_and_error_text_are_kept():
    changed = [(line, scrub(line)) for line in KEPT if scrub(line) != line]
    assert not changed, changed


def test_own_files_keep_their_name():
    here = os.path.join(os.path.dirname(os.path.abspath(log.__file__)), "runtime.py")
    out = scrub(f'  File "{here}", line 7, in tick')
    assert out == '  File "hindsight/bl/runtime.py", line 7, in tick', out
    assert scrub(out) == out, scrub(out)


def test_names_become_numbers_in_a_report():
    """The names come from the open file (test_bl_scrub_names); here what a report makes of them."""
    log._NAMES.clear()
    log.warn("Klant Müller can't be brought back", name=("object", "Klant Müller"))
    log.warn("could not make Secret again", name=("material", "Secret"))
    log.warn("A and None stay", name=("object", None))
    out = log.report(["Secret on Klant Müller, then Klant Müller", 'key "Klant Müller" and key "Secret weg" not found',
                      "KeyError: 'Klant weg'", "KeyError: 'data_type'", "Klant Müllers None", "read Zoë.kra: 40 bytes"])
    assert out.splitlines() == ["material 1 on object 1, then object 1", 'key "object 1" and key "<name>" not found',
                                "KeyError: '<name>'", "KeyError: 'data_type'", "Klant Müllers None", "<file>: 40 bytes"], out


def main():
    for t in (test_nothing_private_is_left, test_the_error_stays_readable,
              test_versions_counts_and_error_text_are_kept, test_own_files_keep_their_name,
              test_names_become_numbers_in_a_report):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
