# DevKB API Reference

Complete reference for **every API used in DevKB**:

1. **[DevKB HTTP REST & SSE API](#1-devkb-http-rest--sse-api)** (all 34 routes served by `devkb/server.py`)
2. **[MCP (Model Context Protocol) stdio API](#2-mcp-model-context-protocol-stdio-api)** (JSON-RPC 2.0 protocol and all 6 tools in `devkb/mcp.py`)
3. **[Upstream External AI Provider APIs](#3-upstream-external-ai-provider-apis)** (every HTTP API, header, and payload DevKB sends to Ollama, LM Studio / Local OpenAI, OpenAI, OpenRouter, Anthropic Claude, and Google Gemini, including Vision and Embeddings)

---

## 1. DevKB HTTP REST & SSE API

### Base URL & Server Info

- **Default Base URL:** `http://127.0.0.1:4173` (configurable via `--host` and `--port`)
- **Server Header:** `Server: DevKB/0.1.0 BaseHTTP/0.6 Python/<version>`
- **Authentication:** None (designed for local developer workspaces or trusted internal networks). Use `--readonly` to expose a browse-only team server.
- **Max Request Body Size:** `26214400` bytes (`25 MB`). Exceeding this returns `400 Bad Request`.
- **URL Encoding:** Path parameters such as `{article_id}` and `{filename}` are URL-decoded via `urllib.parse.unquote`.

### Standard Headers

#### Request Headers

| Header | When Required | Value |
| --- | --- | --- |
| `Content-Type` | JSON `POST` / `PUT` endpoints | `application/json` |
| `Content-Type` | Multipart file upload (`POST /api/articles/{article_id}/attachments`) | `multipart/form-data; boundary=<boundary>` |
| `Content-Length` | All requests with a body | Byte length of the request body (integer string; max `26214400`) |

#### Standard JSON Response Headers

```http
Content-Type: application/json; charset=utf-8
Content-Length: <byte-length>
Cache-Control: no-store
Server: DevKB/0.1.0 ...
```

#### Standard SSE Streaming Response Headers

Used by `POST /api/ai/generate/stream` and `POST /api/ai/ask/stream`:

```http
Content-Type: text/event-stream; charset=utf-8
Cache-Control: no-cache
Connection: close
Server: DevKB/0.1.0 ...
```

Each SSE message follows the format:

```text
event: <event-name>
data: <json-object>

```

#### Standard Binary / Download Response Headers

```http
Content-Type: <guessed-mime-or-application/octet-stream>
Content-Length: <byte-length>
Content-Disposition: attachment; filename="<filename>"   # Included on /api/export only
```

### Error Format & HTTP Status Codes

All JSON error responses return:

```json
{
  "error": "Human-readable error message"
}
```

| Status Code | Meaning |
| --- | --- |
| `200 OK` | Request succeeded |
| `201 Created` | Resource created (project, article, comment, attachment) |
| `400 Bad Request` | Missing required field, invalid JSON, non-object JSON body, invalid base64, payload > 25 MB |
| `403 Forbidden` | Mutating endpoint (or `save: true` AI request) called while server runs with `--readonly` |
| `404 Not Found` | Unknown endpoint, article not found, attachment not found, or directory does not exist (`FileNotFoundError`) |
| `502 Bad Gateway` | Upstream AI provider error (`AIProviderError`: connection refused, HTTP error, empty response, missing API key) |

> **Note:** On `POST /api/git/commit`, if the underlying `git` command fails or the workspace is not a Git repository, `store.git_commit()` raises `RuntimeError` (which is not explicitly caught in `do_POST` and closes with a server-side 500/connection error). Always check `GET /api/git/status` first.

### Read-Only Mode Matrix (`--readonly`)

| Allowed in Read-Only Mode | Blocked (`403 Forbidden`) in Read-Only Mode |
| --- | --- |
| All `GET` endpoints | `POST /api/projects` |
| `POST /api/providers/probe` | `POST /api/articles`, `PUT /api/articles/{id}`, `DELETE /api/articles/{id}` |
| `POST /api/import/scan` | `POST /api/articles/{id}/comments` |
| `POST /api/ai/ask`, `POST /api/ai/ask/stream` | `POST /api/articles/{id}/attachments`, `DELETE /api/articles/{id}/attachments/{filename}` |
| `POST /api/ai/generate` (only when `save` is `false`/omitted) | `POST /api/providers`, `POST /api/providers/local-load` |
| `POST /api/ai/generate/stream` (only when `save` is `false`/omitted) | `POST /api/ai/transform` |
| `POST /api/ai/from-git` (only when `save` is `false`/omitted) | `POST /api/import/run` |
| | `POST /api/git/commit`, `POST /api/search/reindex` |
| | `POST /api/ai/generate`, `/stream`, `/from-git` when `save: true` |

---

### Quick Endpoint Index

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Server health check & KB root |
| `GET` | `/api/bootstrap` | Initial UI state bundle |
| `GET` | `/api/folder` | Folder index (subfolders + direct articles) |
| `GET` | `/api/projects` | List all project spaces |
| `POST` | `/api/projects` | Create a new project space |
| `GET` | `/api/tree` | Nested project → folder → article tree |
| `GET` | `/api/articles` | List articles (optional body inclusion) |
| `POST` | `/api/articles` | Create a new article |
| `GET` | `/api/articles/{article_id}` | Get full article with activity, comments & backlinks |
| `PUT` | `/api/articles/{article_id}` | Update article & record unified diff revision |
| `DELETE` | `/api/articles/{article_id}` | Delete article & its attachments |
| `POST` | `/api/articles/{article_id}/comments` | Add a comment to an article |
| `GET` | `/api/articles/{article_id}/attachments/{filename}` | Download/view an attachment |
| `POST` | `/api/articles/{article_id}/attachments` | Upload an attachment (JSON base64 or multipart) |
| `DELETE` | `/api/articles/{article_id}/attachments/{filename}` | Delete an attachment |
| `GET` | `/api/search` | Hybrid semantic + keyword search |
| `POST` | `/api/search/reindex` | Rebuild `.devkb/embeddings.json` |
| `GET` | `/api/providers` | Get AI provider config & masked key status |
| `POST` | `/api/providers` | Update AI provider config, default author & API keys |
| `POST` | `/api/providers/probe` | Test a provider endpoint and list models |
| `GET` | `/api/providers/local-models` | Auto-discover installed/running Ollama & LM Studio models |
| `POST` | `/api/providers/local-load` | Start LM Studio server & load an installed model |
| `POST` | `/api/ai/generate` | Generate a structured KB article (non-streaming) |
| `POST` | `/api/ai/generate/stream` | Generate a structured KB article (SSE streaming) |
| `POST` | `/api/ai/from-git` | Synthesize a KB article from Git commits & diffs |
| `POST` | `/api/ai/transform` | Run AI Assist transform (`polish`, `troubleshooting`, `faq`, `summarize`) |
| `POST` | `/api/ai/ask` | Ask KB RAG Q&A with citations (non-streaming) |
| `POST` | `/api/ai/ask/stream` | Ask KB RAG Q&A with citations (SSE streaming) |
| `POST` | `/api/import/scan` | Scan a local directory for docs / code files |
| `POST` | `/api/import/run` | Import scanned files directly or with AI synthesis |
| `GET` | `/api/git/status` | Git repository status for the KB root |
| `POST` | `/api/git/commit` | Stage and commit KB changes |
| `GET` | `/api/export` | Export KB as standalone HTML or JSON file |
| `GET` | `/{static_path}` | Serve static SPA files from `devkb/static/` |

---

### System & Workspace Endpoints

#### `GET /api/health`

Returns server status, version, and resolved Knowledge Base path.

- **Request Headers:** None required
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "status": "ok",
  "version": "0.1.0",
  "kb_root": "/path/to/dev-knowledge-base/kb"
}
```

---

#### `GET /api/bootstrap`

Loads everything the Web Studio needs on startup or refresh.

- **Query Parameters:**
  - `project` *(optional, string)* — Filter `tree` and `articles` to a single project slug.
- **Request Headers:** None required
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "version": "0.1.0",
  "readonly": false,
  "kb_root": "/path/to/dev-knowledge-base/kb",
  "config": {
    "workspace_name": "DevKB Workspace",
    "default_author": "Developer",
    "default_project": "engineering-playbook",
    "ai": {
      "active_provider": "ollama",
      "ollama": { "base_url": "http://localhost:11434", "model": "llama3.2" },
      "local_openai": { "base_url": "http://localhost:1234/v1", "model": "local-model" },
      "openai": { "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini" },
      "anthropic": { "base_url": "https://api.anthropic.com", "model": "claude-sonnet-4-20250514" },
      "gemini": { "base_url": "https://generativelanguage.googleapis.com", "model": "gemini-2.5-flash" },
      "openrouter": { "base_url": "https://openrouter.ai/api/v1", "model": "openai/gpt-4o-mini" }
    }
  },
  "providers": {
    "active_provider": "ollama",
    "providers": {
      "ollama": {
        "base_url": "http://localhost:11434",
        "model": "llama3.2",
        "has_key": false,
        "key_source": "none",
        "masked_key": ""
      }
    }
  },
  "templates": {
    "how-to": {
      "name": "How-To Guide",
      "description": "Step-by-step developer instructions, configuration steps, and verification.",
      "outline": "Overview / Goal, Prerequisites, Step-by-Step Instructions, Configuration / Code Example, Verification, Related Notes"
    }
  },
  "projects": [
    {
      "slug": "engineering-playbook",
      "name": "Engineering Playbook",
      "prefix": "ENG",
      "description": "Team runbooks, IDE configuration, and architecture decisions",
      "article_count": 2,
      "created_at": "2026-12-03T18:39:23Z"
    }
  ],
  "tree": [
    {
      "type": "project",
      "id": "project:engineering-playbook",
      "name": "Engineering Playbook",
      "slug": "engineering-playbook",
      "prefix": "ENG",
      "children": []
    }
  ],
  "articles": [
    {
      "id": "ENG-A-102",
      "title": "Zero-Downtime Database Migrations Checklist",
      "project": "Engineering Playbook",
      "project_slug": "engineering-playbook",
      "folder": "Database",
      "author": "Developer",
      "updated_by": "Developer",
      "created_at": "2026-12-03T18:39:23Z",
      "updated_at": "2026-12-03T18:39:23Z",
      "status": "published",
      "visibility": "Visible to article readers",
      "tags": ["postgres", "migrations"],
      "callout": null,
      "source": "",
      "order": 100,
      "attachments": [],
      "file_path": "/path/to/kb/projects/engineering-playbook/articles/ENG-A-102--zero-downtime-database-migrations-checklist.md",
      "excerpt": "Overview ...",
      "word_count": 240
    }
  ],
  "git": {
    "is_git": true,
    "repo_root": "/path/to/dev-knowledge-base",
    "changes": [],
    "dirty": false
  }
}
```

---

#### `GET /api/folder`

Returns direct subfolders and direct articles inside a given project and folder path.

- **Query Parameters:**
  - `project` *(required, string)* — Project slug (returns `400` if omitted/empty).
  - `folder` *(optional, string)* — Folder path (e.g., `CI/CD`). Defaults to `""` (project root).
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "project_slug": "engineering-playbook",
  "project": "Engineering Playbook",
  "folder": "CI/CD",
  "subfolders": ["GitHub Actions"],
  "articles": [
    {
      "id": "ENG-A-105",
      "title": "CI Caching",
      "project": "Engineering Playbook",
      "project_slug": "engineering-playbook",
      "folder": "CI/CD",
      "author": "Developer",
      "updated_by": "Developer",
      "created_at": "2026-12-26T04:00:00Z",
      "updated_at": "2026-12-26T04:00:00Z",
      "status": "published",
      "visibility": "Visible to article readers",
      "tags": ["ci-cd", "yaml"],
      "callout": null,
      "source": "",
      "order": 100,
      "attachments": [],
      "file_path": "/path/to/kb/projects/engineering-playbook/articles/ENG-A-105--ci-caching.md",
      "excerpt": "Cache pip and npm dependencies...",
      "word_count": 48
    }
  ]
}
```

- **Error Response (`400 Bad Request`):**

```json
{ "error": "project is required" }
```

---

### Projects & Tree Endpoints

#### `GET /api/projects`

Lists all project spaces and their article counts.

- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "projects": [
    {
      "slug": "devkb-guide",
      "name": "DevKB Guide",
      "prefix": "DEV",
      "description": "Documentation and workflows for DevKB Studio & CLI",
      "article_count": 1,
      "created_at": "2026-12-03T18:39:23Z"
    }
  ]
}
```

---

#### `POST /api/projects`

Creates a new project space (or returns the existing project if its `project.json` already exists). Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "name": "Backend Services",
  "prefix": "BE",
  "description": "API design, architecture decisions, and runbooks"
}
```

  - `name` *(required, string)* — Project display name.
  - `prefix` *(optional, string)* — Uppercase article ID prefix (auto-derived from `name` if omitted).
  - `description` *(optional, string)* — Short description.

- **Response Status:** `201 Created`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "project": {
    "slug": "backend-services",
    "name": "Backend Services",
    "prefix": "BE",
    "description": "API design, architecture decisions, and runbooks",
    "created_at": "2026-12-26T04:15:00Z"
  }
}
```

