"""List edited and unmanaged Markdown pages in a retired mirror and optionally copy them for reading."""
import argparse
from hashlib import sha256
import json
from pathlib import Path


def audit(mirror, destination=None):
    root = Path(mirror).resolve(strict=True)
    hashes = json.loads((root / ".research-wiki-manifest.json").read_text(encoding="utf-8"))
    if not isinstance(hashes, dict):
        raise ValueError("Invalid legacy manifest")
    dest = Path(destination).resolve() if destination else None
    if dest and (dest == root or root in dest.parents):
        raise ValueError("Choose an archive outside the generated mirror.")
    records = []
    files = {}
    for path in sorted(root.rglob("*.md")):
        if not path.is_file() or not path.resolve().is_relative_to(root):
            continue
        name = path.relative_to(root).as_posix()
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        files[name] = digest
        if hashes.get(name) == digest:
            continue
        records.append({"file": name, "kind": "edited" if name in hashes else "unmanaged", "sha256": digest})
    if dest:
        # New output only; never overwrite an existing user-editable archive.
        dest.mkdir(parents=True, exist_ok=False)
        for row in records:
            source = root / row["file"]
            data = source.read_bytes()
            if not source.resolve().is_relative_to(root) or sha256(data).hexdigest() != row["sha256"]:
                raise ValueError("Mirror changed during archive; run again into another new directory.")
            out = dest / row["file"]
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as handle:
                handle.write(data)
    return {"files": len(files), "managed": len(hashes), "edited_or_unmanaged": len(records),
            "missing": sorted(hashes.keys() - files.keys()), "records": records}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mirror")
    parser.add_argument("--copy-edits-to")
    a = parser.parse_args()
    print(json.dumps(audit(a.mirror, a.copy_edits_to), ensure_ascii=True))
