"""Tests for AI engine: Local Ollama, Local OpenAI, Cloud API keys, Offline synthesis, and Ask KB."""

import json
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from devkb.ai import (
    _attach_vision_to_messages,
    _chunk_text,
    ask_knowledge_base,
    capture_error_log,
    check_code_drift,
    discover_installed_local_models,
    discover_models,
    generate_from_git,
    generate_kb_entry,
    hybrid_search,
    reindex_semantic_index,
    render_kroki_diagram,
    stream_ask_knowledge_base,
    stream_generate_kb_entry,
    transform_article_with_ai,
)
from devkb.importer import (
    classify_project_doc,
    generate_repo_onboarding_pack,
    import_graphify_to_kb,
    import_openapi_spec,
    import_rich_document,
    scan_project_docs,
    sync_project_docs,
    sync_workspace_projects,
)
from devkb.store import KnowledgeBaseStore


class TestAIEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = KnowledgeBaseStore(self.tmp.name)
        self.store.ensure_initialized()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_offline_synthesis_from_markdown(self) -> None:
        md = "# Deploy FastAPI with Docker\n\n```bash\ndocker build -t api .\n```\n"
        res = generate_kb_entry(
            store=self.store,
            description="Guide for deploying our FastAPI microservice.",
            source_markdown=md,
            source_name="DEPLOY.md",
            template="how-to",
            provider="offline",
        )
        self.assertEqual(res["title"], "Deploy FastAPI with Docker")
        self.assertEqual(res["provider_used"], "offline")
        self.assertIn("docker build -t api", res["body"])
        self.assertIn("docker", res["tags"])

    def test_ollama_local_generation_and_discovery(self) -> None:
        def fake_http(url, method="GET", payload=None, headers=None, timeout=90):
            if url.endswith("/api/tags"):
                return {"models": [{"name": "llama3.2:latest"}, {"name": "qwen2.5-coder:7b"}]}
            if url.endswith("/api/chat"):
                self.assertEqual(payload["model"], "qwen2.5-coder:7b")
                return {
                    "message": {
                        "content": json.dumps(
                            {
                                "title": "Local LLM Setup Guide",
                                "folder": "AI/Local",
                                "tags": ["ollama", "llm"],
                                "callout": {"type": "tip", "text": "Runs offline."},
                                "body": "## Steps\n\nRun `ollama serve`.",
                            }
                        )
                    }
                }
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("devkb.ai._http_json", side_effect=fake_http):
            probe = discover_models("ollama", base_url="http://localhost:11434")
            self.assertEqual(probe["models"], ["llama3.2:latest", "qwen2.5-coder:7b"])

            gen = generate_kb_entry(
                store=self.store,
                description="Document local Ollama setup",
                provider="ollama",
                model="qwen2.5-coder:7b",
            )
            self.assertEqual(gen["title"], "Local LLM Setup Guide")
            self.assertEqual(gen["provider_used"], "ollama")
            self.assertEqual(gen["model_used"], "qwen2.5-coder:7b")

    def test_cloud_api_key_providers_and_ask_kb(self) -> None:
        self.store.create_article(
            {
                "id": "ENG-A-101",
                "title": "JWT Key Rotation",
                "project": "Engineering",
                "body": "Rotate JWKS keys every 30 days using dual-signing.",
            }
        )

        captured = {}

        def fake_http(url, method="GET", payload=None, headers=None, timeout=90):
            captured["url"] = url
            captured["headers"] = headers or {}
            if "openai.com" in url:
                return {"choices": [{"message": {"content": "Rotate JWKS every 30 days [ENG-A-101]."}}]}
            if "anthropic.com" in url:
                return {"content": [{"type": "text", "text": "## Updated\n\nPolished content."}]}
            if "generativelanguage.googleapis.com" in url:
                return {"candidates": [{"content": {"parts": [{"text": json.dumps({"title": "Gemini Entry", "folder": "Docs", "tags": ["gemini"], "body": "## Body\n\nOk"})}]}}]}
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("devkb.ai._http_json", side_effect=fake_http):
            ans = ask_knowledge_base(
                store=self.store,
                question="How often do we rotate JWT keys?",
                provider="openai",
                api_key="sk-openai-test",
            )
            self.assertIn("ENG-A-101", ans["answer"])
            self.assertEqual(captured["headers"]["Authorization"], "Bearer sk-openai-test")

            tr = transform_article_with_ai(
                store=self.store,
                title="JWT Key Rotation",
                body="Rotate keys.",
                action="polish",
                provider="anthropic",
                api_key="sk-ant-test",
            )
            self.assertIn("Polished content", tr["body"])
            self.assertEqual(captured["headers"]["x-api-key"], "sk-ant-test")

            gem = generate_kb_entry(
                store=self.store,
                description="Test Gemini",
                provider="gemini",
                api_key="AIza-test",
            )
            self.assertEqual(gem["title"], "Gemini Entry")
            self.assertIn("key=AIza-test", captured["url"])

    def test_discover_installed_local_models_combines_disk_and_running(self) -> None:
        fake_disk_lms = [
            {
                "id": "qwen/qwen3.8-27b",
                "display_name": "Qwen3.8 27B",
                "provider": "local_openai",
                "runtime": "lmstudio",
                "status": "installed",
                "params": "27B",
                "quantization": "4bit",
                "size_gb": 15.0,
                "can_auto_load": True,
            }
        ]
        fake_disk_ollama = [
            {
                "id": "llama3.2:latest",
                "display_name": "llama3.2:latest",
                "provider": "ollama",
                "runtime": "ollama",
                "status": "installed",
                "params": "",
                "quantization": "",
                "size_gb": None,
                "can_auto_load": False,
            }
        ]

        def fake_discover(provider, base_url=None, api_key=""):
            if provider == "ollama":
                return {"ok": True, "provider": "ollama", "models": ["llama3.2:latest"]}
            return {"ok": True, "provider": "local_openai", "models": []}

        with patch("devkb.ai._scan_lmstudio_models", return_value=fake_disk_lms), patch(
            "devkb.ai._scan_ollama_manifests", return_value=fake_disk_ollama
        ), patch("devkb.ai.discover_models", side_effect=fake_discover):
            res = discover_installed_local_models()
            ids = {m["id"]: m for m in res["models"]}
            self.assertIn("qwen/qwen3.8-27b", ids)
            self.assertEqual(ids["qwen/qwen3.8-27b"]["status"], "installed")
            self.assertIn("llama3.2:latest", ids)
            self.assertEqual(ids["llama3.2:latest"]["status"], "running")

    def test_hybrid_search_streaming_vision_and_git_diff(self) -> None:
        self.store.create_article(
            {
                "id": "ENG-A-200",
                "title": "Kubernetes Readiness Probes",
                "project": "Engineering",
                "body": "Configure /healthz readinessProbe and livenessProbe thresholds.",
            }
        )
        idx_res = reindex_semantic_index(self.store)
        self.assertEqual(idx_res["count"], 1)
        hits = hybrid_search(self.store, "healthz readinessProbe")
        self.assertEqual(hits[0]["id"], "ENG-A-200")

        # Vision message formatting for OpenAI/LM Studio & Ollama
        msgs = [{"role": "user", "content": "Explain this diagram"}]
        oai_msgs = _attach_vision_to_messages(msgs, ["data:image/png;base64,AAAA"], "local_openai")
        self.assertIsInstance(oai_msgs[0]["content"], list)
        self.assertEqual(oai_msgs[0]["content"][1]["type"], "image_url")

        ol_msgs = _attach_vision_to_messages(msgs, ["data:image/png;base64,AAAA"], "ollama")
        self.assertEqual(ol_msgs[0]["images"], ["AAAA"])

        # Streaming offline generation & ask
        gen_events = list(stream_generate_kb_entry(self.store, description="How to run healthchecks", provider="offline"))
        self.assertTrue(any(e["type"] == "result" for e in gen_events))
        ask_events = list(stream_ask_knowledge_base(self.store, question="readinessProbe", provider="offline"))
        self.assertEqual(ask_events[-1]["citations"][0]["id"], "ENG-A-200")

        # Git diff synthesis against temporary git repo
        repo_dir = Path(self.tmp.name) / "git-repo"
        repo_dir.mkdir()
        subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo_dir), "config", "user.email", "dev@example.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo_dir), "config", "user.name", "Dev"], check=True, capture_output=True)
        (repo_dir / "app.py").write_text("print('hello')\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo_dir), "commit", "-m", "feat: add app"], check=True, capture_output=True)

        git_gen = generate_from_git(self.store, repo_dir, rev_range="HEAD~1..HEAD", provider="offline")
        self.assertIn("app.py", git_gen["body"])

    def test_chunking_drift_detector_capture_and_openapi_import(self) -> None:
        long_md = "\n\n".join(f"## Section {i}\n\n" + ("word " * 250) for i in range(6))
        chunks = _chunk_text(long_md, max_chars=2500)
        self.assertGreater(len(chunks), 1)

        ws = Path(self.tmp.name) / "ws"
        (ws / "src").mkdir(parents=True)
        (ws / "src" / "real.py").write_text("ok = True\n", encoding="utf-8")

        self.store.create_article(
            {
                "id": "ENG-A-301",
                "title": "Service Entrypoint",
                "project": "Engineering",
                "body": "Valid path `src/real.py` and missing path `src/deleted_file.py`.",
            }
        )
        drift = check_code_drift(self.store, workspace_dir=ws)
        self.assertEqual(drift["flagged_count"], 1)
        self.assertEqual(drift["reports"][0]["status"], "drift")
        self.assertIn("src/deleted_file.py", drift["reports"][0]["missing_paths"])

        cap = capture_error_log(
            self.store,
            log_text="Traceback (most recent call last):\nConnectionError: Redis timeout on port 6379",
            command="pytest tests/",
            save=True,
            provider="offline",
        )
        self.assertIsNotNone(cap["article"])
        self.assertIn("troubleshooting", cap["article"]["tags"])

        openapi_spec = json.dumps(
            {
                "openapi": "3.0.0",
                "info": {"title": "Orders API", "version": "1.0.0"},
                "paths": {
                    "/orders": {
                        "get": {"tags": ["Orders"], "summary": "List orders"},
                        "post": {"tags": ["Orders"], "summary": "Create order"},
                    }
                },
            }
        )
        created = import_openapi_spec(self.store, openapi_spec, project_name="Orders")
        self.assertEqual(len(created), 1)
        self.assertIn("/orders", created[0]["body"])

    def test_ast_symbol_drift_kroki_cache_repo_pack_and_ipynb(self) -> None:
        ws = Path(self.tmp.name) / "ast-ws"
        ws.mkdir()
        (ws / "worker.py").write_text("def process_job(job_id):\n    return job_id\n", encoding="utf-8")
        self.store.create_article(
            {
                "id": "ENG-A-401",
                "title": "Job Worker",
                "project": "Engineering",
                "body": "Calls `process_job()` and deprecated `legacy_dispatch()` in `worker.py`.",
            }
        )
        drift = check_code_drift(self.store, workspace_dir=ws)
        self.assertEqual(drift["flagged_count"], 1)
        self.assertIn("legacy_dispatch", drift["reports"][0]["missing_symbols"])
        self.assertNotIn("process_job", drift["reports"][0]["missing_symbols"])

        # Kroki rendering + disk cache
        class _FakeResp:
            def __init__(self, body: bytes) -> None:
                self._body = body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self) -> bytes:
                return self._body

        with patch.object(urllib.request.OpenerDirector, "open", return_value=_FakeResp(b'<svg><text>D2</text></svg>')) as m_url:
            first = render_kroki_diagram(self.store, "d2", "a -> b", kroki_url="https://kroki.io")
            self.assertFalse(first["cached"])
            self.assertIn("<svg>", first["svg"])
            second = render_kroki_diagram(self.store, "d2", "a -> b", kroki_url="https://kroki.io")
            self.assertTrue(second["cached"])
            self.assertEqual(m_url.call_count, 1)

        # Jupyter .ipynb import + Repo Pack + Graphify import
        nb = {
            "nbformat": 4,
            "metadata": {"language_info": {"name": "python"}},
            "cells": [
                {"cell_type": "markdown", "source": ["# ETL Pipeline\n", "Loads daily events."]},
                {
                    "cell_type": "code",
                    "source": ["print('loaded 42 rows')\n"],
                    "outputs": [{"output_type": "stream", "text": ["loaded 42 rows\n"]}],
                },
            ],
        }
        nb_res = import_rich_document(
            self.store,
            filename="etl_demo.ipynb",
            file_bytes=json.dumps(nb).encode("utf-8"),
            use_ai=False,
        )
        self.assertEqual(nb_res["converter"], "ipynb-native")
        self.assertIn("loaded 42 rows", nb_res["article"]["body"])

        pack_res = generate_repo_onboarding_pack(self.store, ws, project_name="AstService", use_ai=False)
        self.assertGreaterEqual(pack_res["files_packed"], 1)
        self.assertIn("worker.py", pack_res["article"]["body"])

        gf_res = import_graphify_to_kb(self.store, ws, project_name="Architecture", use_ai=False)
        self.assertGreaterEqual(gf_res["nodes"], 1)
        self.assertIn("process_job", gf_res["article"]["body"])

    def test_smart_project_doc_scanner_incremental_sync_and_workspace(self) -> None:
        ws_root = Path(self.tmp.name) / "multi-workspace"
        pay = ws_root / "payments-service"
        (pay / "docs" / "adr").mkdir(parents=True)
        (pay / "PRD.md").write_text("# Payments PRD\n\nAccept card and UPI payments.\n", encoding="utf-8")
        (pay / "ARD.md").write_text("# Payments ARD\n\nEvent-driven ledger architecture.\n", encoding="utf-8")
        (pay / "API.md").write_text("# Payments API\n\nPOST /v1/charges\n", encoding="utf-8")
        (pay / "RUNBOOK.md").write_text("# Settlement Runbook\n\nRetry stuck batches.\n", encoding="utf-8")
        (pay / "README.md").write_text("# Payments Service\n\nQuick start.\n", encoding="utf-8")
        (pay / "docs" / "adr" / "ADR-001-ledger.md").write_text("# Double Entry Ledger\n\nImmutable journal.\n", encoding="utf-8")
        (pay / "openapi.json").write_text(
            json.dumps({"openapi": "3.0.0", "info": {"title": "Pay"}, "paths": {"/charges": {"post": {"summary": "Charge"}}}}),
            encoding="utf-8",
        )

        auth = ws_root / "auth-gateway"
        auth.mkdir(parents=True)
        (auth / "PRD.md").write_text("# Auth Gateway PRD\n\nOAuth2 & JWT issuance.\n", encoding="utf-8")

        scan = scan_project_docs(pay, store=self.store)
        by_rel = {f["rel_path"]: f for f in scan["files"]}
        self.assertEqual(by_rel["PRD.md"]["doc_type"], "prd")
        self.assertEqual(by_rel["PRD.md"]["suggested_folder"], "Product / PRD")
        self.assertEqual(by_rel["ARD.md"]["doc_type"], "ard")
        self.assertEqual(by_rel["ARD.md"]["suggested_folder"], "Architecture / ARD & Design")
        self.assertEqual(by_rel["API.md"]["doc_type"], "api")
        self.assertEqual(by_rel["docs/adr/ADR-001-ledger.md"]["doc_type"], "adr")
        self.assertEqual(by_rel["RUNBOOK.md"]["doc_type"], "runbook")
        self.assertEqual(by_rel["README.md"]["doc_type"], "onboarding")
        self.assertEqual(by_rel["openapi.json"]["doc_type"], "spec")

        # Dry run creates nothing
        dry = sync_project_docs(self.store, pay, dry_run=True)
        self.assertEqual(len(dry["created"]), 0)
        self.assertGreaterEqual(len(dry["plan"]), 7)

        # First real sync creates all docs + index map
        first = sync_project_docs(self.store, pay)
        self.assertGreaterEqual(len(first["created"]), 7)
        self.assertIsNotNone(first["index_article"])
        prd_art = next(a for a in first["created"] if a.get("source_path") == "PRD.md")
        self.assertEqual(prd_art["doc_type"], "prd")

        # Re-running immediately skips all unchanged files
        second = sync_project_docs(self.store, pay)
        self.assertEqual(len(second["created"]), 0)
        self.assertEqual(len(second["updated"]), 0)
        self.assertGreaterEqual(len(second["skipped"]), 6)

        # Modifying PRD updates existing article in-place preserving its ID
        (pay / "PRD.md").write_text("# Payments PRD\n\nAccept card, UPI, and SEPA payments.\n", encoding="utf-8")
        third = sync_project_docs(self.store, pay)
        self.assertEqual(len(third["updated"]), 1)
        self.assertEqual(third["updated"][0]["id"], prd_art["id"])
        self.assertIn("SEPA", third["updated"][0]["body"])

        # Workspace multi-project sync picks up both payments-service & auth-gateway
        ws_sync = sync_workspace_projects(self.store, ws_root)
        self.assertEqual(ws_sync["projects_synced"], 2)
        self.assertGreaterEqual(ws_sync["total_created"], 1)

    def test_bootstrap_missing_docs_for_zero_doc_codebase(self) -> None:
        code_only = Path(self.tmp.name) / "billing-api"
        (code_only / "src").mkdir(parents=True)
        (code_only / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
        (code_only / ".env.example").write_text("STRIPE_SECRET=changeme\nPORT=8080\n", encoding="utf-8")
        (code_only / "package.json").write_text(
            json.dumps({"name": "billing-api", "description": "Billing webhook processor", "scripts": {"test": "pytest"}}),
            encoding="utf-8",
        )
        (code_only / "src" / "routes.py").write_text(
            'import os\n@app.post("/v1/webhooks/stripe")\ndef handle_webhook():\n    return os.getenv("STRIPE_SECRET")\n',
            encoding="utf-8",
        )

        scan = scan_project_docs(code_only, store=self.store)
        self.assertEqual(scan["files"], [])
        gap_types = {g["doc_type"] for g in scan["missing_docs"]}
        self.assertTrue({"onboarding", "ard", "api", "runbook", "prd"}.issubset(gap_types))

        # Auto-bootstraps recommended missing docs when zero docs exist
        res = sync_project_docs(self.store, code_only, write_repo_docs=True)
        boot_types = {a["doc_type"] for a in res["bootstrapped"]}
        self.assertTrue({"onboarding", "ard", "api", "runbook"}.issubset(boot_types))
        self.assertIn("ARD.md", res["repo_files_written"])
        self.assertTrue((code_only / "ARD.md").is_file())
        ard_art = next(a for a in res["bootstrapped"] if a["doc_type"] == "ard")
        self.assertIn("mermaid", ard_art["body"])
        api_art = next(a for a in res["bootstrapped"] if a["doc_type"] == "api")
        self.assertIn("/v1/webhooks/stripe", api_art["body"])
        run_art = next(a for a in res["bootstrapped"] if a["doc_type"] == "runbook")
        self.assertIn("STRIPE_SECRET", run_art["body"])

        # Re-scanning or re-syncing does not duplicate generated docs
        res2 = sync_project_docs(self.store, code_only, bootstrap_missing=True)
        self.assertEqual(len(res2["bootstrapped"]), 0)


if __name__ == "__main__":
    unittest.main()