---

#### `GET /api/tree`

Returns the nested `project → folder → article` tree used by the left sidebar.

- **Query Parameters:**
  - `project` *(optional, string)* — Filter to a single project slug.
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "tree": [
    {
      "type": "project",
      "id": "project:devkb-guide",
      "name": "DevKB Guide",
      "slug": "devkb-guide",
      "prefix": "DEV",
      "children": [
        {
          "type": "folder",
          "id": "folder:devkb-guide:Getting Started",
          "name": "Getting Started",
          "path": "Getting Started",
          "project_slug": "devkb-guide",
          "children": [
            {
              "type": "article",
              "id": "DEV-A-101",
              "name": "Getting Started with DevKB & Local AI Models",
              "status": "published",
              "tags": ["devkb", "ollama", "lm-studio", "ai"],
              "folder": "Getting Started",
              "project_slug": "devkb-guide",
              "updated_at": "2026-12-03T18:39:23Z"
            }
          ]
        }
      ]
    }
  ]
}
```

---

### Articles Endpoints

#### `GET /api/articles`

Lists articles across all projects or a single project.

- **Query Parameters:**
  - `project` *(optional, string)* — Project slug filter.
  - `include_body` *(optional, `"0"` | `"1"`)* — Defaults to `"0"`. When `"0"`, returns `excerpt` and `word_count` instead of `body`. When `"1"`, includes full Markdown `body`.
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload (`include_body=0`):**

```json
{
  "articles": [
    {
      "id": "DEV-A-101",
      "title": "Getting Started with DevKB & Local AI Models",
      "project": "DevKB Guide",
      "project_slug": "devkb-guide",
      "folder": "Getting Started",
      "author": "DevKB Team",
      "updated_by": "DevKB Team",
      "created_at": "2026-12-03T18:39:23Z",
      "updated_at": "2026-12-03T18:39:23Z",
      "status": "published",
      "visibility": "Visible to article readers",
      "tags": ["devkb", "ollama", "lm-studio", "ai"],
      "callout": { "type": "tip", "text": "DevKB works 100% locally..." },
      "source": "",
      "order": 100,
      "attachments": [],
      "file_path": "/path/to/kb/projects/devkb-guide/articles/DEV-A-101--getting-started-with-devkb-local-ai-models.md",
      "excerpt": "DevKB stores every Knowledge Base entry as a clean...",
      "word_count": 215
    }
  ]
}
```

---

#### `POST /api/articles`

Creates a new Markdown article (auto-creating the project space if it does not yet exist) and logs a `Created article` (or `AI Generated` if `source` starts with `"ai:"`) activity event. Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "id": "BE-A-200",
  "title": "Rotating JWT Signing Keys",
  "project": "Backend Services",
  "project_slug": "backend-services",
  "folder": "Security/Auth",
  "author": "Alex",
  "status": "published",
  "visibility": "Visible to article readers",
  "tags": ["security", "jwt", "auth"],
  "callout": { "type": "warning", "text": "Keep the previous public key active during rollout." },
  "body": "## Overview\n\nRotate keys using JWKS kid headers.\n",
  "source": "",
  "source_detail": "Created manually",
  "order": 100
}
```

  - All fields have sensible defaults (e.g., `title` defaults to `"Untitled Article"`, `project` to `"Engineering Playbook"`, `id` auto-generates `<PREFIX>-A-<N>` starting at `101`, `body` defaults to a starter template).

