"""Zero-dependency Model Context Protocol (MCP) stdio server for DevKB."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, TextIO

from devkb import __version__
from devkb.ai import ask_knowledge_base, capture_error_log, check_code_drift, hybrid_search
from devkb.importer import scan_project_docs, sync_project_docs, sync_workspace_projects
from devkb.store import KnowledgeBaseStore

MCP_PROTOCOL_VERSION = "2024-11-05"

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "search_kb",
        "description": "Search the developer Knowledge Base using hybrid keyword + semantic similarity.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query or technical question"},
                "project_slug": {"type": "string", "description": "Optional project slug filter"},
                "limit": {"type": "integer", "description": "Max results (default 8)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "read_article",
        "description": "Read a full Knowledge Base article, including metadata, markdown body, and backlinks.",
        "inputSchema": {
            "type": "object",
            "properties": {"article_id": {"type": "string", "description": "Article ID such as ENG-A-4330"}},
            "required": ["article_id"],
        },
    },
    {
        "name": "list_articles",
        "description": "List Knowledge Base articles and project spaces.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_slug": {"type": "string", "description": "Optional project slug"}},
        },
    },
    {
        "name": "create_article",
        "description": "Create a new Knowledge Base article in the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "project": {"type": "string", "description": "Project space name (default: Engineering Playbook)"},
                "folder": {"type": "string", "description": "Folder path such as Architecture/API"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "body": {"type": "string", "description": "Markdown body"},
            },
            "required": ["title", "body"],
        },
    },
    {
        "name": "update_article",
        "description": "Update an existing Knowledge Base article and record a revision diff.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "article_id": {"type": "string"},
                "title": {"type": "string"},
                "folder": {"type": "string"},
                "body": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["article_id"],
        },
    },
    {
        "name": "ask_kb",
        "description": "Retrieve relevant KB articles and synthesize a cited answer using the configured AI provider.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "project_slug": {"type": "string"},
                "provider": {"type": "string", "description": "Optional provider override (e.g. local_openai, ollama, offline)"},
            },
            "required": ["question"],
        },
    },
    {
        "name": "check_drift",
        "description": "Audit KB articles for missing referenced file paths, stale verification dates, or recent git changes.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_slug": {"type": "string"}},
        },
    },
    {
        "name": "verify_article",
        "description": "Mark a Knowledge Base article as verified up-to-date.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "article_id": {"type": "string"},
                "review_days": {"type": "integer", "description": "Review interval in days (default 90)"},
            },
            "required": ["article_id"],
        },
    },
    {
        "name": "capture_error",
        "description": "Search runbooks for an error/stack trace and optionally save a new Troubleshooting KB entry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "log_text": {"type": "string"},
                "command": {"type": "string"},
                "save": {"type": "boolean"},
                "provider": {"type": "string"},
            },
            "required": ["log_text"],
        },
    },
    {
        "name": "query_code_graph",
        "description": "Query the Graphify/AST codebase knowledge graph and linked KB articles for blast-radius & dependencies.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Symbol, file path, or module name"},
                "workspace": {"type": "string", "description": "Optional workspace path"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "scan_project_docs",
        "description": "Scan a project directory for PRD, ARD, ADR, API.md, Runbooks, OpenAPI, and Notebooks with auto-classification and sync status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "directory": {"type": "string", "description": "Project directory path"},
                "project": {"type": "string", "description": "Optional project space name"},
            },
            "required": ["directory"],
        },
    },
    {
        "name": "sync_project_docs",
        "description": "Automatically scan PRD, ARD, ADR, API.md, Runbooks & OpenAPI docs in a project and adapt DevKB articles incrementally.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "directory": {"type": "string", "description": "Project or workspace directory path"},
                "project": {"type": "string", "description": "Optional project space name"},
                "use_ai": {"type": "boolean", "description": "Synthesize/adapt with AI (default false)"},
                "workspace_scan": {"type": "boolean", "description": "Scan child project folders inside workspace"},
                "dry_run": {"type": "boolean", "description": "Preview plan without modifying KB"},
                "bootstrap_missing": {"type": "boolean", "description": "Generate missing Onboarding/ARD/API/Runbook docs from code (auto-enabled if zero docs exist)"},
                "write_repo_docs": {"type": "boolean", "description": "Also write generated missing .md docs into target repo without overwriting"},
            },
            "required": ["directory"],
        },
    },
]


def _tool_result(text: str, is_error: bool = False) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def handle_mcp_request(store: KnowledgeBaseStore, req: Dict[str, Any], readonly: bool = False) -> Optional[Dict[str, Any]]:
    """Process a single JSON-RPC 2.0 MCP request and return a response dict (or None for notifications)."""
    method = req.get("method", "")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "dev-kb", "version": __version__},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        write_tools = {"create_article", "update_article", "verify_article", "sync_project_docs"}
        visible_tools = [t for t in TOOLS if not readonly or t["name"] not in write_tools]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": visible_tools}}

    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            if name == "search_kb":
                hits = hybrid_search(store, args["query"], project_slug=args.get("project_slug"), limit=int(args.get("limit", 8)))
                for h in hits:
                    h.pop("body", None)
                res = _tool_result(json.dumps(hits, indent=2))
            elif name == "read_article":
                art = store.get_article(args["article_id"])
                if not art:
                    res = _tool_result(f"Article '{args['article_id']}' not found.", is_error=True)
                else:
                    res = _tool_result(json.dumps(art, indent=2))
            elif name == "list_articles":
                items = store.list_articles(project_slug=args.get("project_slug"), include_body=False)
                res = _tool_result(json.dumps(items, indent=2))
            elif name == "create_article":
                if readonly:
                    res = _tool_result("Server is running in read-only mode.", is_error=True)
                else:
                    art = store.create_article(args)
                    res = _tool_result(json.dumps({"id": art["id"], "title": art["title"], "file_path": art["file_path"]}, indent=2))
            elif name == "update_article":
                if readonly:
                    res = _tool_result("Server is running in read-only mode.", is_error=True)
                else:
                    art_id = args.pop("article_id")
                    art = store.update_article(art_id, args)
                    res = _tool_result(json.dumps({"id": art["id"], "title": art["title"]} if art else {"error": "Not found"}, indent=2), is_error=art is None)
            elif name == "ask_kb":
                ans = ask_knowledge_base(
                    store,
                    question=args["question"],
                    project_slug=args.get("project_slug"),
                    provider=args.get("provider"),
                )
                res = _tool_result(json.dumps(ans, indent=2))
            elif name == "check_drift":
                rep = check_code_drift(store, project_slug=args.get("project_slug"))
                res = _tool_result(json.dumps(rep, indent=2))
            elif name == "verify_article":
                if readonly:
                    res = _tool_result("Server is running in read-only mode.", is_error=True)
                else:
                    art = store.verify_article(args["article_id"], review_days=args.get("review_days"))
                    res = _tool_result(json.dumps({"id": art["id"], "verified_at": art["verified_at"]} if art else {"error": "Not found"}, indent=2), is_error=art is None)
            elif name == "capture_error":
                save_flag = bool(args.get("save", False))
                if save_flag and readonly:
                    res = _tool_result("Server is running in read-only mode.", is_error=True)
                else:
                    cap = capture_error_log(
                        store,
                        log_text=args["log_text"],
                        command=args.get("command", ""),
                        save=save_flag,
                        provider=args.get("provider"),
                    )
                    res = _tool_result(json.dumps(cap, indent=2))
            elif name == "query_code_graph":
                cg = store.query_code_graph(args["query"], workspace_dir=args.get("workspace"))
                res = _tool_result(json.dumps(cg, indent=2))
            elif name == "scan_project_docs":
                scanned = scan_project_docs(args["directory"], store=store, project_name=args.get("project", ""))
                for item in scanned.get("files", []):
                    item.pop("preview", None)
                res = _tool_result(json.dumps(scanned, indent=2))
            elif name == "sync_project_docs":
                if readonly:
                    res = _tool_result("Server is running in read-only mode.", is_error=True)
                elif args.get("workspace_scan"):
                    synced = sync_workspace_projects(
                        store,
                        args["directory"],
                        use_ai=bool(args.get("use_ai", False)),
                        dry_run=bool(args.get("dry_run", False)),
                        bootstrap_missing=args.get("bootstrap_missing"),
                        write_repo_docs=bool(args.get("write_repo_docs", False)),
                    )
                    res = _tool_result(json.dumps({"projects_synced": synced["projects_synced"], "total_created": synced["total_created"], "total_updated": synced["total_updated"], "total_bootstrapped": synced["total_bootstrapped"]}, indent=2))
                else:
                    synced = sync_project_docs(
                        store,
                        args["directory"],
                        project_name=args.get("project", ""),
                        use_ai=bool(args.get("use_ai", False)),
                        dry_run=bool(args.get("dry_run", False)),
                        bootstrap_missing=args.get("bootstrap_missing"),
                        write_repo_docs=bool(args.get("write_repo_docs", False)),
                    )
                    res = _tool_result(json.dumps({
                        "project": synced["project"],
                        "created_ids": [a["id"] for a in synced["created"]],
                        "updated_ids": [a["id"] for a in synced["updated"]],
                        "bootstrapped_ids": [a["id"] for a in synced["bootstrapped"]],
                        "repo_files_written": synced["repo_files_written"],
                        "skipped_count": len(synced["skipped"]),
                        "index_article_id": synced["index_article"]["id"] if synced.get("index_article") else None,
                    }, indent=2))
            else:
                res = _tool_result(f"Unknown tool: {name}", is_error=True)
        except Exception as exc:
            res = _tool_result(f"Tool error: {exc}", is_error=True)
        return {"jsonrpc": "2.0", "id": req_id, "result": res}

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_mcp_stdio(
    kb_root: str | Path,
    readonly: bool = False,
    in_stream: TextIO = sys.stdin,
    out_stream: TextIO = sys.stdout,
) -> None:
    """Run the line-delimited JSON-RPC MCP server over stdin/stdout."""
    store = KnowledgeBaseStore(kb_root)
    store.ensure_initialized()
    for line in in_stream:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            req = json.loads(stripped)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            out_stream.write(json.dumps(err) + "\n")
            out_stream.flush()
            continue
        resp = handle_mcp_request(store, req, readonly=readonly)
        if resp is not None:
            out_stream.write(json.dumps(resp) + "\n")
            out_stream.flush()
