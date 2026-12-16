"""Project & Markdown directory scanner and importer for DevKB."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from devkb.ai import generate_kb_entry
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