- **Response Status:** `201 Created`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:** Same shape as `GET /api/articles/{article_id}` (`{"article": { ... }}`).

---

#### `GET /api/articles/{article_id}`

Returns a single article with its Markdown body, attachments, activity timeline, comments, and computed `[[article_id]]` backlinks.

- **Path Parameters:**
  - `article_id` — e.g., `ENG-A-4330`
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "article": {
    "id": "ENG-A-4330",
    "title": "How to configure non-modal commit to behave like modal",
    "project": "Engineering Playbook",
    "project_slug": "engineering-playbook",
    "folder": "Version control/Git",
    "author": "Developer",
    "updated_by": "Developer",
    "created_at": "2026-12-03T18:39:23Z",
    "updated_at": "2026-12-03T18:39:23Z",
    "status": "published",
    "visibility": "Visible to article readers",
    "tags": ["git", "ide"],
    "callout": null,
    "source": "",
    "order": 100,
    "body": "## Overview\n\n...",
    "attachments": [
      {
        "name": "commit-view-mode.svg",
        "size": 1420,
        "mime": "image/svg+xml",
        "is_image": true,
        "url": "/api/articles/ENG-A-4330/attachments/commit-view-mode.svg"
      }
    ],
    "file_path": "/path/to/kb/projects/engineering-playbook/articles/ENG-A-4330--how-to-configure-non-modal-commit-to-behave-like-modal.md",
    "word_count": 180,
    "activity": [
      {
        "id": "evt-1",
        "article_id": "ENG-A-4330",
        "author": "Developer",
        "action": "Created article",
        "details": "Created in Engineering Playbook/Version control/Git",
        "timestamp": "2026-12-03T18:39:23Z"
      }
    ],
    "comments": [
      {
        "id": "cmt-1",
        "author": "Alex",
        "text": "Verified on IntelliJ 2025.3.",
        "timestamp": "2026-12-04T10:00:00Z"
      }
    ],
    "backlinks": [
      {
        "id": "DEV-A-101",
        "title": "Getting Started with DevKB & Local AI Models",
        "project": "DevKB Guide",
        "project_slug": "devkb-guide",
        "folder": "Getting Started"
      }
    ]
  }
}
```

- **Error Response (`404 Not Found`):** `{"error": "Article not found"}`

---

#### `PUT /api/articles/{article_id}`

Updates an article, renames its file if `title` changed, moves its file and attachments if `project_slug` changed, and records unified diff activity events (`Title updated`, `Content updated`, `Moved folder`). Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:** Partial update object; any subset of fields may be sent:

```json
{
  "title": "Updated Title",
  "project_slug": "backend-services",
  "project": "Backend Services",
  "folder": "Security/Auth",
  "status": "draft",
  "visibility": "Visible to article readers",
  "tags": ["security", "jwt"],
  "callout": { "type": "info", "text": "Updated guidance." },
  "body": "## Overview\n\nUpdated markdown content.\n",
  "updated_by": "Alex",
  "order": 100
}
```

- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:** Full updated article object (`{"article": { ... }}`).
- **Error Responses:** `400 Bad Request` (invalid JSON), `403 Forbidden` (read-only), `404 Not Found` (`"Article not found"`).

---

#### `DELETE /api/articles/{article_id}`

Deletes the article's `.md` file and removes its attachment directory recursively. Blocked in `--readonly` mode (`403`).

- **Request Headers:** None required
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{ "deleted": true }
```

- **Error Responses:** `403 Forbidden` (read-only), `404 Not Found` (`"Article not found"`).

---

### Comments & Attachments Endpoints

#### `POST /api/articles/{article_id}/comments`

Appends a comment to the article and logs a `Commented` activity event. Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "author": "Alex",
  "text": "Works on macOS and Linux."
}
```

  - `text` *(required, string)* — Non-empty comment text.
  - `author` *(optional, string)* — Defaults to `"Developer"`.

- **Response Status:** `201 Created`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "comment": {
    "id": "cmt-1",
    "author": "Alex",
    "text": "Works on macOS and Linux.",
    "timestamp": "2026-12-26T04:20:00Z"
  }
}
```

