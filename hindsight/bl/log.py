"""Hindsight's console log: one prefix, a ring buffer for Copy Diagnostics, no repeated spam.

Everything the add-on prints goes through here. ``error_once`` prints the full traceback the first
time a given error happens and stays quiet after that.
"""
import contextlib
import os
import platform
import re
import sys
import threading
import time
import traceback
import unicodedata
from collections import Counter, deque

PREFIX = "Hindsight"
_LINES = deque(maxlen=400)
# {name: kind} of each logged text that holds names from the file, noted when it is logged: by the time of the
# report the object can be deleted, renamed or in another file. As long as _LINES, so no line outlives its names.
_NAMES = deque(maxlen=2 * _LINES.maxlen)      # a text adds two at most
REPORT_TEXT = "Versions, settings and recent log, names replaced. Goes to the clipboard only."
_SEEN = set()
# error_once stays bounded (S4-2). Keys often carry the error text, so an error whose text varies
# (an object name, a number) would be a new key on every timer tick. Per place and exception type
# only the first SAME_KIND_MAX different texts are logged; the rest is the same problem again.
# And at most SEEN_MAX keys are kept in all: past that, nothing new is logged (one line says so).
SAME_KIND_MAX = 3
SEEN_MAX = 1000
_KINDS = {}           # (place, exception type name) -> how many different keys were logged
_FULL = [False]       # SEEN_MAX reached and said so


def _kind(key, exc):
    """(place, exception type) of an error_once key: the key without its last part (the text) for
    tuple keys, when an exception is given. None when there's nothing to group by."""
    if exc is None or not isinstance(key, tuple) or len(key) < 2:
        return None
    return (key[:-1], type(exc).__name__)


def _emit(level, text):
    _remember(str(text))
    stamp = time.strftime("%H:%M:%S")
    for line in str(text).splitlines() or [""]:
        _LINES.append(f"{stamp} {level:5s} {line}")
    with contextlib.suppress(Exception):
        print(f"{PREFIX}: {text}" if level != "TRACE" else text, file=sys.stdout)


# `name`, (kind, name), is for what the open file no longer holds; every other name is found by itself.
def info(text):
    _emit("INFO", text)


def warn(text, name=None):
    _note(name)
    _emit("WARN", text)


def error(text):
    _emit("ERROR", text)


def error_once(key, text, exc=None, name=None):
    """Log `text` (plus the traceback of `exc`) once per key. Returns True if it was logged now.
    Bounded: see SAME_KIND_MAX and SEEN_MAX."""
    if key in _SEEN or _FULL[0]:
        return False
    kind = _kind(key, exc)
    if kind is not None and _KINDS.get(kind, 0) >= SAME_KIND_MAX:
        return False        # the same place failing the same way again, with another text
    if len(_SEEN) >= SEEN_MAX:
        _FULL[0] = True
        _emit("ERROR", f"more than {SEEN_MAX} different errors: no further ones are logged this session")
        return False
    _SEEN.add(key)
    if kind is not None:
        _KINDS[kind] = _KINDS.get(kind, 0) + 1
    _note(name)
    _emit("ERROR", text)
    if exc is not None:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        _emit("TRACE", tb.rstrip())
    return True


def forget(prefix=None):
    """Allow errors to be logged again (all, or keys starting with prefix)."""
    if prefix is None:
        _SEEN.clear()
        _KINDS.clear()
    else:
        for k in [k for k in _SEEN if str(k).startswith(prefix)]:
            _SEEN.discard(k)
        for k in [k for k in _KINDS if str(k[0]).startswith(prefix)]:
            del _KINDS[k]
    _FULL[0] = False


def tail(n=50):
    """The last lines as they were logged, names and all: what leaves the PC goes through `report`."""
    return list(_LINES)[-n:]


# Words of Blender itself that a file also has as names; class names ("Scene", "Material") stay too.
_BLENDER_WORDS = {"position", "radius", "material_index", "sharp_face", "sharp_edge", "crease_edge", "crease_vert",
                  "bevel_weight_edge", "bevel_weight_vert"}
# Names Blender quotes that no list has any more: key "X" not found, Object 'X' can't be ..., modifiers["X"].
_QUOTED_NAME = re.compile(r"""(\bkey |\[|\b(?!File )[A-Z][a-z]\w* )(["'])(.+?)\2(?!\w)""")
_KEY_ERROR = re.compile(r"""(: )(?!["'][a-z_]+["']$)(["'])((?:(?!\2 |: ).)+)\2$""")     # the whole message is a name
_CODE_LINE = re.compile(r"\s*[\d:]{8} TRACE   ")       # file, line and code of a traceback: our own words


