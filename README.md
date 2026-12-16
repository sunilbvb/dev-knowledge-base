<div align="center">

# DevKB — Developer Knowledge Base Studio & AI CLI

**A Git-native, YouTrack-inspired Knowledge Base for developers with Local AI (LM Studio / Ollama) and Cloud AI support.**

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero%20(stdlib)-brightgreen.svg)](#quick-start)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

</div>

<p align="center">
  <img src="docs/assets/devkb-studio.png" alt="DevKB Studio YouTrack-inspired UI" width="900" />
</p>

---

## Why DevKB?

Developer documentation usually ends up scattered across stale wikis, random `README.md` files, Slack threads, and IDE notes. **DevKB** brings a **JetBrains YouTrack–inspired Knowledge Base** directly into any repository or local workspace — backed by **plain Markdown files with YAML frontmatter** so your entire team's knowledge stays version-controlled in Git.

Instead of forcing developers to write every runbook or how-to from scratch, DevKB includes an **AI Studio** and **Ask KB** assistant that automatically discovers **your locally installed AI models** (LM Studio, Ollama, llama.cpp, vLLM) or connects via **Cloud AI API keys** (OpenAI, Anthropic Claude, Google Gemini, OpenRouter).

---

## Key Features

- **YouTrack-Inspired 3-Pane Web Studio**
  - Dark indigo-accented primary rail + Light/Dark theme toggle
  - Multi-project & nested folder hierarchy tree (`Projects / Space / Knowledge Base / Folder / Article-ID`)
  - Rich Markdown reader: callout banners (`NOTE`, `TIP`, `WARNING`, `DEPRECATED`), live **Mermaid diagram rendering**, syntax-highlighted code blocks with copy button, tables, task lists, `[[ARTICLE-ID]]` wiki-links with **Referenced By backlinks**, clickable breadcrumb folder overviews, and toggleable Table of Contents
  - Split-pane live Markdown editor with formatting toolbar, `Tab` indentation, `E` edit shortcut, `Cmd/Ctrl+S` save, and **clipboard screenshot pasting**
  - Collapsible **Attachments Gallery** with drag-and-drop uploads and lightbox modal
  - **Activity & Revision History Timeline** with expandable unified line diffs (`› Details`) and developer comments
  - `Cmd/Ctrl+K` **Hybrid Search & Command Palette** (`>` quick actions, `↑`/`↓` navigation)
- **Local-First AI Model Auto-Discovery & Streaming**
  - Automatically scans and lets you select from **installed local models** on your machine across **LM Studio** (`lms ls` + local model folders) and **Ollama** (`ollama` API + manifests)
  - Live **SSE token streaming** for AI generation and Ask KB, plus **Vision-to-Article** (attach screenshots/diagrams) and **From Git Diff** synthesis
  - **Hybrid Semantic Search**: Combines BM25 keyword scoring with local embeddings (`nomic-embed-text` via LM Studio or deterministic local vectors)
  - One-click **Load in LM Studio** from the UI when a local model isn't loaded yet
  - Works offline with a built-in deterministic **Offline Synthesizer** fallback
- **Cloud AI Provider Support (Bring Your Own Key)**
  - Supports **OpenAI**, **Anthropic Claude**, **Google Gemini**, and **OpenRouter**
  - Accepts environment variables, per-request keys, or locally saved keys in gitignored `.devkb/secrets.json` (masked in all UI/API responses)
- **Developer & Agent Workflows**
  - **AI Studio**: Turn `.md` files, screenshots, Git commit diffs, code snippets, or descriptions into structured `How-To`, `Troubleshooting`, `ADR`, `API Reference`, or `Onboarding` articles
  - **Ask KB (RAG Q&A)**: Ask natural-language questions across your entire Knowledge Base with clickable article ID citations
  - **Built-in MCP Server (`dev-kb mcp`)**: Let Claude Code, Cursor, or Antigravity query and write KB articles over stdio Model Context Protocol
  - **Git Sync & Read-Only Mode**: Commit KB updates straight from the UI, or host internal team docs safely with `dev-kb serve --readonly`
  - **Multi-Page Static Site Generator (`dev-kb build-site`)**: Build a deployable HTML docs site with client-side search for GitHub Pages / Netlify / Cloudflare Pages

---

## Architecture

```mermaid
flowchart LR
    CLI["dev-kb CLI / Web Studio (Vanilla ES6 + CSS)"] --> API["ThreadingHTTPServer REST API"]
    API --> Store["KnowledgeBaseStore (.md + YAML Frontmatter + Attachments + Diffs)"]
    API --> Importer["Project & Markdown Scanner"]
    API --> AI["Unified AI Engine"]
    AI --> Local["Local AI (LM Studio / Ollama / llama.cpp)"]
    AI --> Cloud["Cloud APIs (OpenAI / Anthropic / Gemini / OpenRouter)"]
    AI --> Offline["Deterministic Offline Synthesizer"]
```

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

---

## CLI Reference

```bash
# Initialize a Knowledge Base workspace in any repository
./dev-kb init --project "My Service" --author "Alex"

# List locally installed AI models (LM Studio & Ollama)
./dev-kb models

# Check AI provider connectivity & endpoints
./dev-kb doctor

# Generate a KB entry from a Markdown file using a local model
./dev-kb generate --file ./README.md --project "My Service" --provider local_openai --model qwen/qwen3.8-27b

# Generate from a description using a Cloud API key
OPENAI_API_KEY="sk-..." ./dev-kb generate \
  --desc "How to rotate JWT signing keys with zero downtime" \
  --template how-to \
  --folder "Security/Auth" \
  --provider openai

# Scan & import docs from another project (add --ai to synthesize structured KB articles)
./dev-kb import /path/to/repo/docs --project "Service Docs" --ai

# List & search articles
./dev-kb list
./dev-kb search "non-modal commit"

# Ask a question across your Knowledge Base
./dev-kb ask "How do I configure non-modal commit to behave like modal?"

# Export standalone HTML documentation or build a multi-page static docs site
./dev-kb export --format html --out ./devkb-docs.html
./dev-kb build-site --out ./dist-docs

# Generate an ADR / changelog article from recent Git commits
./dev-kb from-git . --range HEAD~5..HEAD --project "Engineering Playbook"

# Run in read-only mode for team browsing, or expose MCP tools to coding agents
./dev-kb serve --readonly
./dev-kb mcp
```

---

## AI Providers & Environment Variables

| Provider | Default Endpoint / Env Variable | Notes |
| --- | --- | --- |
| **LM Studio / Local OpenAI** | `LOCAL_AI_URL=http://localhost:1234/v1` | Auto-discovers installed models via `lms` & model folders; works with LM Studio, llama.cpp, vLLM, Jan |
| **Ollama (Local)** | `OLLAMA_HOST=http://localhost:11434` | Auto-discovers running & pulled Ollama models |
| **OpenAI** | `OPENAI_API_KEY` | `gpt-4o-mini`, `gpt-4o`, `gpt-4.1`, `o3-mini` |
| **Anthropic Claude** | `ANTHROPIC_API_KEY` | `claude-sonnet-4-20250514`, `claude-3-5-haiku-latest` |
| **Google Gemini** | `GEMINI_API_KEY` | `gemini-2.5-flash`, `gemini-2.5-pro` |
| **OpenRouter** | `OPENROUTER_API_KEY` | Any OpenRouter-hosted model |
| **Offline Synthesizer** | Built-in (`--provider offline`) | Works 100% offline with zero LLM required |

> **Security Note:** API keys saved in the Web UI are stored in `kb/.devkb/secrets.json`, which is ignored by `.gitignore` and masked in all API/UI responses.

---

## Project Structure

```text
dev-knowledge-base/
├── dev-kb                  # Executable CLI entrypoint
├── pyproject.toml          # Packaging & `dev-kb` console script
├── devkb/
│   ├── cli.py              # CLI commands (serve, init, generate, import, ask, models, doctor, export, build-site, from-git, mcp)
│   ├── store.py            # Git-friendly Markdown + frontmatter store, tree, backlinks, attachments, diffs, static site builder
│   ├── ai.py               # Local model discovery, SSE streaming, vision, hybrid embeddings, git-diff AI, cloud providers
│   ├── importer.py         # Repository & Markdown scanner/importer
│   ├── mcp.py              # Model Context Protocol (MCP) stdio server
│   ├── server.py           # REST API + SSE streaming + static SPA server
│   └── static/             # Zero-build frontend (index.html, styles.css, markdown.js, app.js)
├── kb/                     # Default Knowledge Base workspace with starter articles
└── tests/                  # Unit & integration tests
```

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Implemented & Upcoming

- [x] Git commit/sync integration directly from the UI (`git add/commit` KB changes)
- [x] Hybrid semantic search using local embeddings (LM Studio `nomic-embed-text` + local vector fallback)
- [x] Live Mermaid diagram rendering (`flowchart` / `sequenceDiagram`) & `[[ID]]` backlinks
- [x] Built-in MCP stdio server (`./dev-kb mcp`) & SSE token streaming
- [x] Read-only serve mode (`--readonly`) & multi-page static site builder (`./dev-kb build-site`)
- [ ] PyPI / Homebrew package publishing (`pipx install dev-kb`)
- [ ] Dedicated VS Code & JetBrains companion extensions

---

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) before opening a pull request.

## License

MIT — see [LICENSE](LICENSE).
