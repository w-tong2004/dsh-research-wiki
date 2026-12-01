"""Build the three installable Research Wiki packages and check their shared core."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import zipfile


ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {".git", ".env", "node_modules", "__pycache__", "tests", "work", "outputs", "backups"}


def archive_zip(source, target):
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for f in sorted(source.rglob("*")):
            if f.is_file():
                entry = zipfile.ZipInfo(f.relative_to(source).as_posix(), (1980, 1, 1, 0, 0, 0))
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, f.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def check_names(names):
    for name in names:
        p = PurePosixPath(name)
        if (p.is_absolute() or ".." in p.parts or FORBIDDEN.intersection(p.parts)
                or p.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".pyc", ".pem", ".key", ".pdf", ".jsonl"}
                or p.name.endswith(("-wal", "-shm"))):
            raise ValueError(f"Unexpected release material: {name}")


def verify(shared, packed, core_prefix, capability_path):
    check_names(packed)
    for name, expected in shared.items():
        key = capability_path if name == "capabilities.mjs" else core_prefix + name
        if packed.get(key) != expected:
            raise ValueError(f"Invalid shared core at {key}")


def build(output):
    version = json.loads((ROOT / "package.json").read_text(encoding="utf8"))["version"]
    if output.exists():
        raise FileExistsError(f"Choose a new release directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    deps = ["worker.py", "runtime-worker.mjs", "background-index.mjs", "capabilities.mjs"]
    deps += [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "store").rglob("*.py"))]
    shared = {name: (ROOT / name).read_bytes() for name in deps}
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    with TemporaryDirectory(dir=output.parent) as staging:
        stage = Path(staging)
        dest = stage / "release"
        dest.mkdir()
        subprocess.run([npm, "pack", "--pack-destination", str(dest)], cwd=ROOT, check=True)
        subprocess.run(["node", "ports/build.mjs", str(stage / "ports")], cwd=ROOT, check=True)
        tgz, = dest.glob("*.tgz")
        with tarfile.open(tgz) as archive:
            files = {m.name: archive.extractfile(m).read() for m in archive if m.isfile()}
        verify(shared, files, "package/", "package/capabilities.mjs")
        for host, base in (("codex", "plugins/research-wiki/"), ("antigravity", "research-wiki/")):
            zip_path = dest / f"research-wiki-{host}-{version}.zip"
            archive_zip(stage / "ports" / host, zip_path)
            with zipfile.ZipFile(zip_path) as archive:
                files = {name: archive.read(name) for name in archive.namelist()}
            verify(shared, files, base + "core/", base + "capabilities.mjs")
        sums = []
        for f in sorted(dest.iterdir()):
            sums.append(hashlib.sha256(f.read_bytes()).hexdigest() + "  " + f.name)
        (dest / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="ascii")
        dest.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output.resolve())