---

#### `GET /api/articles/{article_id}/attachments/{filename}`

Serves the raw binary content of an attachment.

- **Request Headers:** None required
- **Response Status:** `200 OK`
- **Response Headers:**
  - `Content-Type: <guessed-mime-type>` (falls back to `application/octet-stream`)
  - `Content-Length: <byte-length>`
- **Response Body:** Raw file bytes.
- **Error Response (`404 Not Found`):** `{"error": "Attachment not found"}`

---

#### `POST /api/articles/{article_id}/attachments`

Uploads an attachment to an article. Supports **two request formats** depending on `Content-Type`. Blocked in `--readonly` mode (`403`).

##### Option A: JSON Base64 (or Data URI)

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "filename": "architecture.png",
  "content_base64": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg...",
  "author": "Alex"
}
```

  - `content_base64` accepts either a raw base64 string or a `data:<mime>;base64,...` URI.
  - `filename` defaults to `"attachment.bin"`.

##### Option B: `multipart/form-data`

- **Request Headers:** `Content-Type: multipart/form-data; boundary=----FormBoundary`
- **Request Body:** Standard multipart form with a file part containing a `filename` attribute (parsed via stdlib `email.parser.BytesParser`, no `cgi` dependency).

##### Response (Both Options)

- **Response Status:** `201 Created`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "attachment": {
    "name": "architecture.png",
    "size": 12480,
    "mime": "image/png",
    "is_image": true,
    "url": "/api/articles/ENG-A-4330/attachments/architecture.png"
  }
}
```

---

#### `DELETE /api/articles/{article_id}/attachments/{filename}`

Deletes an attachment file and records an `Attachment removed` activity event. Blocked in `--readonly` mode (`403`).

- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{ "deleted": true }
```

---

### Search Endpoints

#### `GET /api/search`

Searches articles using hybrid keyword + semantic similarity (default) or keyword-only scoring. Note that `body` is stripped from returned search hits.

- **Query Parameters:**
  - `q` *(optional, string)* — Search query. If empty or whitespace, falls back to keyword listing.
  - `project` *(optional, string)* — Filter results to a single project slug.
  - `mode` *(optional, `"hybrid"` | `"keyword"`)* — Defaults to `"hybrid"`.
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "mode": "hybrid",
  "results": [
    {
      "id": "ENG-A-4330",
      "title": "How to configure non-modal commit to behave like modal",
      "project": "Engineering Playbook",
      "project_slug": "engineering-playbook",
      "folder": "Version control/Git",
      "tags": ["git", "ide"],
      "excerpt": "…open Settings | Version Control | Commit and enable the modal dialog…",
      "updated_at": "2026-12-03T18:39:23Z",
      "score": 18.42,
      "semantic_score": 0.552
    }
  ]
}
```

> `semantic_score` is included when `mode=hybrid` and `q` is non-empty.

---

#### `POST /api/search/reindex`

Builds or refreshes `.devkb/embeddings.json` for all articles. Probes `LOCAL_AI_URL/models` for any embedding model (ID containing `"embed"`, e.g. `nomic-embed-text`) and computes embeddings via `/embeddings`; falls back to `local-hash-128` if unavailable. Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:** `{}` (empty object or empty body)
- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "count": 3,
  "backend": "local-hash-128"
}
```

*(Or `"backend": "local_openai:text-embedding-nomic-embed-text-v1.5"` when an LM Studio embedding model is loaded.)*

---

### AI Providers & Local Model Management Endpoints

#### `GET /api/providers`

Returns active provider configuration and masked API key status. **Never returns plaintext API keys.**

- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "active_provider": "ollama",
  "providers": {
    "ollama": {
      "base_url": "http://localhost:11434",
      "model": "llama3.2",
      "has_key": false,
      "key_source": "none",
      "masked_key": ""
    },
    "local_openai": {
      "base_url": "http://localhost:1234/v1",
      "model": "local-model",
      "has_key": false,
      "key_source": "none",
      "masked_key": ""
    },
    "openai": {
      "base_url": "https://api.openai.com/v1",
      "model": "gpt-4o-mini",
      "has_key": true,
      "key_source": "saved",
      "masked_key": "sk-s••••••••9999"
    },
    "anthropic": {
      "base_url": "https://api.anthropic.com",
      "model": "claude-sonnet-4-20250514",
      "has_key": false,
      "key_source": "none",
      "masked_key": ""
    },
    "gemini": {
      "base_url": "https://generativelanguage.googleapis.com",
      "model": "gemini-2.5-flash",
      "has_key": false,
      "key_source": "env",
      "masked_key": "AIza••••••••abcd"
    },
    "openrouter": {
      "base_url": "https://openrouter.ai/api/v1",
      "model": "openai/gpt-4o-mini",
      "has_key": false,
      "key_source": "none",
      "masked_key": ""
    }
  }
}
```

---

#### `POST /api/providers`

Updates `active_provider`, `default_author`, provider `base_url` / `model` values in `.devkb/config.json`, and saves or clears API keys in gitignored `.devkb/secrets.json`. Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "active_provider": "openai",
  "default_author": "Alex",
  "providers": {
    "openai": {
      "base_url": "https://api.openai.com/v1",
      "model": "gpt-4o-mini",
      "api_key": "sk-secret-9999"
    },
    "anthropic": {
      "clear_key": true
    }
  }
}
```

- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:** Same masked structure as `GET /api/providers`.

---

#### `POST /api/providers/probe`

Probes an AI provider endpoint for connectivity and lists available models. Allowed in `--readonly` mode.

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "provider": "ollama",
  "base_url": "http://localhost:11434",
  "api_key": ""
}
```

  - All fields optional; defaults to the configured `active_provider`, its saved `base_url`, and resolved key.

- **Response Status:** `200 OK`
- **Response Payload:**

```json
{
  "ok": true,
  "provider": "ollama",
  "base_url": "http://localhost:11434",
  "models": ["llama3.2:latest", "qwen2.5-coder:7b"]
}
```

- **Error Response (`502 Bad Gateway`):** `{"error": "Could not connect to http://localhost:11434/api/tags: Connection refused"}`

---

#### `GET /api/providers/local-models`

Scans local disks (`lms ls --json`, `~/.lmstudio/models`, `~/.cache/lm-studio/models`, `~/.ollama/models/manifests`) and running local servers (`ollama` & `local_openai`).

- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "models": [
    {
      "id": "qwen/qwen3.8-27b",
      "variant": "qwen/qwen3.8-27b",
      "display_name": "Qwen 3.8 27B",
      "provider": "local_openai",
      "runtime": "lmstudio",
      "status": "loaded",
      "params": "27B",
      "quantization": "Q4_K_M",
      "size_gb": 16.4,
      "can_auto_load": true
    },
    {
      "id": "llama3.2:latest",
      "display_name": "llama3.2:latest",
      "provider": "ollama",
      "runtime": "ollama",
      "status": "installed",
      "params": "",
      "quantization": "",
      "size_gb": null,
      "can_auto_load": false
    }
  ],
  "runtimes": {
    "ollama": { "running": false, "base_url": "http://localhost:11434" },
    "lmstudio": { "running": true, "base_url": "http://localhost:1234/v1", "cli_available": true }
  }
}
```

  - Possible `status` values: `"installed"`, `"running"` (Ollama live), `"loaded"` (LM Studio / OpenAI-compatible live).

---

#### `POST /api/providers/local-load`

Starts the LM Studio local server (`lms server start`) if not running, loads the selected model (`lms load <model> -y`), and updates `config.json` to set `active_provider: "local_openai"` and `local_openai.model`. Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "model": "qwen/qwen3.8-27b",
  "runtime": "lmstudio"
}
```

  - `model` *(required, string)* — Model key/ID.
  - `runtime` *(optional, string)* — Defaults to `"lmstudio"` (only `"lmstudio"` is currently supported).

- **Response Status:** `200 OK`
- **Response Payload:**

```json
{
  "ok": true,
  "model": "qwen/qwen3.8-27b",
  "runtime": "lmstudio",
  "message": "Model loaded successfully"
}
```

---

### AI Studio, Git-Diff, Transform & Ask KB Endpoints

#### `POST /api/ai/generate`

Generates a structured Knowledge Base article from Markdown, source code, text description, and/or vision screenshots (non-streaming). Blocked in `--readonly` mode **only when `save` is `true`**.

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "description": "Cache pip and npm dependencies in GitHub Actions",
  "source_markdown": "# CI Caching\n\n```yaml\nuses: actions/cache@v4\n```\n",
  "source_name": "ci.md",
  "template": "how-to",
  "folder": "CI/CD",
  "project": "Platform",
  "project_slug": "platform",
  "author": "Alex",
  "status": "published",
  "provider": "offline",
  "model": "",
  "base_url": "",
  "api_key": "",
  "image_data_urls": ["data:image/png;base64,iVBORw0KGgo..."],
  "save": true
}
```

  - `template` values: `"how-to"`, `"troubleshooting"`, `"adr"`, `"api-reference"`, `"onboarding"`.
  - `save`: If `true`, persists the article and returns it under `"article"`; otherwise `"article"` is `null`.

- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`
- **Response Payload:**

```json
{
  "generated": {
    "title": "CI Caching",
    "folder": "CI/CD",
    "tags": ["yaml", "ci-cd", "how-to"],
    "callout": {
      "type": "info",
      "text": "Generated with DevKB Offline Synthesizer (How-To Guide). Review and refine steps before publishing."
    },
    "body": "## Overview\n\nCache pip and npm dependencies in GitHub Actions\n\n```yaml\nuses: actions/cache@v4\n```\n",
    "provider_used": "offline",
    "model_used": "devkb-offline-synthesizer"
  },
  "article": {
    "id": "PLAT-A-101",
    "title": "CI Caching",
    "...": "full created article object when save=true, else null"
  }
}
```

---

#### `POST /api/ai/generate/stream`

Same inputs as `POST /api/ai/generate`, but streams tokens over **Server-Sent Events (SSE)**. Blocked in `--readonly` mode **only when `save` is `true`**.

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:** Identical to `POST /api/ai/generate`.
- **Response Status:** `200 OK`
- **Response Headers:**

```http
Content-Type: text/event-stream; charset=utf-8
Cache-Control: no-cache
Connection: close
```

- **SSE Event Sequence:**

```text
event: meta
data: {"type": "meta", "provider": "local_openai", "model": "qwen/qwen3.8-27b"}

event: delta
data: {"text": "{\"title\": \"CI "}

event: delta
data: {"text": "Caching\", ...}"}

event: done
data: {"generated": {"title": "CI Caching", "folder": "CI/CD", "tags": ["ci-cd"], "callout": null, "body": "...", "provider_used": "local_openai", "model_used": "qwen/qwen3.8-27b"}, "article": {"id": "PLAT-A-101", "...": "..."}}
```

- **SSE Error Event (on `AIProviderError` after stream headers are sent):**

```text
event: error
data: {"error": "Could not connect to http://localhost:1234/v1/chat/completions: Connection refused"}
```

---

#### `POST /api/ai/from-git`

Reads recent Git commit logs and diffs from a local repository and synthesizes a Knowledge Base article. Blocked in `--readonly` mode **only when `save` is `true`**.

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "directory": "/path/to/repo",
  "rev_range": "HEAD~5..HEAD",
  "template": "adr",
  "folder": "Changelog & Decisions",
  "project": "Engineering Playbook",
  "provider": "local_openai",
  "model": "",
  "api_key": "",
  "save": true
}
```

  - `directory` defaults to the Knowledge Base root (`store.root`).
  - `rev_range` defaults to `"HEAD~5..HEAD"`.

- **Response Status:** `200 OK`
- **Response Payload:** Same shape as `POST /api/ai/generate` (`{"generated": { ... }, "article": { ... } | null}`).

---

#### `POST /api/ai/transform`

Runs an AI Assist transformation on an existing article body. Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "title": "Zero-Downtime Database Migrations",
  "body": "## Overview\n\nUse expand-and-contract migrations.\n",
  "action": "troubleshooting",
  "provider": "ollama",
  "model": "",
  "base_url": "",
  "api_key": ""
}
```

  - `action` values: `"polish"` (default), `"troubleshooting"`, `"faq"`, `"summarize"`.

- **Response Status:** `200 OK`
- **Response Payload:**

```json
{
  "body": "## Overview\n\nUse expand-and-contract migrations.\n\n## Troubleshooting & Common Pitfalls\n\n...",
  "provider_used": "ollama",
  "model_used": "llama3.2"
}
```

---

#### `POST /api/ai/ask`

Retrieves the top 5 matching articles via hybrid keyword + semantic search and generates a cited answer (non-streaming). Allowed in `--readonly` mode.

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "question": "How do I configure non-modal commit to behave like modal?",
  "project_slug": "",
  "provider": "ollama",
  "model": "",
  "base_url": "",
  "api_key": ""
}
```

  - `question` *(required, string)* — Non-empty question.

- **Response Status:** `200 OK`
- **Response Payload:**

```json
{
  "answer": "Enable modal commit mode in Settings | Version Control | Commit [ENG-A-4330].",
  "citations": [
    {
      "id": "ENG-A-4330",
      "title": "How to configure non-modal commit to behave like modal",
      "project": "Engineering Playbook",
      "folder": "Version control/Git",
      "score": 21.35
    }
  ],
  "provider_used": "ollama",
  "model_used": "llama3.2"
}
```

---

#### `POST /api/ai/ask/stream`

Same as `POST /api/ai/ask`, streaming the answer over **Server-Sent Events (SSE)**. Allowed in `--readonly` mode.

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:** Identical to `POST /api/ai/ask`.
- **Response Headers:** `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control: no-cache`, `Connection: close`
- **SSE Event Sequence:**

```text
event: meta
data: {"type": "meta", "provider": "ollama", "model": "llama3.2"}

