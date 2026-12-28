<div align="center">

# DevKB — Developer Knowledge Base Studio & AI CLI

**A Git-native, YouTrack-inspired Knowledge Base for developers with Local AI (LM Studio / Ollama / llama.cpp / vLLM), Cloud AI, Built-in MCP Server, and Static Site Generation.**

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero%20(stdlib)-brightgreen.svg)](#quick-start)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**[Features & How They Work](#features--how-they-work) • [Quick Start](#quick-start) • [CLI Reference](#cli-reference) • [API Reference](API.md) • [FAQ](FAQ.md) • [Contributing](CONTRIBUTING.md)**

</div>

<p align="center">
  <img src="docs/assets/devkb-studio.png" alt="DevKB Studio YouTrack-inspired UI" width="900" />
</p>

---

## Why DevKB?

Developer documentation usually ends up scattered across stale wikis, random `README.md` files, Slack threads, and IDE notes. **DevKB** brings a **JetBrains YouTrack–inspired Knowledge Base** directly into any repository or local workspace — backed by **plain Markdown files with YAML frontmatter** so your entire team's knowledge stays version-controlled in Git with zero database and zero external runtime dependencies.

Instead of forcing developers to write every runbook, ADR, or how-to from scratch, DevKB pairs a rich 3-pane Web Studio with an **AI Studio**, **Ask KB (RAG Q&A)**, **Git-diff synthesis**, and a **Model Context Protocol (MCP) stdio server**. It automatically discovers **locally installed AI models** (LM Studio, Ollama) or connects to **Cloud AI APIs** (OpenAI, Anthropic Claude, Google Gemini, OpenRouter), and works 100% offline with a deterministic **Offline Synthesizer**.

---

## Documentation Map

| Document | Description |
| --- | --- |
| **[README.md](README.md)** | Overview, complete feature list & how each feature works, Quick Start, CLI, Markdown syntax, storage format, and architecture |
| **[API.md](API.md)** | Complete REST API, SSE streaming, Multipart/Base64 uploads, MCP JSON-RPC 2.0, and upstream AI provider API reference with exact headers and request/response payloads |
| **[FAQ.md](FAQ.md)** | Frequently Asked Questions & answers covering setup, storage, AI models, API keys, security, MCP, read-only hosting, static sites, and troubleshooting |
| **[CONTRIBUTING.md](CONTRIBUTING.md)** | Local development setup, architecture map, how to add AI providers or templates, coding guidelines, and PR checklist |
| **[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)** | Community standards and conduct |

---

## Architecture

```mermaid
flowchart LR
    UI["Web Studio (Vanilla ES6 + CSS)"] --> API["ThreadingHTTPServer REST & SSE API"]
    CLI["dev-kb CLI"] --> Store["KnowledgeBaseStore (.md + YAML Frontmatter)"]
    MCP["dev-kb mcp (JSON-RPC 2.0 stdio)"] --> Store
    API --> Store
    API --> Importer["Directory & Markdown Scanner"]
    API --> AI["Unified AI Engine"]
    CLI --> AI
    MCP --> AI
    AI --> Local["Local AI (LM Studio / Ollama / llama.cpp / vLLM)"]
    AI --> Cloud["Cloud APIs (OpenAI / Anthropic / Gemini / OpenRouter)"]
    AI --> Offline["Deterministic Offline Synthesizer"]
```

- **Zero external runtime dependencies**: Runs purely on Python 3.9+ standard library (`http.server.ThreadingHTTPServer`, `urllib.request`, `email.parser`, `difflib`, `subprocess`, `json`, `re`, `html`).
- **Zero-build frontend**: Vanilla ES6 modules (`app.js`, `markdown.js`) + CSS theme variables (`styles.css`) — no Node.js, npm, or bundler required.
- **Git-native persistence**: Articles live as human-readable `.md` files with YAML frontmatter; project metadata, activity logs, and configs live as clean JSON files; attachments live in per-article folders.

---

## Features & How They Work

### 1. YouTrack-Inspired 3-Pane Web Studio

- **Collapsible Primary Navigation Rail**: Quick access to **Knowledge Base**, **AI Studio**, **Ask KB**, **Import Project**, **AI Providers**, **New Project**, **Export HTML**, **Git Sync** (shown automatically inside a Git repo with a live dirty-file count badge), **Theme Toggle** (Dark / Light), and **Rail Collapse**.
- **Hierarchical Multi-Project Tree Sidebar**:
  - Organizes content as `Project Space → Nested Folders → Articles`.
  - Filter projects via dropdown (`All Projects` or a single project) and filter tree entries live via the `Filter tree...` input (auto-expands matching branches).
  - Hover any project or folder row and click **`+`** to create a new article directly inside that path.
  - Project/folder toggle states are tracked smoothly in the UI, and active article ancestors auto-expand when selected.
- **Interactive Breadcrumbs & Folder Overviews**:
  - Displays `Projects / <Project Name> / Knowledge Base / <Folder> / <Article-ID>` with a one-click **Copy Article ID** button (`⧉`).
  - Clicking any project or folder segment opens a **Folder Overview** showing direct subfolders, article cards with excerpts and relative update times, and a **`+ New Article Here`** button.
- **Dark & Light Themes**: Toggle anytime via the rail button or `>` Command Palette.

### 2. Rich Markdown Reader (Zero-Dependency Renderer)

Built in [`devkb/static/markdown.js`](devkb/static/markdown.js), the reader parses and renders GitHub-Flavored Markdown extensions natively:

- **Headings (`#` to `####`)** with auto-generated anchor IDs feeding the toggleable **"On This Page" Table of Contents** (`H2` and `H3`).
- **Callout Banners**: Blockquotes starting with `[!NOTE]`, `[!TIP]`, `[!WARNING]`, `[!IMPORTANT]`, `[!CAUTION]`, `[!INFO]`, or `[!DEPRECATED]` render as styled YouTrack-like callout banners.
- **Article-Level Callout**: Optional frontmatter `callout: {"type": "info|tip|warning", "text": "..."}` renders above the article body.
- **Live Mermaid & Kroki Diagram Rendering**:
  - Fenced `mermaid` blocks render offline as themed SVGs for `flowchart` / `graph` (`LR`, `RL`, `TD`, `TB`), `sequenceDiagram`, `stateDiagram` / `stateDiagram-v2`, `classDiagram`, and `erDiagram`.
  - Fenced `d2`, `plantuml`, `puml`, `graphviz`, `dot`, `excalidraw`, `bpmn`, `c4plantuml`, `structurizr`, `svgbob`, and `pikchr` blocks render via configurable Kroki (`kroki_url`, default `https://kroki.io`) with automatic SVG disk caching in `.devkb/diagram_cache/`.
- **Interactive Mind Map (`🧠`)**: Toggle a Markmap-style horizontal heading tree at the top of any article; click any node to scroll to that section.
- **Syntax-Highlighted Code Blocks**: Supports fenced code blocks (including indented blocks inside lists) with token highlighting (strings, comments, keywords, numbers, function calls), language badge, and a one-click **Copy** button.
- **Wiki-Links & Automatic Backlinks**:
  - Write `[[ENG-A-4330]]` or `[[ENG-A-4330|Non-modal Commit Guide]]` to link to any article.
  - DevKB automatically scans all articles and renders a **"Referenced By"** section at the bottom of the target article listing every article linking to it.
- **GFM Tables, Task Lists, Inline Formatting, Links & Images**: Pipe tables, `- [x]` / `- [ ]` checkboxes, ordered/unordered lists, `**bold**`, `*italic*`, `~~strikethrough~~`, `` `inline code` ``, horizontal rules, and lazy-loaded images.
- **Article Metadata Bar & Reading Actions**:
  - Shows creator, last updater, relative timestamps, estimated reading time (200 wpm), visibility/status pill (`Published` / `Draft`), tag chips (`#tag`), **Edit**, **Copy Markdown**, **Download `.md`**, **Delete Article**, and **Table of Contents** toggle.
  - URL hash routing (`#ENG-A-4330`) lets you bookmark or share direct links to specific articles.

### 3. Split-Pane Live Markdown Editor

- **Live Side-by-Side Preview**: Edit Markdown on the left and see the rendered output instantly on the right.
- **Metadata Fields**: Edit **Title**, **Folder Path** (moving an article updates its folder immediately), **Tags** (comma-separated), and **Status** (`published`, `draft`, `archived`).
- **Formatting Toolbar**: One-click inserts for **Bold**, *Italic*, `inline code`, **H2**, **H3**, **Code Block**, **Callout**, **Checklist**, and **Table**.
- **Clipboard Screenshot Paste**: Paste an image directly from your clipboard (`Cmd/Ctrl+V`) into the editor — DevKB uploads it as an attachment (`paste-<timestamp>.png`) and automatically inserts `![paste-...png](/api/articles/<ID>/attachments/paste-...png)` at your cursor.
- **Editor Shortcuts**: `Tab` inserts two spaces; `Cmd/Ctrl+S` saves immediately.

### 4. Attachments Gallery & Lightbox

- **Multi-File Drag-and-Drop & File Picker**: Upload images, SVGs, diagrams, logs, PDFs, or any binary file directly on an article page (up to 25 MB per request).
- **Safe Filename Handling**: Strips path traversal and unsafe characters; auto-appends `_1`, `_2`, etc. to prevent silent overwrites.
- **Thumbnail Gallery & Lightbox Modal**: Image attachments show thumbnails; other files show uppercase extension badges. Clicking any card opens a lightbox preview with:
  - **Copy Markdown Embed** (`![name](url)` for images, `[name](url)` for files)
  - **Download**
  - **Delete** (hidden in read-only mode)
- **Automatic Cleanup & Project Moves**: Moving an article to another project moves its attachment directory; deleting an article deletes its attachments.

### 5. Activity Log, Revision Diffs & Developer Comments

- **Automatic Event Tracking**: Every article creation, AI generation, title edit, body edit, folder move, attachment upload/delete, and comment is recorded in `kb/.devkb/activity.json`.
- **Expandable Unified Diffs**: When an article's title or body changes, DevKB computes a `difflib.unified_diff` (up to 120 lines displayed in UI) and renders a collapsible **`› Details`** panel with color-coded additions (`+`), deletions (`-`), and hunk headers (`@@`).
- **Filter Tabs**: Switch between **All Activity**, **Revisions**, **Attachments**, and **Comments**.
- **Comment Composer**: Post developer notes directly below the timeline.

### 6. Hybrid Search (SQLite FTS5 + Semantic Vectors) & `Cmd/Ctrl+K` Command Palette

- **Hybrid Ranking**: Combines **SQLite FTS5 BM25** full-text search (`.devkb/index.db`) and weighted keyword matching (`store.search()`) with vector cosine similarity (`hybrid_search()`):
  - Keyword weights: exact query in ID (`+12`), exact query in title (`+10`), term in title (`+4`), tags (`+3`), folder (`+2`), body hits + SQLite FTS5 BM25 rank boost.
  - Semantic score: cosine similarity × `8.0` against chunked vectors in `.devkb/embeddings.json`.
- **Local Embedding Support with Zero-Config Fallback**:
  - Clicking **Reindex** (or calling `POST /api/search/reindex`) probes your configured Local OpenAI endpoint (e.g., LM Studio `http://localhost:1234/v1/models`) for any model whose ID contains `embed` (such as `nomic-embed-text`) and computes embeddings via `/embeddings`.
  - If no local embedding model is loaded, it seamlessly falls back to a deterministic 128-dimensional local hash vector (`local-hash-128`) built from word tokens and character trigrams.
  - Initial search auto-builds the fast offline index if `.devkb/embeddings.json` does not exist yet so search never blocks on HTTP timeouts.
- **Command Palette (`Cmd/Ctrl+K`)**:
  - Focuses the top search box; type any query for live hybrid search (150 ms debounce).
  - Leave empty or start with **`>`** to access quick actions: **Open AI Studio**, **New Article**, **Configure AI Providers**, **Reindex Semantic Search**, **Ask Knowledge Base**, **Toggle Theme**, and **Export HTML Bundle** (write actions are hidden in `--readonly` mode).
  - Navigate results with `↑` / `↓`, execute with `Enter`, dismiss with `Esc`.

### 7. Local-First AI Model Auto-Discovery & Management

DevKB automatically detects models available on your machine without manual configuration:

- **LM Studio**:
  - Runs `lms ls --json` (searching `PATH` and `~/.lmstudio/bin/lms`), filtering out embedding-only models and returning variant, display name, parameter count, quantization, and size in GB.
  - Falls back to scanning `~/.lmstudio/models` and `~/.cache/lm-studio/models` for `.safetensors` / `.gguf` files if `lms` CLI is not installed.
  - Probes the running server at `LOCAL_AI_URL` (`http://localhost:1234/v1/models`) to mark models as `loaded`.
  - **One-Click Load in LM Studio**: Calls `lms server start` and `lms load <model_id> -y`, then sets `active_provider` to `local_openai` and saves the selected model.
- **Ollama**:
  - Scans local manifests under `~/.ollama/models/manifests/registry.ollama.ai/library`.
  - Probes the running Ollama server at `OLLAMA_HOST` (`http://localhost:11434/api/tags`) to mark models as `running`.
- **Proxy Bypass for Localhost**: All requests to `localhost`, `127.0.0.1`, and `[::1]` automatically bypass system HTTP/HTTPS proxies so corporate proxy settings do not break local LLM calls.

### 8. AI Studio, Vision, Git-Diff Synthesis & AI Assist

- **7 Built-In Article Templates**:
  | Template Key | Name | Outline |
  | --- | --- | --- |
  | `how-to` | How-To Guide | Overview / Goal, Prerequisites, Step-by-Step Instructions, Configuration / Code Example, Verification, Related Notes |
  | `troubleshooting` | Troubleshooting & Runbook | Symptom / Error Message, Root Cause, Quick Workaround, Permanent Solution, Prevention & Monitoring |
  | `adr` | Architecture Decision (ADR) | Status & Context, Decision Drivers, Considered Options, Chosen Decision, Consequences & Follow-ups |
  | `api-reference` | API / CLI Reference | Overview, Authentication, Endpoints / Commands, Request & Response Examples, Error Handling |
  | `onboarding` | Project Onboarding | Project Purpose, Architecture Overview, Local Setup, Running Tests, Common Workflows |
  | `prd` | Product Requirements (PRD) | Problem Statement & Goals, User Personas & Stories, Functional Requirements, Non-Functional Requirements, Success Metrics & Milestones, Open Questions |
  | `ard` | Architecture Requirements (ARD) | System Context & Goals, High-Level Architecture & Diagram, Components & Data Flow, API & Integration Contracts, Security, Reliability & Scale, Risks & Trade-offs |
- **From Markdown / Prompt / Vision Tab**:
  - Drop or upload `.md`, `.mdx`, `.txt`, `.py`, `.ts`, `.js`, `.go`, `.json`, `.yaml`, `.yml`, or `.rst` files (source capped at 18,000 chars sent to LLM).
  - Attach a screenshot or diagram image (**Vision-to-Article**) — automatically formatted for Ollama (`images`), OpenAI / LM Studio / OpenRouter (`image_url`), Anthropic (`image.source`), and Gemini (`inlineData`).
  - Streams live tokens over **Server-Sent Events (SSE)** (`POST /api/ai/generate/stream`) before parsing the structured JSON article (`title`, `folder`, `tags`, `callout`, `body`) and saving it with frontmatter and an `AI Generated` activity event.
- **From Git Diff / Commits Tab (`from-git`)**:
  - Runs `git log --oneline -n 15 <range>` and `git diff --stat --patch <range>` (falls back to latest commits if the repo has fewer commits than `<range>`).
  - Sends commit summary + up to 14,000 chars of diff to synthesize an ADR, changelog, or troubleshooting guide.
- **One-Click AI Assist Transforms** (inside any article's `✨ AI Assist ⌄` menu):
  - `polish`: Improve clarity, structure, headings, and formatting while preserving technical details and code.
  - `troubleshooting`: Append a practical **Troubleshooting & Common Pitfalls** section.
  - `faq`: Append a concise **Frequently Asked Questions** section.
  - `summarize`: Prepend a `> [!TIP]` **TL;DR** callout while keeping the body intact.
  - Each transform automatically saves a new revision and records a unified diff in the article's Activity Timeline.
- **Deterministic Offline Synthesizer (`--provider offline`)**:
  - Requires zero LLM, zero internet, and zero API keys.
  - Extracts titles from H1/first line/filename, infers technical tags from fenced code languages and keywords (`docker`, `kubernetes`, `git`, `python`, `typescript`, `react`, `postgres`, `ollama`, `api`, `auth`, `ci-cd`), structures template sections, and handles all AI Assist actions and Ask KB summaries deterministically.

### 9. Ask KB (RAG Q&A with Citations)

- Retrieves the top 5 matching articles via `hybrid_search()`.
- Clips each article body to 3,500 characters and instructs the configured AI model to answer **strictly from KB context** with inline article ID citations like `[ENG-A-101]`.
- Streams token deltas in real time over SSE (`POST /api/ai/ask/stream`).
- Displays clickable citation pills below the answer that jump straight to the referenced articles.
- In `offline` mode, returns formatted excerpts of the top 3 matching articles.

### 10. Smart Project Sync, Graphify, Repo Pack & Rich Importers

- **⚡ Smart Project Sync (`./dev-kb sync-project` & **Import Docs** modal)**:
  - Automatically scans repositories (or entire multi-repo workspaces via `--workspace-scan`) for engineering docs: `PRD.md` → `Product / PRD`, `ARD.md`/`ARCHITECTURE.md`/`RFC-*` → `Architecture / ARD & Design`, `ADR-*` → `Architecture / Decisions (ADR)`, `API.md` & `openapi.*`/`swagger.*` → `API Reference`, `RUNBOOK*` → `Operations / Runbooks`, `README.md`/`CONTRIBUTING.md` → `Getting Started`, `.ipynb` notebooks, and `graphify-out/graph.json`.
  - **Missing Doc Gap Detection & Auto-Bootstrap (`--bootstrap-missing`, auto-enabled when zero docs exist)**: Extracts real codebase signals (`package.json`, `pyproject.toml`, `go.mod`, `Dockerfile`, `.env.example`, HTTP/CLI routes, AST/Graphify modules) to generate missing **Onboarding**, **ARD** (with Mermaid diagram), **API Reference**, **Runbook**, and optional **[REVIEW NEEDED] PRD Draft** articles inside DevKB (and optionally writes missing `.md` files back into the repo via `--write-repo-docs` without overwriting existing files).
  - Uses SHA-256 `source_hash` tracking to create new articles, update modified docs **in place** (preserving article IDs, comments, attachments, and Activity diffs), skip unchanged files, and auto-generate a `Project Documentation Map` with `[[ID]]` wiki-links.
- **Graphify / AST Architecture Importer (`from-graphify`)**: Reads `graphify-out/graph.json` when present or falls back to DevKB's built-in Python/JS/TS/Go AST scanner.
- **Repository Onboarding Pack (`pack`)**: Compresses a repository's file tree and key source/config files (`Repomix`/`Gitingest`-style) into a single Developer Onboarding article.
- **Notebooks & Documents (`import-doc`)**: Converts `.ipynb` natively (zero dependencies) or `.pdf`, `.docx`, `.pptx`, `.xlsx` via optional `markitdown`.
- **Directory, OpenAPI & GitHub URL Importers**: Includes manual directory import (`--ai` or verbatim), OpenAPI JSON/YAML spec expansion, and GitHub Issue/PR/blob URL imports (`import-url`).

### 11. Git Sync, Pre-Commit Drift Hook & Read-Only Hosting Mode

- **Built-in Git Sync**: Detects Git repositories (`git rev-parse --show-toplevel` and `git status --porcelain .`), supports `Initialize Git`, `Save Remote`, `Commit KB Changes`, `Push to Origin`, and one-click `🛡 Install Drift Hook` (`./dev-kb install-hook`).
- **Read-Only Mode (`--readonly`)**:
  - Hides editing, creation, AI Studio, Import, Providers, New Project, and Git Sync controls in the UI, displaying a **Read-Only** badge.
  - Enforced server-side: returns `403 Forbidden` on all mutating endpoints (and on `save: true` AI generation requests) while still allowing browsing, search, Ask KB, exporting, and non-saving AI previews.
  - Also supported in the MCP server (`dev-kb mcp --readonly`), removing write tools (`create_article`, `update_article`, `verify_article`, `sync_project_docs`) from `tools/list` and blocking calls to them.

### 12. Built-In MCP Server (`dev-kb mcp`)

- Zero-dependency **Model Context Protocol (MCP)** server over **line-delimited JSON-RPC 2.0 `stdin`/`stdout`** (`protocolVersion: "2024-11-05"`).
- Lets coding agents (Claude Code, Cursor, Antigravity, etc.) search, read, create, verify, drift-check, query code blast-radius, and auto-sync project docs.
- Exposed tools (12 total): `search_kb`, `read_article`, `list_articles`, `create_article`, `update_article`, `ask_kb`, `check_drift`, `verify_article`, `capture_error`, `query_code_graph`, `scan_project_docs`, `sync_project_docs` (see [API.md](API.md#2-mcp-model-context-protocol-stdio-api)).

### 13. Export & Multi-Page Static Site Generator

- **Single-File HTML Bundle** (`dev-kb export --format html` or `GET /api/export?format=html`): Self-contained dark-themed HTML file with sticky sidebar navigation and all articles.
- **JSON Export** (`dev-kb export --format json` or `GET /api/export?format=json`): Full structured export including metadata and Markdown bodies.
- **Multi-Page Static Site Generator** (`dev-kb build-site --out ./dist-docs`):
  - Generates `index.html` with article cards, `articles/<ID>.html` for every article, `style.css`, client-side live filter input, `search-index.json`, and copies all attachments under `attachments/<ID>/`.
  - Ready to deploy directly to GitHub Pages, Netlify, Cloudflare Pages, or S3.

### 14. Interactive Force-Directed Knowledge Graph

- Force-directed SVG graph (`🕸 Knowledge Graph` modal) supporting drag-to-move nodes, viewport pan & zoom, live filter search, and 1-hop neighborhood highlighting.
- Toggle **Include Code Modules & Symbols** (`/api/graph?include_code=1`) to overlay `Graphify` / AST code nodes and `documents` edges alongside article `[[ID]]` wiki-links and `#tag` relationships.

### 15. AST-Aware Drift Audit & Verification Freshness

- Articles track `verified_at` and `review_days` freshness (`✓ Verify` button or `./dev-kb verify <ID>`).
- `./dev-kb check-drift` and the **🛡 Drift Audit** modal verify backticked file paths AND backticked `` `symbol()` `` references against workspace AST symbols alongside overdue review cycles.

---

## Quick Start

### 1. Clone & Launch (No `npm` or `pip` dependencies required)

```bash
git clone https://github.com/sunilbvb/dev-knowledge-base.git
cd dev-knowledge-base
./dev-kb serve
```

Open **`http://127.0.0.1:4173`** in your browser.

### 2. Optional: Install `dev-kb` Globally

```bash
pip install -e .
dev-kb serve --port 4173
```

### 3. Optional: Connect a Local AI Model

- **LM Studio**: Download any model in LM Studio. DevKB discovers it automatically in **AI Providers** and **AI Studio** — click **Load in LM Studio** to start the local server and load it in one click.
- **Ollama**:
  ```bash
  ollama serve
  ollama pull llama3.2
  ```
- **Check connectivity**:
  ```bash
  ./dev-kb doctor
  ./dev-kb models
  ```

---

## CLI Reference

### Global Flags

| Flag | Description |
| --- | --- |
| `--version` | Show version (`dev-kb 0.1.0`) and exit |
| `--kb <path>` | Path to Knowledge Base directory (defaults to `./kb`, or `./.devkb-store` if `./kb` does not exist and `./.devkb-store` exists) |

### Subcommands

| Command | Arguments & Flags | Description |
| --- | --- | --- |
| `init` | `--project <name>` (default: `"Engineering Playbook"`), `--author <name>` | Initialize `.devkb/`, `projects/`, and an initial project space |
| `serve` | `--host <host>` (default: `127.0.0.1`), `--port <port>` (default: `4173`), `--verbose`, `--readonly` | Launch the Web Studio & REST/SSE API server |
| `generate` | `--file/-f <path>`, `--desc/-d <text>`, `--project <name>`, `--folder <path>`, `--template <how-to\|troubleshooting\|adr\|api-reference\|onboarding\|prd\|ard>`, `--provider <name>`, `--model <name>`, `--api-key <key>`, `--dry-run` | Generate a structured KB article from a file and/or description |
| `import` | `<directory>`, `--project <name>` (default: `"Imported Docs"`), `--folder <path>`, `--ai`, `--provider <name>`, `--model <name>` | Scan a project directory and import docs (or synthesize with AI via `--ai`) |
| `sync-project` | `[directory]` (default: `.`), `--project <name>`, `--workspace-scan`, `--ai`, `--dry-run`, `--no-index`, `--bootstrap-missing`, `--no-bootstrap`, `--write-repo-docs`, `--provider <name>`, `--model <name>` | Smart-scan project docs (`PRD`, `ARD`, `ADR`, `API.md`, `Runbooks`, `OpenAPI`, `.ipynb`) and auto-generate missing docs from code when absent |
| `list` | `--project <slug>`, `--json` | List articles (human-readable or JSON) |
| `search` | `<query>`, `--project <slug>` | Run hybrid keyword + semantic search |
| `ask` | `<question>`, `--provider <name>`, `--model <name>`, `--api-key <key>` | Ask a natural-language question with cited KB sources |
| `export` | `--format <html\|json>` (default: `html`), `--project <slug>`, `--out <file>` (required) | Export standalone HTML bundle or JSON file |
| `build-site` | `--out <dir>` (required), `--project <slug>` | Build a deployable multi-page static docs site with `search-index.json` |
| `from-git` | `[directory]` (default: `.`), `--range <rev_range>` (default: `HEAD~5..HEAD`), `--project <name>`, `--folder <path>` (default: `"Changelog & Decisions"`), `--template <key>` (default: `adr`), `--provider <name>`, `--model <name>`, `--dry-run` | Synthesize a KB article from recent Git commits and diffs |
| `check-drift` | `--workspace <dir>`, `--strict` | Audit articles for missing files, missing AST symbols, and stale verification |
| `verify` | `<article_id>`, `--review-days <days>` | Mark an article as freshly verified |
| `capture` | `--file <path>`, `--cmd <command>`, `--no-save`, `--provider <name>` | Turn terminal error/log output into a Troubleshooting article |
| `import-openapi` | `<spec>`, `--project <name>`, `--folder <path>`, `--ai`, `--provider <name>` | Import OpenAPI / Swagger JSON or YAML into API Reference articles |
| `import-url` | `<url>`, `--project <name>`, `--folder <path>`, `--template <key>`, `--no-ai` | Import GitHub Issue/PR, raw file, or web page into the KB |
| `from-graphify` | `[path]` (default: `.`), `--project <name>`, `--folder <path>`, `--ai`, `--provider <name>`, `--model <name>` | Import Graphify `graphify-out/graph.json` or repo AST architecture map into KB |
| `pack` | `[directory]` (default: `.`), `--project <name>`, `--folder <path>`, `--no-ai`, `--provider <name>`, `--model <name>` | Pack a repository (`Repomix`/`Gitingest`-style) into a Developer Onboarding Pack |
| `import-doc` | `<file>`, `--project <name>`, `--folder <path>`, `--ai`, `--provider <name>`, `--model <name>` | Convert `.ipynb` natively or `.pdf`/`.docx`/`.pptx`/`.xlsx` via `markitdown` into KB |
| `install-hook` | `--strict` | Install a Git pre-commit hook running `./dev-kb check-drift` |
| `doctor` | `--provider <name>` | Probe configured AI providers, endpoints, and installed local models |
| `models` | `--json` | List installed and running local AI models (LM Studio & Ollama) |
| `mcp` | `--readonly` | Start the MCP JSON-RPC 2.0 stdio server for coding agents |

### Common CLI Examples

```bash
# Initialize a Knowledge Base workspace in any repository
./dev-kb init --project "My Service" --author "Alex"

# List locally installed AI models (LM Studio & Ollama)
./dev-kb models
./dev-kb models --json

# Check AI provider connectivity & endpoints
./dev-kb doctor
./dev-kb doctor --provider local_openai

# Generate a KB entry from a Markdown file using a local model
./dev-kb generate --file ./README.md --project "My Service" --provider local_openai --model qwen/qwen3.8-27b

# Generate from a description using a Cloud API key (or preview with --dry-run)
OPENAI_API_KEY="sk-..." ./dev-kb generate \
  --desc "How to rotate JWT signing keys with zero downtime" \
  --template how-to \
  --folder "Security/Auth" \
  --provider openai

# Scan & import docs from another project (add --ai to synthesize structured KB articles)
./dev-kb import /path/to/repo/docs --project "Service Docs" --ai

# List & search articles
./dev-kb list --json
./dev-kb search "non-modal commit"

# Ask a question across your Knowledge Base
./dev-kb ask "How do I configure non-modal commit to behave like modal?"

# Export standalone HTML/JSON or build a multi-page static docs site
./dev-kb export --format html --out ./devkb-docs.html
./dev-kb export --format json --out ./devkb-docs.json
./dev-kb build-site --out ./dist-docs

# Generate an ADR / changelog article from recent Git commits
./dev-kb from-git . --range HEAD~5..HEAD --project "Engineering Playbook"

# Import Graphify / AST architecture graph, pack repo onboarding docs, or convert notebooks/PDFs
./dev-kb from-graphify . --project "Architecture"
./dev-kb pack . --project "My Service"
./dev-kb import-doc ./analysis.ipynb --project "Data Science"

# Smart-scan a project (PRD, ARD, ADR, API.md, Runbook, OpenAPI) and adapt DevKB incrementally
./dev-kb sync-project /path/to/my-service --dry-run
./dev-kb sync-project /path/to/my-service
./dev-kb sync-project /path/to/code-only-repo --bootstrap-missing --write-repo-docs --ai
./dev-kb sync-project /path/to/workspace --workspace-scan

# Check code-to-docs drift (paths + AST symbols) & install Git pre-commit hook
./dev-kb check-drift --workspace .
./dev-kb install-hook

# Run in read-only mode for team browsing, or expose MCP tools to coding agents
./dev-kb serve --readonly
./dev-kb mcp
./dev-kb mcp --readonly
```

---

## Keyboard Shortcuts

| Shortcut | Context | Action |
| --- | --- | --- |
| `Cmd/Ctrl + K` | Global | Focus Hybrid Search & `>` Command Palette |
| `↑` / `↓` | Search / Command Palette | Navigate results or commands |
| `Enter` | Search / Command Palette | Open selected article or execute command |
| `E` | Reader View (not typing, not read-only) | Enter Split-Pane Editor for active article |
| `Cmd/Ctrl + S` | Split-Pane Editor | Save article changes |
| `Tab` | Split-Pane Editor | Insert two spaces |
| `Cmd/Ctrl + V` | Split-Pane Editor (image in clipboard) | Upload screenshot as attachment & insert Markdown image embed |
| `Esc` | Global | Close modal or dismiss search dropdown |

---

## Markdown Syntax Extensions

````markdown
> [!NOTE]
> Informational note banner (also supports TIP, WARNING, IMPORTANT, CAUTION, INFO, DEPRECATED).

Link to another article: [[ENG-A-4330]] or [[ENG-A-4330|Custom Link Label]]

- [x] Completed checklist item
- [ ] Open checklist item

```mermaid
flowchart LR
  A["Source"] --> B["DevKB AI"]
  B --> C["Markdown Article"]
```

```d2
client -> server: POST /api/diagrams/kroki
server -> cache: SVG Disk Cache
```
````

> [!TIP]
> Click the **🧠** button in any article header to toggle an interactive **Markmap-style Mind Map** built from its headings. Also supports `plantuml`, `puml`, `graphviz`, `dot`, `excalidraw`, `bpmn`, `c4plantuml`, `structurizr`, `svgbob`, and `pikchr` via Kroki (`kroki_url`).

---

## AI Providers & Environment Variables

| Provider Key | Default Base URL | Env Variable (API Key) | Default Model |
| --- | --- | --- | --- |
| `ollama` | `http://localhost:11434` (`OLLAMA_HOST`) | Not required | `llama3.2` |
| `local_openai` | `http://localhost:1234/v1` (`LOCAL_AI_URL`) | `LOCAL_AI_API_KEY` (optional) | `local-model` |
| `openai` | `https://api.openai.com/v1` | `OPENAI_API_KEY` | `gpt-4o-mini` |
| `anthropic` | `https://api.anthropic.com` | `ANTHROPIC_API_KEY` | `claude-sonnet-4-20250514` |
| `gemini` | `https://generativelanguage.googleapis.com` | `GEMINI_API_KEY` | `gemini-2.5-flash` |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `openai/gpt-4o-mini` |
| `offline` | `local-synthesizer` | Not required | `devkb-offline-synthesizer` |

### API Key Resolution Order

1. **Inline per-request key** (`--api-key` CLI flag or `api_key` in REST request body)
2. **Saved key** in `kb/.devkb/secrets.json` (gitignored, written when saving keys in the UI or via `POST /api/providers`)
3. **Environment variable** listed above

> **Security Note:** Saved keys are never committed to Git (`.devkb/secrets.json` and `.devkb/embeddings.json` are in `.gitignore`) and are masked in all API and UI responses (e.g. `sk-s••••••••9999`).

---

## Storage Layout & Frontmatter Schema

```text
kb/
├── .devkb/
│   ├── config.json         # Workspace settings, Kroki URL & AI provider URLs/models (safe to commit)
│   ├── activity.json       # Revision diffs, activity events, and comments
│   ├── secrets.json        # Saved Cloud AI API keys / locker:// URIs (GITIGNORED)
│   ├── embeddings.json     # Cached semantic search vectors (GITIGNORED)
│   ├── index.db            # Cached SQLite FTS5 BM25 search index (GITIGNORED)
│   └── diagram_cache/      # Cached Kroki SVG diagrams (GITIGNORED)
└── projects/
    └── <project-slug>/
        ├── project.json    # Project name, slug, ID prefix, description, created_at
        ├── articles/
        │   └── <ID>--<slug>.md
        └── attachments/
            └── <ID>/
                └── <filename>
```

Example article frontmatter:

```yaml
---
id: "ENG-A-101"
title: "Zero-Downtime Database Migrations Checklist"
project: "Engineering Playbook"
project_slug: "engineering-playbook"
folder: "Operations/Database"
author: "Developer"
updated_by: "Developer"
created_at: "2026-12-03T18:39:23Z"
updated_at: "2026-12-03T18:39:23Z"
verified_at: "2026-12-28T00:00:00Z"
review_days: 90
status: "published"
visibility: "Visible to article readers"
tags: ["postgres", "migrations", "runbook"]
callout: {"type": "warning", "text": "Always test migrations on a staging snapshot first."}
source: "sync:RUNBOOK.md"
doc_type: "runbook"
source_path: "RUNBOOK.md"
source_hash: "a1b2c3d4e5f67890"
order: 100
---
```

---

## Configuring MCP in Coding Agents

Add DevKB as a stdio MCP server in Claude Code, Cursor, or any MCP-compatible client:

```json
{
  "mcpServers": {
    "dev-kb": {
      "command": "/path/to/dev-knowledge-base/dev-kb",
      "args": ["--kb", "/path/to/dev-knowledge-base/kb", "mcp"]
    }
  }
}
```

Use `"mcp", "--readonly"` to restrict agents to read-only tools (`search_kb`, `read_article`, `list_articles`, `ask_kb`).

---

## Project Structure

```text
dev-knowledge-base/
├── dev-kb                  # Executable CLI entrypoint
├── pyproject.toml          # Packaging & `dev-kb` console script
├── README.md               # Main overview, features, CLI & usage guide
├── API.md                  # Full REST, SSE, MCP & upstream AI provider API reference
├── FAQ.md                  # Comprehensive Frequently Asked Questions & answers
├── CONTRIBUTING.md         # Contribution guide & architecture notes
├── CODE_OF_CONDUCT.md      # Community code of conduct
├── LICENSE                 # MIT License
├── devkb/
│   ├── __init__.py         # Package version (__version__ = "0.1.0")
│   ├── cli.py              # CLI commands (init, serve, generate, import, sync-project, from-graphify, pack, import-doc, import-openapi, import-url, capture, check-drift, install-hook, verify, list, search, ask, export, doctor, models, build-site, from-git, mcp)
│   ├── store.py            # Markdown + frontmatter store, tree, backlinks, SQLite FTS5, Graphify/AST code graph, freshness, dkl locker:// keys, git hooks/sync, static site builder
│   ├── ai.py               # Local model discovery, SSE streaming, vision, chunked embeddings, Kroki SVG caching, AST symbol drift detector, error capture, git-diff AI & cloud providers
│   ├── importer.py         # Smart Project Sync (PRD/ARD/ADR/API/Runbook), multi-repo discovery, Graphify importer, Repo Pack, Notebook/.ipynb & MarkItDown importer, OpenAPI & GitHub URL importer
│   ├── mcp.py              # Zero-dependency MCP JSON-RPC 2.0 stdio server (search, read, create, update, verify, check_drift, capture_error, query_code_graph, scan_project_docs, sync_project_docs, ask)
│   ├── server.py           # Pure-stdlib ThreadingHTTPServer REST/SSE API & static SPA server
│   └── static/             # Zero-build frontend (index.html, styles.css, markdown.js, app.js)
├── kb/                     # Default Knowledge Base workspace with starter articles
└── tests/                  # Unit & integration tests (test_ai.py, test_mcp.py, test_server.py, test_store.py)
```

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Implemented & Upcoming

- [x] YouTrack-inspired 3-pane Web Studio with Light/Dark theme toggle, folder overviews, tree drag-and-drop & keyboard navigation
- [x] Rich Markdown renderer with callouts, offline Mermaid diagrams (`flowchart`, `sequenceDiagram`, `stateDiagram`, `classDiagram`, `erDiagram`), Kroki diagram rendering (`d2`, `plantuml`, `graphviz`, `excalidraw`, `bpmn`), interactive Mind Map (`🧠`), syntax highlighting, `[[ID]]` backlinks & print/PDF CSS
- [x] Split-pane live Markdown editor with formatting toolbar & clipboard screenshot paste
- [x] Attachments gallery, lightbox modal (with inline text/JSON/YAML/log preview) & activity/revision history with unified line diffs
- [x] Verification freshness badges (`✓ Verify`), AST-aware Code-to-Docs Drift Detector (`./dev-kb check-drift`, `./dev-kb install-hook`) & Interactive Force-Directed Knowledge Graph (`Graphify` JSON + Python/JS/TS/Go AST code modules)
- [x] Local AI auto-discovery (LM Studio & Ollama), one-click LM Studio loading & SSE token streaming
- [x] Smart Project Sync (`./dev-kb sync-project`, `--workspace-scan`, Web UI **⚡ Smart Project Sync**) auto-adapting `PRD`, `ARD`, `ADR`, `API.md`, `Runbooks`, `OpenAPI`, and `.ipynb` docs incrementally with SHA-256 hash tracking and auto-generated Documentation Maps
- [x] SQLite FTS5 BM25 search index (`.devkb/index.db`) + chunked semantic embeddings (`embeddings.json`)
- [x] OS Keychain `locker://` secret resolution via Dev Keys Locker (`dkl`)
- [x] Git init / remote / commit / push / pre-commit hook installation directly from the UI
- [x] Built-in MCP stdio server (`./dev-kb mcp` & `--readonly`, including `query_code_graph` blast-radius tool) with one-click MCP JSON setup in UI
- [x] Read-only serve mode (`--readonly`), rich multi-page static site builder (`./dev-kb build-site`) & GitHub Pages / PyPI release workflows
- [ ] Dedicated VS Code & JetBrains companion extensions

---

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) before opening a pull request.

## License

MIT — see [LICENSE](LICENSE).
