---
id: "ENG-A-4330"
title: "How to configure non-modal commit to behave like modal"
project: "Engineering Playbook"
project_slug: "engineering-playbook"
folder: "IntelliJ Platform/Version control/Common version control"
author: "Dino Letic"
updated_by: "Anastasiia Solomka"
created_at: "2026-12-03T18:39:23Z"
updated_at: "2026-12-03T18:39:23Z"
status: "published"
visibility: "Visible to article readers"
tags: ["git", "ide", "version-control", "how-to"]
callout: {"type": "info", "text": "Reference example inspired by YouTrack Knowledge Base layout. Adapt IDE shortcuts to your team's keymap."}
order: 100
---
## Overview

By default, modern JetBrains IDEs use the **non-modal Commit tool window** so you can browse code while composing commit messages. If you prefer the classic **modal Commit Changes dialog** behavior, you can configure the Commit tool window to float or restore the modal workflow.

## Option 1: Switch back to the Modal Commit Dialog

1. Open **Settings / Preferences** (`Cmd + ,` on macOS or `Ctrl + Alt + S` on Windows/Linux).
2. Navigate to **Version Control | Commit**.
3. Uncheck **Use non-modal commit interface**.
4. Click **Apply** and **OK**.

## Option 2: Make the Non-Modal Commit Window Behave Like a Modal

If you want to keep the newer commit checks and shelf integration while focusing solely on the commit panel:

- Click the **Options (⋮)** menu in the Commit tool window title bar.
- Enable **View Mode -> Float** (or **Window**) so it opens as an independent overlay.
- Enable **Show Diff Preview on Double Click** or open diff in a separate editor tab.

```json
{
  "vcs.non.modal.commit.enabled": false,
  "vcs.commit.toolwindow.view.mode": "Float"
}
```

## Verification Checklist

- [x] Pressing `Cmd + K` opens your preferred Commit interface immediately.
- [x] Pre-commit checks (Reformat code, Analyze code) remain active.
- [ ] Share updated IDE settings via Settings Sync or `[[DEV-A-101]]`.
> [!TIP]
> Use `Esc` while focused in the floating Commit window to dismiss it without losing staged changes.
