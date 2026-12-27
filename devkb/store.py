"""Markdown-backed Knowledge Base storage, tree indexing, attachments, and revision history."""

from __future__ import annotations

import ast
import difflib
import html
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_CONFIG: Dict[str, Any] = {
    "workspace_name": "DevKB Workspace",
    "default_author": "Developer",
    "default_project": "engineering-playbook",
    "kroki_url": os.environ.get("KROKI_URL", "https://kroki.io"),
    "ai": {
        "active_provider": "ollama",
        "ollama": {
            "base_url": os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
            "model": "llama3.2",
        },
        "local_openai": {
            "base_url": os.environ.get("LOCAL_AI_URL", "http://localhost:1234/v1"),
            "model": "local-model",
        },
        "openai": {
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
        },
        "anthropic": {
            "base_url": "https://api.anthropic.com",
            "model": "claude-sonnet-4-20250514",
        },
        "gemini": {
            "base_url": "https://generativelanguage.googleapis.com",
            "model": "gemini-2.5-flash",
        },
        "openrouter": {
            "base_url": "https://openrouter.ai/api/v1",
            "model": "openai/gpt-4o-mini",
        },
    },
}

ENV_KEY_MAP = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "local_openai": "LOCAL_AI_API_KEY",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str, max_len: int = 60) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9\s-]", "", text.strip().lower())
    collapsed = re.sub(r"[\s_-]+", "-", cleaned).strip("-")
    return (collapsed[:max_len] or "untitled").strip("-")


def make_prefix(project_name: str) -> str:
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", project_name.upper()) if w]
    if not words:
        return "KB"
    if len(words) == 1:
        return words[0][:4]
    return "".join(w[0] for w in words[:4])


def _serialize_scalar(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    return json.dumps(str(val), ensure_ascii=False)


def dump_frontmatter(meta: Dict[str, Any], body: str) -> str:
    """Serialize article metadata and markdown body with clean YAML-compatible frontmatter."""
    lines = ["---"]
    ordered_keys = [
        "id",
        "title",
        "project",
        "project_slug",
        "folder",
        "author",
        "updated_by",
        "created_at",
        "updated_at",
        "verified_at",
        "review_days",
        "status",
        "visibility",
        "tags",
        "callout",
        "source",
        "doc_type",
        "source_path",
        "source_hash",
        "order",
    ]
    seen = set()
    for key in ordered_keys + [k for k in meta.keys() if k not in ordered_keys]:
        if key in seen or key not in meta:
            continue
        seen.add(key)
        val = meta[key]
        if val is None or val == "":
            continue
        if isinstance(val, list):
            if not val:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}: {json.dumps(val, ensure_ascii=False)}")
        elif isinstance(val, dict):
            lines.append(f"{key}: {json.dumps(val, ensure_ascii=False)}")
        else:
            lines.append(f"{key}: {_serialize_scalar(val)}")
    lines.append("---")
    lines.append("")
    return "\n".join(lines) + body.lstrip("\n")


