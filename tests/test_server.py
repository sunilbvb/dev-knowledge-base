"""Integration tests for HTTP REST API, static Web UI serving, importer, and CLI."""

import base64
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from devkb.cli import main as cli_main
from devkb.server import create_server


class TestServerAndCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.kb_dir = Path(self.tmp.name) / "kb"
        self.server = create_server(self.kb_dir, host="127.0.0.1", port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _req(self, path: str, method: str = "GET", payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=5) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def test_static_ui_and_api_lifecycle(self) -> None:
        # 1. Static UI files load cleanly
        status, ctype, html = self._req("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"DevKB", html)

        status, ctype, js = self._req("/app.js")
        self.assertEqual(status, 200)
        self.assertIn(b"loadBootstrap", js)

        # 2. Generate and save an article via AI endpoint (offline mode)
        status, _, raw = self._req(
            "/api/ai/generate",
            method="POST",
            payload={
                "provider": "offline",
                "project": "Platform",
                "folder": "CI/CD",
                "description": "Cache pip and npm dependencies in GitHub Actions",
                "source_markdown": "# CI Caching\n\n```yaml\nuses: actions/cache@v4\n```\n",
                "source_name": "ci.md",
                "save": True,
            },
        )
        self.assertEqual(status, 200)
        art = json.loads(raw)["article"]
        self.assertEqual(art["title"], "CI Caching")

        # 3. Upload base64 attachment and fetch it back
        b64 = base64.b64encode(b"hello-attachment").decode("ascii")
        status, _, att_raw = self._req(
            f"/api/articles/{art['id']}/attachments",
            method="POST",
            payload={"filename": "notes.txt", "content_base64": b64},
        )
        self.assertEqual(status, 201)
        att_url = json.loads(att_raw)["attachment"]["url"]
        status, _, fetched_bytes = self._req(att_url)
        self.assertEqual(status, 200)
        self.assertEqual(fetched_bytes, b"hello-attachment")

        # 4. Save provider API key and confirm masked response
        status, _, prov_raw = self._req(
            "/api/providers",
            method="POST",
            payload={"active_provider": "openai", "providers": {"openai": {"api_key": "sk-secret-9999"}}},
        )
        self.assertEqual(status, 200)
        prov_json = json.loads(prov_raw)
        self.assertEqual(prov_json["active_provider"], "openai")
        self.assertTrue(prov_json["providers"]["openai"]["has_key"])
        self.assertNotIn("sk-secret-9999", json.dumps(prov_json))

        # 5. Scan & import a temp docs directory
        docs_dir = Path(self.tmp.name) / "sample-repo"
        (docs_dir / "guides").mkdir(parents=True)
        (docs_dir / "guides" / "auth.md").write_text("# OAuth Flow\n\nUse PKCE for SPAs.\n", encoding="utf-8")

        status, _, scan_raw = self._req("/api/import/scan", method="POST", payload={"directory": str(docs_dir)})
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(scan_raw)["files"]), 1)

        status, _, imp_raw = self._req(
            "/api/import/run",
            method="POST",
            payload={"directory": str(docs_dir), "project": "Sample Repo"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(imp_raw)["count"], 1)

        # 6. Local models discovery endpoint responds cleanly
        status, _, lm_raw = self._req("/api/providers/local-models")
        self.assertEqual(status, 200)
        lm_json = json.loads(lm_raw)
        self.assertIn("models", lm_json)
        self.assertIn("runtimes", lm_json)

        # 7. Folder index, semantic reindex, and SSE streaming endpoints
        status, _, folder_raw = self._req("/api/folder?project=platform&folder=CI/CD")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(folder_raw)["articles"]), 1)

        status, _, idx_raw = self._req("/api/search/reindex", method="POST", payload={})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(json.loads(idx_raw)["count"], 2)

        status, ctype, sse_raw = self._req(
            "/api/ai/generate/stream",
            method="POST",
            payload={"provider": "offline", "description": "Streaming test guide", "save": True},
        )
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", ctype)
        self.assertIn(b"event: done", sse_raw)

        # 8. Verify, Graph, Drift, Capture, OpenAPI import, and Build-Site endpoints
        status, _, ver_raw = self._req(f"/api/articles/{art['id']}/verify", method="POST", payload={})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(ver_raw)["article"]["verification_status"], "fresh")

        status, _, graph_raw = self._req("/api/graph")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(json.loads(graph_raw)["nodes"]), 1)

        status, _, drift_raw = self._req("/api/drift")
        self.assertEqual(status, 200)
        self.assertIn("reports", json.loads(drift_raw))

        status, _, cap_raw = self._req(
            "/api/ai/capture",
            method="POST",
            payload={"provider": "offline", "log_text": "Error: ECONNREFUSED 127.0.0.1:5432", "save": True},
        )
        self.assertEqual(status, 200)
        self.assertIsNotNone(json.loads(cap_raw)["article"])

        status, _, oapi_raw = self._req(
            "/api/import/openapi",
            method="POST",
            payload={"spec": json.dumps({"info": {"title": "Users"}, "paths": {"/users": {"get": {"summary": "List"}}}})},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(oapi_raw)["count"], 1)

        # 9. Graph include_code, Graphify import, Repo Pack, Rich .ipynb, Kroki mock, Providers kroki_url
        status, _, cg_raw = self._req("/api/graph?include_code=1")
        self.assertEqual(status, 200)
        self.assertIn("code_source", json.loads(cg_raw))

        ws = Path(self.tmp.name) / "ws-api"
        ws.mkdir()
        (ws / "main.py").write_text("def run_server():\n    return True\n", encoding="utf-8")

        status, _, gf_raw = self._req("/api/import/graphify", method="POST", payload={"path": str(ws), "use_ai": False})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(json.loads(gf_raw)["nodes"], 1)

        status, _, pack_raw = self._req("/api/import/repo-pack", method="POST", payload={"directory": str(ws), "use_ai": False})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(json.loads(pack_raw)["files_packed"], 1)

        nb_bytes = json.dumps({"cells": [{"cell_type": "markdown", "source": ["# Notebook\nHello"]}]}).encode("utf-8")
        status, _, rich_raw = self._req(
            "/api/import/rich",
            method="POST",
            payload={"filename": "demo.ipynb", "content_base64": base64.b64encode(nb_bytes).decode("ascii"), "use_ai": False},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(rich_raw)["converter"], "ipynb-native")

        with patch("devkb.server.render_kroki_diagram", return_value={"svg": "<svg>ok</svg>", "cached": False, "diagram_type": "d2"}):
            status, _, kroki_raw = self._req("/api/diagrams/kroki", method="POST", payload={"diagram_type": "d2", "source": "a -> b"})
            self.assertEqual(status, 200)
            self.assertIn("<svg>ok</svg>", json.loads(kroki_raw)["svg"])

        status, _, prov_raw = self._req("/api/providers", method="POST", payload={"kroki_url": "https://kroki.example.com"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(prov_raw)["kroki_url"], "https://kroki.example.com")

        # 10. Smart project doc scan & auto-adapt sync
        (ws / "PRD.md").write_text("# Sample PRD\n\nCore goals.\n", encoding="utf-8")
        (ws / "ARD.md").write_text("# Sample ARD\n\nSystem components.\n", encoding="utf-8")
        status, _, smart_scan_raw = self._req(
            "/api/import/scan",
            method="POST",
            payload={"directory": str(ws), "smart_docs": True, "project": "SampleSvc"},
        )
        self.assertEqual(status, 200)
        scan_data = json.loads(smart_scan_raw)
        self.assertEqual(scan_data["counts_by_type"].get("PRD"), 1)
        self.assertEqual(scan_data["counts_by_type"].get("ARD"), 1)

        status, _, sync_raw = self._req(
            "/api/import/sync-project",
            method="POST",
            payload={"directory": str(ws), "project": "SampleSvc", "use_ai": False},
        )
        self.assertEqual(status, 200)
        sync_data = json.loads(sync_raw)
        self.assertGreaterEqual(len(sync_data["created"]), 2)
        self.assertIsNotNone(sync_data["index_article"])

        site_out = Path(self.tmp.name) / "api-site"
        status, _, site_raw = self._req("/api/build-site", method="POST", payload={"out_dir": str(site_out)})
        self.assertEqual(status, 200)
        self.assertTrue((site_out / "index.html").is_file())

    def test_readonly_mode_blocks_mutations(self) -> None:
        ro_kb = Path(self.tmp.name) / "ro-kb"
        ro_server = create_server(ro_kb, host="127.0.0.1", port=0, readonly=True)
        ro_port = ro_server.server_address[1]
        ro_thread = threading.Thread(target=ro_server.serve_forever, daemon=True)
        ro_thread.start()
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(f"http://127.0.0.1:{ro_port}/api/bootstrap", timeout=5) as resp:
                boot = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(boot["readonly"])

            req = urllib.request.Request(
                f"http://127.0.0.1:{ro_port}/api/articles",
                data=json.dumps({"title": "Blocked"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                opener.open(req, timeout=5)
            self.assertEqual(ctx.exception.code, 403)
        finally:
            ro_server.shutdown()
            ro_server.server_close()

    def test_cli_commands(self) -> None:
        cli_kb = Path(self.tmp.name) / "cli-kb"
        rc = cli_main(["--kb", str(cli_kb), "init", "--project", "CLI Docs", "--author", "Tester"])
        self.assertEqual(rc, 0)

        rc = cli_main(
            [
                "--kb",
                str(cli_kb),
                "generate",
                "--desc",
                "How to debug gRPC timeouts",
                "--project",
                "CLI Docs",
                "--provider",
                "offline",
            ]
        )
        self.assertEqual(rc, 0)
        rc = cli_main(["--kb", str(cli_kb), "search", "gRPC"])
        self.assertEqual(rc, 0)

        ws = Path(self.tmp.name) / "cli-ws"
        ws.mkdir()
        (ws / "app.py").write_text("def cli_ok():\n    pass\n", encoding="utf-8")
        nb_file = ws / "notes.ipynb"
        nb_file.write_text(json.dumps({"cells": [{"cell_type": "markdown", "source": ["# CLI NB"]}]}), encoding="utf-8")

        self.assertEqual(cli_main(["--kb", str(cli_kb), "from-graphify", str(ws)]), 0)
        self.assertEqual(cli_main(["--kb", str(cli_kb), "pack", str(ws), "--no-ai"]), 0)
        self.assertEqual(cli_main(["--kb", str(cli_kb), "import-doc", str(nb_file)]), 0)
        (ws / "PRD.md").write_text("# CLI PRD\n\nGoals.\n", encoding="utf-8")
        (ws / "API.md").write_text("# CLI API\n\nGET /ping\n", encoding="utf-8")
        self.assertEqual(cli_main(["--kb", str(cli_kb), "sync-project", str(ws), "--dry-run"]), 0)
        self.assertEqual(cli_main(["--kb", str(cli_kb), "sync-project", str(ws)]), 0)

        code_only = Path(self.tmp.name) / "zero-doc-svc"
        code_only.mkdir()
        (code_only / "server.py").write_text('if path == "/api/health":\n    pass\n', encoding="utf-8")
        (code_only / "Dockerfile").write_text("FROM python:3.12\n", encoding="utf-8")
        self.assertEqual(cli_main(["--kb", str(cli_kb), "sync-project", str(code_only), "--bootstrap-missing", "--write-repo-docs"]), 0)
        self.assertTrue((code_only / "ARD.md").is_file())


if __name__ == "__main__":
    unittest.main()
