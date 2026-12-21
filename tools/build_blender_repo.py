"""Build the Blender extension repository: one zip per platform (each with only its own wheel) and index.json.

    python tools/build_blender_repo.py --blender PATH_TO_BLENDER [--out dist/blender-repo]
    python tools/build_blender_repo.py --check dist/blender-repo     # validate an existing index.json

Host the output folder anywhere that serves static files (GitHub Pages or a release); in Blender add the
URL of its index.json as a remote repository (see README). Nothing is uploaded here. The manifest in
hindsight/ is not changed: `extension build --split-platforms` needs a "platforms" list, so it is added
to a temporary copy of the add-on folder only.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLATFORMS = ["windows-x64", "windows-arm64", "linux-x64", "linux-arm64", "macos-x64", "macos-arm64"]
REQUIRED = ["schema_version", "id", "name", "version", "type", "blender_version_min", "maintainer", "license",
            "tagline", "website", "archive_url", "archive_size", "archive_hash"]


def check_index(idx, out_dir=None):
    """Problems in an index.json (as parsed); with out_dir, also each archive's presence, size and hash."""
    p = []
    if idx.get("version") != "v1":
        p.append("version is not v1")
    if not isinstance(idx.get("data"), list) or not idx["data"]:
        return p + ["data is empty"]
    seen = set()
    for e in idx["data"]:
        n = f'{e.get("id")} {e.get("version")}'
        p += [f"{n}: missing {k}" for k in REQUIRED if k not in e]
        plats = e.get("platforms") or []
        p += [f"{n}: unknown platform {x}" for x in plats if x not in PLATFORMS]
        for x in plats:
            if (e.get("id"), e.get("version"), x) in seen:
                p.append(f"{n}: two entries for {x}")
            seen.add((e.get("id"), e.get("version"), x))
        url = str(e.get("archive_url", ""))
        if not re.match(r"^(\./[\w.\-]+\.zip|https://\S+\.zip)$", url):
            p.append(f"{n}: archive_url {url!r} is not ./name.zip or an https URL")
        if not (isinstance(e.get("archive_size"), int) and e["archive_size"] > 0):
            p.append(f"{n}: archive_size is not a positive integer")
        if not re.match(r"^sha256:[0-9a-f]{64}$", str(e.get("archive_hash", ""))):
            p.append(f"{n}: archive_hash is not sha256:<64 hex>")
        if out_dir and url.startswith("./"):
            f = os.path.join(out_dir, url[2:])
            if not os.path.isfile(f):
                p.append(f"{n}: {url} is missing")
            else:
                data = open(f, "rb").read()
                if len(data) != e.get("archive_size"):
                    p.append(f"{n}: archive_size differs from the file")
                if "sha256:" + hashlib.sha256(data).hexdigest() != e.get("archive_hash"):
                    p.append(f"{n}: archive_hash differs from the file")
    return p


def build(blender, out):
    """Zips and index.json in out (emptied first). Raises on any Blender failure."""
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "hindsight")
        shutil.copytree(os.path.join(ROOT, "hindsight"), src)
        m = os.path.join(src, "blender_manifest.toml")
        s = open(m, encoding="utf-8").read()
        s = re.sub(r"^(blender_version_min.*)$", r"\1\nplatforms = " + json.dumps(PLATFORMS), s, count=1, flags=re.M)
        open(m, "w", encoding="utf-8", newline="\n").write(s)

        def run(*a):
            subprocess.run([blender, "--command", "extension", *a], check=True)

        run("build", "--source-dir", src, "--split-platforms", "--output-dir", out)
        for z in sorted(os.listdir(out)):
            if z.endswith(".zip"):
                run("validate", os.path.join(out, z))
        run("server-generate", "--repo-dir", out)
    bad = check_index(json.load(open(os.path.join(out, "index.json"))), out)
    if bad:
        raise SystemExit("index.json problems:\n  " + "\n  ".join(bad))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--blender", default=os.environ.get("BLENDER_EXE"))
    a.add_argument("--out", default=os.path.join(ROOT, "dist", "blender-repo"))
    a.add_argument("--check", metavar="DIR")
    a = a.parse_args()
    if a.check:
        bad = check_index(json.load(open(os.path.join(a.check, "index.json"))), a.check)
        print("\n".join(bad) or "index.json ok")
        sys.exit(1 if bad else 0)
    if not a.blender:
        sys.exit("give --blender or set BLENDER_EXE")
    build(a.blender, a.out)
    print("built", a.out)
