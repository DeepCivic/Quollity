"""Match every file of a local Hugging Face download to a Hub commit (decision 36).

    .venv/bin/python -I tools/hub_match.py <repo-id> <local-dir> <commit> [<commit> ...]

LFS files are compared by sha256 against the Hub's lfs.oid, other files by git blob sha1. Stops at the first
commit where every file matches and prints the weight sha256s for `model.weights_sha256`. A gated repo
(e.g. meta-llama/*) hides LFS oids from anonymous requests; set HF_TOKEN (sent as a bearer token) or the
weights will read as DIFFERS. A match on one file is not a match.
"""
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    return h.hexdigest()


def blob(p: Path) -> str:
    d = p.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(d) + d).hexdigest()


def tree(repo: str, commit: str) -> list[dict]:
    req = urllib.request.Request(f"https://huggingface.co/api/models/{repo}/tree/{commit}?recursive=1")
    if os.environ.get("HF_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['HF_TOKEN']}")
    return json.load(urllib.request.urlopen(req))


def main(repo: str, local: Path, commits: list[str]) -> int:
    cache: dict[tuple[str, str], str] = {}
    names = sorted(p.name for p in local.iterdir() if p.is_file())
    # Some downloaders save .gitattributes without the dot.
    hub_name = lambda n, hub: "." + n if n == "gitattributes" and "." + n in hub else n
    for c in commits:
        hub = {e["path"]: e for e in tree(repo, c) if e["type"] == "file"}
        res = {}
        for n in names:
            e = hub.get(hub_name(n, hub))
            if e is None:
                res[n] = "not on the Hub at this commit"
            elif "lfs" in e:
                res[n] = "match" if cache.setdefault(("s", n), sha256(local / n)) == e["lfs"]["oid"] else "DIFFERS"
            else:
                res[n] = "match" if cache.setdefault(("b", n), blob(local / n)) == e["oid"] else "DIFFERS"
        local_set = {hub_name(n, hub) for n in names}
        missing = sorted(p for p in hub if p not in local_set)
        ok = all(v == "match" for v in res.values())
        print(f"commit {c}: {'ALL MATCH' if ok else 'no match'}; {sum(v == 'match' for v in res.values())}/{len(res)} "
              f"local files match; Hub files not downloaded: {missing}")
        for k, v in res.items():
            if v != "match":
                print("   ", k, v)
        if ok:
            weights = {n: cache[("s", n)] for n in names if n.endswith(".safetensors")}
            print(json.dumps({"commit": c, "weights_sha256": weights}, indent=1))
            return 0
    return 1


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], Path(sys.argv[2]), sys.argv[3:]))
