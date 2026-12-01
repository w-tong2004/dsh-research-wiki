from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import worker
from store import library, task_lease


class TaskLeaseTests(unittest.TestCase):
    def setUp(self):
        dir = TemporaryDirectory()
        self.addCleanup(dir.cleanup)
        self.db = str(Path(dir.name)/"tasks.sqlite")
        self.text = "This is a selected source."
        self.digest = sha256(self.text.encode()).hexdigest()
        library.put(self.db,"p","paper","Paper",self.text,self.digest)

    def run_tool(self, action, **args):
        return worker.dispatch({"action":action, "db":self.db, "args":args})

    def test_index_request_survives_crash_change_while_running_and_terminal_errors(self):
        self.assertEqual(task_lease.status(self.db)["index"]["state"],"queued")
        lease = self.run_tool("task_claim",kind="index",owner="DSH")
        self.assertTrue(lease["acquired"])
        busy = self.run_tool("task_claim",kind="index",owner="Codex")
        self.assertEqual(busy["reason"],"busy")
        library.put(self.db,"n","note","Note","another",sha256(b"another").hexdigest())
        self.assertEqual(self.run_tool("task_finish",token=lease["token"],state="done")["state"],"queued")
        new = self.run_tool("task_claim",kind="index",owner="Codex")
        self.assertEqual(self.run_tool("task_finish",token=new["token"],state="blocked",detail="offline")["state"],"blocked")
        self.assertEqual(self.run_tool("task_status")["index"]["detail"],"offline")
        self.assertEqual(self.run_tool("task_claim",kind="index",owner="DSH")["reason"],"blocked")
        self.assertTrue(self.run_tool("task_claim",kind="index",owner="DSH",force=True)["acquired"])

    def test_pressing_retry_and_renewing_preserve_exclusive_source_revision(self):
        fields = {"source_id":"p","digest":self.digest}
        with patch.object(task_lease,"_now",return_value=1000):
            lease = self.run_tool("extraction_claim",**fields)
            self.assertTrue(lease["acquired"])
            read = library.read_source(self.db,"p")
            passage = dict(**fields,offset=0,end=read["end_offset"],receipt=read["receipt"],
                           summary="Grounded summary",entries=[{"claim":self.text,"evidence":self.text}])
            with self.assertRaisesRegex(ValueError,"lease"):
                self.run_tool("checkpoint",**passage)
        with patch.object(task_lease,"_now",return_value=60_000):
            renewed = self.run_tool("extraction_renew",token=lease["token"])
            self.assertGreater(renewed["expires_at"],lease["expires_at"])
        with patch.object(task_lease,"_now",return_value=130_000):
            self.assertEqual(self.run_tool("extraction_claim",**fields)["reason"],"busy")
        with patch.object(task_lease,"_now",return_value=200_000):
            next_lease = self.run_tool("extraction_claim",**fields)
            with self.assertRaisesRegex(ValueError,"lease"):
                self.run_tool("checkpoint",**passage,lease_token=lease["token"])
            with self.assertRaisesRegex(ValueError,"lease"):
                self.run_tool("extraction_finish",token=lease["token"],state="done")
            self.run_tool("checkpoint",**passage,lease_token=next_lease["token"])
            self.run_tool("finalize",**fields,lease_token=next_lease["token"])
            self.run_tool("extraction_finish",token=next_lease["token"],state="done")
            self.assertEqual(self.run_tool("extraction_claim",**fields)["reason"],"done")

    def test_read_status_neither_creates_library_nor_schedules(self):
        unknown = str(Path(self.db).with_name("absent.sqlite"))
        summary = task_lease.status(unknown)
        self.assertEqual(summary["index"],{"state":"idle","requested":0,"completed":0,"detail":""})
        self.assertEqual(summary["extractions"],[])
        self.assertFalse(Path(unknown).exists())
