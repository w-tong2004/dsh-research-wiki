from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from store import legacy_files


class MirrorArchiveTests(unittest.TestCase):
    def test_archive_only_user_changes_and_list_missing_files(self):
        with TemporaryDirectory() as working:
            base = Path(working)
            root = base / "wiki"
            root.mkdir()
            generated = b"unchanged"
            digest = sha256(generated).hexdigest()
            (root / ".research-wiki-manifest.json").write_text(json.dumps({
                "paper.md": digest, "edited.md": digest, "missing.md": digest
            }), encoding="utf-8")
            (root / "paper.md").write_bytes(generated)
            (root / "edited.md").write_bytes(b"personal edit")
            (root / "new.md").write_text("自己的笔记", encoding="utf-8")
            dest = base / "archive"
            report = legacy_files.audit(root, dest)
            self.assertEqual(report["files"], 3)
            self.assertEqual(report["missing"], ["missing.md"])
            self.assertEqual({r["kind"] for r in report["records"]}, {"edited", "unmanaged"})
            self.assertFalse((dest / "paper.md").exists())
            self.assertEqual((dest / "edited.md").read_bytes(), b"personal edit")
            self.assertEqual((dest / "new.md").read_text(encoding="utf-8"), "自己的笔记")
            with self.assertRaises(FileExistsError):
                legacy_files.audit(root, dest)
            with self.assertRaises(ValueError):
                legacy_files.audit(root, root / "nested")