def parse_frontmatter(raw: str) -> Tuple[Dict[str, Any], str]:
    """Parse YAML-like frontmatter block into metadata dict and markdown body."""
    if not raw.startswith("---"):
        return {}, raw
    lines = raw.splitlines()
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, raw

    meta: Dict[str, Any] = {}
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, raw_val = stripped.split(":", 1)
        key = key.strip()
        val_str = raw_val.strip()
        if not val_str:
            meta[key] = ""
            continue
        if val_str in ("true", "false"):
            meta[key] = val_str == "true"
            continue
        if re.fullmatch(r"-?\d+", val_str):
            meta[key] = int(val_str)
            continue
        if (val_str.startswith('"') and val_str.endswith('"')) or (
            val_str.startswith("{") or val_str.startswith("[")
        ):
            try:
                meta[key] = json.loads(val_str)
                continue
            except json.JSONDecodeError:
                pass
        if val_str.startswith("'") and val_str.endswith("'"):
            meta[key] = val_str[1:-1]
            continue
        meta[key] = val_str

    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    return meta, body


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def _find_dkl_binary() -> Optional[str]:
    found = shutil.which("dkl")
    if found:
        return found
    for candidate in (
        Path.home() / ".dev-keys-locker" / "bin" / "dkl",
        Path(__file__).resolve().parent.parent.parent / "dev-keys-locker" / "bin" / "dkl",
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _resolve_locker_uri(uri: str) -> str:
    """Resolve `locker://<project>/<env>/<KEY>` via Dev Keys Locker (`dkl`) without persisting secrets."""
    m = re.fullmatch(r"locker://([^/]+)/([^/]+)/([^/]+)", uri.strip())
    if not m:
        return ""
    dkl_bin = _find_dkl_binary()
    if not dkl_bin:
        return ""
    project, env_name, key_name = m.group(1), m.group(2), m.group(3)
    try:
        proc = subprocess.run(
            [dkl_bin, "run", "-p", project, "-e", env_name, "--no-redact", "--skip-schema-check", "--", "python3", "-c", "import os,sys; print(os.environ.get(sys.argv[1], ''), end='')", key_name],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def mask_secret(secret: str) -> str:
    if not secret:
        return ""
    if secret.startswith("locker://"):
        return secret
    if len(secret) <= 8:
        return "•" * len(secret)
    return f"{secret[:4]}{'•' * 8}{secret[-4:]}"


class KnowledgeBaseStore:
    """File-backed Knowledge Base repository using Markdown files, attachments, and JSON activity logs."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.meta_dir = self.root / ".devkb"
        self.config_path = self.meta_dir / "config.json"
        self.secrets_path = self.meta_dir / "secrets.json"
        self.activity_path = self.meta_dir / "activity.json"
        self.fts_db_path = self.meta_dir / "index.db"
        self.projects_dir = self.root / "projects"

    def ensure_initialized(self) -> None:
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        if not self.config_path.exists():
            self._write_json(self.config_path, DEFAULT_CONFIG)
        if not self.activity_path.exists():
            self._write_json(self.activity_path, {"events": [], "comments": {}})

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return default

    @staticmethod
    def _write_json(path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------
    # Configuration & Secrets
    # ------------------------------------------------------------------
    def get_config(self) -> Dict[str, Any]:
        self.ensure_initialized()
        saved = self._read_json(self.config_path, {})
        return _deep_merge(DEFAULT_CONFIG, saved)

    def update_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.get_config()
        merged = _deep_merge(cfg, patch)
        self._write_json(self.config_path, merged)
        return merged

    def get_secrets(self) -> Dict[str, str]:
        self.ensure_initialized()
        return self._read_json(self.secrets_path, {})

    def set_secret(self, provider: str, api_key: Optional[str]) -> None:
        secrets = self.get_secrets()
        if api_key is None or api_key == "":
            secrets.pop(provider, None)
        else:
            secrets[provider] = api_key.strip()
        self._write_json(self.secrets_path, secrets)

    def resolve_api_key(self, provider: str, inline_key: Optional[str] = None) -> str:
        if inline_key and inline_key.strip():
            val = inline_key.strip()
            return _resolve_locker_uri(val) if val.startswith("locker://") else val
        secrets = self.get_secrets()
        if secrets.get(provider):
            val = secrets[provider]
            return _resolve_locker_uri(val) if val.startswith("locker://") else val
        env_name = ENV_KEY_MAP.get(provider)
        if env_name and os.environ.get(env_name):
            val = os.environ[env_name].strip()
            return _resolve_locker_uri(val) if val.startswith("locker://") else val
        return ""

    def get_provider_status(self) -> Dict[str, Any]:
        cfg = self.get_config()
        secrets = self.get_secrets()
        status: Dict[str, Any] = {
            "active_provider": cfg["ai"].get("active_provider", "ollama"),
            "dkl_available": bool(_find_dkl_binary()),
            "kroki_url": cfg.get("kroki_url", "https://kroki.io"),
            "providers": {},
        }
        for name, settings in cfg["ai"].items():
            if not isinstance(settings, dict):
                continue
            env_name = ENV_KEY_MAP.get(name, "")
            saved_key = secrets.get(name, "")
            env_key = os.environ.get(env_name, "") if env_name else ""
            effective_key = saved_key or env_key
            source = "none"
            if saved_key:
                source = "dkl" if saved_key.startswith("locker://") else "saved"
            elif env_key:
                source = "dkl" if env_key.startswith("locker://") else "env"
            status["providers"][name] = {
                **settings,
                "has_key": bool(effective_key),
                "key_source": source,
                "masked_key": mask_secret(effective_key),
            }
        return status

    # ------------------------------------------------------------------
    # Projects / Spaces
    # ------------------------------------------------------------------
    def _project_meta_path(self, project_slug: str) -> Path:
        return self.projects_dir / project_slug / "project.json"

    def list_projects(self) -> List[Dict[str, Any]]:
        self.ensure_initialized()
        projects: List[Dict[str, Any]] = []
        if not self.projects_dir.exists():
            return projects
        for entry in sorted(self.projects_dir.iterdir()):
            if not entry.is_dir():
                continue
            meta = self._read_json(entry / "project.json", {})
            slug = entry.name
            articles_dir = entry / "articles"
            count = len(list(articles_dir.glob("*.md"))) if articles_dir.exists() else 0
            projects.append(
                {
                    "slug": slug,
                    "name": meta.get("name", slug.replace("-", " ").title()),
                    "prefix": meta.get("prefix", make_prefix(slug)),
                    "description": meta.get("description", ""),
                    "article_count": count,
                    "created_at": meta.get("created_at", ""),
                }
            )
        return projects

    def ensure_project(
        self,
        name: str,
        slug: Optional[str] = None,
        prefix: Optional[str] = None,
        description: str = "",
    ) -> Dict[str, Any]:
        self.ensure_initialized()
        proj_slug = slugify(slug or name)
        proj_dir = self.projects_dir / proj_slug
        (proj_dir / "articles").mkdir(parents=True, exist_ok=True)
        (proj_dir / "attachments").mkdir(parents=True, exist_ok=True)
        meta_path = proj_dir / "project.json"
        existing = self._read_json(meta_path, {})
        meta = {
            "slug": proj_slug,
            "name": existing.get("name") or name,
            "prefix": existing.get("prefix") or (prefix or make_prefix(name)),
            "description": existing.get("description") or description,
            "created_at": existing.get("created_at") or utc_now_iso(),
        }
        if not meta_path.exists():
            self._write_json(meta_path, meta)
        return meta

    def create_project(self, name: str, prefix: Optional[str] = None, description: str = "") -> Dict[str, Any]:
        slug = slugify(name)
        proj_dir = self.projects_dir / slug
        if (proj_dir / "project.json").exists():
            return self.ensure_project(name=name, slug=slug, prefix=prefix, description=description)
        (proj_dir / "articles").mkdir(parents=True, exist_ok=True)
        (proj_dir / "attachments").mkdir(parents=True, exist_ok=True)
        meta = {
            "slug": slug,
            "name": name.strip(),
            "prefix": (prefix or make_prefix(name)).upper(),
            "description": description.strip(),
            "created_at": utc_now_iso(),
        }
        self._write_json(proj_dir / "project.json", meta)
        return meta

    # ------------------------------------------------------------------
    # Articles CRUD & Tree
    # ------------------------------------------------------------------
    def _iter_article_files(self, project_slug: Optional[str] = None) -> List[Path]:
        self.ensure_initialized()
        files: List[Path] = []
        if project_slug:
            art_dir = self.projects_dir / project_slug / "articles"
            if art_dir.exists():
                files.extend(sorted(art_dir.glob("*.md")))
            return files
        for proj_dir in sorted(self.projects_dir.iterdir()):
            if not proj_dir.is_dir():
                continue
            art_dir = proj_dir / "articles"
            if art_dir.exists():
                files.extend(sorted(art_dir.glob("*.md")))
        return files

    def _load_article_file(self, path: Path) -> Dict[str, Any]:
        raw = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(raw)
        project_slug = meta.get("project_slug") or path.parent.parent.name
        proj_meta = self._read_json(self._project_meta_path(project_slug), {})
        project_name = meta.get("project") or proj_meta.get("name") or project_slug.replace("-", " ").title()

        article_id = meta.get("id") or path.stem.split("--", 1)[0]
        title = meta.get("title")
        if not title:
            for line in body.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            title = title or path.stem

        stat = path.stat()
        default_ts = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        attachments = self.list_attachments(project_slug, article_id)

        verified_at = str(meta.get("verified_at") or "").strip()
        review_days = int(meta.get("review_days", 90) or 90)
        verification_status = "unverified"
        days_since_verified: Optional[int] = None
        if verified_at:
            try:
                v_dt = datetime.fromisoformat(verified_at.replace("Z", "+00:00"))
                days_since_verified = max(0, (datetime.now(timezone.utc) - v_dt).days)
                verification_status = "due" if days_since_verified > review_days else "fresh"
            except ValueError:
                verification_status = "unverified"

        return {
            "id": article_id,
            "title": title,
            "project": project_name,
            "project_slug": project_slug,
            "folder": str(meta.get("folder", "")).strip("/"),
            "author": meta.get("author") or "Developer",
            "updated_by": meta.get("updated_by") or meta.get("author") or "Developer",
            "created_at": meta.get("created_at") or default_ts,
            "updated_at": meta.get("updated_at") or default_ts,
            "verified_at": verified_at,
            "review_days": review_days,
            "verification_status": verification_status,
            "days_since_verified": days_since_verified,
            "status": meta.get("status") or "published",
            "visibility": meta.get("visibility") or "Visible to article readers",
            "tags": meta.get("tags") if isinstance(meta.get("tags"), list) else [],
            "callout": meta.get("callout") if isinstance(meta.get("callout"), dict) else None,
            "source": meta.get("source") or "",
            "doc_type": meta.get("doc_type") or "",
            "source_path": meta.get("source_path") or "",
            "source_hash": meta.get("source_hash") or "",
            "order": int(meta.get("order", 100) or 100),
            "body": body,
            "attachments": attachments,
            "file_path": str(path),
        }

    def list_articles(self, project_slug: Optional[str] = None, include_body: bool = False) -> List[Dict[str, Any]]:
        articles = []
        for path in self._iter_article_files(project_slug):
            art = self._load_article_file(path)
            if not include_body:
                art["excerpt"] = self._make_excerpt(art["body"])
                art["word_count"] = len(art["body"].split())
                art.pop("body", None)
            articles.append(art)
        articles.sort(key=lambda a: (a["project_slug"], a["folder"], a["order"], a["title"].lower()))
        return articles

    @staticmethod
    def _make_excerpt(body: str, limit: int = 180) -> str:
        lines = []
        for line in body.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("```") or s.startswith("> [!"):
                continue
            cleaned = re.sub(r"[`*_>\[\]]", "", s)
            lines.append(cleaned)
            if sum(len(x) for x in lines) >= limit:
                break
        text = " ".join(lines).strip()
        return text[:limit] + ("…" if len(text) > limit else "")

    def get_article(self, article_id: str) -> Optional[Dict[str, Any]]:
        for path in self._iter_article_files():
            art = self._load_article_file(path)
            if art["id"] == article_id:
                art["word_count"] = len(art["body"].split())
                art["activity"] = self.get_article_activity(article_id)
                art["comments"] = self.get_comments(article_id)
                art["backlinks"] = self.get_backlinks(article_id)
                return art
        return None

    def get_backlinks(self, article_id: str) -> List[Dict[str, Any]]:
        """Find all articles that reference `[[article_id]]` or `[[article_id|...]]`."""
        pattern = re.compile(rf"\[\[{re.escape(article_id)}(?:\|[^\]]+)?\]\]")
        backlinks: List[Dict[str, Any]] = []
        for path in self._iter_article_files():
            art = self._load_article_file(path)
            if art["id"] == article_id:
                continue
            if pattern.search(art["body"]):
                backlinks.append(
                    {
                        "id": art["id"],
                        "title": art["title"],
                        "project": art["project"],
                        "project_slug": art["project_slug"],
                        "folder": art["folder"],
                    }
                )
        return backlinks

    def list_folder_contents(self, project_slug: str, folder_path: str = "") -> Dict[str, Any]:
        """Return direct subfolders and articles under a given project and folder path."""
        clean_folder = folder_path.strip("/")
        all_articles = self.list_articles(project_slug=project_slug, include_body=False)
        direct_articles = [a for a in all_articles if a["folder"] == clean_folder]
        subfolders: set[str] = set()
        prefix = f"{clean_folder}/" if clean_folder else ""
        for a in all_articles:
            f = a["folder"]
            if not f:
                continue
            if clean_folder and not f.startswith(prefix):
                continue
            rest = f[len(prefix) :] if clean_folder else f
            if rest:
                subfolders.add(rest.split("/", 1)[0])
        proj_meta = self._read_json(self._project_meta_path(project_slug), {})
        return {
            "project_slug": project_slug,
            "project": proj_meta.get("name", project_slug.replace("-", " ").title()),
            "folder": clean_folder,
            "subfolders": sorted(subfolders),
            "articles": direct_articles,
        }

    def next_article_id(self, project_slug: str) -> str:
        proj_meta = self._read_json(self._project_meta_path(project_slug), {})
        prefix = proj_meta.get("prefix") or make_prefix(project_slug)
        max_num = 100
        pattern = re.compile(rf"^{re.escape(prefix)}-A-(\d+)$")
        for path in self._iter_article_files(project_slug):
            stem_id = path.stem.split("--", 1)[0]
            m = pattern.match(stem_id)
            if m:
                max_num = max(max_num, int(m.group(1)))
        return f"{prefix}-A-{max_num + 1}"

    def create_article(self, data: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.get_config()
        project_name = data.get("project") or "Engineering Playbook"
        project_slug = slugify(data.get("project_slug") or project_name)
        proj_meta = self.ensure_project(name=project_name, slug=project_slug)

        article_id = (data.get("id") or "").strip() or self.next_article_id(project_slug)
        # Ensure uniqueness across projects
        if self.get_article(article_id):
            article_id = self.next_article_id(project_slug)

        title = (data.get("title") or "Untitled Article").strip()
        now = utc_now_iso()
        author = (data.get("author") or cfg.get("default_author") or "Developer").strip()
        folder = str(data.get("folder") or "").strip("/")
        body = data.get("body") or f"## Overview\n\nWrite documentation for **{title}** here.\n"

        meta = {
            "id": article_id,
            "title": title,
            "project": proj_meta["name"],
            "project_slug": project_slug,
            "folder": folder,
            "author": author,
            "updated_by": author,
            "created_at": data.get("created_at") or now,
            "updated_at": data.get("updated_at") or now,
            "verified_at": data.get("verified_at") or "",
            "review_days": int(data.get("review_days", 90) or 90),
            "status": data.get("status") or "published",
            "visibility": data.get("visibility") or "Visible to article readers",
            "tags": data.get("tags") or [],
            "callout": data.get("callout"),
            "source": data.get("source") or "",
            "doc_type": data.get("doc_type") or "",
            "source_path": data.get("source_path") or "",
            "source_hash": data.get("source_hash") or "",
            "order": int(data.get("order", 100) or 100),
        }

        filename = f"{article_id}--{slugify(title)}.md"
        target = self.projects_dir / project_slug / "articles" / filename
        target.write_text(dump_frontmatter(meta, body), encoding="utf-8")

        event_action = "AI Generated" if data.get("source", "").startswith("ai:") else "Created article"
        self._record_activity(
            article_id=article_id,
            author=author,
            action=event_action,
            details=data.get("source_detail") or f"Created in {proj_meta['name']}/{folder or 'root'}",
        )
        created = self.get_article(article_id)
        if created:
            self._upsert_fts_article(created)
        return created  # type: ignore[return-value]

    def update_article(self, article_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        existing = self.get_article(article_id)
        if not existing:
            return None

        old_path = Path(existing["file_path"])
        cfg = self.get_config()
        editor = (patch.get("updated_by") or patch.get("author") or cfg.get("default_author") or "Developer").strip()
        now = utc_now_iso()

        new_title = (patch.get("title") if "title" in patch else existing["title"]).strip()
        new_body = patch["body"] if "body" in patch else existing["body"]
        new_folder = str(patch["folder"] if "folder" in patch else existing["folder"]).strip("/")
        new_project_slug = existing["project_slug"]
        new_project_name = existing["project"]

        if patch.get("project_slug") and patch["project_slug"] != existing["project_slug"]:
            new_project_slug = slugify(patch["project_slug"])
            proj_meta = self.ensure_project(patch.get("project") or new_project_slug, slug=new_project_slug)
            new_project_name = proj_meta["name"]

        meta = {
            "id": article_id,
            "title": new_title,
            "project": new_project_name,
            "project_slug": new_project_slug,
            "folder": new_folder,
            "author": existing["author"],
            "updated_by": editor,
            "created_at": existing["created_at"],
            "updated_at": now,
            "verified_at": patch.get("verified_at", existing.get("verified_at", "")),
            "review_days": int(patch.get("review_days", existing.get("review_days", 90)) or 90),
            "status": patch.get("status", existing["status"]),
            "visibility": patch.get("visibility", existing["visibility"]),
            "tags": patch.get("tags", existing["tags"]),
            "callout": patch.get("callout", existing["callout"]),
            "source": patch.get("source", existing.get("source", "")),
            "doc_type": patch.get("doc_type", existing.get("doc_type", "")),
            "source_path": patch.get("source_path", existing.get("source_path", "")),
            "source_hash": patch.get("source_hash", existing.get("source_hash", "")),
            "order": int(patch.get("order", existing["order"])),
        }

        new_filename = f"{article_id}--{slugify(new_title)}.md"
        new_path = self.projects_dir / new_project_slug / "articles" / new_filename
        new_path.parent.mkdir(parents=True, exist_ok=True)
        new_path.write_text(dump_frontmatter(meta, new_body), encoding="utf-8")

        if old_path != new_path and old_path.exists():
            old_path.unlink()

        # Move attachments if project changed
        if new_project_slug != existing["project_slug"]:
            old_att = self.projects_dir / existing["project_slug"] / "attachments" / article_id
            new_att = self.projects_dir / new_project_slug / "attachments" / article_id
            if old_att.exists():
                new_att.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old_att), str(new_att))

        # Record diffs / activity events
        if new_title != existing["title"]:
            self._record_activity(
                article_id=article_id,
                author=editor,
                action="Title updated",
                details=f"- {existing['title']}\n+ {new_title}",
            )
        if new_body != existing["body"]:
            diff_lines = list(
                difflib.unified_diff(
                    existing["body"].splitlines(),
                    new_body.splitlines(),
                    fromfile="previous",
                    tofile="updated",
                    lineterm="",
                    n=2,
                )
            )
            diff_text = "\n".join(diff_lines[:120])
            if len(diff_lines) > 120:
                diff_text += f"\n... ({len(diff_lines) - 120} more diff lines)"
            self._record_activity(
                article_id=article_id,
                author=editor,
                action="Content updated",
                details=diff_text or "Formatting/whitespace updated",
            )
        if new_folder != existing["folder"]:
            self._record_activity(
                article_id=article_id,
                author=editor,
                action="Moved folder",
                details=f"{existing['folder'] or 'root'} -> {new_folder or 'root'}",
            )

        updated = self.get_article(article_id)
        if updated:
            self._upsert_fts_article(updated)
        return updated

    def verify_article(
        self,
        article_id: str,
        author: Optional[str] = None,
        review_days: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Mark an article as freshly verified at the current UTC timestamp."""
        existing = self.get_article(article_id)
        if not existing:
            return None
        cfg = self.get_config()
        verifier = (author or cfg.get("default_author") or "Developer").strip()
        now = utc_now_iso()
        patch: Dict[str, Any] = {"verified_at": now, "updated_by": verifier}
        if review_days is not None:
            patch["review_days"] = int(review_days)
        updated = self.update_article(article_id, patch)
        self._record_activity(
            article_id=article_id,
            author=verifier,
            action="Verified article",
            details=f"Verified accuracy (review cycle: {patch.get('review_days', existing.get('review_days', 90))} days)",
        )
        return self.get_article(article_id) if updated else None

    def build_code_graph(self, workspace_dir: Optional[str | Path] = None) -> Dict[str, Any]:
        """Load Graphify graph.json if present, else parse workspace AST/symbols into a deterministic code graph."""
        ws = Path(workspace_dir).expanduser().resolve() if workspace_dir else self.root.parent
        if not ws.is_dir():
            ws = self.root

        for candidate in (
            ws / "graphify-out" / "graph.json",
            ws / ".graphify" / "graph.json",
            ws / "graph.json",
            self.meta_dir / "graphify.json",
        ):
            if candidate.is_file():
                try:
                    raw = json.loads(candidate.read_text(encoding="utf-8"))
                    g_nodes = raw.get("nodes") or []
                    g_edges = raw.get("links") or raw.get("edges") or []
                    if isinstance(g_nodes, list) and g_nodes:
                        nodes = []
                        for n in g_nodes[:120]:
                            nid = str(n.get("id") or n.get("name") or "")
                            if not nid:
                                continue
                            nodes.append(
                                {
                                    "id": f"code:{nid}",
                                    "raw_id": nid,
                                    "type": "code",
                                    "kind": str(n.get("type") or n.get("kind") or "module"),
                                    "label": str(n.get("label") or n.get("name") or nid),
                                    "file": str(n.get("file") or n.get("path") or ""),
                                    "degree": int(n.get("degree", 0) or 0),
                                }
                            )
                        valid_ids = {n["raw_id"] for n in nodes}
                        edges = []
                        for e in g_edges[:300]:
                            s = str(e.get("source") or "")
                            t = str(e.get("target") or "")
                            if s in valid_ids and t in valid_ids:
                                edges.append({"source": f"code:{s}", "target": f"code:{t}", "type": str(e.get("relation") or e.get("type") or "calls")})
                        return {"source": f"graphify:{candidate.name}", "workspace": str(ws), "nodes": nodes, "edges": edges}
                except (json.JSONDecodeError, OSError):
                    pass

        skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".devkb", "kb"}
        nodes: List[Dict[str, Any]] = []
        edges: List[Dict[str, Any]] = []
        symbols_by_file: Dict[str, List[str]] = {}
        imports_by_file: Dict[str, List[str]] = {}

        for cur, dirs, files in os.walk(ws):
            dirs[:] = sorted(d for d in dirs if d not in skip_dirs and not d.startswith("."))
            for fname in sorted(files):
                fpath = Path(cur) / fname
                ext = fpath.suffix.lower()
                if ext not in (".py", ".js", ".ts", ".tsx", ".go"):
                    continue
                rel = str(fpath.relative_to(ws)).replace("\\", "/")
                if len(nodes) >= 60:
                    break
                try:
                    src = fpath.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                syms: List[str] = []
                imps: List[str] = []
                if ext == ".py":
                    try:
                        tree = ast.parse(src)
                        for node in ast.walk(tree):
                            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                                if not node.name.startswith("_"):
                                    syms.append(node.name)
                            elif isinstance(node, ast.ImportFrom) and node.module:
                                imps.append(node.module.replace(".", "/"))
                            elif isinstance(node, ast.Import):
                                for alias in node.names:
                                    imps.append(alias.name.replace(".", "/"))
                    except SyntaxError:
                        pass
                else:
                    syms = re.findall(r"(?:export\s+)?(?:async\s+)?(?:function|class|type|interface)\s+([A-Za-z0-9_]+)", src)[:15]
                    imps = re.findall(r"(?:import\s+.*from\s+['\"]([^'\"]+)['\"]|require\(['\"]([^'\"]+)['\"]\))", src)
                    imps = [a or b for a, b in imps if (a or b)]

                symbols_by_file[rel] = sorted(set(syms))[:20]
                imports_by_file[rel] = imps
                nodes.append(
                    {
                        "id": f"code:{rel}",
                        "raw_id": rel,
                        "type": "code",
                        "kind": "module",
                        "label": rel,
                        "file": rel,
                        "symbols": symbols_by_file[rel],
                    }
                )

        file_set = set(symbols_by_file.keys())
        for src_file, imps in imports_by_file.items():
            for imp in imps:
                clean_imp = imp.lstrip("./")
                for candidate in file_set:
                    cand_stem = candidate.rsplit(".", 1)[0]
                    if cand_stem == clean_imp or cand_stem.endswith("/" + clean_imp) or candidate.endswith("/" + clean_imp + ".py"):
                        if src_file != candidate:
                            edges.append({"source": f"code:{src_file}", "target": f"code:{candidate}", "type": "imports"})
                            break

        return {"source": "ast-scanner", "workspace": str(ws), "nodes": nodes, "edges": edges}

    def query_code_graph(self, query: str, workspace_dir: Optional[str | Path] = None) -> Dict[str, Any]:
        """Search code nodes/symbols + linked KB articles and return 1-hop blast radius."""
        q = query.strip().lower()
        graph = self.build_knowledge_graph(project_slug=None, include_code=True, workspace_dir=workspace_dir)
        matched_nodes = [
            n for n in graph["nodes"]
            if q in n["id"].lower()
            or q in n.get("label", "").lower()
            or any(q in s.lower() for s in n.get("symbols", []))
        ]
        matched_ids = {n["id"] for n in matched_nodes}
        neighbor_edges = [e for e in graph["edges"] if e["source"] in matched_ids or e["target"] in matched_ids]
        neighbor_ids = set(matched_ids)
        for e in neighbor_edges:
            neighbor_ids.add(e["source"])
            neighbor_ids.add(e["target"])
        neighbors = [n for n in graph["nodes"] if n["id"] in neighbor_ids]
        return {
            "query": query,
            "code_source": graph.get("code_source", ""),
            "matches": matched_nodes[:20],
            "blast_radius_nodes": neighbors[:40],
            "edges": neighbor_edges[:60],
        }

    def build_knowledge_graph(
        self,
        project_slug: Optional[str] = None,
        include_code: bool = False,
        workspace_dir: Optional[str | Path] = None,
    ) -> Dict[str, Any]:
        """Build a node-link graph of articles, tags, [[ID]] references, and optional code modules."""
        articles = self.list_articles(project_slug=project_slug, include_body=True)
        nodes: List[Dict[str, Any]] = []
        edges: List[Dict[str, Any]] = []
        seen_nodes: set[str] = set()
        link_re = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]")
        article_ids = {a["id"] for a in articles}

        for art in articles:
            aid = art["id"]
            if aid not in seen_nodes:
                nodes.append(
                    {
                        "id": aid,
                        "type": "article",
                        "label": art["title"],
                        "project": art["project"],
                        "project_slug": art["project_slug"],
                        "folder": art["folder"],
                        "verification_status": art.get("verification_status", "unverified"),
                    }
                )
                seen_nodes.add(aid)
            for tag in art.get("tags", []):
                tid = f"tag:{tag}"
                if tid not in seen_nodes:
                    nodes.append({"id": tid, "type": "tag", "label": f"#{tag}"})
                    seen_nodes.add(tid)
                edges.append({"source": aid, "target": tid, "type": "tag"})
            for match in link_re.findall(art.get("body", "")):
                target = match.strip()
                if target in article_ids and target != aid:
                    edges.append({"source": aid, "target": target, "type": "wiki"})

        code_source = ""
        if include_code:
            cg = self.build_code_graph(workspace_dir=workspace_dir)
            code_source = cg.get("source", "")
            for cn in cg.get("nodes", []):
                if cn["id"] not in seen_nodes:
                    nodes.append(cn)
                    seen_nodes.add(cn["id"])
            edges.extend(cg.get("edges", []))

            for art in articles:
                body_l = art.get("body", "").lower()
                for cn in cg.get("nodes", []):
                    raw_id = cn.get("raw_id", "")
                    base_name = Path(raw_id).name.lower() if raw_id else ""
                    syms = cn.get("symbols", [])
                    if (raw_id and raw_id.lower() in body_l) or (base_name and f"`{base_name}`" in body_l) or any(f"`{s.lower()}" in body_l for s in syms[:10]):
                        edges.append({"source": art["id"], "target": cn["id"], "type": "documents"})

        return {"nodes": nodes, "edges": edges, "code_source": code_source}

    def delete_article(self, article_id: str) -> bool:
        existing = self.get_article(article_id)
        if not existing:
            return False
        path = Path(existing["file_path"])
        if path.exists():
            path.unlink()
        att_dir = self.projects_dir / existing["project_slug"] / "attachments" / article_id
        if att_dir.exists():
            shutil.rmtree(att_dir, ignore_errors=True)
        self._delete_fts_article(article_id)
        return True

    def build_tree(self, project_slug: Optional[str] = None) -> List[Dict[str, Any]]:
        """Build a nested project -> folder -> article tree structure for the YouTrack-style sidebar."""
        projects = self.list_projects()
        if project_slug:
            projects = [p for p in projects if p["slug"] == project_slug]

        tree: List[Dict[str, Any]] = []
        for proj in projects:
            proj_node: Dict[str, Any] = {
                "type": "project",
                "id": f"project:{proj['slug']}",
                "name": proj["name"],
                "slug": proj["slug"],
                "prefix": proj["prefix"],
                "children": [],
            }
            folder_map: Dict[str, Dict[str, Any]] = {}

            def get_or_create_folder(folder_path: str) -> Dict[str, Any]:
                if not folder_path:
                    return proj_node
                if folder_path in folder_map:
                    return folder_map[folder_path]
                parts = folder_path.split("/")
                parent_path = "/".join(parts[:-1])
                parent_node = get_or_create_folder(parent_path)
                node: Dict[str, Any] = {
                    "type": "folder",
                    "id": f"folder:{proj['slug']}:{folder_path}",
                    "name": parts[-1],
                    "path": folder_path,
                    "project_slug": proj["slug"],
                    "children": [],
                }
                parent_node["children"].append(node)
                folder_map[folder_path] = node
                return node

            articles = self.list_articles(project_slug=proj["slug"], include_body=False)
            for art in articles:
                parent = get_or_create_folder(art["folder"])
                parent["children"].append(
                    {
                        "type": "article",
                        "id": art["id"],
                        "name": art["title"],
                        "status": art["status"],
                        "tags": art["tags"],
                        "folder": art["folder"],
                        "project_slug": art["project_slug"],
                        "updated_at": art["updated_at"],
                    }
                )

            tree.append(proj_node)
        return tree

    # ------------------------------------------------------------------
    # Attachments
    # ------------------------------------------------------------------
    def _attachments_dir(self, project_slug: str, article_id: str) -> Path:
        return self.projects_dir / project_slug / "attachments" / article_id

    def list_attachments(self, project_slug: str, article_id: str) -> List[Dict[str, Any]]:
        att_dir = self._attachments_dir(project_slug, article_id)
        if not att_dir.exists():
            return []
        items = []
        for file_path in sorted(att_dir.iterdir()):
            if not file_path.is_file() or file_path.name.startswith("."):
                continue
            mime, _ = mimetypes.guess_type(file_path.name)
            items.append(
                {
                    "name": file_path.name,
                    "size": file_path.stat().st_size,
                    "mime": mime or "application/octet-stream",
                    "is_image": bool(mime and mime.startswith("image/")),
                    "url": f"/api/articles/{article_id}/attachments/{file_path.name}",
                }
            )
        return items

    def save_attachment(
        self,
        article_id: str,
        filename: str,
        content: bytes,
        author: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        article = self.get_article(article_id)
        if not article:
            return None
        safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", os.path.basename(filename)).strip("._")
        if not safe_name:
            safe_name = "attachment.bin"
        att_dir = self._attachments_dir(article["project_slug"], article_id)
        att_dir.mkdir(parents=True, exist_ok=True)
        target = att_dir / safe_name
        # Avoid silent overwrite if another file with same name exists by appending suffix
        if target.exists():
            stem = target.stem
            suffix = target.suffix
            counter = 1
            while (att_dir / f"{stem}_{counter}{suffix}").exists():
                counter += 1
            target = att_dir / f"{stem}_{counter}{suffix}"
        target.write_bytes(content)

        cfg = self.get_config()
        actor = author or cfg.get("default_author") or "Developer"
        self._record_activity(
            article_id=article_id,
            author=actor,
            action="Attachment added",
            details=target.name,
        )
        mime, _ = mimetypes.guess_type(target.name)
        return {
            "name": target.name,
            "size": len(content),
            "mime": mime or "application/octet-stream",
            "is_image": bool(mime and mime.startswith("image/")),
            "url": f"/api/articles/{article_id}/attachments/{target.name}",
        }

    def get_attachment_path(self, article_id: str, filename: str) -> Optional[Path]:
        article = self.get_article(article_id)
        if not article:
            return None
        safe_name = os.path.basename(filename)
        candidate = self._attachments_dir(article["project_slug"], article_id) / safe_name
        if candidate.is_file():
            return candidate
        return None

    def delete_attachment(self, article_id: str, filename: str, author: Optional[str] = None) -> bool:
        path = self.get_attachment_path(article_id, filename)
        if not path:
            return False
        path.unlink()
        cfg = self.get_config()
        self._record_activity(
            article_id=article_id,
            author=author or cfg.get("default_author") or "Developer",
            action="Attachment removed",
            details=path.name,
        )
        return True

    # ------------------------------------------------------------------
    # Activity & Comments
    # ------------------------------------------------------------------
    def _record_activity(self, article_id: str, author: str, action: str, details: str = "") -> None:
        data = self._read_json(self.activity_path, {"events": [], "comments": {}})
        data.setdefault("events", []).append(
            {
                "id": f"evt-{len(data['events']) + 1}",
                "article_id": article_id,
                "author": author,
                "action": action,
                "details": details,
                "timestamp": utc_now_iso(),
            }
        )
        self._write_json(self.activity_path, data)

    def get_article_activity(self, article_id: str) -> List[Dict[str, Any]]:
        data = self._read_json(self.activity_path, {"events": [], "comments": {}})
        events = [e for e in data.get("events", []) if e.get("article_id") == article_id]
        events.reverse()
        return events

    def get_comments(self, article_id: str) -> List[Dict[str, Any]]:
        data = self._read_json(self.activity_path, {"events": [], "comments": {}})
        return list(data.get("comments", {}).get(article_id, []))

    def add_comment(self, article_id: str, author: str, text: str) -> Optional[Dict[str, Any]]:
        if not self.get_article(article_id):
            return None
        data = self._read_json(self.activity_path, {"events": [], "comments": {}})
        comments_map = data.setdefault("comments", {})
        article_comments = comments_map.setdefault(article_id, [])
        comment = {
            "id": f"cmt-{len(article_comments) + 1}",
            "author": author.strip() or "Developer",
            "text": text.strip(),
            "timestamp": utc_now_iso(),
        }
        article_comments.append(comment)
        self._write_json(self.activity_path, data)
        self._record_activity(article_id=article_id, author=comment["author"], action="Commented", details=comment["text"][:140])
        return comment

    # ------------------------------------------------------------------
    # Search & Export
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # SQLite FTS5 Search Index & Search
    # ------------------------------------------------------------------
    def _connect_fts(self) -> Optional[sqlite3.Connection]:
        try:
            self.meta_dir.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.fts_db_path))
            conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5("
                "id UNINDEXED, project_slug UNINDEXED, title, folder, tags, body, "
                "tokenize='porter unicode61')"
            )
            return conn
        except sqlite3.Error:
            return None

    def reindex_fts(self) -> Dict[str, Any]:
        """Rebuild the SQLite FTS5 full-text search index from Markdown files."""
        conn = self._connect_fts()
        if conn is None:
            return {"enabled": False, "count": 0}
        articles = self.list_articles(include_body=True)
        with conn:
            conn.execute("DELETE FROM articles_fts")
            for a in articles:
                conn.execute(
                    "INSERT INTO articles_fts (id, project_slug, title, folder, tags, body) VALUES (?, ?, ?, ?, ?, ?)",
                    (a["id"], a["project_slug"], a["title"], a["folder"], " ".join(a["tags"]), a["body"]),
                )
        conn.close()
        return {"enabled": True, "count": len(articles)}

    def _upsert_fts_article(self, art: Dict[str, Any]) -> None:
        conn = self._connect_fts()
        if conn is None:
            return
        with conn:
            conn.execute("DELETE FROM articles_fts WHERE id = ?", (art["id"],))
            conn.execute(
                "INSERT INTO articles_fts (id, project_slug, title, folder, tags, body) VALUES (?, ?, ?, ?, ?, ?)",
                (art["id"], art["project_slug"], art["title"], art["folder"], " ".join(art.get("tags", [])), art.get("body", "")),
            )
        conn.close()

    def _delete_fts_article(self, article_id: str) -> None:
        conn = self._connect_fts()
        if conn is None:
            return
        with conn:
            conn.execute("DELETE FROM articles_fts WHERE id = ?", (article_id,))
        conn.close()

    def search(self, query: str, project_slug: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        q = query.strip().lower()
        articles = self.list_articles(project_slug=project_slug, include_body=True)
        if not q:
            return [
                {
                    "id": a["id"],
                    "title": a["title"],
                    "project": a["project"],
                    "project_slug": a["project_slug"],
                    "folder": a["folder"],
                    "tags": a["tags"],
                    "excerpt": self._make_excerpt(a["body"]),
                    "updated_at": a["updated_at"],
                    "score": 1.0,
                }
                for a in articles[:limit]
            ]

        # Build/query SQLite FTS5 BM25 boost when available
        fts_boost: Dict[str, float] = {}
        if not self.fts_db_path.exists():
            self.reindex_fts()
        conn = self._connect_fts()
        if conn is not None:
            try:
                tokens = [re.sub(r"[^a-zA-Z0-9_]", "", t) for t in re.split(r"\s+", q)]
                fts_terms = [f'"{t}"*' for t in tokens if len(t) >= 2]
                if fts_terms:
                    fts_q = " OR ".join(fts_terms)
                    sql = "SELECT id, bm25(articles_fts, 3.0, 1.5, 2.0, 1.0) AS rank FROM articles_fts WHERE articles_fts MATCH ?"
                    params: List[Any] = [fts_q]
                    if project_slug:
                        sql += " AND project_slug = ?"
                        params.append(project_slug)
                    sql += " ORDER BY rank LIMIT ?"
                    params.append(limit * 2)
                    for row_id, rank in conn.execute(sql, params):
                        # SQLite bm25 returns negative values (more negative = better match)
                        fts_boost[str(row_id)] = max(0.5, min(6.0, abs(float(rank))))
            except sqlite3.Error:
                pass
            finally:
                conn.close()

        terms = [t for t in re.split(r"\s+", q) if t]
        results = []
        for art in articles:
            title_l = art["title"].lower()
            id_l = art["id"].lower()
            tags_l = " ".join(art["tags"]).lower()
            folder_l = art["folder"].lower()
            body_l = art["body"].lower()

            score = fts_boost.get(art["id"], 0.0)
            if q in id_l:
                score += 12.0
            if q in title_l:
                score += 10.0
            for term in terms:
                if term in title_l:
                    score += 4.0
                if term in tags_l:
                    score += 3.0
                if term in folder_l:
                    score += 2.0
                body_hits = body_l.count(term)
                if body_hits:
                    score += min(body_hits, 8) * 0.8

            if score > 0:
                results.append(
                    {
                        "id": art["id"],
                        "title": art["title"],
                        "project": art["project"],
                        "project_slug": art["project_slug"],
                        "folder": art["folder"],
                        "tags": art["tags"],
                        "excerpt": self._make_snippet(art["body"], terms),
                        "updated_at": art["updated_at"],
                        "score": round(score, 2),
                        "body": art["body"],
                    }
                )
        results.sort(key=lambda r: r["score"], reverse=True)
        return results[:limit]

    @staticmethod
    def _make_snippet(body: str, terms: List[str], window: int = 180) -> str:
        lower = body.lower()
        pos = -1
        for t in terms:
            idx = lower.find(t)
            if idx != -1:
                pos = idx
                break
        if pos == -1:
            return KnowledgeBaseStore._make_excerpt(body, window)
        start = max(0, pos - 50)
        end = min(len(body), pos + window - 50)
        snippet = body[start:end].replace("\n", " ").strip()
        if start > 0:
            snippet = "…" + snippet
        if end < len(body):
            snippet = snippet + "…"
        return snippet

    def export_html_bundle(self, project_slug: Optional[str] = None) -> str:
        """Export articles as a standalone, self-contained HTML documentation site."""
        articles = self.list_articles(project_slug=project_slug, include_body=True)
        sections = []
        nav_items = []
        for art in articles:
            aid = html.escape(art["id"])
            title = html.escape(art["title"])
            folder = html.escape(art["folder"] or art["project"])
            body_escaped = html.escape(art["body"])
            nav_items.append(f'<li><a href="#{aid}"><code>{aid}</code> {title}</a></li>')
            sections.append(
                f'<article id="{aid}" class="kb-article">'
                f'<div class="meta">{folder} • Updated {html.escape(art["updated_at"])} by {html.escape(art["updated_by"])}</div>'
                f'<h1>{title}</h1>'
                f'<pre class="md-source">{body_escaped}</pre>'
                f"</article>"
            )

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>DevKB Export</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #1e1f22; color: #dfe1e5; margin: 0; display: grid; grid-template-columns: 300px 1fr; min-height: 100vh; }}
  nav {{ background: #18191c; border-right: 1px solid #2b2d30; padding: 20px; position: sticky; top: 0; height: 100vh; overflow-y: auto; }}
  nav h2 {{ font-size: 14px; text-transform: uppercase; letter-spacing: .06em; color: #868a91; }}
  nav ul {{ list-style: none; padding: 0; margin: 12px 0; }}
  nav li {{ margin: 6px 0; }}
  nav a {{ color: #c7cbd1; text-decoration: none; font-size: 13px; display: block; padding: 4px 6px; border-radius: 6px; }}
  nav a:hover {{ background: #2b2d30; color: #fff; }}
  main {{ padding: 40px 56px; max-width: 920px; }}
  .kb-article {{ border-bottom: 1px solid #2b2d30; padding-bottom: 40px; margin-bottom: 40px; }}
  .meta {{ font-size: 12px; color: #868a91; margin-bottom: 8px; }}
  h1 {{ margin: 0 0 16px; color: #fff; }}
  .md-source {{ white-space: pre-wrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; line-height: 1.65; background: #16171a; padding: 18px; border-radius: 8px; border: 1px solid #2b2d30; }}
</style>
</head>
<body>
<nav><h2>DevKB Export ({len(articles)})</h2><ul>{''.join(nav_items)}</ul></nav>
<main>{''.join(sections)}</main>
</body>
</html>"""

    # ------------------------------------------------------------------
    # Multi-page Static Site Builder & Git Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _render_inline_html(text: str, root_rel: str = "../") -> str:
        s = html.escape(text)
        code_slots: List[str] = []

        def _hold_code(m: re.Match[str]) -> str:
            idx = len(code_slots)
            code_slots.append(f'<code class="inline-code">{m.group(1)}</code>')
            return f"@@CODE_{idx}@@"

        s = re.sub(r"`([^`]+)`", _hold_code, s)
        s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r'<img src="\2" alt="\1" style="max-width:100%;border-radius:8px;"/>', s)
        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
        s = re.sub(
            r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]",
            lambda m: f'<a class="wiki-link" href="{root_rel}articles/{m.group(1).strip()}.html">{(m.group(2) or m.group(1)).strip()}</a>',
            s,
        )
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)
        s = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", s)
        for idx, val in enumerate(code_slots):
            s = s.replace(f"@@CODE_{idx}@@", val)
        return s

    @classmethod
    def _simple_md_to_html(cls, md_text: str, root_rel: str = "../") -> str:
        """Convert Markdown body (including tables, callouts, checklists, wiki links) to clean HTML for static site generation."""
        lines = md_text.splitlines()
        out: List[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.strip().startswith("```"):
                lang = line.strip()[3:].strip() or "text"
                i += 1
                buf = []
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    buf.append(lines[i])
                    i += 1
                i += 1
                raw_code = "\n".join(buf)
                if lang.lower() == "mermaid":
                    out.append(f'<div class="mermaid-src"><pre data-lang="mermaid"><code>{html.escape(raw_code)}</code></pre></div>')
                else:
                    out.append(f'<pre data-lang="{html.escape(lang)}"><code>{html.escape(raw_code)}</code></pre>')
                continue
            if not line.strip():
                i += 1
                continue
            if re.match(r"^(-{3,}|\*{3,}|_{3,})$", line.strip()):
                out.append("<hr/>")
                i += 1
                continue
            m_h = re.match(r"^(#{1,4})\s+(.+)$", line)
            if m_h:
                lvl = len(m_h.group(1))
                out.append(f"<h{lvl}>{cls._render_inline_html(m_h.group(2).strip(), root_rel)}</h{lvl}>")
                i += 1
                continue
            if line.startswith(">"):
                q = []
                while i < len(lines) and lines[i].startswith(">"):
                    q.append(re.sub(r"^>\s?", "", lines[i]))
                    i += 1
                first = q[0] if q else ""
                m_alert = re.match(r"^\[!(NOTE|TIP|WARNING|IMPORTANT|CAUTION|INFO|DEPRECATED)\]\s*(.*)$", first, re.I)
                if m_alert:
                    kind = m_alert.group(1).lower()
                    cls_name = "warning" if kind in ("warning", "caution") else ("tip" if kind == "tip" else "info")
                    rest = " ".join(x for x in [m_alert.group(2), *q[1:]] if x)
                    out.append(f'<div class="callout {cls_name}"><strong>{m_alert.group(1).upper()}:</strong> {cls._render_inline_html(rest, root_rel)}</div>')
                else:
                    out.append(f"<blockquote>{'<br/>'.join(cls._render_inline_html(x, root_rel) for x in q)}</blockquote>")
                continue
            if "|" in line and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:-]+\|[\s|:-]*$", lines[i + 1]):
                def _row(r: str) -> List[str]:
                    return [c.strip() for c in r.strip().strip("|").split("|")]
                headers = _row(line)
                i += 2
                rows = []
                while i < len(lines) and "|" in lines[i] and lines[i].strip():
                    rows.append(_row(lines[i]))
                    i += 1
                thead = "<thead><tr>" + "".join(f"<th>{cls._render_inline_html(h, root_rel)}</th>" for h in headers) + "</tr></thead>"
                tbody = "<tbody>" + "".join(
                    "<tr>" + "".join(f"<td>{cls._render_inline_html(r[idx] if idx < len(r) else '', root_rel)}</td>" for idx in range(len(headers))) + "</tr>"
                    for r in rows
                ) + "</tbody>"
                out.append(f"<table>{thead}{tbody}</table>")
                continue
            if re.match(r"^\s*[-*+]\s+", line):
                items = []
                while i < len(lines) and re.match(r"^\s*[-*+]\s+", lines[i]):
                    item_text = re.sub(r"^\s*[-*+]\s+", "", lines[i])
                    task = re.match(r"^\[([ xX])\]\s+(.+)$", item_text)
                    if task:
                        chk = "checked" if task.group(1).lower() == "x" else ""
                        items.append(f'<li style="list-style:none;"><input type="checkbox" disabled {chk}/> {cls._render_inline_html(task.group(2), root_rel)}</li>')
                    else:
                        items.append(f"<li>{cls._render_inline_html(item_text, root_rel)}</li>")
                    i += 1
                out.append(f"<ul>{''.join(items)}</ul>")
                continue
            if re.match(r"^\s*\d+\.\s+", line):
                items = []
                while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                    item_text = re.sub(r"^\s*\d+\.\s+", "", lines[i])
                    items.append(f"<li>{cls._render_inline_html(item_text, root_rel)}</li>")
                    i += 1
                out.append(f"<ol>{''.join(items)}</ol>")
                continue
            para = [cls._render_inline_html(line, root_rel)]
            i += 1
            while i < len(lines) and lines[i].strip() and not lines[i].startswith(("#", ">", "```")):
                para.append(cls._render_inline_html(lines[i], root_rel))
                i += 1
            out.append(f"<p>{' '.join(para)}</p>")
        return "\n".join(out)

    def export_static_site(self, out_dir: str | Path, project_slug: Optional[str] = None) -> Dict[str, Any]:
        """Generate a deployable multi-page static HTML documentation site with search index."""
        dest = Path(out_dir).expanduser().resolve()
        (dest / "articles").mkdir(parents=True, exist_ok=True)
        (dest / "attachments").mkdir(parents=True, exist_ok=True)

        articles = self.list_articles(project_slug=project_slug, include_body=True)
        search_index = []
        nav_links = []
        for art in articles:
            aid = art["id"]
            nav_links.append(
                f'<li><a href="/articles/{html.escape(aid)}.html" data-rel="{html.escape(aid)}.html">'
                f'<code>{html.escape(aid)}</code> {html.escape(art["title"])}</a></li>'
            )
            search_index.append(
                {
                    "id": aid,
                    "title": art["title"],
                    "project": art["project"],
                    "folder": art["folder"],
                    "tags": art["tags"],
                    "excerpt": self._make_excerpt(art["body"]),
                    "href": f"articles/{aid}.html",
                }
            )
            # Copy attachments for this article
            att_src = self._attachments_dir(art["project_slug"], aid)
            if att_src.is_dir():
                att_dst = dest / "attachments" / aid
                att_dst.mkdir(parents=True, exist_ok=True)
                for f in att_src.iterdir():
                    if f.is_file():
                        shutil.copy2(f, att_dst / f.name)

        css = (
            "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;margin:0;"
            "background:#1e1f24;color:#dfe1e5;display:grid;grid-template-columns:290px 1fr;min-height:100vh}"
            "aside{background:#14151a;border-right:1px solid #2b2d35;padding:18px;position:sticky;top:0;height:100vh;overflow:auto}"
            "aside input{width:100%;box-sizing:border-box;padding:8px 10px;border-radius:7px;border:1px solid #2b2d35;background:#1e1f24;color:#fff;margin-bottom:12px}"
            "aside ul{list-style:none;padding:0;margin:0}aside li{margin:4px 0}"
            "aside a{display:block;padding:6px 8px;border-radius:6px;color:#c7cbd1;text-decoration:none;font-size:13px}"
            "aside a:hover{background:#25272d;color:#fff}code{font-family:ui-monospace,Menlo,monospace;font-size:.88em;color:#679eff}"
            "code.inline-code{background:#25272d;padding:1px 5px;border-radius:4px;color:#e6b86a}"
            "main{padding:36px 52px;max-width:860px}h1{color:#fff;margin-top:6px}.meta{font-size:12.5px;color:#9aa0aa}"
            "pre{background:#15161b;border:1px solid #2b2d35;padding:14px;border-radius:8px;overflow:auto}"
            "blockquote{border-left:3px solid #4c8dff;background:rgba(76,141,255,.08);margin:14px 0;padding:10px 14px}"
            ".callout{border-left:3px solid #4c8dff;background:rgba(76,141,255,.08);margin:14px 0;padding:10px 14px;border-radius:0 8px 8px 0}"
            ".callout.tip{border-left-color:#4ec98b;background:rgba(78,201,139,.12)}"
            ".callout.warning{border-left-color:#f0b44c;background:rgba(240,180,76,.12)}"
            "table{width:100%;border-collapse:collapse;margin:14px 0}th,td{border:1px solid #2b2d35;padding:8px 12px;text-align:left}th{background:#25272d}"
            ".wiki-link{background:rgba(76,141,255,.14);color:#679eff;padding:1px 6px;border-radius:4px;text-decoration:none;font-family:ui-monospace,Menlo,monospace}"
        )
        (dest / "style.css").write_text(css, encoding="utf-8")
        (dest / "search-index.json").write_text(json.dumps(search_index, indent=2), encoding="utf-8")

        def page_shell(title: str, content: str, root_rel: str) -> str:
            sidebar_items = "\n".join(
                f'<li><a href="{root_rel}articles/{html.escape(a["id"])}.html"><code>{html.escape(a["id"])}</code> {html.escape(a["title"])}</a></li>'
                for a in articles
            )
            return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{html.escape(title)} — DevKB</title><link rel="stylesheet" href="{root_rel}style.css"/></head>
<body>
<aside>
  <h2 style="margin:0 0 10px;font-size:15px;color:#fff;"><a href="{root_rel}index.html" style="padding:0;color:#fff;">DevKB Docs</a></h2>
  <input id="q" placeholder="Filter articles..." oninput="for(const li of document.querySelectorAll('#nav li')){{li.style.display=li.textContent.toLowerCase().includes(this.value.toLowerCase())?'':'none';}}"/>
  <ul id="nav">{sidebar_items}</ul>
</aside>
<main>{content}</main>
</body></html>"""

        # Write individual article pages
        for art in articles:
            aid = art["id"]
            rendered = self._simple_md_to_html(art["body"])
            att_html = ""
            if art["attachments"]:
                links = "".join(
                    f'<li><a href="../attachments/{html.escape(aid)}/{html.escape(att["name"])}">{html.escape(att["name"])}</a></li>'
                    for att in art["attachments"]
                )
                att_html = f"<h3>Attachments</h3><ul>{links}</ul>"
            content = (
                f'<div class="meta">{html.escape(art["project"])} / {html.escape(art["folder"] or "root")} • '
                f'Updated {html.escape(art["updated_at"])} by {html.escape(art["updated_by"])}</div>'
                f'<h1>{html.escape(art["title"])}</h1>{rendered}{att_html}'
            )
            (dest / "articles" / f"{aid}.html").write_text(page_shell(art["title"], content, "../"), encoding="utf-8")

        # Write index page
        cards = "".join(
            f'<div style="padding:14px;border:1px solid #2b2d35;border-radius:8px;margin-bottom:12px;">'
            f'<a href="articles/{html.escape(a["id"])}.html" style="font-weight:600;font-size:15px;">'
            f'<code>{html.escape(a["id"])}</code> {html.escape(a["title"])}</a>'
            f'<div class="meta" style="margin-top:4px;">{html.escape(a["project"])} / {html.escape(a["folder"] or "root")}</div>'
            f'<p style="margin:8px 0 0;font-size:13px;color:#9aa0aa;">{html.escape(self._make_excerpt(a["body"]))}</p></div>'
            for a in articles
        )
        (dest / "index.html").write_text(
            page_shell("Index", f"<h1>Knowledge Base ({len(articles)} Articles)</h1>{cards}", ""),
            encoding="utf-8",
        )
        return {"out_dir": str(dest), "articles": len(articles)}

    def git_status(self) -> Dict[str, Any]:
        """Return Git repository status for the Knowledge Base root."""
        try:
            top = subprocess.run(
                ["git", "-C", str(self.root), "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if top.returncode != 0:
                return {"is_git": False, "changes": []}
            st = subprocess.run(
                ["git", "-C", str(self.root), "status", "--porcelain", "."],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            rem = subprocess.run(
                ["git", "-C", str(self.root), "remote", "get-url", "origin"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            br = subprocess.run(
                ["git", "-C", str(self.root), "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            changes = [line for line in st.stdout.splitlines() if line.strip()]
            return {
                "is_git": True,
                "repo_root": top.stdout.strip(),
                "remote_url": rem.stdout.strip() if rem.returncode == 0 else "",
                "branch": br.stdout.strip() if br.returncode == 0 else "",
                "changes": changes,
                "dirty": bool(changes),
            }
        except (OSError, subprocess.SubprocessError):
            return {"is_git": False, "changes": []}

    def git_init(self, remote_url: str = "", branch: str = "main") -> Dict[str, Any]:
        """Initialize Git in the Knowledge Base root and optionally set origin remote."""
        st = self.git_status()
        if not st.get("is_git"):
            res = subprocess.run(
                ["git", "-C", str(self.root), "init", "-b", branch],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if res.returncode != 0:
                res2 = subprocess.run(["git", "-C", str(self.root), "init"], capture_output=True, text=True, timeout=10, check=False)
                if res2.returncode != 0:
                    raise RuntimeError(f"git init failed: {(res2.stderr or res.stderr).strip()}")
        if remote_url.strip():
            cur = subprocess.run(["git", "-C", str(self.root), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=5, check=False)
            cmd = ["git", "-C", str(self.root), "remote", "set-url" if cur.returncode == 0 else "add", "origin", remote_url.strip()]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
            if r.returncode != 0:
                raise RuntimeError(f"git remote failed: {r.stderr.strip()}")
        return self.git_status()

    def git_commit(self, message: str) -> Dict[str, Any]:
        """Stage Knowledge Base changes and create a Git commit."""
        msg = message.strip() or f"docs(kb): update knowledge base ({utc_now_iso()})"
        st = self.git_status()
        if not st.get("is_git"):
            raise RuntimeError("Knowledge Base directory is not inside a Git repository.")
        if not st.get("changes"):
            return {"committed": False, "message": "No uncommitted KB changes."}
        add = subprocess.run(["git", "-C", str(self.root), "add", "."], capture_output=True, text=True, timeout=10, check=False)
        if add.returncode != 0:
            raise RuntimeError(f"git add failed: {add.stderr.strip()}")
        cmt = subprocess.run(
            ["git", "-C", str(self.root), "commit", "-m", msg],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if cmt.returncode != 0:
            raise RuntimeError(f"git commit failed: {(cmt.stderr or cmt.stdout).strip()}")
        return {"committed": True, "message": msg, "output": cmt.stdout.strip()}

    def git_push(self, remote: str = "origin", branch: str = "") -> Dict[str, Any]:
        """Push committed Knowledge Base changes to the configured Git remote."""
        st = self.git_status()
        if not st.get("is_git"):
            raise RuntimeError("Knowledge Base directory is not inside a Git repository.")
        if not st.get("remote_url"):
            raise RuntimeError("No 'origin' remote is configured.")
        target_branch = branch.strip() or st.get("branch") or "main"
        res = subprocess.run(
            ["git", "-C", str(self.root), "push", "-u", remote, target_branch],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"git push failed: {(res.stderr or res.stdout).strip()}")
        return {"pushed": True, "remote": remote, "branch": target_branch, "output": (res.stdout or res.stderr).strip()}

    def install_git_hook(self, strict: bool = False) -> Dict[str, Any]:
        """Install a lightweight pre-commit Git hook that runs `dev-kb check-drift`."""
        st = self.git_status()
        if not st.get("is_git") or not st.get("repo_root"):
            raise RuntimeError("Directory is not inside a Git repository.")
        repo_root = Path(st["repo_root"])
        hooks_dir = repo_root / ".git" / "hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        hook_path = hooks_dir / "pre-commit"
        cli_cmd = "./dev-kb" if (repo_root / "dev-kb").is_file() else "dev-kb"
        exit_stmt = "exit $?" if strict else "true"
        script = (
            "#!/usr/bin/env bash\n"
            "# DevKB pre-commit documentation drift check\n"
            f'if command -v {cli_cmd} >/dev/null 2>&1 || [ -x "{cli_cmd}" ]; then\n'
            f'  {cli_cmd} --kb "{self.root}" check-drift || {exit_stmt}\n'
            "fi\n"
        )
        hook_path.write_text(script, encoding="utf-8")
        os.chmod(hook_path, 0o755)
        return {"installed": True, "hook_path": str(hook_path), "strict": strict}
