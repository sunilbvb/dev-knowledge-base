"""Project & Markdown directory scanner and importer for DevKB."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from devkb.ai import AIProviderError, generate_kb_entry
from devkb.store import KnowledgeBaseStore, slugify

IGNORED_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    ".devkb",
    "target",
    ".idea",
    ".vscode",
}

DOC_EXTENSIONS = {".md", ".mdx", ".txt", ".rst"}
CODE_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".kt", ".yaml", ".yml", ".toml", ".json"}
SPEC_EXTENSIONS = {".json", ".yaml", ".yml"}
PROJECT_MARKERS = {
    ".git",
    "package.json",
    "pyproject.toml",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "README.md",
    "PRD.md",
    "ARD.md",
    "API.md",
    "ARCHITECTURE.md",
    "docs",
}


def _file_hash(text_or_bytes: str | bytes) -> str:
    data = text_or_bytes if isinstance(text_or_bytes, bytes) else text_or_bytes.encode("utf-8", errors="replace")
    return hashlib.sha256(data).hexdigest()[:16]


def _is_openapi_content(name_lower: str, content: str) -> bool:
    if any(k in name_lower for k in ("openapi", "swagger")):
        return True
    head = content[:1500]
    if ('"openapi"' in head or "openapi:" in head or '"swagger"' in head or "swagger:" in head) and (
        '"paths"' in content or "paths:" in content
    ):
        return True
    return False


def classify_project_doc(rel_path: str, content: str = "") -> Dict[str, Any]:
    """Classify a project document (PRD, ARD, ADR, API, Runbook, Onboarding, Spec, etc.) to adapt KB layout."""
    rel_norm = rel_path.replace("\\", "/")
    p = Path(rel_norm)
    name_lower = p.name.lower()
    stem_lower = p.stem.lower()
    path_lower = rel_norm.lower()
    ext = p.suffix.lower()
    head = "\n".join(content.splitlines()[:45]).lower()

    if rel_norm.endswith("graphify-out/graph.json") or stem_lower == "graph_report":
        return {
            "doc_type": "code_graph",
            "doc_type_label": "Code Graph",
            "suggested_folder": "Architecture / Codebase Graph",
            "suggested_template": "ard",
            "suggested_tags": ["architecture", "graphify", "code-graph"],
            "priority": 2,
        }
    if ext in SPEC_EXTENSIONS and _is_openapi_content(name_lower, content):
        return {
            "doc_type": "spec",
            "doc_type_label": "OpenAPI",
            "suggested_folder": "API Reference",
            "suggested_template": "api-reference",
            "suggested_tags": ["openapi", "api-reference", "spec"],
            "priority": 3,
        }
    if ext == ".ipynb":
        return {
            "doc_type": "notebook",
            "doc_type_label": "Notebook",
            "suggested_folder": "Data & Notebooks",
            "suggested_template": "how-to",
            "suggested_tags": ["notebook", "ipynb"],
            "priority": 6,
        }
    if (
        stem_lower == "prd"
        or stem_lower.startswith(("prd-", "prd_"))
        or stem_lower.endswith(("-prd", "_prd"))
        or "product-req" in stem_lower
        or "product_req" in stem_lower
        or "/prd/" in path_lower
        or "# product requirement" in head
    ):
        return {
            "doc_type": "prd",
            "doc_type_label": "PRD",
            "suggested_folder": "Product / PRD",
            "suggested_template": "prd",
            "suggested_tags": ["prd", "product", "requirements"],
            "priority": 1,
        }
    if (
        stem_lower.startswith(("adr-", "adr_"))
        or stem_lower == "adr"
        or "/adr/" in path_lower
        or "/adrs/" in path_lower
        or "/decisions/" in path_lower
        or "architecture decision record" in head
    ):
        return {
            "doc_type": "adr",
            "doc_type_label": "ADR",
            "suggested_folder": "Architecture / Decisions (ADR)",
            "suggested_template": "adr",
            "suggested_tags": ["adr", "decision", "architecture"],
            "priority": 2,
        }
    if (
        stem_lower == "ard"
        or stem_lower.startswith(("ard-", "ard_", "rfc-", "rfc_", "hld", "lld"))
        or stem_lower.endswith(("-ard", "_ard"))
        or "architecture" in stem_lower
        or "system-design" in stem_lower
        or "system_design" in stem_lower
        or stem_lower == "design"
        or "/architecture/" in path_lower
        or "/rfc/" in path_lower
        or "# architecture requirement" in head
    ):
        return {
            "doc_type": "ard",
            "doc_type_label": "ARD",
            "suggested_folder": "Architecture / ARD & Design",
            "suggested_template": "ard",
            "suggested_tags": ["ard", "architecture", "design"],
            "priority": 2,
        }
    if (
        stem_lower in ("api", "apis", "endpoints", "rest-api", "graphql", "grpc", "sdk")
        or stem_lower.startswith(("api-", "api_"))
        or stem_lower.endswith(("-api", "_api"))
        or "/api/" in path_lower
    ):
        return {
            "doc_type": "api",
            "doc_type_label": "API",
            "suggested_folder": "API Reference",
            "suggested_template": "api-reference",
            "suggested_tags": ["api", "reference"],
            "priority": 3,
        }
    if (
        any(k in stem_lower for k in ("runbook", "playbook", "troubleshoot", "incident", "ops", "deploy"))
        or "/runbooks/" in path_lower
        or "/ops/" in path_lower
    ):
        return {
            "doc_type": "runbook",
            "doc_type_label": "Runbook",
            "suggested_folder": "Operations / Runbooks",
            "suggested_template": "troubleshooting",
            "suggested_tags": ["runbook", "operations", "troubleshooting"],
            "priority": 4,
        }
    if stem_lower in ("readme", "onboarding", "quickstart", "getting-started", "getting_started", "setup", "install", "contributing"):
        return {
            "doc_type": "onboarding",
            "doc_type_label": "Onboarding",
            "suggested_folder": "Getting Started",
            "suggested_template": "onboarding",
            "suggested_tags": ["onboarding", "getting-started"],
            "priority": 1,
        }
    if any(k in stem_lower for k in ("changelog", "release", "migration")):
        return {
            "doc_type": "changelog",
            "doc_type_label": "Changelog",
            "suggested_folder": "Releases & Changelog",
            "suggested_template": "adr",
            "suggested_tags": ["changelog", "release"],
            "priority": 5,
        }
    if any(k in stem_lower for k in ("faq", "howto", "how-to", "guide")):
        return {
            "doc_type": "faq",
            "doc_type_label": "Guide / FAQ",
            "suggested_folder": "Guides & FAQ",
            "suggested_template": "how-to",
            "suggested_tags": ["faq", "guide"],
            "priority": 5,
        }

    parent_rel = str(p.parent) if str(p.parent) != "." else ""
    return {
        "doc_type": "doc",
        "doc_type_label": "Doc",
        "suggested_folder": parent_rel or "Imported Docs",
        "suggested_template": "how-to",
        "suggested_tags": ["imported", ext.lstrip(".") or "doc"],
        "priority": 7,
    }


def scan_directory(target_dir: str | Path, include_code: bool = False, max_files: int = 80) -> List[Dict[str, Any]]:
    """Scan a project or documentation directory for Markdown, docs, and optional code files."""
    root = Path(target_dir).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {root}")

    allowed = set(DOC_EXTENSIONS)
    if include_code:
        allowed |= CODE_EXTENSIONS

    discovered: List[Dict[str, Any]] = []
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS and not d.startswith("."))
        for fname in sorted(files):
            fpath = Path(current) / fname
            if fpath.suffix.lower() not in allowed:
                continue
            try:
                size = fpath.stat().st_size
                if size > 512_000:
                    continue
                content = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = fpath.relative_to(root)
            rel_str = str(rel)
            title_hint = fpath.stem.replace("-", " ").replace("_", " ").title()
            for line in content.splitlines()[:15]:
                if line.startswith("# "):
                    title_hint = line[2:].strip()
                    break
            cls = classify_project_doc(rel_str, content)
            discovered.append(
                {
                    "path": str(fpath),
                    "rel_path": rel_str,
                    "folder": str(rel.parent) if str(rel.parent) != "." else "",
                    "name": fname,
                    "extension": fpath.suffix.lower(),
                    "size": size,
                    "title_hint": title_hint,
                    "preview": content[:300],
                    "source_hash": _file_hash(content),
                    **cls,
                }
            )
            if len(discovered) >= max_files:
                return discovered
    return discovered


def import_markdown_files(
    store: KnowledgeBaseStore,
    target_dir: str | Path,
    project_name: str,
    use_ai: bool = False,
    template: str = "how-to",
    provider: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    base_folder: str = "",
    selected_paths: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Import markdown/doc files from a directory directly or synthesize via AI."""
    root = Path(target_dir).expanduser().resolve()
    files = scan_directory(root, include_code=use_ai)
    if selected_paths:
        selected_set = {str(Path(p).resolve()) if Path(p).is_absolute() else p for p in selected_paths}
        files = [f for f in files if f["path"] in selected_set or f["rel_path"] in selected_set]

    created: List[Dict[str, Any]] = []
    for item in files:
        content = Path(item["path"]).read_text(encoding="utf-8", errors="replace")
        rel_folder = item["folder"]
        target_folder = "/".join(p for p in [base_folder.strip("/"), rel_folder.strip("/")] if p)

        if use_ai:
            generated = generate_kb_entry(
                store=store,
                description=f"Create a Knowledge Base entry from `{item['rel_path']}` in project `{project_name}`.",
                source_markdown=content,
                source_name=item["rel_path"],
                template=template,
                folder=target_folder,
                provider=provider,
                model=model,
                api_key=api_key,
            )
            art = store.create_article(
                {
                    "title": generated["title"],
                    "project": project_name,
                    "folder": generated["folder"] or target_folder,
                    "tags": generated["tags"],
                    "callout": generated.get("callout"),
                    "body": generated["body"],
                    "source": f"ai:{generated['provider_used']}:{generated['model_used']}",
                    "source_detail": f"AI generated from {item['rel_path']} ({generated['provider_used']}/{generated['model_used']})",
                }
            )
        else:
            body = content
            lines = content.splitlines()
            title = item["title_hint"]
            if lines and lines[0].startswith("# "):
                title = lines[0][2:].strip()
                body = "\n".join(lines[1:]).lstrip("\n")
            art = store.create_article(
                {
                    "title": title,
                    "project": project_name,
                    "folder": target_folder or "Imported Docs",
                    "tags": ["imported", item["extension"].lstrip(".")],
                    "body": body or f"Imported from `{item['rel_path']}`.",
                    "source": f"import:{item['rel_path']}",
                    "source_detail": f"Imported from {item['rel_path']}",
                }
            )
        created.append(art)
    return created


