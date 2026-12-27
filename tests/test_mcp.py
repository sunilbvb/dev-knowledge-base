"""Tests for the DevKB Model Context Protocol (MCP) stdio server."""

import io
import json
import tempfile
import unittest

from devkb.mcp import serve_mcp_stdio
from devkb.store import KnowledgeBaseStore


class TestMCPServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = KnowledgeBaseStore(self.tmp.name)
        self.store.ensure_initialized()
        self.art = self.store.create_article(
            {
                "id": "ENG-A-101",
                "title": "Redis Connection Pooling",
                "project": "Engineering",
                "folder": "Infra/Cache",
                "body": "Configure max_connections=50 in production.",
            }
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_mcp_stdio_protocol_lifecycle(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_kb", "arguments": {"query": "Redis"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "read_article", "arguments": {"article_id": "ENG-A-101"}}},
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "create_article",
                    "arguments": {"title": "MCP Created", "project": "Engineering", "body": "## Hello\n\nVia MCP."},
                },
            },
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "verify_article", "arguments": {"article_id": "ENG-A-101"}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "check_drift", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "query_code_graph", "arguments": {"query": "store"}}},
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "scan_project_docs", "arguments": {"directory": "."}}},
        ]
        stdin = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
        stdout = io.StringIO()
        serve_mcp_stdio(self.tmp.name, readonly=False, in_stream=stdin, out_stream=stdout)

        responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(responses), 9)  # notification emits no response
        self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "dev-kb")
        tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
        self.assertIn("create_article", tool_names)
        self.assertIn("check_drift", tool_names)
        self.assertIn("verify_article", tool_names)
        self.assertIn("query_code_graph", tool_names)
        self.assertIn("scan_project_docs", tool_names)
        self.assertIn("sync_project_docs", tool_names)

        search_hits = json.loads(responses[2]["result"]["content"][0]["text"])
        self.assertEqual(search_hits[0]["id"], "ENG-A-101")

        read_art = json.loads(responses[3]["result"]["content"][0]["text"])
        self.assertEqual(read_art["title"], "Redis Connection Pooling")

        created = json.loads(responses[4]["result"]["content"][0]["text"])
        self.assertEqual(created["title"], "MCP Created")

        verified = json.loads(responses[5]["result"]["content"][0]["text"])
        self.assertTrue(verified["verified_at"])

        drift = json.loads(responses[6]["result"]["content"][0]["text"])
        self.assertGreaterEqual(drift["total_articles"], 2)

        cg = json.loads(responses[7]["result"]["content"][0]["text"])
        self.assertIn("matches", cg)
        self.assertIn("blast_radius_nodes", cg)

        scanned = json.loads(responses[8]["result"]["content"][0]["text"])
        self.assertIn("counts_by_type", scanned)

    def test_mcp_readonly_blocks_writes(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "create_article", "arguments": {"title": "Blocked", "body": "x"}},
            },
        ]
        stdin = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
        stdout = io.StringIO()
        serve_mcp_stdio(self.tmp.name, readonly=True, in_stream=stdin, out_stream=stdout)

        responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        tool_names = [t["name"] for t in responses[0]["result"]["tools"]]
        self.assertNotIn("create_article", tool_names)
        self.assertNotIn("sync_project_docs", tool_names)
        self.assertIn("scan_project_docs", tool_names)
        self.assertTrue(responses[1]["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