def _parts(owner, ident):
    try:
        return getattr(owner, ident)
    except Exception:       # while the add-on registers there is no bpy.data yet; `report` looks again
        return None


def _names_in_file():
    """(name, kind) of everything in the open file that has a name, in any Blender version. Datablocks first and
    the parts of objects last, so a bone isn't called after its vertex group."""
    try:
        import bpy
        lists = [p for p in bpy.data.bl_rna.properties if p.type == "COLLECTION"]
    except (ImportError, AttributeError):
        return
    lists.sort(key=lambda p: p.identifier != "objects")
    for p in lists:
        for idb in _parts(bpy.data, p.identifier) or ():
            yield idb.name, p.fixed_type.name.lower()
    named = {}      # type -> its lists of named parts: modifiers, bones, nodes, view layers ...
    for p in lists[1:] + lists[:1]:
        for idb in _parts(bpy.data, p.identifier) or ():
            for owner in (idb, _parts(idb, "node_tree"), _parts(idb, "animation_data")):
                if owner is None:
                    continue
                if type(owner) not in named:
                    named[type(owner)] = [(q.identifier, q.fixed_type.name.lower()) for q in owner.bl_rna.properties
                                          if q.type == "COLLECTION" and q.fixed_type.name_property
                                          and "name_full" not in q.fixed_type.properties]
                for ident, kind in named[type(owner)]:
                    for name in (_parts(owner, ident) or {}).keys():
                        yield name, kind


def _tells(name):
    # shortcut: one letter and a number under five digits stay, as replacing them would garble the text.
    if len(re.findall(r"\w", name)) < 2 or (name.isdigit() and len(name) < 5) or name in _BLENDER_WORDS:
        return False
    return not hasattr(getattr(sys.modules.get("bpy"), "types", None), name)


def _note(name):
    if name and name[1] and _tells(name[1]):
        _NAMES.append({name[1]: name[0]})


def _remember(text):
    found = {}
    if threading.current_thread() is threading.main_thread():       # bpy.data is not for other threads
        for n, kind in _names_in_file():
            if n not in found and (n in text or "\\" in text and repr(n)[1:-1] in text) and _tells(n):
                found[n] = kind
    if found:
        _NAMES.append(found)


def report(lines):
    """`lines` for a bug report, as one text: a name from the file becomes "object 1" or "material 2" (the same
    name the same number in this text), and the rest goes through `scrub`."""
    _remember("\n".join(lines))       # what a helper thread logged, or nobody
    known = {}
    for found in _NAMES:
        for name, kind in found.items():
            for form in (name, repr(name)[1:-1]):
                known.setdefault(unicodedata.normalize("NFC", form), (name, kind))
    # shortcut: an object and its mesh with one name get one label, the object's.
    either = "(?:" + "|".join(map(re.escape, sorted(known, key=len, reverse=True))) + ")"
    names = re.compile(rf"(?<!\w){either}(?!\w)")
    literals = re.compile(rf"(?<=[\"']){either}(?=[\"'])")      # in code only a quoted name can be one
    labels, count = {}, Counter()

    def label(m):
        name, kind = known[m[0]]
        if name not in labels:
            count[kind] += 1
            labels[name] = f"{kind} {count[kind]}"
        return labels[name]

    def quoted(m):
        return m[0] if m[3] in labels.values() else f"{m[1]}{m[2]}<name>{m[2]}"

    out = []
    for line in lines:
        line = unicodedata.normalize("NFC", line)
        code = _CODE_LINE.match(line)
        if known:
            line = (literals if code else names).sub(label, line)
        if not code:
            line = _KEY_ERROR.sub(quoted, _QUOTED_NAME.sub(quoted, line))
        out.append(line)
    return scrub("\n".join(out))


