# DevKB Frequently Asked Questions (FAQ)

Common questions and answers about installing, using, securing, integrating, and troubleshooting **DevKB**.

- [General & Getting Started](#general--getting-started)
- [Storage, Markdown & Git](#storage-markdown--git)
- [Web Studio, Editor, Diagrams & Search](#web-studio-editor-diagrams--search)
- [Local AI Models & Offline Mode](#local-ai-models--offline-mode)
- [Cloud AI Providers, API Keys & Security](#cloud-ai-providers-api-keys--security)
- [MCP Server & Coding Agents](#mcp-server--coding-agents)
- [Importing, Exporting, Static Sites & Team Hosting](#importing-exporting-static-sites--team-hosting)
- [Troubleshooting](#troubleshooting)
- [Contributing & Extending DevKB](#contributing--extending-devkb)

---

## General & Getting Started

### What is DevKB?
DevKB is a **Git-native, YouTrack-inspired developer Knowledge Base** with a 3-pane Web Studio, a CLI (`dev-kb`), a built-in REST/SSE API, a Model Context Protocol (MCP) stdio server, and a multi-page static site generator. All articles are stored as plain Markdown files with YAML frontmatter.

### Do I need Node.js, npm, Docker, or a database?
**No.** DevKB has **zero external runtime dependencies** and requires only **Python 3.9+**. The frontend (`devkb/static/`) is vanilla ES6 + CSS with no build step, and all storage is plain files under `kb/` (or whatever directory you pass with `--kb`).

### How do I install and run DevKB?
Run directly from the repository:
```bash
git clone https://github.com/sunilbvb/dev-knowledge-base.git
cd dev-knowledge-base
./dev-kb serve
```
Then open `http://127.0.0.1:4173`. You can optionally install `dev-kb` globally in editable mode with `pip install -e .`.

### Can I keep multiple separate Knowledge Bases for different repositories or teams?
**Yes.** Pass `--kb /path/to/another-kb` to any CLI command:
```bash
./dev-kb --kb ~/work/platform-kb init --project "Platform"
./dev-kb --kb ~/work/platform-kb serve --port 4174
```
If `--kb` is omitted, DevKB checks `./kb` first and falls back to `./.devkb-store` if it exists (otherwise uses `./kb`).

---

## Storage, Markdown & Git

### Where are my articles, attachments, and metadata stored?
Everything lives inside your Knowledge Base root (default `./kb`):
- `kb/projects/<project-slug>/project.json` — Project name, slug, ID prefix, description.
- `kb/projects/<project-slug>/articles/<ID>--<slug>.md` — Individual Markdown articles with YAML frontmatter.
- `kb/projects/<project-slug>/attachments/<ID>/<filename>` — Uploaded images and files for that article.
- `kb/.devkb/config.json` — Workspace defaults and AI provider URLs/models (safe to commit).
- `kb/.devkb/activity.json` — Activity timeline, unified line diffs, and comments.
- `kb/.devkb/secrets.json` — Saved Cloud AI API keys or `locker://` references (**gitignored**).
- `kb/.devkb/embeddings.json` — Cached semantic search vectors (**gitignored**).
- `kb/.devkb/index.db` — Cached SQLite FTS5 BM25 full-text index (**gitignored**).
- `kb/.devkb/diagram_cache/` — Cached Kroki SVG renders (**gitignored**).

### How are Article IDs generated?
Each project has an uppercase prefix (e.g., `ENG` for *Engineering Playbook*, `DEV` for *DevKB Guide*, or a custom prefix you choose when creating the project). New articles are automatically numbered `<PREFIX>-A-101`, `<PREFIX>-A-102`, and so on (always one above the highest existing number in that project).

### Can I edit articles directly in VS Code, IntelliJ, or Vim instead of the Web Studio?
**Yes.** Articles are plain `.md` files with YAML frontmatter. Any edits made in your IDE appear immediately when you refresh or re-open the article in DevKB. Note that external edits won't automatically append a diff entry to `.devkb/activity.json` — Git history tracks those changes instead.

### What happens to the filename when I rename an article or move it to another project?
- **Renaming the title:** DevKB keeps the same `<ID>`, writes `<ID>--<new-slug>.md`, removes the old file, and logs a `Title updated` event.
- **Changing folders:** The `folder` frontmatter field is updated (files live flat inside `articles/`), and a `Moved folder` event is recorded.
- **Moving to another project:** The `.md` file and the article's `attachments/<ID>/` directory are moved to the destination project.

### How does Git Sync work in the UI?
When your KB folder is inside a Git repository, DevKB shows a **Git Sync** button in the left rail with a badge indicating uncommitted files. Clicking it lets you initialize Git, configure an origin remote, inspect `git status --porcelain .`, commit changes, push to origin, or click **🛡 Install Drift Hook** to add a `.git/hooks/pre-commit` script running `./dev-kb check-drift`.

### Can I put `.devkb/activity.json` in Git?
Yes. It is safe to commit and contains only revision events, unified diffs, and comments. Keep `.devkb/secrets.json`, `.devkb/embeddings.json`, `.devkb/index.db*`, and `.devkb/diagram_cache/` gitignored.

---

## Web Studio, Editor, Diagrams & Search

### What Markdown extensions does DevKB support?
- **Callout banners:** `> [!NOTE]`, `> [!TIP]`, `> [!WARNING]`, `> [!IMPORTANT]`, `> [!CAUTION]`, `> [!INFO]`, `> [!DEPRECATED]`
- **Mermaid diagrams:** Fenced `mermaid` blocks for `flowchart`/`graph` (`LR`, `RL`, `TD`, `TB`) and `sequenceDiagram`
- **Wiki-links & backlinks:** `[[ARTICLE-ID]]` or `[[ARTICLE-ID|Custom Label]]` — DevKB automatically builds a **Referenced By** panel on the target article
- **Syntax-highlighted code blocks** with language badge and one-click **Copy** button
- **GFM tables, task lists (`- [x]` / `- [ ]`), strikethrough (`~~text~~`), inline code, and lazy-loaded images**
- **Auto-generated Table of Contents** from `H2` and `H3` headings

### Can I paste screenshots directly into an article?
**Yes.** In the Split-Pane Editor (`E`), press `Cmd/Ctrl+V` with an image in your clipboard. DevKB uploads it as an attachment (`paste-<timestamp>.png`) and inserts the Markdown image link at your cursor. You can also drag-and-drop multiple files in the **Attachments** section in Reader View.

### What is the maximum attachment or request size?
The HTTP server enforces a **25 MB (`26,214,400` bytes)** maximum request body limit. Exceeding it returns `400 Bad Request`.

### How do I delete or embed an uploaded attachment?
Click any attachment card in the **Attachments** gallery to open the lightbox modal. From there you can preview images, **Copy Markdown Embed**, **Download**, or **Delete** the file.

### What keyboard shortcuts are available?
- `Cmd/Ctrl + K`: Open Hybrid Search & `>` Command Palette
- `↑` / `↓` and `Enter`: Navigate and execute items in Search / Command Palette
- `E`: Edit the currently open article (when not typing and not in read-only mode)
- `Cmd/Ctrl + S`: Save changes in the Split-Pane Editor
- `Tab`: Insert two spaces in the editor
- `Esc`: Close modals or the search dropdown

### How does Hybrid Search work without a vector database?
DevKB combines two fast local signals with zero external services:
1. **SQLite FTS5 BM25 + Weighted Keyword Scoring** (`store.py`): DevKB maintains an automatic FTS5 full-text index in `.devkb/index.db` alongside weighted exact/title/tag/folder matching (`+12` ID, `+10` exact title, `+4` per title term, BM25 rank boost).
2. **Semantic cosine similarity** (`ai.py`): vectors stored in `.devkb/embeddings.json` (weighted × `8.0`).

When you click **Reindex** (or call `POST /api/search/reindex`), DevKB rebuilds the SQLite FTS5 index and checks your Local OpenAI endpoint (e.g., LM Studio) for any loaded embedding model whose ID contains `"embed"` (such as `nomic-embed-text`). If none is running, it falls back automatically to a deterministic 128-dimensional local hash vector (`local-hash-128`) built from words and character trigrams.

### Which diagram formats and Mind Maps are supported?
- **Mermaid (100% offline zero-dep SVG):** `flowchart` / `graph` (`LR`, `RL`, `TD`, `TB`), `sequenceDiagram`, `stateDiagram` / `stateDiagram-v2`, `classDiagram`, and `erDiagram`.
- **Kroki diagrams (`d2`, `plantuml`, `puml`, `graphviz`, `dot`, `excalidraw`, `bpmn`, `c4plantuml`, `structurizr`, `svgbob`, `pikchr`):** Rendered server-side via your configured `kroki_url` (default `https://kroki.io`, or a self-hosted Docker Kroki server) with automatic SVG disk caching in `.devkb/diagram_cache/`.
- **Interactive Mind Map (`🧠`):** Click the **🧠** button in any article header to toggle a Markmap-style horizontal heading mind map; click any branch node to jump to that section.

### Why don't I see a "Git Sync" or "Edit" button in the sidebar?
- **Git Sync** only appears when the KB directory is inside a Git repository and the server is **not** running with `--readonly`.
- **Edit**, **New Article**, **AI Studio**, **Import Project**, **AI Providers**, and **New Project** are automatically hidden when the server runs with `--readonly`.

---

## Local AI Models & Offline Mode

### Which local AI runtimes does DevKB support?
- **LM Studio** (via `lms` CLI auto-discovery, model folder fallback, and OpenAI-compatible HTTP server at `http://localhost:1234/v1`)
- **Ollama** (via `~/.ollama/models/manifests` and HTTP API at `http://localhost:11434`)
- **llama.cpp**, **vLLM**, **Jan**, or any **OpenAI-compatible local server** using the `local_openai` provider (`LOCAL_AI_URL`)

### How does DevKB discover my installed local models?
It checks three sources in order:
1. Local **Ollama** manifest files under `~/.ollama/models/manifests/registry.ollama.ai/library`.
2. **LM Studio** models via `lms ls --json` (searching `PATH` and `~/.lmstudio/bin/lms`), falling back to scanning `~/.lmstudio/models` and `~/.cache/lm-studio/models` for `.safetensors` / `.gguf` files.
3. Live HTTP probes to Ollama (`/api/tags`) and Local OpenAI (`/v1/models`) to mark models as `running` or `loaded`.

### What does the "Load in LM Studio" button do?
When an installed LM Studio model is not currently loaded, clicking **Load in LM Studio** calls `POST /api/providers/local-load`, which runs `lms server start` (if needed) followed by `lms load <model_id> -y`, then sets `active_provider` to `local_openai` and saves the model in `config.json`.

### Can I use DevKB with zero LLM and zero internet access?
**Yes.** Select the **`offline`** provider (`Built-in Offline Synthesizer` in the UI or `--provider offline` in the CLI). It deterministically extracts titles, infers technical tags, builds template sections, supports all AI Assist actions (`polish`, `troubleshooting`, `faq`, `summarize`), and answers Ask KB queries using hybrid-search excerpts.

### Why are some local models missing from the AI Studio dropdown?
DevKB intentionally skips **embedding-only models** (type `"embedding"` from `lms ls --json` or IDs containing `"embedding"` from `/v1/models`) in the chat/generation picker so you don't accidentally try to generate articles with an embedding model. Those models are automatically used for **semantic search reindexing** instead.

### Does DevKB work behind a corporate HTTP proxy?
For local endpoints (`localhost`, `127.0.0.1`, `[::1]`), DevKB explicitly bypasses system proxy environment variables (`HTTP_PROXY` / `HTTPS_PROXY`) using `urllib.request.ProxyHandler({})`, while respecting your normal proxy configuration for Cloud AI APIs.

---

## Cloud AI Providers, API Keys & Security

### Which Cloud AI providers are supported?
- **OpenAI** (`OPENAI_API_KEY`, default: `gpt-4o-mini`)
- **Anthropic Claude** (`ANTHROPIC_API_KEY`, default: `claude-sonnet-4-20250514`)
- **Google Gemini** (`GEMINI_API_KEY`, default: `gemini-2.5-flash`)
- **OpenRouter** (`OPENROUTER_API_KEY`, default: `openai/gpt-4o-mini`)

### How are API keys resolved and stored?
Keys are resolved in this precedence order:
1. Inline per-request key (`--api-key` CLI flag or `api_key` in REST body)
2. Saved key in `kb/.devkb/secrets.json` (created when you save a key in **AI Providers** or `POST /api/providers`)
3. Environment variable (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `LOCAL_AI_API_KEY`)

### Are my API keys safe from accidental Git commits or API leaks?
Yes:
- `.devkb/secrets.json` is listed in `.gitignore`.
- Every UI and API response (`GET /api/providers`, `POST /api/providers`, `GET /api/bootstrap`) **masks keys** (e.g., `sk-s••••••••9999`) and never returns plaintext secrets.
- You can clear a saved key by sending `"clear_key": true` to `POST /api/providers`.

### Does DevKB send my Knowledge Base anywhere automatically?
**No.** DevKB is completely local-first and has zero telemetry. Your articles only leave your machine when **you explicitly trigger** an AI request (AI Studio, AI Assist, Ask KB, or `import --ai`) using a **Cloud AI provider**. With `ollama`, `local_openai`, or `offline`, nothing ever leaves your machine.

### Which providers support Vision (screenshots/diagrams in AI Studio)?
All chat providers except `offline` support `image_data_urls`:
- **Ollama** (`images`)
- **LM Studio / Local OpenAI, OpenAI, OpenRouter** (`image_url`)
- **Anthropic Claude** (`image.source`)
- **Google Gemini** (`inlineData`)

Make sure the model you select is vision-capable (e.g., `gpt-4o`, `claude-sonnet-4-20250514`, `gemini-2.5-flash`, `llava`, or a vision-enabled LM Studio model).

### Does DevKB stream AI tokens in real time?
**Yes.** **AI Studio** (`POST /api/ai/generate/stream`) and **Ask KB** (`POST /api/ai/ask/stream`) stream tokens over Server-Sent Events (SSE) for Ollama, LM Studio / Local OpenAI, OpenAI, OpenRouter, and Anthropic. Google Gemini currently calls `generateContent` and emits the full response cleanly as a single delta event.

### How much source text is sent to the AI?
To keep prompts fast and within context windows:
- **AI Studio source markdown/code:** truncated to **18,000 characters**.
- **From Git diff output:** truncated to **14,000 characters** (up to 15 commit log lines).
- **Ask KB context:** top **5 articles**, each clipped to **3,500 characters**.
- **Embeddings input:** clipped to **4,000 characters**.

---

## MCP Server & Coding Agents

### How do I connect DevKB to Claude Code, Cursor, or Antigravity?
Add this to your client's MCP configuration:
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
Use `"mcp", "--readonly"` if you want agents to read and search without modifying articles.

### What tools does the MCP server expose?
- **Read-only tools:** `search_kb`, `read_article`, `list_articles`, `ask_kb`, `check_drift`, `query_code_graph`, `scan_project_docs`, `capture_error` (with `save: false`)
- **Write tools (hidden when `--readonly` is set):** `create_article`, `update_article`, `verify_article`, `sync_project_docs` (plus `capture_error` with `save: true`)

See [API.md](API.md#2-mcp-model-context-protocol-stdio-api) for full JSON-RPC schemas and example payloads.

---

## Importing, Exporting, Static Sites & Team Hosting

### How do I scan & adapt project documentation (`PRD.md`, `ARD.md`, `API.md`, Runbooks)?
Use the **⚡ Smart Project Sync** tab in **Import Docs** or run:
```bash
# Preview auto-classification & sync plan across PRD, ARD, ADR, API.md, OpenAPI, Runbooks, Notebooks
./dev-kb sync-project /path/to/repo --dry-run

# Adapt & sync incrementally (creates new docs, updates changed ones in-place, skips unchanged, builds Doc Map)
./dev-kb sync-project /path/to/repo

# Scan an entire multi-repo workspace folder and adapt each project into its own KB space
./dev-kb sync-project /path/to/workspace --workspace-scan

# If a codebase has zero or partial docs, auto-generate missing Onboarding, ARD, API & Runbook docs from code
./dev-kb sync-project /path/to/code-repo --bootstrap-missing --ai
./dev-kb sync-project /path/to/code-repo --bootstrap-missing --write-repo-docs
```
DevKB classifies `PRD` -> `Product / PRD`, `ARD`/`ARCHITECTURE`/`RFC` -> `Architecture / ARD & Design`, `ADR-*` -> `Architecture / Decisions (ADR)`, `API.md`/OpenAPI -> `API Reference`, `RUNBOOK` -> `Operations / Runbooks`, and `README` -> `Getting Started`, hashing files (`source_hash`) so re-syncing never creates duplicates. When docs are missing, DevKB extracts factual code signals (`package.json`, `pyproject.toml`, `Dockerfile`, `.env.example`, HTTP/CLI routes, and AST/Graphify modules) to draft grounded docs instead of empty placeholders.

### How do I import existing documentation from another repository?
Use the **Import Project** modal in the UI or run:
```bash
# Direct import (preserves folder structure, strips leading H1 as title)
./dev-kb import /path/to/repo/docs --project "Service Docs"

# AI-synthesized import (also includes code/config files)
./dev-kb import /path/to/repo/docs --project "Service Docs" --ai --provider ollama

# Import Graphify / AST codebase architecture map, pack repo onboarding docs, or convert notebooks/PDFs
./dev-kb from-graphify /path/to/repo --project "Architecture"
./dev-kb pack /path/to/repo --project "Service Docs"
./dev-kb import-doc ./notebook.ipynb --project "Imported Docs"
```
DevKB also includes dedicated tabs inside the **Import Docs** Web UI modal for **🕸 Graphify / AST**, **📦 Repo Pack**, **📓 Notebook / PDF** (`.ipynb` natively + `.pdf`/`.docx`/`.pptx`/`.xlsx` via optional `markitdown`), **📜 OpenAPI**, and **🌐 Web URL**. Note that local directory scanning automatically skips `.git`, `node_modules`, `__pycache__`, `.venv`, `venv`, `dist`, `build`, `.next`, `.devkb`, `target`, `.idea`, `.vscode`, hidden folders, and files larger than 512 KB (up to 80 files per scan).

### What is the difference between `export` and `build-site`?
- **`dev-kb export --format html --out ./devkb-docs.html`**: Produces a **single self-contained HTML file** with a sticky sidebar (great for sharing one file offline or attaching to a ticket).
- **`dev-kb export --format json --out ./devkb-export.json`**: Exports all article metadata and Markdown bodies as JSON.
- **`dev-kb build-site --out ./dist-docs`**: Generates a **multi-page static docs website** with `index.html`, individual `articles/<ID>.html` pages, `style.css`, client-side live filtering, `search-index.json`, and copied `attachments/` — ready for GitHub Pages, Netlify, or Cloudflare Pages.

### How can I host DevKB safely for a team to browse?
Start the server with `--readonly`:
```bash
./dev-kb serve --host 0.0.0.0 --port 4173 --readonly
```
This hides all authoring UI buttons and enforces `403 Forbidden` server-side on every mutating endpoint (and on AI generation calls with `save: true`). Because DevKB does not include built-in user authentication, place it behind your internal VPN or reverse proxy (Nginx/Caddy/SSO) when exposing it on a network.

### Can I bookmark or link directly to a specific article?
**Yes.** Selecting any article updates the URL hash (e.g., `http://127.0.0.1:4173/#ENG-A-4330`). Opening that link loads the article directly.

---

## Troubleshooting

### `Could not connect to http://localhost:11434` or `http://localhost:1234`
1. Make sure **Ollama** (`ollama serve`) or **LM Studio** (Local Server enabled) is running.
2. Run `./dev-kb doctor` to test all configured providers and see detected local models.
3. If using a non-default port/host, set `OLLAMA_HOST` or `LOCAL_AI_URL` (or update Base URL in **AI Providers**).

### `LM Studio CLI (lms) was not found`
Open LM Studio, install its CLI (`lms`), or simply start the **Local Server** manually inside LM Studio's Developer tab. Once running on `http://localhost:1234/v1`, DevKB detects the loaded model automatically without needing `lms`.

### AI generation returns `HTTP 502` or `"Missing API key"`
DevKB maps upstream AI provider errors to HTTP `502 Bad Gateway`. Check:
- Your API key is saved in **AI Providers** or exported in your shell (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`).
- The model name matches a model available on your provider (click **Test / Models** in **AI Providers** or run `./dev-kb doctor`).

### I got `403 Forbidden` calling an API endpoint
Your server is running with `--readonly`. Restart without `--readonly` to enable edits, uploads, deletes, provider changes, imports, reindexing, or Git commits. See the [Read-Only Mode Matrix](API.md#read-only-mode-matrix---readonly) in `API.md`.

### `POST /api/ai/generate` with `local_openai` fell back or formatted raw Markdown instead of JSON
Smaller local models occasionally wrap or omit JSON structure. DevKB handles this gracefully: it checks direct JSON, fenced ```` ```json ```` blocks, outermost `{...}`, and if still unparseable, treats the raw Markdown output as the article body (extracting an `# H1` line as the title if present).

### Why doesn't `git commit` from the UI work?
Ensure your KB directory (`./kb`) is inside an initialized Git repository with `git` installed and `user.name` / `user.email` configured. Also verify there are uncommitted changes under the KB path via `GET /api/git/status`.

### How do I change the port or inspect HTTP requests for debugging?
```bash
./dev-kb serve --port 8080 --verbose
```

### Does DevKB work on Python 3.13?
**Yes.** Multipart file uploads use Python's stdlib `email.parser.BytesParser` instead of the removed `cgi` module.

---

## Contributing & Extending DevKB

### How do I add a new AI provider or article template?
- **New AI Provider:** Add defaults to `DEFAULT_CONFIG["ai"]` and `ENV_KEY_MAP` in `devkb/store.py`, add discovery/call/streaming support in `devkb/ai.py`, add the UI option in `devkb/static/app.js`, and add mocked tests in `tests/test_ai.py`.
- **New Template:** Add an entry to `TEMPLATES` in `devkb/ai.py` and add its key to `--template` choices in `devkb/cli.py`.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full guide.

### How do I run the test suite?
```bash
python3 -m unittest discover -s tests -v
```
