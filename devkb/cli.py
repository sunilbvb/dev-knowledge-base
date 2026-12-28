"""Command-line interface for DevKB."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from devkb import __version__
from devkb.ai import (
    AIProviderError,
    ask_knowledge_base,
    capture_error_log,
    check_code_drift,
    discover_installed_local_models,
    discover_models,
    generate_from_git,
    generate_kb_entry,
    hybrid_search,
)
from devkb.importer import (
    generate_repo_onboarding_pack,
    import_graphify_to_kb,
    import_markdown_files,
    import_openapi_spec,
    import_rich_document,
    import_url_to_kb,
    sync_project_docs,
    sync_workspace_projects,
)
from devkb.mcp import serve_mcp_stdio
from devkb.server import run_server
from devkb.store import KnowledgeBaseStore


def _default_kb_dir(explicit: Optional[str]) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    cwd_kb = Path.cwd() / "kb"
    if cwd_kb.exists():
        return cwd_kb
    return Path.cwd() / ".devkb-store" if (Path.cwd() / ".devkb-store").exists() else cwd_kb


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dev-kb",
        description="DevKB — YouTrack-inspired developer Knowledge Base studio & AI CLI",
    )
    parser.add_argument("--version", action="version", version=f"dev-kb {__version__}")
    parser.add_argument("--kb", help="Path to Knowledge Base directory (defaults to ./kb)")

    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Initialize a new Knowledge Base workspace")
    p_init.add_argument("--project", default="Engineering Playbook", help="Initial project space name")
    p_init.add_argument("--author", default="", help="Default author name")

    # serve
    p_serve = sub.add_parser("serve", help="Launch the YouTrack-inspired DevKB web studio")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=4173, help="Port (default: 4173)")
    p_serve.add_argument("--verbose", action="store_true", help="Log HTTP requests")
    p_serve.add_argument("--readonly", action="store_true", help="Disable edits, deletes, and settings changes")

    # generate
    p_gen = sub.add_parser("generate", help="Generate a KB article from .md files, docs, or description using AI")
    p_gen.add_argument("--file", "-f", help="Path to source .md, .txt, or code file")
    p_gen.add_argument("--desc", "-d", default="", help="Description or prompt for the KB article")
    p_gen.add_argument("--project", default="Engineering Playbook", help="Target project space")
    p_gen.add_argument("--folder", default="", help="Target folder path (e.g. Version control/Git)")
    p_gen.add_argument(
        "--template",
        default="how-to",
        choices=["how-to", "troubleshooting", "adr", "api-reference", "onboarding", "prd", "ard"],
    )
    p_gen.add_argument("--provider", help="AI provider: ollama, local_openai, openai, anthropic, gemini, openrouter, offline")
    p_gen.add_argument("--model", help="Override model name")
    p_gen.add_argument("--api-key", help="API key (overrides saved/env key)")
    p_gen.add_argument("--dry-run", action="store_true", help="Print generated article instead of saving")

    # import
    p_imp = sub.add_parser("import", help="Scan a project directory and import docs into the KB")
    p_imp.add_argument("directory", help="Path to project or docs directory")
    p_imp.add_argument("--project", default="Imported Docs", help="Target project space")
    p_imp.add_argument("--folder", default="", help="Base folder path")
    p_imp.add_argument("--ai", action="store_true", help="Synthesize structured KB articles with AI")
    p_imp.add_argument("--provider", help="AI provider when --ai is used")
    p_imp.add_argument("--model", help="Model override when --ai is used")

    # list
    p_list = sub.add_parser("list", help="List Knowledge Base articles")
    p_list.add_argument("--project", help="Filter by project slug")
    p_list.add_argument("--json", action="store_true", help="Output JSON")

    # search
    p_search = sub.add_parser("search", help="Search Knowledge Base articles")
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("--project", help="Filter by project slug")

    # ask
    p_ask = sub.add_parser("ask", help="Ask a question across your Knowledge Base using AI")
    p_ask.add_argument("question", help="Question to answer from KB articles")
    p_ask.add_argument("--provider", help="AI provider override")
    p_ask.add_argument("--model", help="Model override")
    p_ask.add_argument("--api-key", help="API key override")

    # export
    p_exp = sub.add_parser("export", help="Export Knowledge Base to standalone HTML or JSON")
    p_exp.add_argument("--format", choices=["html", "json"], default="html")
    p_exp.add_argument("--project", help="Filter by project slug")
    p_exp.add_argument("--out", required=True, help="Output file path")

    # doctor
    p_doc = sub.add_parser("doctor", help="Check configured AI providers and local LLM connectivity")
    p_doc.add_argument("--provider", help="Probe a specific provider (e.g. ollama, local_openai)")

    # models
    p_mod = sub.add_parser("models", help="List installed and running local AI models (LM Studio, Ollama)")
    p_mod.add_argument("--json", action="store_true", help="Output JSON")

    # build-site
    p_site = sub.add_parser("build-site", help="Generate a multi-page static HTML documentation site")
    p_site.add_argument("--out", required=True, help="Output directory for static site")
    p_site.add_argument("--project", help="Filter by project slug")

    # from-git
    p_git = sub.add_parser("from-git", help="Generate a KB article from recent Git commits and diffs")
    p_git.add_argument("directory", nargs="?", default=".", help="Path to git repository (default: .)")
    p_git.add_argument("--range", dest="rev_range", default="HEAD~5..HEAD", help="Git revision range")
    p_git.add_argument("--project", default="Engineering Playbook", help="Target project space")
    p_git.add_argument("--folder", default="Changelog & Decisions", help="Target folder")
    p_git.add_argument("--template", default="adr", choices=["how-to", "troubleshooting", "adr", "api-reference", "onboarding"])
    p_git.add_argument("--provider", help="AI provider override")
    p_git.add_argument("--model", help="Model override")
    p_git.add_argument("--dry-run", action="store_true", help="Print output without saving")

    # mcp
    p_mcp = sub.add_parser("mcp", help="Run a Model Context Protocol (MCP) stdio server for coding agents")
    p_mcp.add_argument("--readonly", action="store_true", help="Expose read-only KB tools only")

    # check-drift
    p_drift = sub.add_parser("check-drift", help="Audit KB articles for missing referenced paths, recent changes, or stale verification")
    p_drift.add_argument("--workspace", help="Workspace directory to check referenced files against")
    p_drift.add_argument("--project", help="Filter by project slug")
    p_drift.add_argument("--json", action="store_true", help="Output JSON")

    # verify
    p_ver = sub.add_parser("verify", help="Mark an article as freshly verified")
    p_ver.add_argument("article_id", help="Article ID (e.g. ENG-A-4330)")
    p_ver.add_argument("--review-days", type=int, default=90, help="Review interval in days")

    # capture
    p_cap = sub.add_parser("capture", help="Capture terminal error/log from stdin or --file and search/draft a Troubleshooting KB entry")
    p_cap.add_argument("--file", "-f", help="Log file path (defaults to reading stdin)")
    p_cap.add_argument("--cmd", default="", help="Command that produced the error")
    p_cap.add_argument("--project", default="Engineering Playbook", help="Target project space")
    p_cap.add_argument("--folder", default="Troubleshooting", help="Target folder")
    p_cap.add_argument("--save", action="store_true", help="Save drafted Troubleshooting article to KB")
    p_cap.add_argument("--provider", help="AI provider override")
    p_cap.add_argument("--model", help="Model override")

    # import-openapi
    p_oapi = sub.add_parser("import-openapi", help="Import an OpenAPI / Swagger JSON or YAML spec into API Reference KB articles")
    p_oapi.add_argument("spec", help="Path to OpenAPI JSON/YAML file")
    p_oapi.add_argument("--project", default="API Reference", help="Target project space")
    p_oapi.add_argument("--folder", default="API Reference", help="Base folder")
    p_oapi.add_argument("--ai", action="store_true", help="Polish articles with AI")
    p_oapi.add_argument("--provider", help="AI provider when --ai is used")

    # import-url
    p_url = sub.add_parser("import-url", help="Import a GitHub Issue/PR, file URL, or web page into a KB article")
    p_url.add_argument("url", help="HTTP/HTTPS URL to import")
    p_url.add_argument("--project", default="Imported Docs", help="Target project space")
    p_url.add_argument("--folder", default="External References", help="Target folder")
    p_url.add_argument("--template", default="how-to", choices=["how-to", "troubleshooting", "adr", "api-reference", "onboarding"])
    p_url.add_argument("--no-ai", action="store_true", help="Import raw content without AI structuring")
    p_url.add_argument("--provider", help="AI provider override")

    # from-graphify
    p_graphify = sub.add_parser("from-graphify", help="Import Graphify graph.json / repo AST architecture map into KB")
    p_graphify.add_argument("path", nargs="?", default=".", help="Workspace dir or path to graphify-out/graph.json")
    p_graphify.add_argument("--project", default="Architecture", help="Target project space")
    p_graphify.add_argument("--folder", default="Codebase Graph", help="Target folder")
    p_graphify.add_argument("--ai", action="store_true", help="Generate AI architectural summary instead of deterministic overview")
    p_graphify.add_argument("--provider", help="AI provider override")
    p_graphify.add_argument("--model", help="AI model override")

    # pack (Repomix / Gitingest style)
    p_pack = sub.add_parser("pack", help="Pack a repository into a Developer Onboarding Pack KB article")
    p_pack.add_argument("directory", nargs="?", default=".", help="Repository directory to pack")
    p_pack.add_argument("--project", default="", help="Target project space (defaults to directory name)")
    p_pack.add_argument("--folder", default="Onboarding", help="Target folder")
    p_pack.add_argument("--no-ai", action="store_true", help="Generate raw structured repository digest without AI synthesis")
    p_pack.add_argument("--provider", help="AI provider override")
    p_pack.add_argument("--model", help="AI model override")

    # import-doc (Jupyter .ipynb + MarkItDown for PDF/DOCX/PPTX/XLSX)
    p_doc = sub.add_parser("import-doc", help="Import .ipynb notebooks cleanly or .pdf/.docx/.pptx/.xlsx via MarkItDown")
    p_doc.add_argument("file", help="Path to .ipynb, .pdf, .docx, .pptx, or .xlsx file")
    p_doc.add_argument("--project", default="Imported Docs", help="Target project space")
    p_doc.add_argument("--folder", default="Documents", help="Target folder")
    p_doc.add_argument("--ai", action="store_true", help="Synthesize imported document with AI")
    p_doc.add_argument("--provider", help="AI provider override")
    p_doc.add_argument("--model", help="AI model override")

    # install-hook
    p_hook = sub.add_parser("install-hook", help="Install a Git pre-commit hook to audit changed files for KB drift")
    p_hook.add_argument("--strict", action="store_true", help="Block commit if KB drift warnings are found")

    # sync-project (Auto-discover PRD, ARD, ADR, API.md, Runbooks, OpenAPI & adapt KB)
    p_sync = sub.add_parser("sync-project", help="Scan project(s) for PRD, ARD, ADR, API.md, Runbooks & OpenAPI docs and auto-adapt DevKB")
    p_sync.add_argument("directory", nargs="?", default=".", help="Project or workspace directory to scan")
    p_sync.add_argument("--project", default="", help="Target project space (defaults to directory name)")
    p_sync.add_argument("--workspace-scan", action="store_true", help="Scan subdirectories as separate projects")
    p_sync.add_argument("--ai", action="store_true", help="Adapt/synthesize documents with AI")
    p_sync.add_argument("--dry-run", action="store_true", help="Preview detected document mapping without writing")
    p_sync.add_argument("--no-index", action="store_true", help="Skip creating/updating Project Documentation Map article")
    p_sync.add_argument("--bootstrap-missing", action="store_true", default=None, help="Auto-generate missing docs (Onboarding, ARD, API, Runbook) from codebase")
    p_sync.add_argument("--no-bootstrap", action="store_true", help="Disable auto-generating missing docs even if repo has zero docs")
    p_sync.add_argument("--write-repo-docs", action="store_true", help="Also write generated missing .md docs into target repo (never overwrites existing)")
    p_sync.add_argument("--provider", help="AI provider override")
    p_sync.add_argument("--model", help="AI model override")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    kb_dir = _default_kb_dir(args.kb)
    store = KnowledgeBaseStore(kb_dir)

    if args.command == "init":
        store.ensure_initialized()
        if args.author:
            store.update_config({"default_author": args.author})
        proj = store.create_project(args.project)
        print(f"Initialized DevKB at {kb_dir}")
        print(f"Project ready: {proj['name']} ({proj['prefix']})")
        return 0

    if args.command == "serve":
        store.ensure_initialized()
        run_server(kb_root=kb_dir, host=args.host, port=args.port, verbose=args.verbose, readonly=args.readonly)
        return 0

    if args.command == "generate":
        source_md = ""
        source_name = ""
        if args.file:
            fpath = Path(args.file).expanduser().resolve()
            if not fpath.is_file():
                print(f"Error: file not found: {fpath}", file=sys.stderr)
                return 1
            source_md = fpath.read_text(encoding="utf-8", errors="replace")
            source_name = fpath.name
        if not source_md and not args.desc:
            print("Error: provide --file and/or --desc", file=sys.stderr)
            return 1
        try:
            gen = generate_kb_entry(
                store=store,
                description=args.desc,
                source_markdown=source_md,
                source_name=source_name,
                template=args.template,
                folder=args.folder,
                provider=args.provider,
                model=args.model,
                api_key=args.api_key,
            )
        except AIProviderError as exc:
            print(f"AI Error: {exc}", file=sys.stderr)
            return 2

        if args.dry_run:
            print(f"# {gen['title']}")
            print(f"Folder: {gen['folder']} | Tags: {', '.join(gen['tags'])} | AI: {gen['provider_used']}/{gen['model_used']}\n")
            print(gen["body"])
            return 0

        art = store.create_article(
            {
                "title": gen["title"],
                "project": args.project,
                "folder": gen["folder"],
                "tags": gen["tags"],
                "callout": gen.get("callout"),
                "body": gen["body"],
                "source": f"ai:{gen['provider_used']}:{gen['model_used']}",
                "source_detail": f"CLI generated ({gen['provider_used']}/{gen['model_used']})",
            }
        )
        print(f"Created [{art['id']}] {art['title']}")
        print(f"Saved to: {art['file_path']}")
        return 0

    if args.command == "import":
        try:
            created = import_markdown_files(
                store=store,
                target_dir=args.directory,
                project_name=args.project,
                use_ai=args.ai,
                provider=args.provider,
                model=args.model,
                base_folder=args.folder,
            )
        except (FileNotFoundError, AIProviderError) as exc:
            print(f"Import failed: {exc}", file=sys.stderr)
            return 1
        print(f"Imported {len(created)} article(s) into project '{args.project}'.")
        for a in created:
            print(f"  - [{a['id']}] {a['title']} ({a['folder'] or 'root'})")
        return 0

    if args.command == "list":
        articles = store.list_articles(project_slug=args.project, include_body=False)
        if args.json:
            print(json.dumps(articles, indent=2))
            return 0
        if not articles:
            print("No articles found.")
            return 0
        for a in articles:
            print(f"[{a['id']}] {a['title']}  ({a['project']} / {a['folder'] or 'root'})")
        return 0

    if args.command == "search":
        hits = hybrid_search(store, args.query, project_slug=args.project)
        if not hits:
            print("No matching articles.")
            return 0
        for h in hits:
            print(f"[{h['id']}] {h['title']} (score={h['score']})\n  {h['excerpt']}\n")
        return 0

    if args.command == "ask":
        try:
            res = ask_knowledge_base(
                store=store,
                question=args.question,
                provider=args.provider,
                model=args.model,
                api_key=args.api_key,
            )
        except AIProviderError as exc:
            print(f"AI Error: {exc}", file=sys.stderr)
            return 2
        print(res["answer"])
        if res["citations"]:
            print("\nSources:")
            for c in res["citations"]:
                print(f"  - [{c['id']}] {c['title']}")
        return 0

    if args.command == "export":
        out_path = Path(args.out).expanduser().resolve()
        if args.format == "json":
            articles = store.list_articles(project_slug=args.project, include_body=True)
            out_path.write_text(json.dumps({"articles": articles}, indent=2), encoding="utf-8")
        else:
            out_path.write_text(store.export_html_bundle(project_slug=args.project), encoding="utf-8")
        print(f"Exported to {out_path}")
        return 0

    if args.command == "doctor":
        status = store.get_provider_status()
        print(f"Active AI provider: {status['active_provider']}")
        targets = [args.provider] if args.provider else ["ollama", "local_openai", "openai", "anthropic", "gemini", "openrouter"]
        for p in targets:
            info = status["providers"].get(p, {})
            key = store.resolve_api_key(p)
            try:
                probe = discover_models(p, base_url=info.get("base_url"), api_key=key)
                models_preview = ", ".join(probe["models"][:5]) or "(none listed)"
                print(f"  [OK] {p}: {probe['base_url']} | models: {models_preview}")
            except AIProviderError as exc:
                print(f"  [--] {p}: {exc}")
        ai_cfg = store.get_config()["ai"]
        local_res = discover_installed_local_models(
            ollama_url=ai_cfg.get("ollama", {}).get("base_url", "http://localhost:11434"),
            local_openai_url=ai_cfg.get("local_openai", {}).get("base_url", "http://localhost:1234/v1"),
        )
        if local_res["models"]:
            print("\nInstalled Local Models:")
            for m in local_res["models"]:
                size = f" • {m['size_gb']} GB" if m.get("size_gb") else ""
                print(f"  - {m['display_name']} [{m['id']}] ({m['runtime']}, {m['status']}{size})")
        return 0

    if args.command == "models":
        ai_cfg = store.get_config()["ai"]
        local_res = discover_installed_local_models(
            ollama_url=ai_cfg.get("ollama", {}).get("base_url", "http://localhost:11434"),
            local_openai_url=ai_cfg.get("local_openai", {}).get("base_url", "http://localhost:1234/v1"),
        )
        if args.json:
            print(json.dumps(local_res, indent=2))
            return 0
        if not local_res["models"]:
            print("No installed local models detected (checked LM Studio and Ollama).")
            return 0
        for m in local_res["models"]:
            meta = ", ".join(x for x in [m["runtime"], m.get("params"), m.get("quantization"), m["status"]] if x)
            print(f"{m['id']}  ({m['display_name']} — {meta})")
        return 0

    if args.command == "build-site":
        res = store.export_static_site(args.out, project_slug=args.project)
        print(f"Built static site with {res['articles']} article(s) at {res['out_dir']}")
        return 0

    if args.command == "from-git":
        try:
            gen = generate_from_git(
                store=store,
                repo_dir=args.directory,
                rev_range=args.rev_range,
                template=args.template,
                folder=args.folder,
                provider=args.provider,
                model=args.model,
            )
        except (FileNotFoundError, AIProviderError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if args.dry_run:
            print(f"# {gen['title']}\n\n{gen['body']}")
            return 0
        art = store.create_article(
            {
                "title": gen["title"],
                "project": args.project,
                "folder": gen["folder"],
                "tags": gen["tags"],
                "callout": gen.get("callout"),
                "body": gen["body"],
                "source": f"ai-git:{gen['provider_used']}:{gen['model_used']}",
                "source_detail": f"Git Diff ({args.rev_range})",
            }
        )
        print(f"Created [{art['id']}] {art['title']}")
        return 0

    if args.command == "mcp":
        serve_mcp_stdio(kb_root=kb_dir, readonly=args.readonly)
        return 0

    if args.command == "check-drift":
        report = check_code_drift(store, workspace_dir=args.workspace, project_slug=args.project)
        if args.json:
            print(json.dumps(report, indent=2))
            return 0
        print(f"Checked {report['total_articles']} article(s); {report['flagged_count']} flagged.")
        for r in report["reports"]:
            tag = "[DRIFT]" if r["status"] == "drift" else ("[REVIEW]" if r["status"] == "review" else "[OK]")
            print(f"  {tag} [{r['id']}] {r['title']}")
            for reason in r["reasons"]:
                print(f"       - {reason}")
        return 0

    if args.command == "verify":
        art = store.verify_article(args.article_id, review_days=args.review_days)
        if not art:
            print(f"Error: article '{args.article_id}' not found", file=sys.stderr)
            return 1
        print(f"Verified [{art['id']}] {art['title']} (review every {art['review_days']} days)")
        return 0

    if args.command == "capture":
        if args.file:
            log_text = Path(args.file).expanduser().read_text(encoding="utf-8", errors="replace")
        else:
            log_text = sys.stdin.read()
        if not log_text.strip():
            print("Error: provide log input via stdin or --file", file=sys.stderr)
            return 1
        res = capture_error_log(
            store=store,
            log_text=log_text,
            command=args.cmd,
            project_name=args.project,
            folder=args.folder,
            save=args.save,
            provider=args.provider,
            model=args.model,
        )
        if res["existing_matches"]:
            print("Existing matching KB articles:")
            for m in res["existing_matches"]:
                print(f"  - [{m['id']}] {m['title']} (score={m['score']})")
        if res["article"]:
            print(f"\nSaved Troubleshooting article: [{res['article']['id']}] {res['article']['title']}")
        else:
            print(f"\nDrafted Title: {res['generated']['title']}\n\n{res['generated']['body']}")
        return 0

    if args.command == "import-openapi":
        created = import_openapi_spec(
            store=store,
            spec_source=args.spec,
            project_name=args.project,
            base_folder=args.folder,
            use_ai=args.ai,
            provider=args.provider,
        )
        print(f"Imported {len(created)} API Reference article(s).")
        for a in created:
            print(f"  - [{a['id']}] {a['title']}")
        return 0

    if args.command == "import-url":
        art = import_url_to_kb(
            store=store,
            url=args.url,
            project_name=args.project,
            folder=args.folder,
            template=args.template,
            use_ai=not args.no_ai,
            provider=args.provider,
        )
        print(f"Imported [{art['id']}] {art['title']}")
        return 0

    if args.command == "from-graphify":
        res = import_graphify_to_kb(
            store=store,
            target_path=args.path,
            project_name=args.project,
            folder=args.folder,
            use_ai=bool(args.ai),
            provider=args.provider,
            model=args.model,
        )
        art = res["article"]
        print(f"Imported code graph [{art['id']}] {art['title']} ({res['nodes']} nodes, {res['edges']} edges, source={res['source']})")
        return 0

    if args.command == "pack":
        res = generate_repo_onboarding_pack(
            store=store,
            repo_dir=args.directory,
            project_name=args.project,
            folder=args.folder,
            use_ai=not args.no_ai,
            provider=args.provider,
            model=args.model,
        )
        art = res["article"]
        print(f"Generated onboarding pack [{art['id']}] {art['title']} ({res['files_packed']} files packed)")
        return 0

    if args.command == "import-doc":
        res = import_rich_document(
            store=store,
            filename=Path(args.file).name,
            file_path=args.file,
            project_name=args.project,
            folder=args.folder,
            use_ai=bool(args.ai),
            provider=args.provider,
            model=args.model,
        )
        art = res["article"]
        print(f"Imported document [{art['id']}] {art['title']} (converter={res['converter']})")
        return 0

    if args.command == "install-hook":
        res = store.install_git_hook(strict=bool(args.strict))
        print(f"Installed pre-commit drift hook at {res['hook_path']} (strict={res['strict']})")
        return 0

    if args.command == "sync-project":
        bootstrap_flag: Optional[bool] = False if args.no_bootstrap else (True if args.bootstrap_missing else None)
        if args.workspace_scan:
            res = sync_workspace_projects(
                store=store,
                workspace_dir=args.directory,
                use_ai=bool(args.ai),
                provider=args.provider,
                model=args.model,
                dry_run=bool(args.dry_run),
                bootstrap_missing=bootstrap_flag,
                write_repo_docs=bool(args.write_repo_docs),
            )
            print(
                f"Workspace sync ({res['workspace']}): {res['projects_synced']} project(s) | "
                f"created={res['total_created']} updated={res['total_updated']} skipped={res['total_skipped']} bootstrapped={res['total_bootstrapped']}"
            )
            for pr in res["results"]:
                print(f"  - {pr['project']}: +{len(pr['created'])} ~{len(pr['updated'])} ={len(pr['skipped'])} (bootstrapped={len(pr['bootstrapped'])})")
            return 0

        res = sync_project_docs(
            store=store,
            target_dir=args.directory,
            project_name=args.project,
            use_ai=bool(args.ai),
            provider=args.provider,
            model=args.model,
            dry_run=bool(args.dry_run),
            create_index=not args.no_index,
            bootstrap_missing=bootstrap_flag,
            write_repo_docs=bool(args.write_repo_docs),
        )
        mode_lbl = "DRY-RUN" if res["dry_run"] else "Synced"
        print(
            f"{mode_lbl} project '{res['project']}': created={len(res['created'])}, "
            f"updated={len(res['updated'])}, skipped={len(res['skipped'])}, bootstrapped={len(res['bootstrapped'])}"
        )
        for p in res["plan"]:
            print(f"  [{p['action'].upper():9}] [{p['doc_type_label']}] {p['rel_path']} -> {p['folder']}")
        if res.get("repo_files_written"):
            print(f"Wrote repo files: {', '.join(res['repo_files_written'])}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