# What text for a bug report may not hold is found by its form, never by a list of known folders. A name
# with spaces has no visible end or start, so when in doubt more is hidden: a path runs to its last file
# type or to the end of the phrase (": ", a double quote or the line's end), and a phrase that holds a bare
# file name goes from its start.
# shortcut: a bare name without quotes, folder or known file type looks like any word and stays; log it
# in quotes with its type.
_FILE_TYPE = re.compile(
    r"\.(?:blend\w*|py[cd]?|cs|json|txt|log|journal|hindsight|png|jpe?g|exr|hdr|tiff?|tga|bmp|webp|psd|svg|fbx|obj"
    r"|mtl|glb|gltf|abc|usd[acz]?|stl|ply|dae|bvh|vdb|mp4|mov|mkv|avi|webm|gif|wav|mp3|ogg|flac|ttf|otf|csv|zip"
    r"|unity|unitypackage|prefab|asset|mat|meta|controller|anim|shader|dll|so|dylib|exe|ini|cfg|toml|xml|ya?ml"
    r"|html?|pdf|docx?|xlsx?|tmp|bak|kra|xcf|ai|dds|sbsar|heic|dng|ies|cube)(?!\w)", re.I)
_START = r"(?:[A-Za-z]:[\\/]|~\w*[\\/]|%\w+%[\\/]|\$\{?\w+\}?[\\/]|\.{1,2}[\\/]|[\\/](?=\S))"
_QUOTED_PATH = re.compile(rf"(?<!\w)(['\"`])(?={_START})(.*)\1")
_PATH = re.compile(rf"(?<![\w<]){_START}(?:[^\":\n]|:(?!\s|$))*", re.M)
_QUOTED = re.compile(r"(?<!\w)(['\"`])((?:(?!\1).)+)\1")
_PHRASE = re.compile(r"\d\d:\d\d:\d\d(?: [A-Z]+ +)?|(?:[^\":<>\n]|:(?!\s|$))+", re.M)  # precheck: allow (no path, a regex)
# Slashes that are no path, and the files of Hindsight itself.
_HARMLESS = re.compile(r"(?<![\w\\/])(?:and/or|n/a|I/O|[KMG]i?B/s|\d+/\d+|native/[\w./-]+\.rs|hindsight/(?:\w+/)*\w+\.py)(?![\w\\/])")
_OWN = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/") + "/"


def _keep(s):
    """`s` with its slashes and dots as marks, so no rule sees a path in it; scrub puts them back."""
    return s.replace("/", "\x02").replace(".", "\x03")


def _cut(s, label):
    """`label` for the name at the start of `s`: up to its last file type, or all of `s`."""
    ends = [m.end() for m in _FILE_TYPE.finditer(s)]
    if not ends or re.search(r"[\\/]", s[ends[-1]:]):
        return label
    return label + s[ends[-1]:]


def _quoted_path(m):
    name = re.sub(r"[\\/]+", "/", m[2])
    if name.lower().startswith(_OWN.lower()) and re.fullmatch(r"(?:\w+/)*\w+\.py", name[len(_OWN):]):
        return m[1] + _keep("hindsight/" + name[len(_OWN):]) + m[1]
    return m[1] + "<path>" + m[1]


def _has_name(s):
    return re.search(r"(?<=\S)[\\/]", s) or _FILE_TYPE.search(s)


def _phrase(m):
    body = m[0].lstrip()
    return m[0][:len(m[0]) - len(body)] + _cut(body, "<file>") if _has_name(body) else m[0]


def scrub(text):
    """`text` for a bug report: without folder and file names, the user's name and the PC's name."""
    s = unicodedata.normalize("NFC", str(text)).replace("\x02", "").replace("\x03", "")
    s = _QUOTED_PATH.sub(_quoted_path, s)
    s = _PATH.sub(lambda m: _cut(m[0], "<path>"), s)
    s = _HARMLESS.sub(lambda m: _keep(m[0]), s)
    s = _QUOTED.sub(lambda m: m[1] + "<file>" + m[1] if _has_name(m[2]) else m[0], s)
    s = _PHRASE.sub(_phrase, s)
    s = s.replace("\x02", "/").replace("\x03", ".")
    names = {}
    for v in (os.environ.get("USERNAME"), os.environ.get("USER"), os.path.basename(os.path.expanduser("~"))):
        names[v] = "<user>"
    for v in (os.environ.get("COMPUTERNAME"), platform.node()):
        names[v] = names[(v or "").split(".")[0]] = "<pc>"
    # shortcut: a one letter name stays, as replacing it would garble the text.
    for name in sorted((n for n in names if n and len(n) > 1), key=len, reverse=True):
        s = re.sub(rf"(?<![^\W_]){re.escape(unicodedata.normalize('NFC', name))}(?![^\W_])", names[name], s, flags=re.I)
    return s