event: delta
data: {"text": "Enable modal commit mode "}

event: delta
data: {"text": "in Settings [ENG-A-4330]."}

event: done
data: {"type": "result", "answer": "Enable modal commit mode in Settings [ENG-A-4330].", "citations": [{"id": "ENG-A-4330", "title": "How to configure non-modal commit to behave like modal", "project": "Engineering Playbook", "folder": "Version control/Git", "score": 21.35}], "provider_used": "ollama", "model_used": "llama3.2"}
```

- **Error Responses:** `400 Bad Request` (`"Question is required"` before stream begins), or SSE `event: error` if the provider fails mid-request.

---

### Importer Endpoints

#### `POST /api/import/scan`

Recursively scans a local directory for documentation files (`.md`, `.mdx`, `.txt`, `.rst`) and optionally code/config files (`.py`, `.ts`, `.tsx`, `.js`, `.jsx`, `.go`, `.rs`, `.java`, `.kt`, `.yaml`, `.yml`, `.toml`, `.json`). Ignores `.git`, `node_modules`, `__pycache__`, `.venv`, `venv`, `dist`, `build`, `.next`, `.devkb`, `target`, `.idea`, `.vscode`, hidden folders, and files > 512 KB. Returns up to 80 files. Allowed in `--readonly` mode.

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "directory": "/path/to/repo/docs",
  "include_code": false
}
```

- **Response Status:** `200 OK`
- **Response Payload:**

```json
{
  "files": [
    {
      "path": "/path/to/repo/docs/guides/auth.md",
      "rel_path": "guides/auth.md",
      "folder": "guides",
      "name": "auth.md",
      "extension": ".md",
      "size": 1024,
      "title_hint": "OAuth Flow",
      "preview": "# OAuth Flow\n\nUse PKCE for SPAs.\n"
    }
  ]
}
```

- **Error Response (`404 Not Found`):** `{"error": "Directory does not exist: ..."}`

---

#### `POST /api/import/run`

Imports selected files from a local directory directly into the KB (or synthesizes structured articles via AI when `use_ai: true`). Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "directory": "/path/to/repo/docs",
  "project": "Sample Repo",
  "folder": "Imported",
  "use_ai": false,
  "template": "how-to",
  "provider": "ollama",
  "model": "",
  "api_key": "",
  "selected_paths": ["/path/to/repo/docs/guides/auth.md"]
}
```

  - `selected_paths` accepts absolute paths or relative paths matching `rel_path`. If omitted, imports all discovered files.
  - Note: When `use_ai: true`, `scan_directory` also includes code extensions.

- **Response Status:** `200 OK`
- **Response Payload:**

```json
{
  "created": [
    { "id": "SR-A-101", "title": "OAuth Flow", "...": "full article object" }
  ],
  "count": 1
}
```

---

### Git Sync Endpoints

#### `GET /api/git/status`

Checks if the KB directory is inside a Git repo and lists uncommitted changes under the KB root.

- **Response Status:** `200 OK`
- **Response Payload (inside Git repo):**

```json
{
  "is_git": true,
  "repo_root": "/path/to/dev-knowledge-base",
  "changes": [
    "M  kb/projects/engineering-playbook/articles/ENG-A-102--zero-downtime-database-migrations-checklist.md"
  ],
  "dirty": true
}
```

- **Response Payload (outside Git repo):**

```json
{
  "is_git": false,
  "changes": []
}
```

---

#### `POST /api/git/commit`

Stages all changes inside the KB root (`git add .`) and commits them with the given message. Blocked in `--readonly` mode (`403`).

- **Request Headers:** `Content-Type: application/json`
- **Request Payload:**

```json
{
  "message": "docs(kb): update database migration runbook"
}
```

  - If `message` is omitted/blank, defaults to `"docs(kb): update knowledge base (<UTC ISO timestamp>)"`.

- **Response Status:** `200 OK`
- **Response Payload (committed):**

```json
{
  "committed": true,
  "message": "docs(kb): update database migration runbook",
  "output": "[main abc1234] docs(kb): update database migration runbook\n 1 file changed, 12 insertions(+)"
}
```

- **Response Payload (nothing to commit):**

```json
{
  "committed": false,
  "message": "No uncommitted KB changes."
}
```

---

### Graphify, Repo Pack, Rich Documents, Kroki & Git Hook Endpoints

#### `POST /api/import/scan` & `POST /api/import/sync-project`

- **`POST /api/import/scan`** supports `smart_docs: true` (auto-classifying `PRD`, `ARD`, `ADR`, `API.md`, `Runbook`, `Onboarding`, `OpenAPI`, `.ipynb`, `Graphify` into target KB folders, reporting `sync_status`: `new | updated | unchanged`, and detecting `missing_docs` gaps with `code_signals`) and `workspace_scan: true` (discovering child project directories).
- **`POST /api/import/sync-project`** *(Blocked in `--readonly` mode with `403`.)* accepts `{directory, project, workspace_scan, use_ai, selected_paths, bootstrap_missing, selected_missing, write_repo_docs, dry_run, create_index}` and incrementally creates/updates adapted articles, bootstraps missing docs from codebase signals (`bootstrapped`, optional `repo_files_written`), and builds a `Project Documentation Map` wiki-link index.

#### `GET /api/graph`

Returns articles, tags, wiki-link edges, and optionally codebase AST / Graphify nodes (`include_code=1`) with `documents` edges linking KB articles to the code files they reference.

- **Query Parameters:** `project` *(optional slug)*, `include_code` (`1` or `true`), `workspace` *(optional path)*.
- **Response (`200 OK`):** `{"nodes": [...], "edges": [...], "code_source": "ast-scanner" | "graphify:..."}`

#### `POST /api/diagrams/kroki`

Renders D2, PlantUML, Graphviz/DOT, Excalidraw, BPMN, or C4 diagrams via configured `kroki_url` (default `https://kroki.io`) and caches resulting SVG files in `.devkb/diagram_cache/`.

- **Request Body:** `{"diagram_type": "d2", "source": "a -> b", "kroki_url": "..."}`
- **Response (`200 OK`):** `{"svg": "<svg>...</svg>", "cached": false, "diagram_type": "d2"}`

#### `POST /api/import/graphify`

Imports `graphify-out/graph.json` (if found) or runs the built-in Python/JS/TS/Go AST scanner to generate an Architecture KB article. *(Blocked in `--readonly` mode with `403`.)*

- **Request Body:** `{"path": ".", "project": "Architecture", "folder": "Codebase Graph", "use_ai": false}`
- **Response (`200 OK`):** `{"article": {...}, "nodes": 12, "edges": 8, "source": "ast-scanner"}`

#### `POST /api/import/repo-pack`

Generates a Repomix/Gitingest-style Developer Onboarding Pack article from a repository directory. *(Blocked in `--readonly` mode with `403`.)*

