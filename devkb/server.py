"""HTTP REST API and Static Web UI Server for DevKB."""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import urllib.parse
from email.parser import BytesParser
from email.policy import default as default_email_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from devkb import __version__
from devkb.ai import (
    AIProviderError,
    TEMPLATES,
    ask_knowledge_base,
    capture_error_log,
    check_code_drift,
    discover_installed_local_models,
    discover_models,
    generate_from_git,
    generate_kb_entry,
    hybrid_search,
    load_local_model,
    reindex_semantic_index,
    render_kroki_diagram,
    stream_ask_knowledge_base,
    stream_generate_kb_entry,
    transform_article_with_ai,
)
from devkb.importer import (
    discover_workspace_projects,
    generate_repo_onboarding_pack,
    import_graphify_to_kb,
    import_markdown_files,
    import_openapi_spec,
    import_rich_document,
    import_url_to_kb,
    scan_directory,
    scan_project_docs,
    sync_project_docs,
    sync_workspace_projects,
)
from devkb.store import KnowledgeBaseStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _parse_multipart(content_type: str, body: bytes) -> Optional[Tuple[str, bytes]]:
    """Parse a single file upload from multipart/form-data without deprecated cgi module."""
    raw_msg = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + body
    msg = BytesParser(policy=default_email_policy).parsebytes(raw_msg)
    if not msg.is_multipart():
        return None
    for part in msg.iter_parts():
        filename = part.get_filename()
        if filename:
            payload = part.get_payload(decode=True)
            if payload is not None:
                return filename, payload
    return None


