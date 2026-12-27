"""Tests for KnowledgeBaseStore: CRUD, tree hierarchy, attachments, diffs, search, and export."""

import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch

from devkb.store import KnowledgeBaseStore, _resolve_locker_uri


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

    def test_verify_article_graph_rich_static_site_and_locker(self) -> None:
        a1 = self.store.create_article(
            {
                "id": "BE-A-101",
                "title": "API Auth Rules",
                "project": "Backend",
                "tags": ["auth", "security"],
                "body": "| Key | Value |\n| --- | --- |\n| Token | JWT |\n\n> [!TIP]\n> Rotate every 30d.\n\n- [x] Enforce TLS\n",
            }
        )
        self.assertEqual(a1["verification_status"], "unverified")
        verified = self.store.verify_article("BE-A-101", author="Reviewer", review_days=30)
        assert verified is not None
        self.assertEqual(verified["verification_status"], "fresh")
        self.assertEqual(verified["review_days"], 30)

        self.store.create_article(
            {
                "id": "BE-A-102",
                "title": "Gateway Setup",
                "project": "Backend",
                "tags": ["auth"],
                "body": "Follow [[BE-A-101]] before deploying.",
            }
        )
        graph = self.store.build_knowledge_graph()
        node_ids = {n["id"] for n in graph["nodes"]}
        self.assertIn("BE-A-101", node_ids)
        self.assertIn("tag:auth", node_ids)
        self.assertTrue(any(e["type"] == "wiki" and e["target"] == "BE-A-101" for e in graph["edges"]))

        site_dir = Path(self.tmp.name) / "rich-site"
        self.store.export_static_site(site_dir)
        page_html = (site_dir / "articles" / "BE-A-101.html").read_text(encoding="utf-8")
        self.assertIn("<table>", page_html)
        self.assertIn('class="callout tip"', page_html)
        self.assertIn('type="checkbox"', page_html)

        # Locker URI resolution via dkl mock
        self.store.set_secret("openai", "locker://dev-kb/prod/OPENAI_API_KEY")
        with patch("devkb.store._resolve_locker_uri", return_value="sk-from-dkl") as m_lock:
            self.assertEqual(self.store.resolve_api_key("openai"), "sk-from-dkl")
            m_lock.assert_called_once_with("locker://dev-kb/prod/OPENAI_API_KEY")
        status = self.store.get_provider_status()
        self.assertEqual(status["providers"]["openai"]["key_source"], "dkl")
        self.assertEqual(_resolve_locker_uri("invalid-uri"), "")

    def test_sqlite_fts5_search_reindexing_and_cleanup(self) -> None:
        a1 = self.store.create_article(
            {
                "id": "ENG-A-501",
                "title": "PostgreSQL Connection Pooling",
                "project": "Engineering",
                "tags": ["postgres", "pgbouncer"],
                "body": "Use PgBouncer transaction pooling for high-throughput microservices.",
            }
        )
        self.assertTrue(self.store.fts_db_path.is_file())
        hits = self.store.search("PgBouncer")
        self.assertEqual(hits[0]["id"], a1["id"])

        self.store.update_article(a1["id"], {"body": "Use Odyssey connection pooler for PostgreSQL.", "tags": ["postgres", "odyssey"]})
        self.assertEqual(self.store.search("PgBouncer"), [])
        self.assertEqual(self.store.search("Odyssey")[0]["id"], a1["id"])

        self.store.delete_article(a1["id"])
        self.assertEqual(self.store.search("Odyssey"), [])

    def test_code_graph_ast_and_graphify_json(self) -> None:
        ws = Path(self.tmp.name) / "workspace"
        (ws / "pkg").mkdir(parents=True)
        (ws / "pkg" / "auth.py").write_text(
            "def verify_token(tok):\n    return tok == 'ok'\n",
            encoding="utf-8",
        )
        (ws / "pkg" / "api.py").write_text(
            "from pkg import auth\n\ndef handle_req():\n    return auth.verify_token('ok')\n",
            encoding="utf-8",
        )
        self.store.create_article(
            {
                "id": "ENG-A-601",
                "title": "Auth Token Verification",
                "project": "Engineering",
                "body": "Implemented inside `pkg/auth.py` via `verify_token()`.",
            }
        )
        cg = self.store.build_code_graph(ws)
        self.assertEqual(cg["source"], "ast-scanner")
        self.assertTrue(any(n["id"] == "code:pkg/auth.py" for n in cg["nodes"]))
        auth_node = next(n for n in cg["nodes"] if n["id"] == "code:pkg/auth.py")
        self.assertIn("verify_token", auth_node["symbols"])

        q = self.store.query_code_graph("verify_token", workspace_dir=ws)
        self.assertGreaterEqual(len(q["matches"]), 1)

        kg = self.store.build_knowledge_graph(include_code=True, workspace_dir=ws)
        self.assertTrue(any(n["type"] == "code" for n in kg["nodes"]))
        self.assertTrue(any(e["type"] == "documents" and e["source"] == "ENG-A-601" for e in kg["edges"]))

        # Graphify JSON override
        gf_dir = ws / "graphify-out"
        gf_dir.mkdir()
        (gf_dir / "graph.json").write_text(
            json.dumps(
                {
                    "nodes": [
                        {"id": "mod:gateway", "label": "gateway.go", "type": "module", "file": "gateway.go"},
                        {"id": "sym:ServeHTTP", "label": "ServeHTTP()", "type": "function", "file": "gateway.go"},
                    ],
                    "links": [{"source": "mod:gateway", "target": "sym:ServeHTTP", "relation": "contains"}],
                }
            ),
            encoding="utf-8",
        )
        cg_gf = self.store.build_code_graph(ws)
        self.assertTrue(cg_gf["source"].startswith("graphify:"))
        self.assertEqual(len(cg_gf["nodes"]), 2)

    def test_install_git_hook(self) -> None:
        subprocess.run(["git", "-C", str(self.store.root), "init"], check=True, capture_output=True)
        res = self.store.install_git_hook(strict=True)
        self.assertTrue(res["installed"])
        hook_file = Path(res["hook_path"])
        self.assertTrue(hook_file.is_file())
        content = hook_file.read_text(encoding="utf-8")
        self.assertIn("check-drift", content)
        self.assertIn("exit $?", content)


if __name__ == "__main__":
    unittest.main()