- **Request Body:** `{"directory": ".", "project": "", "folder": "Onboarding", "use_ai": true}`
- **Response (`200 OK`):** `{"article": {...}, "files_packed": 24}`

#### `POST /api/import/rich`

Converts Jupyter `.ipynb` notebooks natively or `.pdf`/`.docx`/`.pptx`/`.xlsx` documents via `markitdown` into a KB article. *(Blocked in `--readonly` mode with `403`.)*

- **Request Body:** `{"filename": "notes.ipynb", "content_base64": "...", "project": "Imported Docs", "folder": "Documents", "use_ai": false}`
- **Response (`200 OK`):** `{"article": {...}, "converter": "ipynb-native"}`

#### `POST /api/git/install-hook`

Installs `.git/hooks/pre-commit` to run `dev-kb check-drift`. *(Blocked in `--readonly` mode with `403`.)*

- **Request Body:** `{"strict": false}`
- **Response (`200 OK`):** `{"installed": true, "hook_path": ".../.git/hooks/pre-commit", "strict": false}`

---

### Export & Static Asset Endpoints

#### `GET /api/export`

Downloads the Knowledge Base as either a standalone HTML bundle or JSON file.

- **Query Parameters:**
  - `format` *(optional, `"html"` | `"json"`)* — Defaults to `"html"`.
  - `project` *(optional, string)* — Filter to a single project slug.
- **Response Status:** `200 OK`
- **Response Headers (`format=html`):**
  - `Content-Type: text/html; charset=utf-8`
  - `Content-Length: <byte-length>`
  - `Content-Disposition: attachment; filename="devkb-export.html"`
- **Response Headers (`format=json`):**
  - `Content-Type: application/json; charset=utf-8`
  - `Content-Length: <byte-length>`
  - `Content-Disposition: attachment; filename="devkb-export.json"`
- **Response Payload (`format=json`):**

```json
{
  "exported_at": "0.1.0",
  "articles": [
    {
      "id": "DEV-A-101",
      "title": "Getting Started with DevKB & Local AI Models",
      "body": "## Overview\n\n...",
      "...": "full article metadata + body"
    }
  ]
}
```

---

#### `GET /{static_path}`

Serves static assets from `devkb/static/` (`index.html`, `app.js`, `markdown.js`, `styles.css`). Unknown paths fall back to `index.html` for SPA routing. Path traversal outside `devkb/static/` is blocked and falls back to `index.html`.

- **Response Status:** `200 OK`
- **Response Headers:** `Content-Type: <mime-type>`, `Content-Length: <byte-length>`

---

### `curl` Examples

```bash
# Health check
curl -s http://127.0.0.1:4173/api/health

# Create an article
curl -s -X POST http://127.0.0.1:4173/api/articles \
  -H "Content-Type: application/json" \
  -d '{"title":"Redis Caching","project":"Engineering Playbook","folder":"Caching","tags":["redis"],"body":"## Overview\n\nUse TTLs.\n"}'

# Upload an attachment via multipart/form-data
curl -s -X POST http://127.0.0.1:4173/api/articles/ENG-A-103/attachments \
  -F "file=@./diagram.png"

# Hybrid search
curl -s "http://127.0.0.1:4173/api/search?q=redis&mode=hybrid"

# Stream AI article generation (SSE)
curl -N -X POST http://127.0.0.1:4173/api/ai/generate/stream \
  -H "Content-Type: application/json" \
  -d '{"provider":"offline","description":"How to tune Postgres autovacuum","template":"how-to","save":false}'

# Export JSON
curl -OJ "http://127.0.0.1:4173/api/export?format=json"
```

---

## 2. MCP (Model Context Protocol) stdio API

Invoked via:

```bash
./dev-kb mcp
./dev-kb mcp --readonly
```

- **Transport:** Line-delimited JSON-RPC 2.0 over `stdin` / `stdout` (one JSON object per line).
- **Protocol Version:** `2024-11-05`
- **Server Info:** `{"name": "dev-kb", "version": "0.1.0"}`
- **Notifications:** Any message without `id` or with `method: "notifications/initialized"` produces no response.

### JSON-RPC Error Codes

| Code | Meaning |
| --- | --- |
| `-32700` | Parse error (invalid JSON line) |
| `-32601` | Method not found |

### Lifecycle Methods

#### `initialize`

Request:
```json
{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "client", "version": "1.0"}}}
```

Response:
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "protocolVersion": "2024-11-05",
    "capabilities": { "tools": {} },
    "serverInfo": { "name": "dev-kb", "version": "0.1.0" }
  }
}
```

#### `ping`

Request:
```json
{"jsonrpc": "2.0", "id": 2, "method": "ping"}
```

Response:
```json
{"jsonrpc": "2.0", "id": 2, "result": {}}
```

#### `tools/list`

Returns all 12 tools (in `--readonly` mode, write tools `create_article`, `update_article`, `verify_article`, and `sync_project_docs` are omitted).

Request:
```json
{"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
```

| Tool Name | Read-Only Available | Required Arguments | Optional Arguments |
| --- | --- | --- | --- |
| `search_kb` | Yes | `query` (string) | `project_slug` (string), `limit` (integer, default `8`) |
| `read_article` | Yes | `article_id` (string) | — |
| `list_articles` | Yes | — | `project_slug` (string) |
| `create_article` | **No** | `title` (string), `body` (string) | `project` (string), `folder` (string), `tags` (string[]) |
| `update_article` | **No** | `article_id` (string) | `title`, `folder`, `body`, `tags` |
| `verify_article` | **No** | `article_id` (string) | `review_days` (integer) |
| `check_drift` | Yes | — | `project_slug` (string), `workspace` (string) |
| `query_code_graph` | Yes | `query` (string) | `workspace` (string) |
| `scan_project_docs` | Yes | `directory` (string) | `project` (string) |
| `sync_project_docs` | **No** | `directory` (string) | `project` (string), `use_ai` (boolean), `workspace_scan` (boolean), `bootstrap_missing` (boolean), `write_repo_docs` (boolean), `dry_run` (boolean) |
| `ask_kb` | Yes | `question` (string) | `project_slug` (string), `provider` (string) |

#### `tools/call`

Request:
```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "method": "tools/call",
  "params": {
    "name": "search_kb",
    "arguments": { "query": "non-modal commit", "limit": 5 }
  }
}
```

Response (success):
```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "result": {
    "content": [
      { "type": "text", "text": "[{\"id\": \"ENG-A-4330\", \"title\": \"...\", \"score\": 18.42}]" }
    ],
    "isError": false
  }
}
```

Response (tool error, e.g. article not found or write attempted in `--readonly`):
```json
{
  "jsonrpc": "2.0",
  "id": 5,
  "result": {
    "content": [
      { "type": "text", "text": "Server is running in read-only mode." }
    ],
    "isError": true
  }
}
```

---

## 3. Upstream External AI Provider APIs

Below are the exact outbound HTTP requests, headers, and payloads that `devkb/ai.py` sends to external/local AI providers. For `localhost`, `127.0.0.1`, and `[::1]`, DevKB disables system HTTP proxies via `urllib.request.ProxyHandler({})`.

### 3.1 Ollama (Local)

- **Default Base URL:** `http://localhost:11434` (env: `OLLAMA_HOST`)

