"""Tests for AI engine: Local Ollama, Local OpenAI, Cloud API keys, Offline synthesis, and Ask KB."""

import json
import subprocess
import tempfile
import unittest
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
    stream_ask_knowledge_base,
    stream_generate_kb_entry,
    transform_article_with_ai,
)
from devkb.importer import import_openapi_spec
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


if __name__ == "__main__":
    unittest.main()
