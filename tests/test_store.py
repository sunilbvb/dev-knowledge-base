"""Tests for KnowledgeBaseStore: CRUD, tree hierarchy, attachments, diffs, search, and export."""

import tempfile
import unittest
from pathlib import Path

from devkb.store import KnowledgeBaseStore


class TestKnowledgeBaseStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = KnowledgeBaseStore(self.tmp.name)
        self.store.ensure_initialized()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_article_crud_tree_and_diffs(self) -> None:
        art = self.store.create_article(
            {
                "title": "Configure Non-Modal Commit",
                "project": "IntelliJ Platform",
                "folder": "Version control/Common",
                "author": "Alice",
                "tags": ["git", "ide"],
                "body": "## Step 1\n\nOpen Settings.\n",
            }
        )
        self.assertTrue(art["id"].startswith("IP-A-"))
        self.assertEqual(art["folder"], "Version control/Common")

        # Update and verify revision diff recorded
        updated = self.store.update_article(
            art["id"],
            {"title": "Configure Non-Modal Commit Behavior", "body": "## Step 1\n\nOpen Settings.\n\n## Step 2\n\nToggle Float.\n", "updated_by": "Bob"},
        )
        self.assertIsNotNone(updated)
        assert updated is not None
        actions = [e["action"] for e in updated["activity"]]
        self.assertIn("Title updated", actions)
        self.assertIn("Content updated", actions)

        # Tree hierarchy
        tree = self.store.build_tree()
        self.assertEqual(len(tree), 1)
        proj = tree[0]
        self.assertEqual(proj["children"][0]["name"], "Version control")
        self.assertEqual(proj["children"][0]["children"][0]["name"], "Common")
        self.assertEqual(proj["children"][0]["children"][0]["children"][0]["id"], art["id"])

    def test_attachments_comments_search_and_export(self) -> None:
        art = self.store.create_article(
            {
                "title": "Docker Compose Networking",
                "project": "Backend",
                "tags": ["docker"],
                "body": "Use `host.docker.internal` to reach local Ollama.\n",
            }
        )
        att = self.store.save_attachment(art["id"], "arch.png", b"\x89PNG\r\n\x1a\n", author="Alice")
        self.assertIsNotNone(att)
        assert att is not None
        self.assertTrue(att["is_image"])

        cmt = self.store.add_comment(art["id"], "Bob", "Works on macOS too.")
        self.assertIsNotNone(cmt)

        hits = self.store.search("Ollama")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], art["id"])

        html_out = self.store.export_html_bundle()
        self.assertIn("Docker Compose Networking", html_out)
        self.assertIn(art["id"], html_out)

        self.assertTrue(self.store.delete_attachment(art["id"], att["name"]))
        self.assertTrue(self.store.delete_article(art["id"]))
        self.assertIsNone(self.store.get_article(art["id"]))

    def test_secrets_are_resolved_and_masked(self) -> None:
        self.store.set_secret("openai", "sk-test-1234567890abcdef")
        self.assertEqual(self.store.resolve_api_key("openai"), "sk-test-1234567890abcdef")
        status = self.store.get_provider_status()
        masked = status["providers"]["openai"]["masked_key"]
        self.assertTrue(masked.startswith("sk-t"))
        self.assertTrue(masked.endswith("cdef"))
        self.assertNotIn("1234567890", masked)

    def test_backlinks_folder_contents_and_static_site_builder(self) -> None:
        a1 = self.store.create_article(
            {
                "id": "BE-A-101",
                "title": "Database Indexing",
                "project": "Backend",
                "folder": "Database/Postgres",
                "body": "Always index foreign keys.",
            }
        )
        self.store.save_attachment(a1["id"], "index.txt", b"btree")
        self.store.create_article(
            {
                "id": "BE-A-102",
                "title": "Query Performance Guide",
                "project": "Backend",
                "folder": "Database",
                "body": "See [[BE-A-101]] for indexing rules.",
            }
        )
        loaded = self.store.get_article("BE-A-101")
        assert loaded is not None
        self.assertEqual(len(loaded["backlinks"]), 1)
        self.assertEqual(loaded["backlinks"][0]["id"], "BE-A-102")

        folder_info = self.store.list_folder_contents("backend", "Database")
        self.assertEqual(folder_info["subfolders"], ["Postgres"])
        self.assertEqual(len(folder_info["articles"]), 1)

        site_dir = Path(self.tmp.name) / "site"
        res = self.store.export_static_site(site_dir)
        self.assertEqual(res["articles"], 2)
        self.assertTrue((site_dir / "index.html").is_file())
        self.assertTrue((site_dir / "search-index.json").is_file())
        self.assertTrue((site_dir / "articles" / "BE-A-101.html").is_file())
        self.assertTrue((site_dir / "attachments" / "BE-A-101" / "index.txt").is_file())


if __name__ == "__main__":
    unittest.main()