#### List Models — `GET {base_url}/api/tags`
- **Headers:** `Accept: application/json`
- **Timeout:** `5s`
- **Response fields used:** `models[].name`

#### Chat Completion — `POST {base_url}/api/chat`
- **Headers:** `Accept: application/json` (or `text/event-stream, application/json` when streaming), `Content-Type: application/json`
- **Timeout:** `120s`
- **Request Payload:**
```json
{
  "model": "llama3.2",
  "messages": [
    { "role": "system", "content": "..." },
    { "role": "user", "content": "...", "images": ["<base64-without-data-prefix>"] }
  ],
  "stream": false,
  "options": { "temperature": 0.25 }
}
```
  - `images` is added only when vision screenshots are attached.
  - When streaming, `"stream": true` and Ollama emits newline-delimited JSON chunks containing `message.content`.
- **Response fields used:** `message.content`

---

### 3.2 LM Studio / Local OpenAI-Compatible Server

- **Default Base URL:** `http://localhost:1234/v1` (env: `LOCAL_AI_URL`)
- **Optional Auth Header:** `Authorization: Bearer <LOCAL_AI_API_KEY>` (if configured)

#### List Models — `GET {base_url}/models`
- **Headers:** `Accept: application/json`, optional `Authorization: Bearer <api_key>`
- **Timeout:** `8s` (`2s` during embedding probe)
- **Response fields used:** `data[].id`

#### Chat Completions — `POST {base_url}/chat/completions`
- **Headers:** `Accept: application/json` (or `text/event-stream, application/json`), `Content-Type: application/json`, optional `Authorization: Bearer <api_key>`
- **Timeout:** `120s`
- **Request Payload:**
```json
{
  "model": "local-model",
  "messages": [
    { "role": "system", "content": "..." },
    { "role": "user", "content": "..." }
  ],
  "temperature": 0.25,
  "stream": true
}
```
  - `stream` is included only on streaming calls (SSE `data: {...}` ending with `data: [DONE]`).
- **Response fields used:** `choices[0].message.content` (non-stream) or `choices[0].delta.content` (stream).

#### Embeddings — `POST {base_url}/embeddings`
- **Headers:** `Accept: application/json`, `Content-Type: application/json`
- **Timeout:** `10s`
- **Request Payload:**
```json
{
  "model": "text-embedding-nomic-embed-text-v1.5",
  "input": "<article title + folder + tags + body (max 4000 chars)>"
}
```
- **Response fields used:** `data[0].embedding` (array of floats)

---

### 3.3 OpenAI

- **Default Base URL:** `https://api.openai.com/v1`
- **Auth Header:** `Authorization: Bearer <OPENAI_API_KEY>`
- **Endpoints:**
  - `GET {base_url}/models` (lists up to 60 sorted model IDs)
  - `POST {base_url}/chat/completions` (default model: `gpt-4o-mini`; same payload shape as [3.2](#32-lm-studio--local-openai-compatible-server))

---

### 3.4 OpenRouter

- **Default Base URL:** `https://openrouter.ai/api/v1`
- **Headers (non-stream chat):**
```http
Accept: application/json
Content-Type: application/json
Authorization: Bearer <OPENROUTER_API_KEY>
HTTP-Referer: https://github.com/dev-kb/dev-knowledge-base
X-Title: DevKB
```
- **Headers (stream chat & models):** `Accept`, `Content-Type` (for POST), `Authorization: Bearer <OPENROUTER_API_KEY>`
- **Endpoints:**
  - `GET {base_url}/models`
  - `POST {base_url}/chat/completions` (default model: `openai/gpt-4o-mini`)

---

### 3.5 Anthropic Claude

- **Default Base URL:** `https://api.anthropic.com`
- **Headers:**
```http
Accept: application/json
Content-Type: application/json
x-api-key: <ANTHROPIC_API_KEY>
anthropic-version: 2023-06-01
```
  *(On streaming calls, `Accept: text/event-stream, application/json`.)*
- **Model Discovery:** Returns hardcoded defaults (`claude-sonnet-4-20250514`, `claude-3-7-sonnet-latest`, `claude-3-5-haiku-latest`); `ok` reflects whether an API key is present.
- **Messages — `POST {base_url}/v1/messages`:**
```json
{
  "model": "claude-sonnet-4-20250514",
  "max_tokens": 4096,
  "temperature": 0.25,
  "system": "<system prompt>",
  "messages": [
    { "role": "user", "content": "..." }
  ],
  "stream": true
}
```
  - `stream` is included only on streaming calls; DevKB reads SSE `data:` chunks where `type == "content_block_delta"` and extracts `delta.text`.
- **Non-stream response fields used:** Joins `content[].text` where `content[].type == "text"`.

---

### 3.6 Google Gemini

- **Default Base URL:** `https://generativelanguage.googleapis.com`
- **Authentication:** API key passed via query parameter `?key=<GEMINI_API_KEY>`
- **Streaming note:** Currently uses the non-streaming `generateContent` endpoint and emits the completed text as a single SSE `delta` event.

#### List Models — `GET {base_url}/v1beta/models?key={api_key}`
- **Headers:** `Accept: application/json`
- **Filter:** Models whose `supportedGenerationMethods` includes `"generateContent"` (up to 40).

#### Generate Content — `POST {base_url}/v1beta/models/{model}:generateContent?key={api_key}`
- **Headers:** `Accept: application/json`, `Content-Type: application/json`
- **Default Model:** `gemini-2.5-flash`
- **Request Payload:**
```json
{
  "systemInstruction": {
    "parts": [{ "text": "<system prompt>" }]
  },
  "contents": [
    {
      "role": "user",
      "parts": [
        { "text": "<user prompt>" },
        { "inlineData": { "mimeType": "image/png", "data": "<base64>" } }
      ]
    }
  ],
  "generationConfig": {
    "temperature": 0.25
  }
}
```
- **Response fields used:** Joins `candidates[0].content.parts[].text`.

---

### 3.7 Vision Image Payload Formats by Provider

When `image_data_urls` (data URIs such as `data:image/png;base64,...`) are provided to `/api/ai/generate` or `/api/ai/generate/stream`, DevKB adapts the last `user` message for each provider:

| Provider | Message Field Format |
| --- | --- |
| `ollama` | `"images": ["<raw-base64>"]` (strips `data:...;base64,` prefix) |
| `local_openai`, `openai`, `openrouter` | `"content": [{"type": "text", "text": "..."}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}]` |
| `anthropic` | `"content": [{"type": "text", "text": "..."}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "<raw-base64>"}}]` |
| `gemini` | `"parts": [{"text": "..."}, {"inlineData": {"mimeType": "image/png", "data": "<raw-base64>"}}]` |
