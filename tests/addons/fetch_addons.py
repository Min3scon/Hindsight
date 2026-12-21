"""Fetch the pinned third-party add-ons of #15 into DEST (one new folder per add-on); never committed.

    python -I tests/addons/fetch_addons.py DEST [id ...]

`addons.lock.json` pins id, version, url and sha256 (the platform's own published hash). Each archive is checked
against its pinned hash and the download is refused if it differs. Nothing in DEST is imported or run here.
"""
import hashlib, json, os, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def fetch(dest, ids=None):
    lock = json.load(open(os.path.join(HERE, "addons.lock.json")))
    out = []
    for e in lock:
        if ids and e["id"] not in ids:
            continue
        d = os.path.join(dest, e["id"])
        os.makedirs(d)                                           # new and empty, or this fails
        data = urllib.request.urlopen(urllib.request.Request(e["url"], headers={"User-Agent": "curl/8"}), timeout=120).read()
        got = hashlib.sha256(data).hexdigest()
        if got != e["sha256"]:
            raise SystemExit("%s: sha256 %s, pinned %s" % (e["id"], got, e["sha256"]))
        p = os.path.join(d, "%s-%s.zip" % (e["id"], e["version"]))
        open(p, "wb").write(data)
        out.append(p)
    return out


if __name__ == "__main__":
    for p in fetch(sys.argv[1], set(sys.argv[2:])):
        print(p)
