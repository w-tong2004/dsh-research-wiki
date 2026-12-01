import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import worker
from store import deployment, library, workspace_migrate as migration


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.configured = self.root / "library.sqlite3"
        self.new = self.root / "library.v1.sqlite3"
        self.saved = self.root / "original-backup.sqlite3"
        self.recovery = self.root / "restore.sqlite3"
        self.put("original", "First evidence.")
        with sqlite3.connect(self.configured) as db:
            db.execute("PRAGMA user_version=2")
        db.close()
        migration.migrate(self.configured, self.new, self.saved)

    def run_action(self, action, **args):
        return worker.dispatch({"db": str(self.configured), "action": action, "args": args})

    def put(self, sid, text):
        return self.run_action("import", source_id=sid, kind="note", content=text)

    def test_activation_restart_restore_preserves_late_addition_and_deletion(self):
        with self.assertRaisesRegex(ValueError, "egacy"):
            self.put("early", "Must migrate first.")
        deployment.activate(self.configured, self.new, self.saved)
        self.assertTrue(deployment.activate(self.configured, self.new, self.saved)["already_active"])
        self.put("later", "Added after cutover.")
        self.run_action("remove", source_id="original")
        with patch.object(deployment, "finish_restore", side_effect=OSError("simulated interruption")):
            with self.assertRaises(OSError):
                deployment.restore(self.configured, self.recovery, self.saved)
        readable = deployment.finish_restore(self.configured, self.recovery)
        records = [json.loads(line) for line in readable.read_text(encoding="utf8").splitlines()]
        self.assertIn("workspace_project_sources", records[0]["tables"])
        self.assertEqual(deployment.resolved(self.configured), self.configured)
        with sqlite3.connect(self.configured) as conn:
            self.assertEqual(conn.execute("SELECT source_id,content FROM sources").fetchall(),
                             [("later", "Added after cutover.")])
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
        conn.close()

    def test_refuses_drift_and_pointer_escape(self):
        with sqlite3.connect(self.configured) as db:
            db.execute("UPDATE sources SET title='A concurrent legacy edit'")
        db.close()
        with self.assertRaisesRegex(ValueError, "changed"):
            deployment.activate(self.configured, self.new, self.saved)
        self.assertFalse(deployment._pointer(self.configured).exists())
        deployment._pointer(self.configured).write_text(json.dumps({"format": 1, "target": "../outside.sqlite3"}))
        with self.assertRaisesRegex(ValueError, "manifest"):
            deployment.resolved(self.configured)


if __name__ == "__main__":
    unittest.main()