class DevKBRequestHandler(BaseHTTPRequestHandler):
    store: KnowledgeBaseStore
    readonly: bool = False
    server_version = f"DevKB/{__version__}"

    def _reject_if_readonly(self) -> bool:
        if getattr(self.server, "readonly", self.readonly):
            self._send_error_json("Server is running in read-only mode", HTTPStatus.FORBIDDEN)
            return True
        return False

    def _begin_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

    def _send_sse_event(self, event: str, data: Any) -> None:
        payload = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
        self.wfile.write(payload)
        self.wfile.flush()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        # Keep console output clean unless DEVKB_VERBOSE=1
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(self, data: bytes, content_type: str, status: int = HTTPStatus.OK, download_name: Optional[str] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        self.wfile.write(data)

    def _send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self._send_json({"error": message}, status=status)

    def _read_body(self, max_bytes: int = 25 * 1024 * 1024) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length > max_bytes:
            raise ValueError(f"Payload exceeds {max_bytes} bytes limit")
        return self.rfile.read(length) if length > 0 else b""

    def _read_json_body(self) -> Dict[str, Any]:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON body: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json({"status": "ok", "version": __version__, "kb_root": str(self.store.root)})
            return

        if path == "/api/bootstrap":
            proj = query.get("project", [None])[0]
            self._send_json(
                {
                    "version": __version__,
                    "readonly": bool(getattr(self.server, "readonly", self.readonly)),
                    "kb_root": str(self.store.root),
                    "config": self.store.get_config(),
                    "providers": self.store.get_provider_status(),
                    "templates": TEMPLATES,
                    "projects": self.store.list_projects(),
                    "tree": self.store.build_tree(project_slug=proj),
                    "articles": self.store.list_articles(project_slug=proj, include_body=False),
                    "git": self.store.git_status(),
                }
            )
            return

        if path == "/api/folder":
            proj = query.get("project", [""])[0]
            folder = query.get("folder", [""])[0]
            if not proj:
                self._send_error_json("project is required")
                return
            self._send_json(self.store.list_folder_contents(proj, folder))
            return

        if path == "/api/git/status":
            self._send_json(self.store.git_status())
            return

        if path == "/api/graph":
            proj = query.get("project", [None])[0]
            inc_code = query.get("include_code", ["0"])[0] == "1"
            ws = query.get("workspace", [None])[0]
            self._send_json(self.store.build_knowledge_graph(project_slug=proj, include_code=inc_code, workspace_dir=ws))
            return

        if path == "/api/drift":
            proj = query.get("project", [None])[0]
            ws = query.get("workspace", [None])[0]
            self._send_json(check_code_drift(self.store, workspace_dir=ws, project_slug=proj))
            return

        if path == "/api/projects":
            self._send_json({"projects": self.store.list_projects()})
            return

        if path == "/api/tree":
            proj = query.get("project", [None])[0]
            self._send_json({"tree": self.store.build_tree(project_slug=proj)})
            return

        if path == "/api/articles":
            proj = query.get("project", [None])[0]
            include_body = query.get("include_body", ["0"])[0] == "1"
            self._send_json({"articles": self.store.list_articles(project_slug=proj, include_body=include_body)})
            return

        m_att = re.fullmatch(r"/api/articles/([^/]+)/attachments/([^/]+)", path)
        if m_att:
            article_id = urllib.parse.unquote(m_att.group(1))
            filename = urllib.parse.unquote(m_att.group(2))
            fpath = self.store.get_attachment_path(article_id, filename)
            if not fpath:
                self._send_error_json("Attachment not found", HTTPStatus.NOT_FOUND)
                return
            mime, _ = mimetypes.guess_type(fpath.name)
            self._send_bytes(fpath.read_bytes(), mime or "application/octet-stream")
            return

        m_art = re.fullmatch(r"/api/articles/([^/]+)", path)
        if m_art:
            article_id = urllib.parse.unquote(m_art.group(1))
            art = self.store.get_article(article_id)
            if not art:
                self._send_error_json("Article not found", HTTPStatus.NOT_FOUND)
                return
            self._send_json({"article": art})
            return

        if path == "/api/search":
            q = query.get("q", [""])[0]
            proj = query.get("project", [None])[0]
            mode = query.get("mode", ["hybrid"])[0]
            if mode == "hybrid" and q.strip():
                results = hybrid_search(self.store, q, project_slug=proj)
            else:
                results = self.store.search(q, project_slug=proj)
            for r in results:
                r.pop("body", None)
            self._send_json({"results": results, "mode": mode})
            return

        if path == "/api/providers":
            self._send_json(self.store.get_provider_status())
            return

        if path == "/api/providers/local-models":
            ai_cfg = self.store.get_config()["ai"]
            ollama_url = ai_cfg.get("ollama", {}).get("base_url", "http://localhost:11434")
            local_url = ai_cfg.get("local_openai", {}).get("base_url", "http://localhost:1234/v1")
            self._send_json(discover_installed_local_models(ollama_url=ollama_url, local_openai_url=local_url))
            return

        if path == "/api/export":
            proj = query.get("project", [None])[0]
            fmt = query.get("format", ["html"])[0]
            if fmt == "json":
                articles = self.store.list_articles(project_slug=proj, include_body=True)
                payload = json.dumps({"exported_at": __version__, "articles": articles}, indent=2).encode("utf-8")
                self._send_bytes(payload, "application/json; charset=utf-8", download_name="devkb-export.json")
                return
            html_doc = self.store.export_html_bundle(project_slug=proj)
            self._send_bytes(html_doc.encode("utf-8"), "text/html; charset=utf-8", download_name="devkb-export.html")
            return

        # Static Web UI assets
        self._serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            mutating_paths = {
                "/api/projects",
                "/api/articles",
                "/api/providers",
                "/api/providers/local-load",
                "/api/ai/transform",
                "/api/import/run",
                "/api/import/sync-project",
                "/api/import/openapi",
                "/api/import/url",
                "/api/import/graphify",
                "/api/import/repo-pack",
                "/api/import/rich",
                "/api/build-site",
                "/api/git/init",
                "/api/git/commit",
                "/api/git/push",
                "/api/git/install-hook",
                "/api/search/reindex",
            }
            if path in mutating_paths or re.fullmatch(r"/api/articles/[^/]+/(comments|attachments|verify)", path):
                if self._reject_if_readonly():
                    return

            if path == "/api/search/reindex":
                emb_res = reindex_semantic_index(self.store)
                fts_res = self.store.reindex_fts()
                self._send_json({**emb_res, "fts": fts_res})
                return

            if path == "/api/git/init":
                data = self._read_json_body()
                try:
                    res = self.store.git_init(remote_url=data.get("remote_url", ""), branch=data.get("branch", "main"))
                    self._send_json(res)
                except RuntimeError as exc:
                    self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/git/commit":
                data = self._read_json_body()
                try:
                    res = self.store.git_commit(data.get("message", ""))
                    self._send_json(res)
                except RuntimeError as exc:
                    self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/git/push":
                data = self._read_json_body()
                try:
                    res = self.store.git_push(remote=data.get("remote", "origin"), branch=data.get("branch", ""))
                    self._send_json(res)
                except RuntimeError as exc:
                    self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/git/install-hook":
                data = self._read_json_body()
                try:
                    res = self.store.install_git_hook(strict=bool(data.get("strict", False)))
                    self._send_json(res)
                except RuntimeError as exc:
                    self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/build-site":
                data = self._read_json_body()
                out_dir = (data.get("out_dir") or str(self.store.root.parent / "dist-docs")).strip()
                res = self.store.export_static_site(out_dir, project_slug=data.get("project_slug"))
                self._send_json(res)
                return

            if path == "/api/projects":
                data = self._read_json_body()
                name = (data.get("name") or "").strip()
                if not name:
                    self._send_error_json("Project name is required")
                    return
                proj = self.store.create_project(
                    name=name,
                    prefix=data.get("prefix"),
                    description=data.get("description", ""),
                )
                self._send_json({"project": proj}, status=HTTPStatus.CREATED)
                return

            if path == "/api/articles":
                data = self._read_json_body()
                art = self.store.create_article(data)
                self._send_json({"article": art}, status=HTTPStatus.CREATED)
                return

            m_ver = re.fullmatch(r"/api/articles/([^/]+)/verify", path)
            if m_ver:
                article_id = urllib.parse.unquote(m_ver.group(1))
                data = self._read_json_body()
                art = self.store.verify_article(
                    article_id,
                    author=data.get("author"),
                    review_days=data.get("review_days"),
                )
                if not art:
                    self._send_error_json("Article not found", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"article": art})
                return

            m_cmt = re.fullmatch(r"/api/articles/([^/]+)/comments", path)
            if m_cmt:
                article_id = urllib.parse.unquote(m_cmt.group(1))
                data = self._read_json_body()
                text = (data.get("text") or "").strip()
                if not text:
                    self._send_error_json("Comment text is required")
                    return
                cmt = self.store.add_comment(article_id, data.get("author", ""), text)
                if not cmt:
                    self._send_error_json("Article not found", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"comment": cmt}, status=HTTPStatus.CREATED)
                return

            m_att = re.fullmatch(r"/api/articles/([^/]+)/attachments", path)
            if m_att:
                article_id = urllib.parse.unquote(m_att.group(1))
                ctype = self.headers.get("Content-Type", "")
                if ctype.startswith("multipart/form-data"):
                    raw = self._read_body()
                    parsed_file = _parse_multipart(ctype, raw)
                    if not parsed_file:
                        self._send_error_json("No file found in multipart payload")
                        return
                    filename, file_bytes = parsed_file
                    author = None
                else:
                    data = self._read_json_body()
                    filename = data.get("filename") or "attachment.bin"
                    b64 = data.get("content_base64") or ""
                    if "," in b64 and b64.startswith("data:"):
                        b64 = b64.split(",", 1)[1]
                    try:
                        file_bytes = base64.b64decode(b64)
                    except Exception as exc:
                        self._send_error_json(f"Invalid base64 payload: {exc}")
                        return
                    author = data.get("author")

                saved = self.store.save_attachment(article_id, filename, file_bytes, author=author)
                if not saved:
                    self._send_error_json("Article not found", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"attachment": saved}, status=HTTPStatus.CREATED)
                return

            if path == "/api/providers":
                data = self._read_json_body()
                ai_patch: Dict[str, Any] = {}
                if "active_provider" in data:
                    ai_patch["active_provider"] = data["active_provider"]
                providers_map = data.get("providers", {})
                if isinstance(providers_map, dict):
                    for pname, pvals in providers_map.items():
                        if not isinstance(pvals, dict):
                            continue
                        clean_cfg: Dict[str, Any] = {}
                        if "base_url" in pvals:
                            clean_cfg["base_url"] = str(pvals["base_url"]).strip()
                        if "model" in pvals:
                            clean_cfg["model"] = str(pvals["model"]).strip()
                        if clean_cfg:
                            ai_patch[pname] = clean_cfg
                        if pvals.get("clear_key"):
                            self.store.set_secret(pname, None)
                        elif pvals.get("api_key"):
                            self.store.set_secret(pname, str(pvals["api_key"]))
                if ai_patch:
                    self.store.update_config({"ai": ai_patch})
                if "default_author" in data:
                    self.store.update_config({"default_author": str(data["default_author"]).strip() or "Developer"})
                if "kroki_url" in data:
                    self.store.update_config({"kroki_url": str(data["kroki_url"]).strip() or "https://kroki.io"})
                self._send_json(self.store.get_provider_status())
                return

            if path == "/api/providers/probe":
                data = self._read_json_body()
                provider = data.get("provider") or self.store.get_config()["ai"].get("active_provider", "ollama")
                p_cfg = self.store.get_config()["ai"].get(provider, {})
                base_url = data.get("base_url") or (p_cfg.get("base_url") if isinstance(p_cfg, dict) else None)
                api_key = self.store.resolve_api_key(provider, inline_key=data.get("api_key"))
                result = discover_models(provider=provider, base_url=base_url, api_key=api_key)
                self._send_json(result)
                return

            if path == "/api/providers/local-load":
                data = self._read_json_body()
                model_id = (data.get("model") or "").strip()
                runtime = (data.get("runtime") or "lmstudio").strip()
                if not model_id:
                    self._send_error_json("model is required")
                    return
                res = load_local_model(model_id=model_id, runtime=runtime)
                if runtime == "lmstudio":
                    self.store.update_config({"ai": {"active_provider": "local_openai", "local_openai": {"model": model_id}}})
                self._send_json(res)
                return

            if path == "/api/ai/generate":
                data = self._read_json_body()
                if data.get("save") and self._reject_if_readonly():
                    return
                generated = generate_kb_entry(
                    store=self.store,
                    description=data.get("description", ""),
                    source_markdown=data.get("source_markdown", ""),
                    source_name=data.get("source_name", ""),
                    template=data.get("template", "how-to"),
                    folder=data.get("folder", ""),
                    provider=data.get("provider"),
                    model=data.get("model"),
                    base_url=data.get("base_url"),
                    api_key=data.get("api_key"),
                    image_data_urls=data.get("image_data_urls"),
                )
                saved_article = None
                if data.get("save"):
                    saved_article = self.store.create_article(
                        {
                            "title": generated["title"],
                            "project": data.get("project") or "Engineering Playbook",
                            "project_slug": data.get("project_slug"),
                            "folder": generated["folder"],
                            "tags": generated["tags"],
                            "callout": generated.get("callout"),
                            "body": generated["body"],
                            "author": data.get("author"),
                            "status": data.get("status", "published"),
                            "source": f"ai:{generated['provider_used']}:{generated['model_used']}",
                            "source_detail": f"AI Studio ({generated['provider_used']} / {generated['model_used']})",
                        }
                    )
                self._send_json({"generated": generated, "article": saved_article})
                return

            if path == "/api/ai/generate/stream":
                data = self._read_json_body()
                if data.get("save") and self._reject_if_readonly():
                    return
                self._begin_sse()
                try:
                    final_gen = None
                    for ev in stream_generate_kb_entry(
                        store=self.store,
                        description=data.get("description", ""),
                        source_markdown=data.get("source_markdown", ""),
                        source_name=data.get("source_name", ""),
                        template=data.get("template", "how-to"),
                        folder=data.get("folder", ""),
                        provider=data.get("provider"),
                        model=data.get("model"),
                        base_url=data.get("base_url"),
                        api_key=data.get("api_key"),
                        image_data_urls=data.get("image_data_urls"),
                    ):
                        if ev["type"] == "delta":
                            self._send_sse_event("delta", {"text": ev["text"]})
                        elif ev["type"] == "meta":
                            self._send_sse_event("meta", ev)
                        elif ev["type"] == "result":
                            final_gen = ev["generated"]
                    saved_article = None
                    if final_gen and data.get("save"):
                        saved_article = self.store.create_article(
                            {
                                "title": final_gen["title"],
                                "project": data.get("project") or "Engineering Playbook",
                                "project_slug": data.get("project_slug"),
                                "folder": final_gen["folder"],
                                "tags": final_gen["tags"],
                                "callout": final_gen.get("callout"),
                                "body": final_gen["body"],
                                "author": data.get("author"),
                                "status": data.get("status", "published"),
                                "source": f"ai:{final_gen['provider_used']}:{final_gen['model_used']}",
                                "source_detail": f"AI Studio ({final_gen['provider_used']} / {final_gen['model_used']})",
                            }
                        )
                    self._send_sse_event("done", {"generated": final_gen, "article": saved_article})
                except AIProviderError as exc:
                    self._send_sse_event("error", {"error": str(exc)})
                return

            if path == "/api/ai/from-git":
                data = self._read_json_body()
                if data.get("save") and self._reject_if_readonly():
                    return
                repo_dir = (data.get("directory") or str(self.store.root)).strip()
                generated = generate_from_git(
                    store=self.store,
                    repo_dir=repo_dir,
                    rev_range=data.get("rev_range") or "HEAD~5..HEAD",
                    template=data.get("template") or "adr",
                    folder=data.get("folder") or "Changelog & Decisions",
                    provider=data.get("provider"),
                    model=data.get("model"),
                    api_key=data.get("api_key"),
                )
                saved_article = None
                if data.get("save"):
                    saved_article = self.store.create_article(
                        {
                            "title": generated["title"],
                            "project": data.get("project") or "Engineering Playbook",
                            "folder": generated["folder"],
                            "tags": generated["tags"],
                            "callout": generated.get("callout"),
                            "body": generated["body"],
                            "source": f"ai-git:{generated['provider_used']}:{generated['model_used']}",
                            "source_detail": f"Git Diff ({data.get('rev_range') or 'HEAD~5..HEAD'})",
                        }
                    )
                self._send_json({"generated": generated, "article": saved_article})
                return

            if path == "/api/ai/ask/stream":
                data = self._read_json_body()
                question = (data.get("question") or "").strip()
                if not question:
                    self._send_error_json("Question is required")
                    return
                self._begin_sse()
                try:
                    for ev in stream_ask_knowledge_base(
                        store=self.store,
                        question=question,
                        project_slug=data.get("project_slug"),
                        provider=data.get("provider"),
                        model=data.get("model"),
                        base_url=data.get("base_url"),
                        api_key=data.get("api_key"),
                    ):
                        if ev["type"] == "delta":
                            self._send_sse_event("delta", {"text": ev["text"]})
                        elif ev["type"] == "meta":
                            self._send_sse_event("meta", ev)
                        elif ev["type"] == "result":
                            self._send_sse_event("done", ev)
                except AIProviderError as exc:
                    self._send_sse_event("error", {"error": str(exc)})
                return

            if path == "/api/ai/transform":
                data = self._read_json_body()
                result = transform_article_with_ai(
                    store=self.store,
                    title=data.get("title", "Untitled"),
                    body=data.get("body", ""),
                    action=data.get("action", "polish"),
                    provider=data.get("provider"),
                    model=data.get("model"),
                    base_url=data.get("base_url"),
                    api_key=data.get("api_key"),
                )
                self._send_json(result)
                return

            if path == "/api/ai/ask":
                data = self._read_json_body()
                question = (data.get("question") or "").strip()
                if not question:
                    self._send_error_json("Question is required")
                    return
                result = ask_knowledge_base(
                    store=self.store,
                    question=question,
                    project_slug=data.get("project_slug"),
                    provider=data.get("provider"),
                    model=data.get("model"),
                    base_url=data.get("base_url"),
                    api_key=data.get("api_key"),
                )
                self._send_json(result)
                return

            if path == "/api/import/scan":
                data = self._read_json_body()
                target_dir = (data.get("directory") or "").strip()
                if not target_dir:
                    self._send_error_json("directory is required")
                    return
                if data.get("workspace_scan"):
                    projects = discover_workspace_projects(target_dir)
                    self._send_json({"workspace": target_dir, "subprojects": projects, "files": []})
                    return
                if data.get("smart_docs") and not data.get("include_code"):
                    res = scan_project_docs(
                        target_dir,
                        store=self.store,
                        project_name=data.get("project") or "",
                    )
                    self._send_json(res)
                    return
                files = scan_directory(target_dir, include_code=bool(data.get("include_code", False)))
                self._send_json({"files": files})
                return

            if path == "/api/import/sync-project":
                data = self._read_json_body()
                target_dir = (data.get("directory") or ".").strip()
                bootstrap_arg = data.get("bootstrap_missing")
                if bootstrap_arg is not None:
                    bootstrap_arg = bool(bootstrap_arg)
                if data.get("workspace_scan"):
                    res = sync_workspace_projects(
                        store=self.store,
                        workspace_dir=target_dir,
                        use_ai=bool(data.get("use_ai", False)),
                        provider=data.get("provider"),
                        model=data.get("model"),
                        dry_run=bool(data.get("dry_run", False)),
                        bootstrap_missing=bootstrap_arg,
                        write_repo_docs=bool(data.get("write_repo_docs", False)),
                    )
                else:
                    res = sync_project_docs(
                        store=self.store,
                        target_dir=target_dir,
                        project_name=data.get("project") or "",
                        use_ai=bool(data.get("use_ai", False)),
                        provider=data.get("provider"),
                        model=data.get("model"),
                        selected_paths=data.get("selected_paths"),
                        dry_run=bool(data.get("dry_run", False)),
                        create_index=bool(data.get("create_index", True)),
                        bootstrap_missing=bootstrap_arg,
                        selected_missing=data.get("selected_missing"),
                        write_repo_docs=bool(data.get("write_repo_docs", False)),
                    )
                self._send_json(res)
                return

            if path == "/api/import/run":
                data = self._read_json_body()
                target_dir = (data.get("directory") or "").strip()
                if not target_dir:
                    self._send_error_json("directory is required")
                    return
                created = import_markdown_files(
                    store=self.store,
                    target_dir=target_dir,
                    project_name=data.get("project") or "Imported Project",
                    use_ai=bool(data.get("use_ai", False)),
                    template=data.get("template", "how-to"),
                    provider=data.get("provider"),
                    model=data.get("model"),
                    api_key=data.get("api_key"),
                    base_folder=data.get("folder", ""),
                    selected_paths=data.get("selected_paths"),
                )
                self._send_json({"created": created, "count": len(created)})
                return

            if path == "/api/ai/capture":
                data = self._read_json_body()
                if data.get("save") and self._reject_if_readonly():
                    return
                res = capture_error_log(
                    store=self.store,
                    log_text=data.get("log_text", ""),
                    command=data.get("command", ""),
                    project_name=data.get("project") or "Engineering Playbook",
                    folder=data.get("folder") or "Troubleshooting",
                    save=bool(data.get("save", False)),
                    provider=data.get("provider"),
                    model=data.get("model"),
                    api_key=data.get("api_key"),
                )
                self._send_json(res)
                return

            if path == "/api/import/openapi":
                data = self._read_json_body()
                spec_source = (data.get("spec") or data.get("path") or "").strip()
                if not spec_source:
                    self._send_error_json("spec or path is required")
                    return
                created = import_openapi_spec(
                    store=self.store,
                    spec_source=spec_source,
                    project_name=data.get("project") or "API Reference",
                    base_folder=data.get("folder") or "API Reference",
                    use_ai=bool(data.get("use_ai", False)),
                    provider=data.get("provider"),
                    model=data.get("model"),
                )
                self._send_json({"created": created, "count": len(created)})
                return

            if path == "/api/import/url":
                data = self._read_json_body()
                url = (data.get("url") or "").strip()
                if not url:
                    self._send_error_json("url is required")
                    return
                art = import_url_to_kb(
                    store=self.store,
                    url=url,
                    project_name=data.get("project") or "Imported Docs",
                    folder=data.get("folder") or "External References",
                    template=data.get("template") or "how-to",
                    use_ai=bool(data.get("use_ai", True)),
                    provider=data.get("provider"),
                    model=data.get("model"),
                )
                self._send_json({"article": art})
                return

            if path == "/api/import/graphify":
                data = self._read_json_body()
                target = (data.get("path") or str(self.store.root.parent)).strip()
                res = import_graphify_to_kb(
                    store=self.store,
                    target_path=target,
                    project_name=data.get("project") or "Architecture",
                    folder=data.get("folder") or "Codebase Graph",
                    use_ai=bool(data.get("use_ai", False)),
                    provider=data.get("provider"),
                    model=data.get("model"),
                )
                self._send_json(res)
                return

            if path == "/api/import/repo-pack":
                data = self._read_json_body()
                repo_dir = (data.get("directory") or str(self.store.root.parent)).strip()
                res = generate_repo_onboarding_pack(
                    store=self.store,
                    repo_dir=repo_dir,
                    project_name=data.get("project") or "",
                    folder=data.get("folder") or "Onboarding",
                    use_ai=bool(data.get("use_ai", True)),
                    provider=data.get("provider"),
                    model=data.get("model"),
                )
                self._send_json(res)
                return

            if path == "/api/import/rich":
                data = self._read_json_body()
                filename = (data.get("filename") or "").strip()
                file_path = (data.get("path") or "").strip()
                b64 = data.get("content_base64") or ""
                file_bytes = None
                if b64:
                    if "," in b64 and b64.startswith("data:"):
                        b64 = b64.split(",", 1)[1]
                    file_bytes = base64.b64decode(b64)
                res = import_rich_document(
                    store=self.store,
                    filename=filename or (Path(file_path).name if file_path else "document.txt"),
                    file_bytes=file_bytes,
                    file_path=file_path or None,
                    project_name=data.get("project") or "Imported Docs",
                    folder=data.get("folder") or "Documents",
                    use_ai=bool(data.get("use_ai", False)),
                    provider=data.get("provider"),
                    model=data.get("model"),
                )
                self._send_json(res)
                return

            if path == "/api/diagrams/kroki":
                data = self._read_json_body()
                res = render_kroki_diagram(
                    store=self.store,
                    diagram_type=data.get("diagram_type", "d2"),
                    source=data.get("source", ""),
                    kroki_url=data.get("kroki_url"),
                )
                self._send_json(res)
                return

            self._send_error_json("Endpoint not found", HTTPStatus.NOT_FOUND)
        except AIProviderError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_GATEWAY)
        except FileNotFoundError as exc:
            self._send_error_json(str(exc), HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)

    def do_PUT(self) -> None:  # noqa: N802
        if self._reject_if_readonly():
            return
        parsed = urllib.parse.urlparse(self.path)
        m_art = re.fullmatch(r"/api/articles/([^/]+)", parsed.path)
        if not m_art:
            self._send_error_json("Endpoint not found", HTTPStatus.NOT_FOUND)
            return
        article_id = urllib.parse.unquote(m_art.group(1))
        try:
            data = self._read_json_body()
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            return
        updated = self.store.update_article(article_id, data)
        if not updated:
            self._send_error_json("Article not found", HTTPStatus.NOT_FOUND)
            return
        self._send_json({"article": updated})

    def do_DELETE(self) -> None:  # noqa: N802
        if self._reject_if_readonly():
            return
        parsed = urllib.parse.urlparse(self.path)
        m_att = re.fullmatch(r"/api/articles/([^/]+)/attachments/([^/]+)", parsed.path)
        if m_att:
            article_id = urllib.parse.unquote(m_att.group(1))
            filename = urllib.parse.unquote(m_att.group(2))
            if self.store.delete_attachment(article_id, filename):
                self._send_json({"deleted": True})
            else:
                self._send_error_json("Attachment not found", HTTPStatus.NOT_FOUND)
            return

        m_art = re.fullmatch(r"/api/articles/([^/]+)", parsed.path)
        if m_art:
            article_id = urllib.parse.unquote(m_art.group(1))
            if self.store.delete_article(article_id):
                self._send_json({"deleted": True})
            else:
                self._send_error_json("Article not found", HTTPStatus.NOT_FOUND)
            return

        self._send_error_json("Endpoint not found", HTTPStatus.NOT_FOUND)

    def _serve_static(self, req_path: str) -> None:
        clean = req_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / clean).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            target = STATIC_DIR / "index.html"
        mime, _ = mimetypes.guess_type(target.name)
        self._send_bytes(target.read_bytes(), mime or "application/octet-stream")


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def create_server(
    kb_root: str | Path,
    host: str = "127.0.0.1",
    port: int = 4173,
    verbose: bool = False,
    readonly: bool = False,
) -> ThreadingHTTPServer:
    store = KnowledgeBaseStore(kb_root)
    store.ensure_initialized()

    class BoundHandler(DevKBRequestHandler):
        pass

    BoundHandler.store = store
    BoundHandler.readonly = readonly
    server = ReusableThreadingHTTPServer((host, port), BoundHandler)
    setattr(server, "verbose", verbose)
    setattr(server, "readonly", readonly)
    return server


def run_server(
    kb_root: str | Path,
    host: str = "127.0.0.1",
    port: int = 4173,
    verbose: bool = False,
    readonly: bool = False,
) -> None:
    server = create_server(kb_root=kb_root, host=host, port=port, verbose=verbose, readonly=readonly)
    actual_port = server.server_address[1]
    mode = " (read-only)" if readonly else ""
    print(f"DevKB Studio{mode} running at http://{host}:{actual_port}")
    print(f"Knowledge Base directory: {Path(kb_root).resolve()}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down DevKB Studio...")
    finally:
        server.server_close()
