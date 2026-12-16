---
id: "DEV-A-101"
title: "Getting Started with DevKB & Local AI Models"
project: "DevKB Guide"
project_slug: "devkb-guide"
folder: "Getting Started"
author: "DevKB Team"
updated_by: "DevKB Team"
created_at: "2026-12-03T18:39:23Z"
updated_at: "2026-12-03T18:39:23Z"
status: "published"
visibility: "Visible to article readers"
tags: ["devkb", "ollama", "lm-studio", "ai"]
callout: {"type": "tip", "text": "DevKB works 100% locally with Ollama or LM Studio, and also accepts OpenAI, Anthropic, Gemini, and OpenRouter API keys."}
order: 100
---
## Overview

**DevKB** stores every Knowledge Base entry as a clean, Git-friendly Markdown file with YAML frontmatter under `kb/projects/<project>/articles/`.

```mermaid
flowchart LR
  Docs["Markdown / Git Diff / Screenshot"] --> AI["DevKB AI Studio"]
  AI --> Local["Local AI (LM Studio / Ollama)"]
  AI --> Cloud["Cloud Keys (OpenAI / Claude / Gemini)"]
  Local --> KB["Git-Native KB Article"]
  Cloud --> KB
```

## Generating Entries with Local AI (LM Studio / Ollama)

1. Start Ollama locally:
   ```bash
   ollama serve
   ollama pull llama3.2
   ```
2. Open **AI Providers** in the left rail (or run `./dev-kb doctor`) to verify connection to `http://localhost:11434`.
3. Click **✨ AI Generate**, drop any `.md` file or describe your feature, and save directly into your project tree.

## Using Cloud AI API Keys

You can configure keys either via **AI Providers** in the UI or via environment variables:

| Provider | Environment Variable | Default Model |
| --- | --- | --- |
| OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Anthropic | `ANTHROPIC_API_KEY` | `claude-sonnet-4-20250514` |
| Google Gemini | `GEMINI_API_KEY` | `gemini-2.5-flash` |
| OpenRouter | `OPENROUTER_API_KEY` | `openai/gpt-4o-mini` |

## Keyboard Shortcuts

- `Cmd/Ctrl + K`: Global hybrid search & `>` Command Palette
- `E`: Edit active article
- `Cmd/Ctrl + S`: Save article while in Split Editor
- `Esc`: Close modals or search dropdown

See also: [[ENG-A-4330]] for a YouTrack-style how-to example with attachments and revision diffs.
