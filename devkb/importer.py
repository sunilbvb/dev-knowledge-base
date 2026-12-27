"""Project & Markdown directory scanner and importer for DevKB."""

from __future__ import annotations

import base64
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
from devkb.store import KnowledgeBaseStore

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
            title_hint = fpath.stem.replace("-", " ").replace("_", " ").title()
            for line in content.splitlines()[:15]:
                if line.startswith("# "):
                    title_hint = line[2:].strip()
                    break
            discovered.append(
                {
                    "path": str(fpath),
                    "rel_path": str(rel),
                    "folder": str(rel.parent) if str(rel.parent) != "." else "",
                    "name": fname,
                    "extension": fpath.suffix.lower(),
                    "size": size,
                    "title_hint": title_hint,
                    "preview": content[:300],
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