def _parse_openapi_text(raw_text: str) -> Dict[str, Any]:
    """Parse JSON OpenAPI/Swagger text, or extract paths from simple YAML OpenAPI specs."""
    stripped = raw_text.strip()
    if stripped.startswith("{"):
        spec = json.loads(stripped)
        if not isinstance(spec, dict) or "paths" not in spec:
            raise ValueError("JSON does not look like an OpenAPI/Swagger spec (missing 'paths').")
        return spec

    # Lightweight YAML subset parser for OpenAPI title/version/paths/methods/summary
    title = "API Reference"
    version = ""
    paths: Dict[str, Dict[str, Any]] = {}
    current_path: Optional[str] = None
    current_method: Optional[str] = None
    in_paths = False

    for line in stripped.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        content = line.strip()
        if indent == 0:
            in_paths = content.startswith("paths:")
            continue
        if not in_paths:
            if content.startswith("title:"):
                title = content.split(":", 1)[1].strip().strip("\"'")
            elif content.startswith("version:"):
                version = content.split(":", 1)[1].strip().strip("\"'")
            continue
        if indent == 2 and content.endswith(":") and content.startswith("/"):
            current_path = content[:-1]
            paths.setdefault(current_path, {})
            current_method = None
        elif indent == 4 and current_path and content.endswith(":"):
            meth = content[:-1].lower()
            if meth in ("get", "post", "put", "patch", "delete", "options", "head"):
                current_method = meth
                paths[current_path][current_method] = {}
        elif indent >= 6 and current_path and current_method and ":" in content:
            k, v = content.split(":", 1)
            k = k.strip()
            v = v.strip().strip("\"'")
            if k in ("summary", "description", "operationId"):
                paths[current_path][current_method][k] = v

    if not paths:
        raise ValueError("Could not parse OpenAPI 'paths' from specification.")
    return {"info": {"title": title, "version": version}, "paths": paths}


