# Contributing to DevKB

Thank you for your interest in improving **DevKB**! Whether you are fixing a bug, adding a new AI provider, improving the YouTrack-inspired UI, or creating templates, your contributions are welcome.

---

## Development Setup

DevKB intentionally has **zero external runtime dependencies** and runs on **Python 3.9+**.

1. Fork and clone the repository:
   ```bash
   git clone https://github.com/sunilbvb/dev-knowledge-base.git
   cd dev-knowledge-base
   ```
2. Run the test suite to verify your baseline environment:
   ```bash
   python3 -m unittest discover -s tests -v
   ```
3. Launch the local dev server:
   ```bash
   ./dev-kb serve --port 4173 --verbose
   ```
4. Open `http://127.0.0.1:4173` in your browser. Changes to `devkb/static/` take effect on browser refresh; changes to Python modules take effect after restarting `./dev-kb serve`.

---

## Project Architecture & Where to Contribute

- **`devkb/store.py`**: Markdown + YAML frontmatter persistence, hierarchical tree generation, `[[ID]]` backlinks, SQLite FTS5 BM25 search, Graphify/AST codebase graph, verification freshness, `dkl` `locker://` secret resolution, attachments, unified diff revision tracking, Git hooks/sync, and multi-page static site builder.
- **`devkb/ai.py`**: Local model auto-discovery (`LM Studio`, `Ollama`), one-click LM Studio loading, provider integrations (`OpenAI`, `Anthropic`, `Gemini`, `OpenRouter`, `Offline`), SSE streaming, vision attachment encoding, Kroki diagram SVG caching, AST-aware drift detector, Git-diff synthesis, error log capture, 7 article templates (`how-to`, `troubleshooting`, `adr`, `api-reference`, `onboarding`, `prd`, `ard`), AI Assist transforms, and hybrid semantic search.
- **`devkb/importer.py`**: Smart Project Sync (`PRD`/`ARD`/`ADR`/`API.md`/`Runbooks`/`OpenAPI`/`.ipynb`), multi-repo workspace discovery, Graphify importer, Repo Onboarding Pack generator, rich document converter, and GitHub URL importer.
- **`devkb/mcp.py`**: Zero-dependency Model Context Protocol (MCP) JSON-RPC 2.0 stdio server (12 tools including `query_code_graph`, `scan_project_docs`, and `sync_project_docs`).
- **`devkb/server.py`**: Pure-stdlib `ThreadingHTTPServer` REST & SSE streaming endpoints, read-only enforcement, and static SPA asset serving.
- **`devkb/cli.py`**: Command-line subcommands (`init`, `serve`, `generate`, `import`, `sync-project`, `from-graphify`, `pack`, `import-doc`, `import-openapi`, `import-url`, `capture`, `check-drift`, `install-hook`, `verify`, `list`, `search`, `ask`, `export`, `doctor`, `models`, `build-site`, `from-git`, `mcp`).
- **`devkb/static/`**: Vanilla ES6 modules (`app.js`, `markdown.js`) and theme variables (`styles.css`).

---

## How to Add a New AI Provider

1. Add default configuration keys (`base_url`, `model`) to `DEFAULT_CONFIG["ai"]` and `ENV_KEY_MAP` in `devkb/store.py`.
2. Add model discovery logic in `discover_models()` and completion call logic in `call_llm()` in `devkb/ai.py` (always using `_http_json` and bypassing proxies for `localhost`/`127.0.0.1`).
3. Add the provider option to `providerOptionsHtml()` and `openProvidersModal()` in `devkb/static/app.js`.
4. Add unit tests with mocked `_http_json` responses in `tests/test_ai.py`.

## How to Add a New Article Template

1. Add an entry to `TEMPLATES` in `devkb/ai.py` with `name`, `description`, and `outline`.
2. Add the template key to `--template` choices in `devkb/cli.py`.

---

## Coding Guidelines

- Keep the codebase **dependency-free** unless an optional extra is strictly justified.
- Avoid introducing deprecated stdlib APIs (such as `cgi`, which was removed in Python 3.13).
- Preserve backward compatibility with existing Markdown + frontmatter files in `kb/`.
- Write tests in `tests/` for any new backend, CLI, or API behavior; never commit real API keys (`.devkb/secrets.json` is gitignored).

---

## Pull Request Checklist

- [ ] All tests pass (`python3 -m unittest discover -s tests -v`)
- [ ] UI changes verified in both Dark and Light themes
- [ ] New CLI flags or API endpoints documented in `README.md` and `API.md` (and update `FAQ.md` if relevant)
- [ ] Commits are focused and clearly described
