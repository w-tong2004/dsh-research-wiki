"""Exercise the research wiki through its actual JSON worker interface."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


WORKER = Path(__file__).resolve().parents[1] / "worker.py"


class ResearchWikiSmoke(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="research-wiki-test-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.db = str(self.directory / "library.sqlite3")

    def request(self, action, args=None, *, succeeds=True):
        payload = {"action": action, "db": self.db, "args": args or {}}
        process = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(WORKER)],
            input=json.dumps(payload).encode("utf-8"),
            capture_output=True,
            timeout=20,
        )
        body = json.loads(process.stdout)
        self.assertEqual(process.returncode == 0, succeeds, body)
        self.assertEqual(body["ok"], succeeds, body)
        if succeeds:
            return body["result"]
        self.assertTrue(body["error"])
        return body["error"]

    def publish_short_fixture(self, data):
        part = self.request("read", {"source_id": data["source_id"], "digest": data["digest"]})
        self.assertIsNone(part["next_offset"])
        self.request("checkpoint", {**data, "offset": part["offset"], "end": part["end_offset"], "receipt": part["receipt"]})
        return self.request("finalize", {"source_id": data["source_id"], "digest": data["digest"]})

    def test_evidence_revision_shared_method_and_removal(self):
        problem = "如何提高恢复率"
        method = "失败后检索"
        a = "相对基线 A，恢复率上升。"
        b = "相对基线 B，恢复率下降。"
        sources = {}
        for source_id, kind, evidence in [("paper-A", "paper", a), ("chat-B", "chat", b)]:
            item = self.request("import", {
                "source_id": source_id, "kind": kind, "title": source_id, "content": evidence,
            })
            self.assertEqual(item["change"], "added")
            self.assertTrue(item["needs_extraction"])
            data = {
                "source_id": source_id, "digest": item["digest"], "summary": evidence,
                "entries": [{"problem": problem, "method": method, "claim": evidence, "evidence": evidence}],
            }
            self.publish_short_fixture(data)
            sources[source_id] = data

        self.assertEqual(self.request("status")["counts"]["ready"], 2)
        review = self.request("compare", {"problem": problem, "method": method})
        self.assertEqual(review["source_count"], 2)
        self.assertEqual({x["evidence"] for x in review["entries"]}, {a, b})
        self.assertTrue(self.request("compare", {"problem": problem, "limit": 1})["truncated"])
        self.assertEqual(len(self.request("search", {"query": method})["entries"]), 2)
        topic = self.request("page", {"page_type": "method", "name": method})
        self.assertEqual(topic["entry_count"], 2)
        self.assertIn(a, topic["markdown"])
        self.assertIn(b, topic["markdown"])
        self.assertEqual({p["name"] for p in topic["related_pages"] if p["page_type"] == "source"},
                         set(sources))
        graph = self.request("graph")
        methods = [n for n in graph["nodes"] if n["type"] == "method" and n["label"] == method]
        self.assertEqual(len(methods), 1)
        self.assertEqual(len({e["source"] for e in graph["edges"] if e["target"] == methods[0]["id"]}), 2)
        html_file = self.directory / "wiki.html"
        self.request("graph", {"output_path": str(html_file)})
        original_html = html_file.read_text(encoding="utf-8")
        self.assertIn(methods[0]["id"], original_html)
        self.assertNotIn("__WIKI_GRAPH_DATA__", original_html)
        self.request("graph", {"output_path": str(html_file)}, succeeds=False)
        self.assertEqual(html_file.read_text(encoding="utf-8"), original_html)

        previous = sources["paper-A"]
        invalid = {**previous, "entries": [{"problem": problem, "evidence": "文中不存在的证据"}]}
        self.request("commit", invalid, succeeds=False)
        self.assertEqual(self.request("compare", {"problem": problem})["source_count"], 2)
        update = self.request("import", {
            "source_id": "paper-A", "title": "paper-A", "kind": "paper", "content": a + "更正。",
        })
        self.assertEqual(update["change"], "updated")
        self.assertNotEqual(update["digest"], previous["digest"])
        self.request("commit", previous, succeeds=False)
        during_update = self.request("compare", {"problem": problem})
        self.assertEqual(during_update["source_count"], 2)
        self.assertTrue(next(x for x in during_update["entries"] if x["source_id"] == "paper-A")["pending_update"])
        self.publish_short_fixture({**previous, "digest": update["digest"]})
        self.assertTrue(self.request("remove", {"source_id": "chat-B"})["removed"])
        self.assertFalse(self.request("remove", {"source_id": "chat-B"})["removed"])
        review = self.request("compare", {"problem": problem})
        self.assertEqual([entry["evidence"] for entry in review["entries"]], [a])
        self.assertTrue(any(node["id"] == methods[0]["id"] for node in self.request("graph")["nodes"]))

    def test_incremental_directory_import_read_and_exclusion(self):
        inbox = self.directory / "inbox"
        inbox.mkdir()
        paths = [inbox / "a.md", inbox / "b.txt"]
        for path in paths:
            path.write_text("可回查的原句。", encoding="utf-8")
        folder = {"directory": str(inbox)}
        page = self.request("sync", {**folder, "limit": 1})
        self.assertEqual(len(page["items"]), 1)
        self.assertIsNotNone(page["next_offset"])
        page_2 = self.request("sync", {**folder, "limit": 1, "offset": page["next_offset"]})
        self.assertIsNone(page_2["next_offset"])
        self.assertNotEqual(page["items"][0]["source_id"], page_2["items"][0]["source_id"])

        selected = self.request("import", {"path": str(paths[0])})
        source_id = selected["source_id"]
        self.assertEqual(selected["change"], "unchanged")
        partial = self.request("read", {"source_id": source_id, "limit": 3})
        tail = self.request("read", {"source_id": source_id, "offset": partial["next_offset"]})
        original = partial["content"] + tail["content"]
        self.assertEqual(original, paths[0].read_text(encoding="utf-8"))
        self.publish_short_fixture({
            "source_id": source_id, "digest": selected["digest"], "summary": original,
            "entries": [{"claim": original, "evidence": original}],
        })
        refreshed = self.request("sync", folder)
        self.assertEqual(refreshed["counts"]["unchanged"], 2)
        self.assertEqual(refreshed["errors"], [])
        row = next(item for item in refreshed["items"] if item["source_id"] == source_id)
        self.assertFalse(row["needs_extraction"])
        self.request("remove", {"source_id": source_id})
        self.assertTrue(paths[0].is_file())
        self.assertEqual(self.request("sync", folder)["counts"]["excluded"], 1)
        self.request("read", {"source_id": source_id}, succeeds=False)
        restored = self.request("import", {"path": str(paths[0])})
        self.assertTrue(restored["needs_extraction"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