def import_openapi_spec(
    store: KnowledgeBaseStore,
    spec_source: str,
    project_name: str = "API Reference",
    base_folder: str = "API Reference",
    use_ai: bool = False,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Import an OpenAPI / Swagger JSON or YAML spec (file path or raw content) into KB articles."""
    maybe_path = Path(spec_source).expanduser()
    if len(spec_source) < 400 and maybe_path.is_file():
        raw_text = maybe_path.read_text(encoding="utf-8", errors="replace")
        source_label = maybe_path.name
    else:
        raw_text = spec_source
        source_label = "openapi-spec"

    spec = _parse_openapi_text(raw_text)
    info = spec.get("info") or {}
    api_title = str(info.get("title") or project_name or "API Reference").strip()
    api_ver = str(info.get("version") or "").strip()
    paths = spec.get("paths") or {}

    # Group operations by first tag (or path prefix)
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for route, ops in paths.items():
        if not isinstance(ops, dict):
            continue
        for method, op in ops.items():
            if method.lower() not in ("get", "post", "put", "patch", "delete", "head", "options"):
                continue
            op_dict = op if isinstance(op, dict) else {}
            tags = op_dict.get("tags") or []
            group = str(tags[0]) if tags else (route.strip("/").split("/")[0] or "General").title()
            groups.setdefault(group, []).append({"method": method.upper(), "path": route, "op": op_dict})

    created: List[Dict[str, Any]] = []
    for group_name, endpoints in groups.items():
        lines = [
            f"> [!NOTE]\n> Imported from `{source_label}` ({api_title} {api_ver}).\n",
            "## Endpoints\n",
            "| Method | Path | Summary |",
            "| --- | --- | --- |",
        ]
        for ep in endpoints:
            summary = str(ep["op"].get("summary") or ep["op"].get("operationId") or "").replace("|", "\\|")
            lines.append(f"| `{ep['method']}` | `{ep['path']}` | {summary} |")

        for ep in endpoints:
            op = ep["op"]
            lines.append(f"\n### `{ep['method']} {ep['path']}`\n")
            if op.get("description"):
                lines.append(str(op["description"]).strip() + "\n")
            params = op.get("parameters") or []
            if isinstance(params, list) and params:
                lines.append("**Parameters:**")
                for p in params:
                    if isinstance(p, dict):
                        req_flag = " *(required)*" if p.get("required") else ""
                        lines.append(f"- `{p.get('name')}` ({p.get('in', 'query')}){req_flag}: {p.get('description', '')}")
            lines.append(f"\n```bash\ncurl -X {ep['method']} \"https://api.example.com{ep['path']}\"\n```")

        raw_md = "\n".join(lines).strip() + "\n"
        folder = "/".join(x for x in [base_folder.strip("/"), group_name] if x)
        if use_ai:
            gen = generate_kb_entry(
                store=store,
                description=f"Create an API Reference article for the `{group_name}` endpoints of `{api_title}`.",
                source_markdown=raw_md,
                source_name=source_label,
                template="api-reference",
                folder=folder,
                provider=provider,
                model=model,
            )
            art = store.create_article(
                {
                    "title": gen["title"],
                    "project": project_name,
                    "folder": gen["folder"] or folder,
                    "tags": sorted(set([*gen["tags"], "openapi", "api"])),
                    "callout": gen.get("callout"),
                    "body": gen["body"],
                    "source": f"openapi-ai:{source_label}",
                }
            )
        else:
            art = store.create_article(
                {
                    "title": f"{api_title} — {group_name} API",
                    "project": project_name,
                    "folder": folder,
                    "tags": ["openapi", "api-reference", group_name.lower()],
                    "body": raw_md,
                    "source": f"openapi:{source_label}",
                    "source_detail": f"Imported {len(endpoints)} OpenAPI endpoint(s) from {source_label}",
                }
            )
        created.append(art)
    return created


def import_url_to_kb(
    store: KnowledgeBaseStore,
    url: str,
    project_name: str = "Imported Docs",
    folder: str = "External References",
    template: str = "how-to",
    use_ai: bool = True,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Import a GitHub Issue/PR, GitHub blob, or Markdown/web URL into a KB article."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://")

    fetch_url = url.strip()
    source_label = parsed.netloc
    extracted_title = ""
    raw_content = ""

    # GitHub Issue / PR -> GitHub REST API
    gh_issue = re.match(r"^/([^/]+)/([^/]+)/(issues|pull)/(\d+)", parsed.path)
    if parsed.netloc == "github.com" and gh_issue:
        owner, repo, kind, num = gh_issue.groups()
        api_kind = "issues" if kind == "issues" else "pulls"
        api_url = f"https://api.github.com/repos/{owner}/{repo}/{api_kind}/{num}"
        req = urllib.request.Request(api_url, headers={"Accept": "application/vnd.github+json", "User-Agent": "DevKB"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            item = json.loads(resp.read().decode("utf-8", errors="replace"))
        extracted_title = f"[{owner}/{repo} #{num}] {item.get('title', 'GitHub Item')}"
        raw_content = (
            f"# {extracted_title}\n\n"
            f"- **URL**: {url}\n- **State**: {item.get('state')}\n- **Author**: {(item.get('user') or {}).get('login')}\n\n"
            f"## Description\n\n{item.get('body') or '(empty)'}\n"
        )
        source_label = f"github:{owner}/{repo}#{num}"
    else:
        # GitHub blob -> raw.githubusercontent.com
        gh_blob = re.match(r"^/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$", parsed.path)
        if parsed.netloc == "github.com" and gh_blob:
            owner, repo, branch, file_path = gh_blob.groups()
            fetch_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{file_path}"
        req = urllib.request.Request(fetch_url, headers={"User-Agent": "DevKB"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_bytes = resp.read(512_000)
            ctype = resp.headers.get("Content-Type", "")
        text = raw_bytes.decode("utf-8", errors="replace")
        if "html" in ctype.lower():
            m_title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
            extracted_title = re.sub(r"\s+", " ", m_title.group(1)).strip() if m_title else parsed.netloc
            # Strip script/style/tags cleanly
            cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.I | re.S)
            cleaned = re.sub(r"<[^>]+>", " ", cleaned)
            raw_content = re.sub(r"[ \t]+", " ", cleaned).strip()
        else:
            raw_content = text

    if use_ai:
        gen = generate_kb_entry(
            store=store,
            description=f"Convert the fetched resource from `{url}` into a clean developer Knowledge Base article.",
            source_markdown=raw_content,
            source_name=source_label,
            template=template,
            folder=folder,
            provider=provider,
            model=model,
        )
        return store.create_article(
            {
                "title": extracted_title or gen["title"],
                "project": project_name,
                "folder": gen["folder"] or folder,
                "tags": sorted(set([*gen["tags"], "imported-url"])),
                "callout": gen.get("callout"),
                "body": gen["body"],
                "source": f"url:{url}",
                "source_detail": f"Imported from {url}",
            }
        )

    title = extracted_title or (Path(parsed.path).name or parsed.netloc)
    return store.create_article(
        {
            "title": title,
            "project": project_name,
            "folder": folder,
            "tags": ["imported-url"],
            "body": f"> [!NOTE]\n> Imported from [{url}]({url}).\n\n{raw_content[:20000]}",
            "source": f"url:{url}",
            "source_detail": f"Imported from {url}",
        }
    )


def import_graphify_to_kb(
    store: KnowledgeBaseStore,
    target_path: str | Path,
    project_name: str = "Architecture",
    folder: str = "Codebase Graph",
    use_ai: bool = False,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Import a Graphify output directory/graph.json or run AST code-graph analysis to create KB architecture docs."""
    p = Path(target_path).expanduser().resolve()
    ws = p.parent if p.is_file() else p
    if not ws.exists():
        raise FileNotFoundError(f"Path does not exist: {p}")

    # Copy explicit graph.json into .devkb/graphify.json if provided so Knowledge Graph uses it
    if p.is_file() and p.suffix.lower() == ".json":
        store.meta_dir.mkdir(parents=True, exist_ok=True)
        (store.meta_dir / "graphify.json").write_text(p.read_text(encoding="utf-8"), encoding="utf-8")

    cg = store.build_code_graph(workspace_dir=ws)
    nodes = cg.get("nodes", [])
    edges = cg.get("edges", [])

    # Check if Graphify GRAPH_REPORT.md exists nearby
    report_md = ""
    for cand in (ws / "graphify-out" / "GRAPH_REPORT.md", ws / ".graphify" / "GRAPH_REPORT.md", ws / "GRAPH_REPORT.md"):
        if cand.is_file():
            report_md = cand.read_text(encoding="utf-8", errors="replace")
            break

    # Compute node degrees to identify "God Nodes" / core modules
    degree: Dict[str, int] = {}
    for e in edges:
        degree[e["source"]] = degree.get(e["source"], 0) + 1
        degree[e["target"]] = degree.get(e["target"], 0) + 1

    ranked = sorted(nodes, key=lambda n: degree.get(n["id"], n.get("degree", 0)), reverse=True)
    lines = [
        f"> [!NOTE]\n> Codebase knowledge graph generated from `{cg['source']}` ({len(nodes)} modules/symbols, {len(edges)} relationships).\n",
        "## Core Modules & High-Impact Nodes\n",
        "| Module / Node | Kind | Connections | Key Symbols |",
        "| --- | --- | --- | --- |",
    ]
    for n in ranked[:20]:
        syms = ", ".join(f"`{s}`" for s in (n.get("symbols") or [])[:5]) or "—"
        deg = degree.get(n["id"], n.get("degree", 0))
        lines.append(f"| `{n.get('label')}` | {n.get('kind', 'module')} | {deg} | {syms} |")

    if edges:
        lines.append("\n## Dependency Topology\n\n```mermaid\nflowchart LR")
        for e in edges[:12]:
            s_lbl = e["source"].replace("code:", "").split("/")[-1].replace(".", "_")
            t_lbl = e["target"].replace("code:", "").split("/")[-1].replace(".", "_")
            lines.append(f"  {s_lbl} --> {t_lbl}")
        lines.append("```\n")

    if report_md:
        lines.append("\n## Graphify Structural Report\n\n" + report_md[:10000])

    body = "\n".join(lines).strip() + "\n"
    if use_ai:
        gen = generate_kb_entry(
            store=store,
            description=f"Synthesize a clear Architecture Overview KB article for `{ws.name}` from this codebase dependency graph.",
            source_markdown=body,
            source_name=cg["source"],
            template="adr",
            folder=folder,
            provider=provider,
            model=model,
        )
        art = store.create_article(
            {
                "title": gen["title"],
                "project": project_name,
                "folder": gen["folder"] or folder,
                "tags": sorted(set([*gen["tags"], "architecture", "code-graph"])),
                "callout": gen.get("callout"),
                "body": gen["body"],
                "source": f"graphify-ai:{cg['source']}",
            }
        )
    else:
        art = store.create_article(
            {
                "title": f"{ws.name} — Codebase Architecture Graph",
                "project": project_name,
                "folder": folder,
                "tags": ["architecture", "code-graph", "graphify"],
                "body": body,
                "source": f"graphify:{cg['source']}",
                "source_detail": f"Generated from {cg['source']}",
            }
        )
    return {"article": art, "nodes": len(nodes), "edges": len(edges), "source": cg["source"]}


def generate_repo_onboarding_pack(
    store: KnowledgeBaseStore,
    repo_dir: str | Path,
    project_name: str = "",
    folder: str = "Onboarding",
    use_ai: bool = True,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Pack a repository (Repomix/Gitingest style) and generate a comprehensive Developer Onboarding KB entry."""
    root = Path(repo_dir).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {root}")

    proj = project_name.strip() or root.name.replace("-", " ").title()
    files = scan_directory(root, include_code=True, max_files=60)
    priority_names = ("readme.md", "pyproject.toml", "package.json", "cargo.toml", "go.mod", "makefile", "dockerfile")

    def _prio(item: Dict[str, Any]) -> tuple[int, int]:
        low = item["name"].lower()
        return (0 if low in priority_names else (1 if item["extension"] in DOC_EXTENSIONS else 2), item["size"])

    ranked = sorted(files, key=_prio)
    packed_parts: List[str] = [f"# Repository Pack: {root.name}\n\n## File Tree ({len(files)} files)"]
    packed_parts.extend(f"- `{f['rel_path']}` ({f['size']} B)" for f in files[:40])
    budget = 16000
    for item in ranked:
        if budget <= 0:
            break
        try:
            content = Path(item["path"]).read_text(encoding="utf-8", errors="replace")[:3500]
        except OSError:
            continue
        packed_parts.append(f"\n### File: `{item['rel_path']}`\n```\n{content}\n```")
        budget -= len(content)

    packed_text = "\n".join(packed_parts)
    if use_ai:
        gen = generate_kb_entry(
            store=store,
            description=f"Create a complete Developer Onboarding Guide for `{root.name}` covering purpose, architecture, local setup, key commands, and testing.",
            source_markdown=packed_text,
            source_name=root.name,
            template="onboarding",
            folder=folder,
            provider=provider,
            model=model,
        )
        art = store.create_article(
            {
                "title": gen["title"],
                "project": proj,
                "folder": gen["folder"] or folder,
                "tags": sorted(set([*gen["tags"], "onboarding", "repo-pack"])),
                "callout": gen.get("callout"),
                "body": gen["body"],
                "source": f"repo-pack:{gen['provider_used']}:{gen['model_used']}",
            }
        )
    else:
        art = store.create_article(
            {
                "title": f"{proj} — Repository Pack & Onboarding",
                "project": proj,
                "folder": folder,
                "tags": ["onboarding", "repo-pack"],
                "body": packed_text,
                "source": f"repo-pack:{root.name}",
            }
        )
    return {"article": art, "files_packed": len(files)}


def import_rich_document(
    store: KnowledgeBaseStore,
    filename: str,
    file_bytes: Optional[bytes] = None,
    file_path: Optional[str | Path] = None,
    project_name: str = "Imported Docs",
    folder: str = "Documents",
    use_ai: bool = False,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert Jupyter notebooks (.ipynb) natively or .pdf/.docx/.pptx/.xlsx via MarkItDown into a KB article."""
    if file_bytes is None:
        if not file_path:
            raise ValueError("Provide file_bytes or file_path")
        p = Path(file_path).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"File not found: {p}")
        file_bytes = p.read_bytes()
        filename = filename or p.name

    ext = Path(filename).suffix.lower()
    stem_title = Path(filename).stem.replace("-", " ").replace("_", " ").title()
    extracted_md = ""
    converter = "native"

    if ext == ".ipynb":
        nb = json.loads(file_bytes.decode("utf-8", errors="replace"))
        cells = nb.get("cells") or []
        parts: List[str] = []
        lang = ((nb.get("metadata") or {}).get("kernelspec") or {}).get("language") or "python"
        for cell in cells:
            ctype = cell.get("cell_type")
            src = "".join(cell.get("source") or [])
            if not src.strip():
                continue
            if ctype == "markdown":
                parts.append(src.strip())
            elif ctype == "code":
                parts.append(f"```{lang}\n{src.rstrip()}\n```")
        extracted_md = "\n\n".join(parts)
        converter = "ipynb-native"
    elif ext in (".md", ".mdx", ".txt", ".rst", ".json", ".yaml", ".yml", ".csv", ".py", ".ts", ".js"):
        extracted_md = file_bytes.decode("utf-8", errors="replace")
        if ext in (".json", ".yaml", ".yml", ".csv", ".py", ".ts", ".js"):
            extracted_md = f"```{ext.lstrip('.')}\n{extracted_md}\n```"
    else:
        # Delegate binary docs (.pdf, .docx, .pptx, .xlsx) to MarkItDown if installed
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name
        try:
            proc = subprocess.run(["markitdown", tmp_path], capture_output=True, text=True, timeout=30, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                extracted_md = proc.stdout.strip()
                converter = "markitdown"
            else:
                # Try python -m markitdown
                proc2 = subprocess.run(["python3", "-m", "markitdown", tmp_path], capture_output=True, text=True, timeout=30, check=False)
                if proc2.returncode == 0 and proc2.stdout.strip():
                    extracted_md = proc2.stdout.strip()
                    converter = "markitdown"
                else:
                    raise ValueError(
                        f"Converting `{ext}` requires `markitdown` (`pip install markitdown`). "
                        "Notebooks (.ipynb), Markdown, CSV, JSON, and code files convert natively with zero dependencies."
                    )
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    if use_ai:
        gen = generate_kb_entry(
            store=store,
            description=f"Convert `{filename}` into a clean developer Knowledge Base article.",
            source_markdown=extracted_md,
            source_name=filename,
            template="how-to",
            folder=folder,
            provider=provider,
            model=model,
        )
        art = store.create_article(
            {
                "title": gen["title"],
                "project": project_name,
                "folder": gen["folder"] or folder,
                "tags": sorted(set([*gen["tags"], ext.lstrip("."), "imported"])),
                "callout": gen.get("callout"),
                "body": gen["body"],
                "source": f"doc-{converter}:{filename}",
            }
        )
    else:
        art = store.create_article(
            {
                "title": stem_title,
                "project": project_name,
                "folder": folder,
                "tags": [ext.lstrip(".") or "doc", "imported"],
                "body": extracted_md or f"Imported `{filename}`.",
                "source": f"doc-{converter}:{filename}",
                "source_detail": f"Converted {filename} via {converter}",
            }
        )
    return {"article": art, "converter": converter}


def _index_existing_project_sources(store: KnowledgeBaseStore, project_name: str) -> Dict[str, List[Dict[str, Any]]]:
    """Map source_path -> matching KB articles for idempotent project synchronization."""
    p_slug = slugify(project_name)
    by_source: Dict[str, List[Dict[str, Any]]] = {}
    for art in store.list_articles(project_slug=p_slug):
        sp = (art.get("source_path") or "").strip()
        if not sp:
            src = art.get("source") or ""
            for prefix in ("import:", "sync:", "sync-ai:", "openapi:", "openapi-ai:"):
                if src.startswith(prefix):
                    sp = src[len(prefix) :].strip()
                    break
        if sp:
            by_source.setdefault(sp.replace("\\", "/"), []).append(art)
    return by_source


def _extract_repo_signals(root: Path, store: Optional[KnowledgeBaseStore] = None) -> Dict[str, Any]:
    """Extract factual manifests, code modules, API/CLI endpoints, env vars, and ops files from a repo."""
    manifests: List[str] = []
    deps: List[str] = []
    scripts: Dict[str, str] = {}
    description = ""

    pkg_path = root / "package.json"
    if pkg_path.is_file():
        manifests.append("package.json")
        try:
            pkg = json.loads(pkg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(pkg, dict):
                description = str(pkg.get("description") or "")
                for k, v in (pkg.get("scripts") or {}).items():
                    scripts[f"npm run {k}"] = str(v)
                deps.extend(list((pkg.get("dependencies") or {}).keys())[:25])
                deps.extend(list((pkg.get("devDependencies") or {}).keys())[:15])
        except (OSError, json.JSONDecodeError):
            pass

    pyproj = root / "pyproject.toml"
    if pyproj.is_file():
        manifests.append("pyproject.toml")
        try:
            txt = pyproj.read_text(encoding="utf-8", errors="replace")
            m_desc = re.search(r'^\s*description\s*=\s*["\']([^"\']+)["\']', txt, re.M)
            if m_desc and not description:
                description = m_desc.group(1)
            for m_scr in re.finditer(r'^\s*([a-zA-Z0-9_-]+)\s*=\s*["\']([^"\']+:[^"\']+)["\']', txt, re.M):
                scripts[m_scr.group(1)] = m_scr.group(2)
        except OSError:
            pass

    req_txt = root / "requirements.txt"
    if req_txt.is_file():
        manifests.append("requirements.txt")
        try:
            for ln in req_txt.read_text(encoding="utf-8", errors="replace").splitlines()[:30]:
                ln = ln.strip()
                if ln and not ln.startswith("#"):
                    deps.append(re.split(r"[=<>!~]", ln, maxsplit=1)[0].strip())
        except OSError:
            pass

    for mf in ("go.mod", "Cargo.toml", "pom.xml", "build.gradle", "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "Makefile"):
        if (root / mf).is_file():
            manifests.append(mf)

    workflows: List[str] = []
    wf_dir = root / ".github" / "workflows"
    if wf_dir.is_dir():
        workflows = sorted(f.name for f in wf_dir.iterdir() if f.is_file() and f.suffix.lower() in (".yml", ".yaml"))

    env_vars: List[str] = []
    for env_name in (".env.example", ".env.sample", ".env.template"):
        ep = root / env_name
        if ep.is_file():
            manifests.append(env_name)
            try:
                for ln in ep.read_text(encoding="utf-8", errors="replace").splitlines():
                    ln = ln.strip()
                    if ln and not ln.startswith("#") and "=" in ln:
                        env_vars.append(ln.split("=", 1)[0].strip())
            except OSError:
                pass

    routes: List[str] = []
    cli_cmds: List[str] = []
    code_files: List[str] = []
    test_files: List[str] = []
    languages: Dict[str, int] = {}

    route_patterns = [
        re.compile(r'@\w+\.(get|post|put|patch|delete)\(\s*["\']([^"\']+)["\']', re.I),
        re.compile(r'\b(?:app|router)\.(get|post|put|patch|delete)\(\s*["\']([^"\']+)["\']', re.I),
        re.compile(r'path\s*==\s*["\'](/api/[^"\']+)["\']'),
        re.compile(r'HandleFunc\(\s*["\']([^"\']+)["\']'),
    ]
    env_pat = re.compile(r'(?:os\.environ(?:\.get)?\(|os\.getenv\(|process\.env\.)["\']?([A-Z][A-Z0-9_]{2,})')
    cli_pat = re.compile(r'add_parser\(\s*["\']([a-zA-Z0-9_-]+)["\']')

    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d for d in dirs if d not in IGNORED_DIRS and not d.startswith(".") and not (Path(current) / d / ".devkb").is_dir()
        )
        for fname in sorted(files):
            fpath = Path(current) / fname
            ext = fpath.suffix.lower()
            if ext not in CODE_EXTENSIONS and ext not in (".sql", ".sh"):
                continue
            rel = str(fpath.relative_to(root)).replace("\\", "/")
            if "test" in rel.lower() or rel.startswith("tests/"):
                test_files.append(rel)
            else:
                code_files.append(rel)
            languages[ext.lstrip(".")] = languages.get(ext.lstrip("."), 0) + 1
            if len(code_files) + len(test_files) > 120:
                continue
            try:
                if fpath.stat().st_size > 200_000:
                    continue
                txt = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for pat in route_patterns:
                for m in pat.finditer(txt):
                    if m.lastindex == 2:
                        routes.append(f"{m.group(1).upper()} {m.group(2)} (`{rel}`)")
                    else:
                        routes.append(f"{m.group(1)} (`{rel}`)")
            for m in env_pat.finditer(txt):
                env_vars.append(m.group(1))
            for m in cli_pat.finditer(txt):
                cli_cmds.append(m.group(1))

    code_graph = {"source": "ast-scanner", "nodes": [], "edges": []}
    if store is not None:
        try:
            code_graph = store.build_code_graph(root)
        except Exception:
            pass

    return {
        "description": description,
        "manifests": manifests,
        "dependencies": sorted(set(deps))[:30],
        "scripts": scripts,
        "workflows": workflows,
        "env_vars": sorted(set(env_vars))[:30],
        "routes": list(dict.fromkeys(routes))[:30],
        "cli_commands": list(dict.fromkeys(cli_cmds))[:25],
        "code_files": code_files[:60],
        "test_files": test_files[:30],
        "languages": languages,
        "code_graph": code_graph,
    }


def _build_missing_doc_markdown(doc_type: str, project_name: str, signals: Dict[str, Any]) -> Dict[str, Any]:
    """Build grounded deterministic Markdown when a project lacks core documentation."""
    langs = ", ".join(f"`.{k}` ({v})" for k, v in sorted(signals["languages"].items(), key=lambda x: -x[1])[:6]) or "none detected"
    manifests = ", ".join(f"`{m}`" for m in signals["manifests"]) or "none detected"
    modules = [n for n in (signals.get("code_graph") or {}).get("nodes", []) if n.get("kind") == "module" or n.get("type") == "code"][:20]
    edges = (signals.get("code_graph") or {}).get("edges", [])[:25]

    if doc_type == "onboarding":
        title = f"{project_name} — Onboarding & Developer Setup"
        lines = [
            f"## Project Overview\n\n{signals['description'] or f'Developer onboarding guide generated from the `{project_name}` codebase.'}\n",
            f"- **Detected Manifests:** {manifests}",
            f"- **Languages:** {langs}",
            f"- **Source Files Scanned:** {len(signals['code_files'])} | **Test Files:** {len(signals['test_files'])}\n",
            "## Dependencies & Stack\n",
            (", ".join(f"`{d}`" for d in signals["dependencies"]) if signals["dependencies"] else "- Uses standard library / local modules.") + "\n",
            "## Scripts & Running Locally\n",
        ]
        if signals["scripts"]:
            for cmd, target in list(signals["scripts"].items())[:12]:
                lines.append(f"- `{cmd}` → `{target}`")
        else:
            lines.append("- Inspect project entrypoints: " + (", ".join(f"`{f}`" for f in signals["code_files"][:6]) or "`main`"))
        if signals["test_files"]:
            lines.append("\n## Tests\n")
            for tf in signals["test_files"][:10]:
                lines.append(f"- `{tf}`")
        if signals["env_vars"]:
            lines.append("\n## Environment Variables\n")
            for ev in signals["env_vars"][:15]:
                lines.append(f"- `{ev}`")
        return {
            "title": title,
            "folder": "Getting Started",
            "tags": ["onboarding", "setup", "auto-generated"],
            "callout": {"type": "info", "text": "Auto-generated from codebase manifests and AST scan. Review & refine as needed."},
            "body": "\n".join(lines).strip() + "\n",
        }

    if doc_type == "ard":
        title = f"{project_name} — Architecture Requirements (ARD)"
        lines = [
            "## System Context & Goals\n",
            f"{signals['description'] or f'High-level architecture extracted from `{project_name}` source modules and dependency edges.'}\n",
            "## High-Level Module Graph\n",
        ]
        if modules:
            lines.append("```mermaid\nflowchart LR")
            shown_edges = [e for e in edges if e.get("type") in ("imports", "calls")][:14]
            if shown_edges:
                id_map = {n["id"]: re.sub(r"[^a-zA-Z0-9_]", "_", n["label"]) for n in modules}
                for e in shown_edges:
                    s_lbl = e["source"].replace("code:", "")
                    t_lbl = e["target"].replace("code:", "")
                    s_id = id_map.get(e["source"], re.sub(r"[^a-zA-Z0-9_]", "_", s_lbl))
                    t_id = id_map.get(e["target"], re.sub(r"[^a-zA-Z0-9_]", "_", t_lbl))
                    lines.append(f'  {s_id}["{s_lbl}"] --> {t_id}["{t_lbl}"]')
            else:
                for n in modules[:10]:
                    nid = re.sub(r"[^a-zA-Z0-9_]", "_", n["label"])
                    lines.append(f'  {nid}["{n["label"]}"]')
            lines.append("```\n")
        lines.append("## Components & Key Symbols\n")
        lines.append("| Module | Detected Symbols / Exports |")
        lines.append("| --- | --- |")
        for n in modules[:15]:
            syms = ", ".join(f"`{s}`" for s in (n.get("symbols") or [])[:6]) or "—"
            lines.append(f"| `{n.get('file') or n['label']}` | {syms} |")
        if not modules:
            for cf in signals["code_files"][:12]:
                lines.append(f"| `{cf}` | — |")
        lines.append("\n## Trade-offs & Verification Notes\n\n- Verify component boundaries, persistence guarantees, and scaling limits with the owning team.\n")
        return {
            "title": title,
            "folder": "Architecture / ARD & Design",
            "tags": ["ard", "architecture", "auto-generated"],
            "callout": {"type": "info", "text": "Auto-generated ARD from codebase AST & dependency graph. Review architectural constraints."},
            "body": "\n".join(lines).strip() + "\n",
        }

    if doc_type == "api":
        title = f"{project_name} — API & CLI Reference"
        lines = ["## Detected Endpoints & Commands\n"]
        if signals["routes"]:
            lines.append("### HTTP / API Routes\n")
            for r in signals["routes"]:
                lines.append(f"- `{r}`")
            lines.append("")
        if signals["cli_commands"]:
            lines.append("### CLI Subcommands\n")
            for c in signals["cli_commands"]:
                lines.append(f"- `{c}`")
            lines.append("")
        if not signals["routes"] and not signals["cli_commands"]:
            lines.append("- No explicit HTTP routes or CLI subcommands were matched; inspect exported module functions directly.\n")
        lines.append("## Authentication & Error Handling\n\n- Document required headers/tokens and status codes for each interface.\n")
        return {
            "title": title,
            "folder": "API Reference",
            "tags": ["api", "reference", "auto-generated"],
            "callout": {"type": "info", "text": "Auto-generated API/CLI surface inventory from source files."},
            "body": "\n".join(lines).strip() + "\n",
        }

    if doc_type == "runbook":
        title = f"{project_name} — Operations & Runbook"
        lines = [
            "## Runtime & Deployment Artifacts\n",
            f"- **Manifests / Containers:** {manifests}",
            f"- **CI Workflows:** {', '.join(f'`{w}`' for w in signals['workflows']) or 'none detected'}\n",
            "## Environment Configuration\n",
        ]
        if signals["env_vars"]:
            lines.append("| Variable | Purpose / Default |\n| --- | --- |")
            for ev in signals["env_vars"][:20]:
                lines.append(f"| `{ev}` | *(document required value)* |")
        else:
            lines.append("- No explicit `ENV` keys detected in `.env.example` or source.")
        lines.append("\n## Incident Triage Checklist\n\n1. Check service logs and health endpoints.\n2. Verify environment variables and external service connectivity.\n3. Run test suite before rolling back or hotfixing.\n")
        return {
            "title": title,
            "folder": "Operations / Runbooks",
            "tags": ["runbook", "operations", "auto-generated"],
            "callout": {"type": "info", "text": "Auto-generated operational runbook from Docker/CI/env signals."},
            "body": "\n".join(lines).strip() + "\n",
        }

    # PRD (Draft / Review Needed)
    title = f"{project_name} — Product Requirements (PRD Draft)"
    lines = [
        "## Problem Statement & Observed Scope\n",
        f"{signals['description'] or f'Reverse-engineered product specification draft derived from `{project_name}` routes, CLI commands, and modules.'}\n",
        "## Observed Capabilities\n",
    ]
    for r in signals["routes"][:10]:
        lines.append(f"- API endpoint: `{r}`")
    for c in signals["cli_commands"][:10]:
        lines.append(f"- CLI capability: `{c}`")
    if not signals["routes"] and not signals["cli_commands"]:
        for f in signals["code_files"][:8]:
            lines.append(f"- Module `{f}`")
    lines.append("\n## Open Questions & Non-Functional Requirements\n\n- Confirm target user personas, SLAs, and product success metrics with stakeholders.\n")
    return {
        "title": title,
        "folder": "Product / PRD",
        "tags": ["prd", "draft", "auto-generated"],
        "callout": {"type": "warning", "text": "[REVIEW NEEDED] Reverse-engineered PRD draft from code — validate business goals with product owners."},
        "body": "\n".join(lines).strip() + "\n",
    }


def _detect_missing_docs(
    root: Path,
    discovered: List[Dict[str, Any]],
    store: Optional[KnowledgeBaseStore],
    project_name: str,
    signals: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Identify missing core documentation categories (Onboarding, ARD, API, Runbook, PRD) with code evidence."""
    has_code = bool(signals["code_files"] or signals["manifests"] or signals["test_files"])
    if not has_code:
        return []

    found_types = {d["doc_type"] for d in discovered}
    existing_kb_types = set()
    existing_gen_map: Dict[str, Dict[str, Any]] = {}
    if store is not None:
        p_slug = slugify(project_name)
        for art in store.list_articles(project_slug=p_slug):
            sp = art.get("source_path") or ""
            dt = (art.get("doc_type") or "").lower()
            if sp == "__devkb_project_map__":
                continue
            if sp.startswith("__generated__:"):
                gen_key = sp.split(":", 1)[1].strip()
                existing_gen_map[gen_key] = art
                existing_kb_types.add(gen_key)
            elif dt:
                existing_kb_types.add(dt)

    present = found_types | existing_kb_types
    gaps: List[Dict[str, Any]] = []

    candidates = [
        {
            "doc_type": "onboarding",
            "doc_type_label": "Onboarding",
            "target_repo_file": "README.md",
            "suggested_folder": "Getting Started",
            "suggested_template": "onboarding",
            "recommended": True,
            "condition": "onboarding" not in present,
            "reason": f"No README/Onboarding doc found ({len(signals['code_files'])} code files, manifests: {', '.join(signals['manifests'][:3]) or 'none'})",
        },
        {
            "doc_type": "ard",
            "doc_type_label": "ARD",
            "target_repo_file": "ARD.md",
            "suggested_folder": "Architecture / ARD & Design",
            "suggested_template": "ard",
            "recommended": True,
            "condition": "ard" not in present and "code_graph" not in present,
            "reason": f"No ARD/Architecture doc found ({len((signals.get('code_graph') or {}).get('nodes', []))} AST/Graph nodes detected)",
        },
        {
            "doc_type": "api",
            "doc_type_label": "API",
            "target_repo_file": "API.md",
            "suggested_folder": "API Reference",
            "suggested_template": "api-reference",
            "recommended": bool(signals["routes"] or signals["cli_commands"]),
            "condition": ("api" not in present and "spec" not in present) and (bool(signals["routes"] or signals["cli_commands"]) or not discovered),
            "reason": (
                f"Detected {len(signals['routes'])} route(s) & {len(signals['cli_commands'])} CLI command(s) without API.md"
                if (signals["routes"] or signals["cli_commands"])
                else "No API/Interface reference found"
            ),
        },
        {
            "doc_type": "runbook",
            "doc_type_label": "Runbook",
            "target_repo_file": "RUNBOOK.md",
            "suggested_folder": "Operations / Runbooks",
            "suggested_template": "troubleshooting",
            "recommended": bool(signals["env_vars"] or signals["workflows"] or any(m in signals["manifests"] for m in ("Dockerfile", "docker-compose.yml", "docker-compose.yaml", "Makefile"))),
            "condition": "runbook" not in present,
            "reason": (
                f"Detected runtime signals ({len(signals['env_vars'])} env var(s), {len(signals['workflows'])} workflow(s)) without Runbook"
                if (signals["env_vars"] or signals["workflows"])
                else "No operational Runbook found"
            ),
        },
        {
            "doc_type": "prd",
            "doc_type_label": "PRD",
            "target_repo_file": "PRD.md",
            "suggested_folder": "Product / PRD",
            "suggested_template": "prd",
            "recommended": False,
            "condition": "prd" not in present,
            "reason": "No PRD found — can reverse-engineer a [REVIEW NEEDED] draft from routes & features",
        },
    ]

    for c in candidates:
        if not c.pop("condition"):
            continue
        if (root / c["target_repo_file"]).exists():
            continue
        c["existing_article_id"] = existing_gen_map.get(c["doc_type"], {}).get("id")
        gaps.append(c)
    return gaps


def scan_project_docs(
    target_dir: str | Path,
    store: Optional[KnowledgeBaseStore] = None,
    project_name: str = "",
    max_files: int = 120,
) -> Dict[str, Any]:
    """Discover all engineering documentation in a project (PRD, ARD, ADR, API, Runbooks, OpenAPI, Notebooks, Graphify)."""
    root = Path(target_dir).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {root}")

    resolved_project = project_name.strip() or root.name.replace("-", " ").replace("_", " ").title()
    existing_map = _index_existing_project_sources(store, resolved_project) if store else {}
    store_root = store.root.resolve() if store else None

    discovered: List[Dict[str, Any]] = []
    for current, dirs, files in os.walk(root):
        cur_path = Path(current).resolve()
        is_kb_dir = (cur_path / ".devkb").is_dir() or (store_root is not None and cur_path == store_root)
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in IGNORED_DIRS
            and (not d.startswith(".") or d == "graphify-out")
            and not (is_kb_dir and d == "projects")
            and not (Path(current) / d / ".devkb").is_dir()
            and not (store_root and (Path(current) / d).resolve() == store_root)
        )
        for fname in sorted(files):
            fpath = Path(current) / fname
            ext = fpath.suffix.lower()
            is_spec_candidate = ext in SPEC_EXTENSIONS and any(k in fname.lower() for k in ("openapi", "swagger"))
            is_graphify = fname == "graph.json" and fpath.parent.name == "graphify-out"
            is_nb = ext == ".ipynb"
            is_doc = ext in DOC_EXTENSIONS
            if not (is_doc or is_nb or is_spec_candidate or is_graphify):
                if ext in SPEC_EXTENSIONS:
                    # Peek small JSON/YAML files for OpenAPI header
                    try:
                        if fpath.stat().st_size <= 256_000:
                            peek = fpath.read_text(encoding="utf-8", errors="replace")[:1500]
                            is_spec_candidate = _is_openapi_content(fname.lower(), peek)
                    except OSError:
                        pass
                if not is_spec_candidate:
                    continue

            try:
                size = fpath.stat().st_size
                if size > 1_000_000:
                    continue
                content = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            rel_str = str(fpath.relative_to(root)).replace("\\", "/")
            cls = classify_project_doc(rel_str, content)
            src_hash = _file_hash(content)

            title_hint = fpath.stem.replace("-", " ").replace("_", " ").title()
            if cls["doc_type"] == "code_graph":
                title_hint = f"{resolved_project} — Codebase Architecture Graph"
            elif cls["doc_type"] == "spec":
                title_hint = f"{resolved_project} — OpenAPI Specification ({fname})"
            else:
                for line in content.splitlines()[:20]:
                    if line.startswith("# "):
                        title_hint = line[2:].strip()
                        break

            matched = existing_map.get(rel_str, [])
            sync_status = "new"
            existing_id = None
            if matched:
                existing_id = matched[0]["id"]
                if any(m.get("source_hash") == src_hash for m in matched):
                    sync_status = "unchanged"
                else:
                    sync_status = "updated"

            discovered.append(
                {
                    "path": str(fpath),
                    "rel_path": rel_str,
                    "folder": str(Path(rel_str).parent) if str(Path(rel_str).parent) != "." else "",
                    "name": fname,
                    "extension": ext,
                    "size": size,
                    "title_hint": title_hint,
                    "preview": content[:300],
                    "source_hash": src_hash,
                    "sync_status": sync_status,
                    "existing_article_id": existing_id,
                    **cls,
                }
            )
            if len(discovered) >= max_files:
                break
        if len(discovered) >= max_files:
            break

    discovered.sort(key=lambda d: (d.get("priority", 9), d["rel_path"]))
    counts_by_type: Dict[str, int] = {}
    sync_summary = {"new": 0, "updated": 0, "unchanged": 0}
    for d in discovered:
        counts_by_type[d["doc_type_label"]] = counts_by_type.get(d["doc_type_label"], 0) + 1
        sync_summary[d["sync_status"]] = sync_summary.get(d["sync_status"], 0) + 1

    signals = _extract_repo_signals(root, store=store)
    missing_docs = _detect_missing_docs(root, discovered, store, resolved_project, signals)

    return {
        "directory": str(root),
        "project_suggestion": resolved_project,
        "files": discovered,
        "counts_by_type": counts_by_type,
        "sync_summary": sync_summary,
        "missing_docs": missing_docs,
        "code_signals": {
            "code_files_count": len(signals["code_files"]),
            "test_files_count": len(signals["test_files"]),
            "routes_count": len(signals["routes"]),
            "cli_commands_count": len(signals["cli_commands"]),
            "env_vars_count": len(signals["env_vars"]),
            "manifests": signals["manifests"],
            "languages": signals["languages"],
        },
    }


def discover_workspace_projects(workspace_dir: str | Path, max_projects: int = 25) -> List[Dict[str, Any]]:
    """Scan a parent workspace directory to locate individual codebases/projects containing documentation or code."""
    root = Path(workspace_dir).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {root}")

    candidates: List[Dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name in IGNORED_DIRS or entry.name.startswith("."):
            continue
        # Skip pure DevKB storage dirs
        if (entry / ".devkb").is_dir() and not (entry / "devkb").is_dir() and not (entry / "package.json").is_file():
            continue
        markers = [m for m in sorted(PROJECT_MARKERS) if (entry / m).exists()]
        has_code_dir = any((entry / d).is_dir() for d in ("src", "app", "lib", "pkg", "cmd", "tests"))
        if not markers and not has_code_dir:
            continue
        scan = scan_project_docs(entry, max_files=60)
        if not scan["files"] and not scan["missing_docs"]:
            continue
        candidates.append(
            {
                "name": entry.name.replace("-", " ").replace("_", " ").title(),
                "dir_name": entry.name,
                "path": str(entry),
                "markers": markers[:6],
                "doc_count": len(scan["files"]),
                "missing_count": len(scan["missing_docs"]),
                "counts_by_type": scan["counts_by_type"],
            }
        )
        if len(candidates) >= max_projects:
            break
    return candidates


def _upsert_project_doc_map(
    store: KnowledgeBaseStore,
    project_name: str,
    root: Path,
) -> Optional[Dict[str, Any]]:
    """Create or update a Project Documentation Map article linking categorized docs with [[ID]] wiki-links."""
    p_slug = slugify(project_name)
    all_articles = [
        a for a in store.list_articles(project_slug=p_slug) if a.get("source_path") != "__devkb_project_map__"
    ]
    if len(all_articles) < 2:
        return None

    groups: Dict[str, List[Dict[str, Any]]] = {}
    for a in all_articles:
        dt = (a.get("doc_type") or "").lower()
        label = {
            "prd": "Product Requirements (PRD)",
            "ard": "Architecture & Design (ARD)",
            "adr": "Architecture Decisions (ADR)",
            "code_graph": "Codebase Graph",
            "spec": "OpenAPI Specifications",
            "api": "API Reference",
            "runbook": "Operations & Runbooks",
            "onboarding": "Getting Started & Onboarding",
            "changelog": "Releases & Changelog",
            "faq": "Guides & FAQ",
            "notebook": "Data & Notebooks",
        }.get(dt, a.get("folder") or "Project Documentation")
        groups.setdefault(label, []).append(a)

    lines = [
        f"> [!INFO]\n> Auto-adapted Knowledge Base index for project `{root.name}`. Links automatically update the Knowledge Graph & backlinks.\n",
        f"## {project_name} Documentation Map\n",
    ]
    for section, items in groups.items():
        lines.append(f"### {section}\n")
        for item in sorted(items, key=lambda x: x["title"].lower()):
            sp = f" — `{item['source_path']}`" if item.get("source_path") else ""
            lines.append(f"- [[{item['id']}|{item['title']}]]{sp}")
        lines.append("")

    body = "\n".join(lines).strip() + "\n"
    existing_map = next(
        (a for a in store.list_articles(project_slug=p_slug) if a.get("source_path") == "__devkb_project_map__"),
        None,
    )
    title = f"{project_name} — Project Documentation Map"
    if existing_map:
        if existing_map.get("body", "").strip() == body.strip():
            return existing_map
        return store.update_article(
            existing_map["id"],
            {
                "title": title,
                "folder": "Getting Started",
                "tags": ["index", "overview", "auto-adapted"],
                "body": body,
                "source": "sync:project-map",
            },
        )
    return store.create_article(
        {
            "title": title,
            "project": project_name,
            "folder": "Getting Started",
            "tags": ["index", "overview", "auto-adapted"],
            "body": body,
            "source": "sync:project-map",
            "doc_type": "onboarding",
            "source_path": "__devkb_project_map__",
            "order": 1,
        }
    )


def sync_project_docs(
    store: KnowledgeBaseStore,
    target_dir: str | Path,
    project_name: str = "",
    use_ai: bool = False,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    selected_paths: Optional[List[str]] = None,
    dry_run: bool = False,
    create_index: bool = True,
    include_openapi: bool = True,
    bootstrap_missing: Optional[bool] = None,
    selected_missing: Optional[List[str]] = None,
    write_repo_docs: bool = False,
) -> Dict[str, Any]:
    """Scan a project for PRD, ARD, ADR, API.md, Runbooks, OpenAPI & notebooks and bootstrap missing docs when absent."""
    scan = scan_project_docs(target_dir, store=store, project_name=project_name)
    root = Path(scan["directory"])
    resolved_project = scan["project_suggestion"]
    files = scan["files"]

    if selected_paths:
        selected_set = {str(Path(p).resolve()) if Path(p).is_absolute() else p.replace("\\", "/") for p in selected_paths}
        files = [f for f in files if f["path"] in selected_set or f["rel_path"] in selected_set]

    # Auto-enable missing-doc bootstrapping when the repo has no docs at all (unless explicitly disabled)
    should_bootstrap = bootstrap_missing if bootstrap_missing is not None else (len(scan["files"]) == 0)
    missing_list = scan.get("missing_docs") or []
    if selected_missing is not None:
        sel_m = {m.lower().strip() for m in selected_missing}
        missing_to_create = [m for m in missing_list if m["doc_type"] in sel_m]
    else:
        missing_to_create = [m for m in missing_list if m.get("recommended")]

    created: List[Dict[str, Any]] = []
    updated: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    bootstrapped: List[Dict[str, Any]] = []
    repo_files_written: List[str] = []
    plan: List[Dict[str, Any]] = []

    for item in files:
        action = "create" if item["sync_status"] == "new" else "update" if item["sync_status"] == "updated" else "skip"
        plan_entry = {
            "rel_path": item["rel_path"],
            "doc_type": item["doc_type"],
            "doc_type_label": item["doc_type_label"],
            "folder": item["suggested_folder"],
            "template": item["suggested_template"],
            "action": action,
            "existing_article_id": item.get("existing_article_id"),
        }
        plan.append(plan_entry)
        if dry_run or action == "skip":
            if action == "skip":
                skipped.append(plan_entry)
            continue

        fpath = Path(item["path"])
        rel_path = item["rel_path"]
        src_hash = item["source_hash"]
        doc_type = item["doc_type"]
        folder = item["suggested_folder"]
        tags = list(dict.fromkeys([*item["suggested_tags"], "auto-adapted"]))

        if doc_type == "spec" and include_openapi:
            spec_arts = import_openapi_spec(
                store=store,
                spec_source=str(fpath),
                project_name=resolved_project,
                base_folder=folder,
                use_ai=use_ai,
                provider=provider,
                model=model,
            )
            for s_art in spec_arts:
                upd = store.update_article(
                    s_art["id"],
                    {"doc_type": "spec", "source_path": rel_path, "source_hash": src_hash},
                )
                created.append(upd or s_art)
            continue

        if doc_type == "code_graph" and fpath.suffix.lower() == ".json":
            gf = import_graphify_to_kb(
                store=store,
                target_path=fpath,
                project_name=resolved_project,
                folder=folder,
                use_ai=use_ai,
                provider=provider,
                model=model,
            )
            upd = store.update_article(
                gf["article"]["id"],
                {"doc_type": "code_graph", "source_path": rel_path, "source_hash": src_hash},
            )
            created.append(upd or gf["article"])
            continue

        if doc_type == "notebook":
            rich = import_rich_document(
                store=store,
                filename=item["name"],
                file_path=fpath,
                project_name=resolved_project,
                folder=folder,
                use_ai=use_ai,
                provider=provider,
                model=model,
            )
            art_nb = rich["article"]
            if item["existing_article_id"] and item["existing_article_id"] != art_nb["id"]:
                updated_nb = store.update_article(
                    item["existing_article_id"],
                    {
                        "title": art_nb["title"],
                        "folder": folder,
                        "tags": tags,
                        "body": art_nb["body"],
                        "doc_type": "notebook",
                        "source": f"sync:{rel_path}",
                        "source_path": rel_path,
                        "source_hash": src_hash,
                    },
                )
                store.delete_article(art_nb["id"])
                if updated_nb:
                    updated.append(updated_nb)
            else:
                upd = store.update_article(
                    art_nb["id"],
                    {"doc_type": "notebook", "source_path": rel_path, "source_hash": src_hash},
                )
                created.append(upd or art_nb)
            continue

        # Standard Markdown / Text / RST documentation (PRD, ARD, ADR, API.md, Runbook, Onboarding, etc.)
        content = fpath.read_text(encoding="utf-8", errors="replace")
        if use_ai:
            gen = generate_kb_entry(
                store=store,
                description=f"Adapt `{rel_path}` ({item['doc_type_label']}) into a structured {item['doc_type_label']} Knowledge Base article for project `{resolved_project}`.",
                source_markdown=content,
                source_name=rel_path,
                template=item["suggested_template"],
                folder=folder,
                provider=provider,
                model=model,
                api_key=api_key,
            )
            title = gen["title"]
            body = gen["body"]
            tags = list(dict.fromkeys([*tags, *gen["tags"]]))
            folder = gen["folder"] or folder
            callout = gen.get("callout")
            src_label = f"sync-ai:{rel_path}"
        else:
            lines = content.splitlines()
            title = item["title_hint"]
            body = content
            if lines and lines[0].startswith("# "):
                title = lines[0][2:].strip() or title
                body = "\n".join(lines[1:]).lstrip("\n")
            callout = None
            src_label = f"sync:{rel_path}"

        if action == "update" and item.get("existing_article_id"):
            art = store.update_article(
                item["existing_article_id"],
                {
                    "title": title,
                    "folder": folder,
                    "tags": tags,
                    "callout": callout,
                    "body": body or f"Synced from `{rel_path}`.",
                    "source": src_label,
                    "doc_type": doc_type,
                    "source_path": rel_path,
                    "source_hash": src_hash,
                },
            )
            if art:
                updated.append(art)
        else:
            art = store.create_article(
                {
                    "title": title,
                    "project": resolved_project,
                    "folder": folder,
                    "tags": tags,
                    "callout": callout,
                    "body": body or f"Synced from `{rel_path}`.",
                    "source": src_label,
                    "source_detail": f"Auto-adapted {item['doc_type_label']} from {rel_path}",
                    "doc_type": doc_type,
                    "source_path": rel_path,
                    "source_hash": src_hash,
                }
            )
            created.append(art)

    if should_bootstrap and missing_to_create:
        for gap in missing_to_create:
            plan.append(
                {
                    "rel_path": gap["target_repo_file"],
                    "doc_type": gap["doc_type"],
                    "doc_type_label": gap["doc_type_label"],
                    "folder": gap["suggested_folder"],
                    "template": gap["suggested_template"],
                    "action": "bootstrap",
                    "existing_article_id": gap.get("existing_article_id"),
                }
            )
        if not dry_run:
            signals = _extract_repo_signals(root, store=store)
            for gap in missing_to_create:
                if gap.get("existing_article_id"):
                    continue
                dt = gap["doc_type"]
                det = _build_missing_doc_markdown(dt, resolved_project, signals)
                title = det["title"]
                folder = det["folder"]
                tags = det["tags"]
                callout = det.get("callout")
                body = det["body"]
                src_label = f"bootstrap:{dt}"

                if use_ai:
                    try:
                        gen = generate_kb_entry(
                            store=store,
                            description=f"Create a `{gap['doc_type_label']}` document for project `{resolved_project}` based strictly on the extracted codebase signals.",
                            source_markdown=f"# {title}\n\n{body}",
                            source_name=gap["target_repo_file"],
                            template=gap["suggested_template"],
                            folder=folder,
                            provider=provider,
                            model=model,
                            api_key=api_key,
                        )
                        title = gen["title"]
                        body = gen["body"]
                        tags = list(dict.fromkeys([*tags, *gen["tags"]]))
                        folder = gen["folder"] or folder
                        callout = gen.get("callout") or callout
                        src_label = f"bootstrap-ai:{dt}"
                    except AIProviderError:
                        pass

                source_path = f"__generated__:{dt}"
                source_hash = _file_hash(body)
                if write_repo_docs:
                    repo_target = root / gap["target_repo_file"]
                    if not repo_target.exists():
                        repo_target.write_text(f"# {title}\n\n{body}", encoding="utf-8")
                        repo_files_written.append(gap["target_repo_file"])
                        source_path = gap["target_repo_file"]
                        source_hash = _file_hash(repo_target.read_text(encoding="utf-8"))

                art = store.create_article(
                    {
                        "title": title,
                        "project": resolved_project,
                        "folder": folder,
                        "tags": tags,
                        "callout": callout,
                        "body": body,
                        "source": src_label,
                        "source_detail": f"Auto-bootstrapped missing {gap['doc_type_label']} from codebase analysis",
                        "doc_type": dt,
                        "source_path": source_path,
                        "source_hash": source_hash,
                    }
                )
                bootstrapped.append(art)
                created.append(art)

    index_article = _upsert_project_doc_map(store, resolved_project, root) if (not dry_run and create_index) else None
    return {
        "project": resolved_project,
        "directory": str(root),
        "dry_run": dry_run,
        "counts_by_type": scan["counts_by_type"],
        "missing_docs": missing_list,
        "plan": plan,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "bootstrapped": bootstrapped,
        "repo_files_written": repo_files_written,
        "index_article": index_article,
    }


def sync_workspace_projects(
    store: KnowledgeBaseStore,
    workspace_dir: str | Path,
    use_ai: bool = False,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    dry_run: bool = False,
    bootstrap_missing: Optional[bool] = None,
    write_repo_docs: bool = False,
) -> Dict[str, Any]:
    """Scan all projects inside a workspace directory and auto-adapt each into its own KB Project Space."""
    projects = discover_workspace_projects(workspace_dir)
    results = []
    for proj in projects:
        results.append(
            sync_project_docs(
                store=store,
                target_dir=proj["path"],
                project_name=proj["name"],
                use_ai=use_ai,
                provider=provider,
                model=model,
                dry_run=dry_run,
                bootstrap_missing=bootstrap_missing,
                write_repo_docs=write_repo_docs,
            )
        )
    return {
        "workspace": str(Path(workspace_dir).expanduser().resolve()),
        "projects_synced": len(results),
        "total_created": sum(len(r["created"]) for r in results),
        "total_updated": sum(len(r["updated"]) for r in results),
        "total_skipped": sum(len(r["skipped"]) for r in results),
        "total_bootstrapped": sum(len(r["bootstrapped"]) for r in results),
        "results": results,
    }
