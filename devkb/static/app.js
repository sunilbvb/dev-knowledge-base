import { escapeHtml, renderDiff, renderMarkdown, renderMindMapSvg } from "/markdown.js";

const state = {
  projects: [],
  tree: [],
  articles: [],
  providers: null,
  localModels: [],
  localRuntimes: {},
  templates: {},
  config: null,
  readonly: false,
  git: { is_git: false, changes: [] },
  selectedProject: "",
  activeArticle: null,
  activeFolder: null,
  editing: false,
  editDraft: null,
  tocOpen: false,
  mindMapOpen: false,
  attachmentsOpen: true,
  activityTab: "all",
  expandedNodes: new Set(),
  expandedDiffs: new Set(),
  treeFilter: "",
};

// ---------------------------------------------------------------------------
// API & Toast Helpers
// ---------------------------------------------------------------------------
async function api(url, options = {}) {
  const opts = { ...options };
  if (opts.body && typeof opts.body === "object" && !(opts.body instanceof FormData)) {
    opts.headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(url, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `Request failed (${resp.status})`);
  }
  return data;
}

async function streamPost(url, body, handlers = {}) {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    throw new Error(err.error || `Stream failed (${resp.status})`);
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let eventName = "message";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() || "";
    for (const rawLine of lines) {
      const line = rawLine.replace(/\r$/, "");
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        const payload = JSON.parse(line.slice(5).trim() || "{}");
        if (eventName === "delta" && handlers.onDelta) handlers.onDelta(payload.text || "");
        else if (eventName === "meta" && handlers.onMeta) handlers.onMeta(payload);
        else if (eventName === "done" && handlers.onDone) handlers.onDone(payload);
        else if (eventName === "error") throw new Error(payload.error || "Streaming error");
      }
    }
  }
}

function toast(msg, type = "info") {
  const stack = document.getElementById("toastStack");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

function formatRelativeTime(iso) {
  if (!iso) return "just now";
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  const days = Math.floor(diffSec / 86400);
  if (days < 30) return `${days} day${days === 1 ? "" : "s"} ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months} month${months === 1 ? "" : "s"} ago`;
  const years = Math.floor(months / 12);
  return `${years} year${years === 1 ? "" : "s"} ago`;
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// ---------------------------------------------------------------------------
// Bootstrap & Data Loading
// ---------------------------------------------------------------------------
async function loadBootstrap(keepArticleId = null) {
  const q = state.selectedProject ? `?project=${encodeURIComponent(state.selectedProject)}` : "";
  const data = await api(`/api/bootstrap${q}`);
  state.projects = data.projects;
  state.tree = data.tree;
  state.articles = data.articles;
  state.providers = data.providers;
  state.templates = data.templates;
  state.config = data.config;
  state.readonly = Boolean(data.readonly);
  state.git = data.git || { is_git: false, changes: [] };

  applyReadonlyAndGit();

  // Auto-expand project roots and first-level folders on initial load
  if (state.expandedNodes.size === 0) {
    for (const p of state.tree) {
      state.expandedNodes.add(p.id);
      for (const child of p.children || []) {
        if (child.type === "folder") state.expandedNodes.add(child.id);
      }
    }
  }

  renderProjectSelect();
  renderTree();

  const targetId = keepArticleId || (state.activeArticle && state.activeArticle.id) || (state.articles[0] && state.articles[0].id);
  if (targetId) {
    await selectArticle(targetId);
  } else {
    state.activeArticle = null;
    renderBreadcrumbs();
    renderMainCanvas();
  }
}

async function selectArticle(articleId) {
  try {
    const { article } = await api(`/api/articles/${encodeURIComponent(articleId)}`);
    state.activeArticle = article;
    state.activeFolder = null;
    state.editing = false;
    state.editDraft = null;
    expandAncestors(article);
    renderTree();
    renderBreadcrumbs();
    renderMainCanvas();
    window.history.replaceState(null, "", `#${article.id}`);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function selectFolder(projectSlug, folderPath = "") {
  try {
    const data = await api(
      `/api/folder?project=${encodeURIComponent(projectSlug)}&folder=${encodeURIComponent(folderPath)}`
    );
    state.activeFolder = data;
    state.activeArticle = null;
    state.editing = false;
    state.editDraft = null;
    renderTree();
    renderBreadcrumbs();
    renderMainCanvas();
  } catch (err) {
    toast(err.message, "error");
  }
}

function applyReadonlyAndGit() {
  const ro = state.readonly;
  document.getElementById("readonlyBadge")?.classList.toggle("hidden", !ro);
  document.getElementById("btnNewArticle")?.classList.toggle("hidden", ro);
  document.getElementById("btnOpenAiStudio")?.classList.toggle("hidden", ro);
  document.querySelector('[data-nav="ai-studio"]')?.classList.toggle("hidden", ro);
  document.querySelector('[data-nav="import-project"]')?.classList.toggle("hidden", ro);
  document.querySelector('[data-nav="templates"]')?.classList.toggle("hidden", ro);
  document.querySelector('[data-nav="providers"]')?.classList.toggle("hidden", ro);
  document.querySelector('[data-nav="new-project"]')?.classList.toggle("hidden", ro);
  document.querySelector('[data-nav="build-site"]')?.classList.toggle("hidden", ro);
  document.getElementById("navGitSync")?.classList.toggle("hidden", ro);

  const badge = document.getElementById("gitBadge");
  if (badge && state.git?.is_git) {
    const count = (state.git.changes || []).length;
    badge.textContent = String(count);
    badge.classList.toggle("hidden", count === 0);
  }
}

function expandAncestors(article) {
  state.expandedNodes.add(`project:${article.project_slug}`);
  if (article.folder) {
    const parts = article.folder.split("/").filter(Boolean);
    let acc = "";
    for (const part of parts) {
      acc = acc ? `${acc}/${part}` : part;
      state.expandedNodes.add(`folder:${article.project_slug}:${acc}`);
    }
  }
}

// ---------------------------------------------------------------------------
// Project Selector & Tree Sidebar
// ---------------------------------------------------------------------------
function renderProjectSelect() {
  const sel = document.getElementById("projectFilterSelect");
  const current = state.selectedProject;
  sel.innerHTML = `<option value="">All Projects (${state.projects.length})</option>` +
    state.projects.map((p) => `<option value="${escapeHtml(p.slug)}">${escapeHtml(p.name)} (${p.article_count})</option>`).join("");
  sel.value = current;
}

function nodeMatchesFilter(node, filterLower) {
  if (!filterLower) return true;
  if ((node.name || "").toLowerCase().includes(filterLower)) return true;
  if ((node.id || "").toLowerCase().includes(filterLower)) return true;
  return (node.children || []).some((c) => nodeMatchesFilter(c, filterLower));
}

function renderTree() {
  const container = document.getElementById("treeContainer");
  const filterLower = state.treeFilter.trim().toLowerCase();

  const renderNode = (node, depth) => {
    if (!nodeMatchesFilter(node, filterLower)) return "";
    const indent = depth * 14 + 6;
    if (node.type === "project" || node.type === "folder") {
      const isOpen = filterLower ? true : state.expandedNodes.has(node.id);
      const isProject = node.type === "project";
      const icon = isProject
        ? `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z"/></svg>`
        : `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>`;
      const projSlug = isProject ? node.slug : node.project_slug;
      const folderPath = isProject ? "" : node.path;
      const childrenHtml = isOpen ? (node.children || []).map((c) => renderNode(c, depth + 1)).join("") : "";
      return `
        <div class="tree-node">
          <div class="tree-row" data-toggle-node="${escapeHtml(node.id)}" data-drop-project="${escapeHtml(projSlug)}" data-drop-folder="${escapeHtml(folderPath)}" style="padding-left:${indent}px">
            <span class="tree-chevron ${isOpen ? "open" : ""}">›</span>
            ${icon}
            <span class="tree-label ${isProject ? "tree-project-label" : ""}">${escapeHtml(node.name)}</span>
            <button type="button" class="tree-add-btn" title="New article here" data-quick-create="${escapeHtml(projSlug)}" data-quick-folder="${escapeHtml(folderPath)}">+</button>
          </div>
          ${childrenHtml}
        </div>
      `;
    }

    const isActive = state.activeArticle && state.activeArticle.id === node.id;
    return `
      <div class="tree-row ${isActive ? "active" : ""}" tabindex="0" draggable="${state.readonly ? "false" : "true"}" data-select-article="${escapeHtml(node.id)}" style="padding-left:${indent + 14}px">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="flex-shrink:0;opacity:0.75"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
        <span class="tree-label" title="${escapeHtml(node.name)}">${escapeHtml(node.name)}</span>
      </div>
    `;
  };

  container.innerHTML = state.tree.map((n) => renderNode(n, 0)).join("") || `<div style="padding:16px;color:var(--text-muted);font-size:12.5px;">No articles yet. Click <strong>+ New Article</strong> or <strong>✨ AI Generate</strong>.</div>`;
}

// ---------------------------------------------------------------------------
// Breadcrumbs
// ---------------------------------------------------------------------------
function renderBreadcrumbs() {
  const el = document.getElementById("breadcrumbs");
  const art = state.activeArticle;
  const folderCtx = state.activeFolder;
  if (!art && !folderCtx) {
    el.innerHTML = `<span class="crumb-btn">Projects</span><span class="crumb-sep">/</span><span>Knowledge Base</span>`;
    return;
  }

  const projectSlug = art ? art.project_slug : folderCtx.project_slug;
  const projectName = art ? art.project : folderCtx.project;
  const folderStr = art ? art.folder || "" : folderCtx.folder || "";
  const folderParts = folderStr.split("/").filter(Boolean);

  const parts = [
    `<span style="opacity:.7">📁</span>`,
    `<button type="button" class="crumb-btn" data-crumb-project="">Projects</button>`,
    `<span class="crumb-sep">/</span>`,
    `<button type="button" class="crumb-btn" data-crumb-folder="" data-crumb-proj="${escapeHtml(projectSlug)}">${escapeHtml(projectName)}</button>`,
    `<span class="crumb-sep">/</span>`,
    `<button type="button" class="crumb-btn" data-crumb-folder="" data-crumb-proj="${escapeHtml(projectSlug)}">Knowledge Base</button>`,
  ];
  let acc = "";
  for (const fp of folderParts) {
    acc = acc ? `${acc}/${fp}` : fp;
    parts.push(
      `<span class="crumb-sep">/</span><button type="button" class="crumb-btn" data-crumb-proj="${escapeHtml(projectSlug)}" data-crumb-folder="${escapeHtml(acc)}">${escapeHtml(fp)}</button>`
    );
  }
  if (art) {
    parts.push(`<span class="crumb-sep">/</span><span class="crumb-id">${escapeHtml(art.id)}</span>`);
    parts.push(`<button type="button" class="icon-btn" id="btnCopyArticleId" title="Copy Article ID">⧉</button>`);
  }
  el.innerHTML = parts.join("");

  el.querySelectorAll("[data-crumb-folder]").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectFolder(btn.dataset.crumbProj, btn.dataset.crumbFolder);
    });
  });

  document.getElementById("btnCopyArticleId")?.addEventListener("click", () => {
    if (!art) return;
    navigator.clipboard?.writeText(art.id);
    toast(`Copied ${art.id}`, "success");
  });
}

// ---------------------------------------------------------------------------
// Main Canvas: Reader, Folder Index & Split Editor
// ---------------------------------------------------------------------------
function renderMainCanvas() {
  const mainWrap = document.getElementById("mainCanvasWrap");
  if (state.editing && state.editDraft && !state.readonly) {
    renderEditorView(mainWrap);
    return;
  }

  // Restore standard reader layout
  mainWrap.innerHTML = `
    <div id="articleScroll" class="article-scroll">
      <div id="articleContainer" class="article-container"></div>
    </div>
    <aside id="tocPanel" class="toc-panel ${state.tocOpen && state.activeArticle ? "" : "hidden"}">
      <div class="toc-title">On This Page</div>
      <div id="tocList"></div>
    </aside>
  `;
  if (state.activeFolder) {
    renderFolderIndexView();
    return;
  }
  renderReaderView();
}

function renderFolderIndexView() {
  const container = document.getElementById("articleContainer");
  const f = state.activeFolder;
  if (!f) return;
  const subHtml = (f.subfolders || []).map((sf) => {
    const target = f.folder ? `${f.folder}/${sf}` : sf;
    return `
      <button type="button" class="folder-index-card" data-open-subfolder="${escapeHtml(target)}">
        <span>📁 <strong>${escapeHtml(sf)}</strong></span>
        <span style="color:var(--text-muted);font-size:12px;">Folder ›</span>
      </button>
    `;
  }).join("");

  const artHtml = (f.articles || []).map((a) => `
    <button type="button" class="folder-index-card" data-open-art="${escapeHtml(a.id)}">
      <div>
        <div><code style="color:var(--accent)">${escapeHtml(a.id)}</code> <strong>${escapeHtml(a.title)}</strong></div>
        <div style="font-size:12px;color:var(--text-secondary);margin-top:3px;">${escapeHtml(a.excerpt || "")}</div>
      </div>
      <span style="color:var(--text-muted);font-size:12px;">${formatRelativeTime(a.updated_at)}</span>
    </button>
  `).join("");

  container.innerHTML = `
    <div class="article-meta-bar">
      <div class="meta-authors"><span>${escapeHtml(f.project)} • Folder Overview</span></div>
      ${state.readonly ? "" : `<button type="button" class="btn btn-primary btn-sm" id="btnFolderNewArt">+ New Article Here</button>`}
    </div>
    <h1 class="article-h1">📁 ${escapeHtml(f.folder || f.project)}</h1>
    <div class="folder-index-list">
      ${subHtml}
      ${artHtml || `<div style="color:var(--text-muted);padding:12px 0;">No articles directly in this folder.</div>`}
    </div>
  `;

  container.querySelectorAll("[data-open-subfolder]").forEach((b) => {
    b.addEventListener("click", () => selectFolder(f.project_slug, b.dataset.openSubfolder));
  });
  container.querySelectorAll("[data-open-art]").forEach((b) => {
    b.addEventListener("click", () => selectArticle(b.dataset.openArt));
  });
  document.getElementById("btnFolderNewArt")?.addEventListener("click", () => openNewArticleModal(f.project_slug, f.folder));
}

function renderReaderView() {
  const container = document.getElementById("articleContainer");
  const art = state.activeArticle;
  if (!art) {
    container.innerHTML = `
      <div style="text-align:center;padding:64px 20px;">
        <h2 style="color:var(--text-strong);margin-bottom:8px;">Welcome to DevKB</h2>
        <p style="color:var(--text-secondary);max-width:460px;margin:0 auto 20px;">
          Create developer knowledge base entries manually, import project Markdown docs, or generate structured guides using Local AI (Ollama / LM Studio) or Cloud AI keys.
        </p>
        <div style="display:flex;gap:10px;justify-content:center;">
          <button class="btn btn-ai" id="emptyAiBtn">✨ Generate with AI</button>
          <button class="btn btn-primary" id="emptyNewBtn">+ New Article</button>
        </div>
      </div>
    `;
    document.getElementById("emptyAiBtn")?.addEventListener("click", openAiStudioModal);
    document.getElementById("emptyNewBtn")?.addEventListener("click", () => openNewArticleModal());
    return;
  }

  const { html: bodyHtml, toc } = renderMarkdown(art.body || "");
  const readMins = Math.max(1, Math.ceil((art.word_count || 100) / 200));

  const calloutHtml = art.callout && art.callout.text
    ? `<div class="yt-callout ${escapeHtml(art.callout.type || "info")}">${escapeHtml(art.callout.text)}</div>`
    : "";

  const tagsHtml = (art.tags || []).length
    ? `<div class="tag-row">${art.tags.map((t) => `<span class="tag-chip">#${escapeHtml(t)}</span>`).join("")}</div>`
    : "";

  const attCount = (art.attachments || []).length;
  const attachmentsGridHtml = (art.attachments || []).map((att) => `
    <div class="att-card" data-open-att="${escapeHtml(att.name)}">
      <div class="att-thumb">
        ${att.is_image ? `<img src="${escapeHtml(att.url)}" alt="${escapeHtml(att.name)}" loading="lazy" />` : `<span class="att-file-badge">${escapeHtml((att.name.split(".").pop() || "FILE").toUpperCase())}</span>`}
      </div>
      <div class="att-meta" title="${escapeHtml(att.name)}">${escapeHtml(att.name)}</div>
    </div>
  `).join("");

  const activityEvents = (art.activity || []).filter((e) => {
    if (state.activityTab === "updates") return e.action.includes("updated") || e.action.includes("Created") || e.action.includes("AI");
    if (state.activityTab === "attachments") return e.action.includes("Attachment");
    if (state.activityTab === "comments") return e.action === "Commented";
    return true;
  });

  const timelineHtml = activityEvents.map((ev) => {
    const initial = (ev.author || "D").charAt(0).toUpperCase();
    const isDiff = ev.details && (ev.details.includes("\n+") || ev.details.includes("\n-") || ev.details.startsWith("- "));
    const expanded = state.expandedDiffs.has(ev.id);
    return `
      <div class="timeline-item">
        <div class="timeline-dot">${escapeHtml(initial)}</div>
        <div class="timeline-head">
          <strong>${escapeHtml(ev.author)}</strong> • ${escapeHtml(ev.action)} <span title="${escapeHtml(ev.timestamp)}">${formatRelativeTime(ev.timestamp)}</span>
        </div>
        ${ev.details ? `
          <div class="timeline-action">
            ${isDiff
              ? `${escapeHtml(ev.action)}: <button type="button" class="details-toggle" data-toggle-diff="${escapeHtml(ev.id)}">${expanded ? "⌄ Hide details" : "› Details"}</button>
                 ${expanded ? `<div class="diff-box">${renderDiff(ev.details)}</div>` : ""}`
              : `<span style="color:var(--text-secondary)">${escapeHtml(ev.details)}</span>`}
          </div>` : ""}
      </div>
    `;
  }).join("");

  const backlinks = art.backlinks || [];
  const backlinksHtml = backlinks.length
    ? `
      <section class="section-block">
        <div class="section-header">
          <div class="section-toggle" style="cursor:default">
            <span>🔗 Referenced By</span>
            <span class="count-badge">${backlinks.length}</span>
          </div>
        </div>
        <div class="backlinks-grid">
          ${backlinks.map((bl) => `
            <button type="button" class="backlink-card" data-open-backlink="${escapeHtml(bl.id)}">
              <span style="font-family:var(--font-mono);font-size:11.5px;color:var(--accent)">${escapeHtml(bl.id)}</span>
              <strong style="font-size:13px;color:var(--text-strong)">${escapeHtml(bl.title)}</strong>
              <span style="font-size:11.5px;color:var(--text-muted)">${escapeHtml(bl.project)} / ${escapeHtml(bl.folder || "root")}</span>
            </button>
          `).join("")}
        </div>
      </section>
    `
    : "";

  const verStatus = art.verification_status || "unverified";
  const verLabel =
    verStatus === "fresh"
      ? `✓ Verified ${art.days_since_verified === 0 ? "today" : `${art.days_since_verified}d ago`}`
      : verStatus === "due"
      ? `⚠ Review overdue (${art.days_since_verified}d)`
      : "Unverified";

  container.innerHTML = `
    <div class="article-meta-bar">
      <div class="meta-authors">
        <span>Created by <strong>${escapeHtml(art.author)}</strong> ${formatRelativeTime(art.created_at)}</span>
        <span>Updated by <strong>${escapeHtml(art.updated_by)}</strong> ${formatRelativeTime(art.updated_at)}</span>
        <span>• ${readMins} min read</span>
      </div>
      <div class="meta-right">
        <span class="freshness-pill ${escapeHtml(verStatus)}" title="Review cycle: ${escapeHtml(art.review_days || 90)} days">${escapeHtml(verLabel)}</span>
        ${state.readonly ? "" : `<button type="button" class="btn btn-sm" id="btnVerifyArticle" title="Mark article verified up-to-date">✓ Verify</button>`}
        <span class="visibility-pill ${art.status === "draft" ? "draft" : ""}">👁 ${escapeHtml(art.status === "draft" ? "Draft" : art.visibility)}</span>
        ${state.readonly ? "" : `
          <div class="dropdown-wrap">
            <button type="button" class="btn btn-ai btn-sm" id="btnAiAssistMenu">✨ AI Assist ⌄</button>
            <div id="aiAssistDropdown" class="dropdown-menu hidden">
              <button type="button" class="dropdown-item" data-ai-action="polish">✨ Polish & Structure</button>
              <button type="button" class="dropdown-item" data-ai-action="troubleshooting">🛠 Add Troubleshooting</button>
              <button type="button" class="dropdown-item" data-ai-action="faq">❓ Add FAQ Section</button>
              <button type="button" class="dropdown-item" data-ai-action="summarize">📝 Prepend TL;DR Callout</button>
            </div>
          </div>
          <button type="button" class="btn btn-sm" id="btnEditArticle">✎ Edit</button>
        `}
        <div class="dropdown-wrap">
          <button type="button" class="icon-btn" id="btnMoreMenu" title="More actions">⋯</button>
          <div id="moreDropdown" class="dropdown-menu hidden">
            <button type="button" class="dropdown-item" id="btnCopyMd">📋 Copy Markdown</button>
            <button type="button" class="dropdown-item" id="btnDownloadMd">⬇ Download .md</button>
            ${state.readonly ? "" : `<button type="button" class="dropdown-item" id="btnDeleteArt" style="color:var(--red)">🗑 Delete Article</button>`}
          </div>
        </div>
        <button type="button" class="icon-btn ${state.mindMapOpen ? "active" : ""}" id="btnToggleMindMap" title="Interactive Mind Map">🧠</button>
        <button type="button" class="icon-btn ${state.tocOpen ? "active" : ""}" id="btnToggleToc" title="Table of Contents">≡</button>
      </div>
    </div>

    <div class="article-title-row">
      <h1 class="article-h1">${escapeHtml(art.title)}</h1>
    </div>

    ${tagsHtml}
    ${calloutHtml}

    <div id="mindMapPanel" class="mindmap-panel ${state.mindMapOpen ? "" : "hidden"}">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
        <strong style="font-size:12px;color:var(--text-secondary);">🧠 Article Mind Map (click any node to jump)</strong>
      </div>
      ${renderMindMapSvg(toc, art.title)}
    </div>

    <div id="markdownBody" class="markdown-body">${bodyHtml}</div>

    ${backlinksHtml}

    <!-- Attachments Section -->
    <section class="section-block">
      <div class="section-header">
        <button type="button" class="section-toggle" id="btnToggleAttachments">
          <span>${state.attachmentsOpen ? "⌄" : "›"}</span>
          <span>Attachments</span>
          <span class="count-badge">${attCount}</span>
        </button>
        ${state.readonly ? "" : `
          <div>
            <input type="file" id="attFileInput" multiple class="hidden" />
            <button type="button" class="btn btn-sm" id="btnAttachFiles">Attach files</button>
          </div>
        `}
      </div>
      <div class="${state.attachmentsOpen ? "" : "hidden"}">
        ${attCount ? `<div class="attachments-grid">${attachmentsGridHtml}</div>` : ""}
        ${state.readonly ? "" : `<div id="attDropzone" class="attachments-dropzone">Drop screenshots, diagrams, logs, or docs here to attach (or click to browse)</div>`}
      </div>
    </section>

    <!-- Activity & Revision History -->
    <section class="section-block">
      <div class="section-header">
        <div class="activity-tabs">
          <span style="margin-right:6px;">🕒</span>
          <button type="button" class="tab-pill ${state.activityTab === "all" ? "active" : ""}" data-act-tab="all">All Activity</button>
          <button type="button" class="tab-pill ${state.activityTab === "updates" ? "active" : ""}" data-act-tab="updates">Revisions</button>
          <button type="button" class="tab-pill ${state.activityTab === "attachments" ? "active" : ""}" data-act-tab="attachments">Attachments</button>
          <button type="button" class="tab-pill ${state.activityTab === "comments" ? "active" : ""}" data-act-tab="comments">Comments</button>
        </div>
      </div>
      <div class="timeline">${timelineHtml || `<div style="color:var(--text-muted);font-size:12.5px;">No matching activity events yet.</div>`}</div>
      ${state.readonly ? "" : `
        <form id="commentForm" class="comment-composer">
          <input id="commentInput" class="input-control" type="text" placeholder="Add a developer note or comment..." />
          <button type="submit" class="btn btn-sm">Post</button>
        </form>
      `}
    </section>
  `;

  // Populate TOC
  const tocList = document.getElementById("tocList");
  if (tocList) {
    tocList.innerHTML = toc.length
      ? toc.map((t) => `<a href="#${escapeHtml(t.id)}" class="toc-link lvl-${t.level}">${escapeHtml(t.text)}</a>`).join("")
      : `<div style="color:var(--text-muted);font-size:12px;">No headings in this article.</div>`;
  }

  bindReaderInteractions(art);
}

function hydrateArticleDiagrams(mdBody) {
  if (!mdBody) return;
  const krokiBoxes = mdBody.querySelectorAll(".kroki-diagram[data-kroki-type]");
  krokiBoxes.forEach(async (box) => {
    const diagramType = box.getAttribute("data-kroki-type");
    const source = box.getAttribute("data-kroki-src") || "";
    if (!diagramType || !source) return;
    try {
      const res = await api("/api/diagrams/kroki", {
        method: "POST",
        body: { diagram_type: diagramType, source },
      });
      if (res && res.svg && document.body.contains(box)) {
        box.innerHTML = res.svg;
      }
    } catch (err) {
      const status = box.querySelector(".kroki-status");
      const pre = box.querySelector(".kroki-fallback");
      if (status) status.textContent = `Kroki (${diagramType}) unavailable: ${err.message}`;
      if (pre) pre.style.display = "block";
    }
  });
}

function bindReaderInteractions(art) {
  document.getElementById("btnVerifyArticle")?.addEventListener("click", async () => {
    await api(`/api/articles/${encodeURIComponent(art.id)}/verify`, { method: "POST", body: {} });
    toast(`Verified ${art.id}`, "success");
    await selectArticle(art.id);
  });
  document.getElementById("btnEditArticle")?.addEventListener("click", startEditing);
  document.getElementById("btnToggleToc")?.addEventListener("click", () => {
    state.tocOpen = !state.tocOpen;
    document.getElementById("tocPanel")?.classList.toggle("hidden", !state.tocOpen);
    document.getElementById("btnToggleToc")?.classList.toggle("active", state.tocOpen);
  });
  document.getElementById("btnToggleMindMap")?.addEventListener("click", () => {
    state.mindMapOpen = !state.mindMapOpen;
    document.getElementById("mindMapPanel")?.classList.toggle("hidden", !state.mindMapOpen);
    document.getElementById("btnToggleMindMap")?.classList.toggle("active", state.mindMapOpen);
  });
  document.querySelectorAll("#mindMapPanel [data-toc-id]").forEach((node) => {
    node.addEventListener("click", () => {
      const targetId = node.getAttribute("data-toc-id");
      if (targetId) document.getElementById(targetId)?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });

  // Dropdown toggles
  const aiBtn = document.getElementById("btnAiAssistMenu");
  const aiDrop = document.getElementById("aiAssistDropdown");
  aiBtn?.addEventListener("click", (e) => {
    e.stopPropagation();
    aiDrop.classList.toggle("hidden");
  });

  const moreBtn = document.getElementById("btnMoreMenu");
  const moreDrop = document.getElementById("moreDropdown");
  moreBtn?.addEventListener("click", (e) => {
    e.stopPropagation();
    moreDrop.classList.toggle("hidden");
  });

  aiDrop?.querySelectorAll("[data-ai-action]").forEach((btn) => {
    btn.addEventListener("click", () => runAiTransform(btn.dataset.aiAction));
  });

  document.getElementById("btnCopyMd")?.addEventListener("click", () => {
    navigator.clipboard?.writeText(`# ${art.title}\n\n${art.body}`);
    toast("Copied Markdown to clipboard", "success");
  });

  document.getElementById("btnDownloadMd")?.addEventListener("click", () => {
    const blob = new Blob([`# ${art.title}\n\n${art.body}`], { type: "text/markdown" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${art.id}.md`;
    a.click();
  });

  document.getElementById("btnDeleteArt")?.addEventListener("click", async () => {
    if (!confirm(`Delete "${art.title}" (${art.id})?`)) return;
    await api(`/api/articles/${encodeURIComponent(art.id)}`, { method: "DELETE" });
    toast(`Deleted ${art.id}`, "success");
    state.activeArticle = null;
    await loadBootstrap();
  });

  // Code copy, wiki links & Kroki/Mermaid diagram hydration
  const mdBody = document.getElementById("markdownBody");
  hydrateArticleDiagrams(mdBody);
  mdBody?.querySelectorAll(".code-copy-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      navigator.clipboard?.writeText(btn.dataset.copyCode || "");
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = "Copy"; }, 1400);
    });
  });
  mdBody?.querySelectorAll(".wiki-link").forEach((btn) => {
    btn.addEventListener("click", () => selectArticle(btn.dataset.wikiId));
  });
  document.querySelectorAll("[data-open-backlink]").forEach((btn) => {
    btn.addEventListener("click", () => selectArticle(btn.dataset.openBacklink));
  });

  // Attachments
  document.getElementById("btnToggleAttachments")?.addEventListener("click", () => {
    state.attachmentsOpen = !state.attachmentsOpen;
    renderReaderView();
  });

  const fileInput = document.getElementById("attFileInput");
  document.getElementById("btnAttachFiles")?.addEventListener("click", () => fileInput?.click());
  const dropzone = document.getElementById("attDropzone");
  dropzone?.addEventListener("click", () => fileInput?.click());
  dropzone?.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("drag-over"); });
  dropzone?.addEventListener("dragleave", () => dropzone.classList.remove("drag-over"));
  dropzone?.addEventListener("drop", async (e) => {
    e.preventDefault();
    dropzone.classList.remove("drag-over");
    if (e.dataTransfer?.files?.length) await uploadFiles(art.id, e.dataTransfer.files);
  });
  fileInput?.addEventListener("change", async () => {
    if (fileInput.files?.length) await uploadFiles(art.id, fileInput.files);
  });

  document.querySelectorAll("[data-open-att]").forEach((card) => {
    card.addEventListener("click", () => openAttachmentModal(art, card.dataset.openAtt));
  });

  // Activity tabs & diffs
  document.querySelectorAll("[data-act-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activityTab = btn.dataset.actTab;
      renderReaderView();
    });
  });

  document.querySelectorAll("[data-toggle-diff]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.toggleDiff;
      if (state.expandedDiffs.has(id)) state.expandedDiffs.delete(id);
      else state.expandedDiffs.add(id);
      renderReaderView();
    });
  });

  document.getElementById("commentForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("commentInput");
    const text = input.value.trim();
    if (!text) return;
    await api(`/api/articles/${encodeURIComponent(art.id)}/comments`, {
      method: "POST",
      body: { text, author: state.config?.default_author || "Developer" },
    });
    toast("Comment added", "success");
    await selectArticle(art.id);
  });
}

async function uploadFiles(articleId, fileList) {
  for (const file of fileList) {
    const base64 = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = reject;
      reader.readAsDataURL(file);
    });
    await api(`/api/articles/${encodeURIComponent(articleId)}/attachments`, {
      method: "POST",
      body: { filename: file.name, content_base64: base64 },
    });
  }
  toast(`Attached ${fileList.length} file(s)`, "success");
  await selectArticle(articleId);
}

// ---------------------------------------------------------------------------
// Split-Pane Live Editor
// ---------------------------------------------------------------------------
function startEditing() {
  if (!state.activeArticle) return;
  const a = state.activeArticle;
  state.editing = true;
  state.editDraft = {
    title: a.title,
    folder: a.folder || "",
    status: a.status || "published",
    tags: (a.tags || []).join(", "),
    calloutText: a.callout?.text || "",
    calloutType: a.callout?.type || "info",
    body: a.body || "",
  };
  renderMainCanvas();
}

function renderEditorView(mainWrap) {
  const d = state.editDraft;
  mainWrap.innerHTML = `
    <div class="editor-shell">
      <div class="editor-meta-grid">
        <div>
          <label class="field-label">Title</label>
          <input id="edTitle" class="input-control" value="${escapeHtml(d.title)}" />
        </div>
        <div>
          <label class="field-label">Folder Path</label>
          <input id="edFolder" class="input-control" placeholder="e.g. Version control/Git" value="${escapeHtml(d.folder)}" />
        </div>
        <div>
          <label class="field-label">Tags (comma separated)</label>
          <input id="edTags" class="input-control" placeholder="git, ide, setup" value="${escapeHtml(d.tags)}" />
        </div>
        <div>
          <label class="field-label">Status</label>
          <select id="edStatus" class="select-control">
            <option value="published" ${d.status === "published" ? "selected" : ""}>Published</option>
            <option value="draft" ${d.status === "draft" ? "selected" : ""}>Draft</option>
            <option value="archived" ${d.status === "archived" ? "selected" : ""}>Archived</option>
          </select>
        </div>
      </div>

      <div class="editor-toolbar">
        <div class="toolbar-group">
          <button type="button" class="tb-btn" data-insert="**bold**">B</button>
          <button type="button" class="tb-btn" data-insert="*italic*">I</button>
          <button type="button" class="tb-btn" data-insert="\`code\`">&lt;/&gt;</button>
          <button type="button" class="tb-btn" data-insert="\n## Section Heading\n">H2</button>
          <button type="button" class="tb-btn" data-insert="\n### Subsection\n">H3</button>
          <button type="button" class="tb-btn" data-insert="\n\`\`\`bash\n# command\n\`\`\`\n">Code Block</button>
          <button type="button" class="tb-btn" data-insert="\n> [!NOTE]\n> Helpful context here.\n">Callout</button>
          <button type="button" class="tb-btn" data-insert="\n- [ ] Checklist item\n">Checklist</button>
          <button type="button" class="tb-btn" data-insert="\n| Column A | Column B |\n| --- | --- |\n| Value 1 | Value 2 |\n">Table</button>
        </div>
        <div class="toolbar-group">
          <button type="button" class="btn btn-sm" id="edCancel">Cancel</button>
          <button type="button" class="btn btn-primary btn-sm" id="edSave">Save Changes (⌘S)</button>
        </div>
      </div>

      <div class="editor-panes">
        <textarea id="edBody" class="editor-textarea" placeholder="Write Markdown here... Paste screenshots directly!">${escapeHtml(d.body)}</textarea>
        <div id="edPreview" class="editor-preview markdown-body"></div>
      </div>
    </div>
  `;

  const ta = document.getElementById("edBody");
  const prev = document.getElementById("edPreview");
  const syncPreview = () => {
    state.editDraft.body = ta.value;
    prev.innerHTML = renderMarkdown(ta.value).html;
  };
  syncPreview();
  ta.addEventListener("input", syncPreview);

  ta.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveEditedArticle();
    } else if (e.key === "Tab") {
      e.preventDefault();
      const s = ta.selectionStart;
      ta.setRangeText("  ", s, ta.selectionEnd, "end");
      syncPreview();
    }
  });

  // Paste screenshot directly into editor -> upload as attachment & insert markdown image!
  ta.addEventListener("paste", async (e) => {
    const items = e.clipboardData?.items || [];
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        e.preventDefault();
        const file = item.getAsFile();
        if (!file) continue;
        const b64 = await new Promise((res) => {
          const r = new FileReader();
          r.onload = () => res(r.result);
          r.readAsDataURL(file);
        });
        const name = `paste-${Date.now()}.png`;
        const { attachment } = await api(`/api/articles/${encodeURIComponent(state.activeArticle.id)}/attachments`, {
          method: "POST",
          body: { filename: name, content_base64: b64 },
        });
        const pos = ta.selectionStart;
        ta.setRangeText(`\n![${attachment.name}](${attachment.url})\n`, pos, ta.selectionEnd, "end");
        syncPreview();
        toast(`Pasted & attached ${attachment.name}`, "success");
      }
    }
  });

  document.querySelectorAll("[data-insert]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const pos = ta.selectionStart;
      ta.setRangeText(btn.dataset.insert, pos, ta.selectionEnd, "end");
      ta.focus();
      syncPreview();
    });
  });

  document.getElementById("edCancel")?.addEventListener("click", () => {
    state.editing = false;
    state.editDraft = null;
    renderMainCanvas();
  });

  document.getElementById("edSave")?.addEventListener("click", saveEditedArticle);
}

async function saveEditedArticle() {
  const art = state.activeArticle;
  if (!art) return;
  const title = document.getElementById("edTitle").value.trim() || art.title;
  const folder = document.getElementById("edFolder").value.trim();
  const status = document.getElementById("edStatus").value;
  const tags = document.getElementById("edTags").value.split(",").map((s) => s.trim()).filter(Boolean);
  const body = document.getElementById("edBody").value;

  const { article } = await api(`/api/articles/${encodeURIComponent(art.id)}`, {
    method: "PUT",
    body: { title, folder, status, tags, body },
  });
  toast(`Saved ${article.id}`, "success");
  state.editing = false;
  state.editDraft = null;
  await loadBootstrap(article.id);
}

async function runAiTransform(action) {
  const art = state.activeArticle;
  if (!art) return;
  toast(`Running AI (${action})...`);
  try {
    const res = await api("/api/ai/transform", {
      method: "POST",
      body: { title: art.title, body: art.body, action },
    });
    const { article } = await api(`/api/articles/${encodeURIComponent(art.id)}`, {
      method: "PUT",
      body: { body: res.body, updated_by: `AI (${res.provider_used})` },
    });
    toast(`Updated via ${res.provider_used}/${res.model_used}`, "success");
    await loadBootstrap(article.id);
  } catch (err) {
    toast(err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Modals (AI Studio, Ask KB, Import Project, AI Providers, New Article, Lightbox)
// ---------------------------------------------------------------------------
function openModal(html) {
  const backdrop = document.getElementById("modalBackdrop");
  const card = document.getElementById("modalCard");
  card.innerHTML = html;
  backdrop.classList.remove("hidden");
  card.querySelectorAll("[data-close-modal]").forEach((b) => b.addEventListener("click", closeModal));
}

function closeModal() {
  document.getElementById("modalBackdrop").classList.add("hidden");
}

function providerOptionsHtml(selected) {
  const list = [
    ["ollama", "Local AI — Ollama (localhost:11434)"],
    ["local_openai", "Local AI — LM Studio / llama.cpp / vLLM"],
    ["openai", "Cloud AI — OpenAI (API Key)"],
    ["anthropic", "Cloud AI — Anthropic Claude (API Key)"],
    ["gemini", "Cloud AI — Google Gemini (API Key)"],
    ["openrouter", "Cloud AI — OpenRouter (API Key)"],
    ["offline", "Built-in Offline Synthesizer (No LLM needed)"],
  ];
  return list
    .map(([val, label]) => `<option value="${val}" ${selected === val ? "selected" : ""}>${label}</option>`)
    .join("");
}

function localModelLabel(m) {
  const rt = m.runtime === "ollama" ? "Ollama" : "LM Studio";
  const parts = [rt, m.params, m.quantization, m.size_gb ? `${m.size_gb} GB` : "", m.status].filter(Boolean);
  return `${m.display_name || m.id} (${parts.join(" • ")})`;
}

async function refreshLocalModels() {
  const res = await api("/api/providers/local-models");
  state.localModels = res.models || [];
  state.localRuntimes = res.runtimes || {};
  return res;
}

function setupLocalModelPicker({ selectId, refreshBtnId, loadBtnId, statusId, providerSelectId, modelInputId }) {
  const sel = document.getElementById(selectId);
  const refreshBtn = document.getElementById(refreshBtnId);
  const loadBtn = document.getElementById(loadBtnId);
  const statusEl = document.getElementById(statusId);
  const provSel = document.getElementById(providerSelectId);
  const modelIn = modelInputId ? document.getElementById(modelInputId) : null;

  const renderOptions = () => {
    const models = state.localModels || [];
    const currentModel = modelIn ? modelIn.value.trim() : "";
    sel.innerHTML = `<option value="">-- Choose an installed local model (${models.length} found) --</option>` +
      models
        .map((m, idx) => `<option value="${idx}" ${m.id === currentModel ? "selected" : ""}>${escapeHtml(localModelLabel(m))}</option>`)
        .join("");
    updateLoadButton();
  };

  const updateLoadButton = () => {
    if (!loadBtn || !statusEl) return;
    const idx = sel.value;
    const m = idx !== "" ? state.localModels[Number(idx)] : null;
    if (!m) {
      loadBtn.classList.add("hidden");
      statusEl.textContent = state.localModels.length
        ? "Pick an installed local model to auto-configure Provider & Model."
        : "No local models detected yet. Start Ollama or LM Studio, or use a Cloud API key.";
      return;
    }
    if (m.runtime === "lmstudio" && m.status !== "loaded" && m.can_auto_load) {
      loadBtn.classList.remove("hidden");
      statusEl.textContent = `LM Studio server is not loaded with "${m.display_name}". Click "Load in LM Studio" to start & load it.`;
    } else {
      loadBtn.classList.add("hidden");
      statusEl.textContent = `Ready: ${m.display_name} via ${m.runtime === "ollama" ? "Ollama" : "LM Studio / Local OpenAI"}.`;
    }
  };

  sel.addEventListener("change", () => {
    const idx = sel.value;
    if (idx === "") {
      updateLoadButton();
      return;
    }
    const m = state.localModels[Number(idx)];
    if (!m) return;
    if (provSel) provSel.value = m.provider;
    if (modelIn) modelIn.value = m.id;
    updateLoadButton();
  });

  refreshBtn?.addEventListener("click", async () => {
    refreshBtn.disabled = true;
    try {
      await refreshLocalModels();
      renderOptions();
      toast(`Detected ${state.localModels.length} local model(s)`, "success");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      refreshBtn.disabled = false;
    }
  });

  loadBtn?.addEventListener("click", async () => {
    const idx = sel.value;
    const m = idx !== "" ? state.localModels[Number(idx)] : null;
    if (!m) return;
    loadBtn.disabled = true;
    loadBtn.textContent = "Loading...";
    try {
      await api("/api/providers/local-load", {
        method: "POST",
        body: { model: m.id, runtime: m.runtime },
      });
      await refreshLocalModels();
      renderOptions();
      toast(`Loaded ${m.display_name} in LM Studio`, "success");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      loadBtn.disabled = false;
      loadBtn.textContent = "⚡ Load in LM Studio";
    }
  });

  refreshLocalModels().then(renderOptions).catch(() => renderOptions());
}

function openAiStudioModal() {
  const activeProv = state.providers?.active_provider || "ollama";
  const projOptions = state.projects
    .map((p) => `<option value="${escapeHtml(p.name)}">${escapeHtml(p.name)}</option>`)
    .join("");
  const tplOptions = Object.entries(state.templates || {})
    .map(([k, v]) => `<option value="${k}">${escapeHtml(v.name)}</option>`)
    .join("");

  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">✨ AI Knowledge Base Studio</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div class="modal-tabs">
        <button type="button" class="tab-pill active" data-studio-tab="doc">📄 From Markdown / Prompt / Vision</button>
        <button type="button" class="tab-pill" data-studio-tab="git">🔀 From Git Diff / Commits</button>
        <button type="button" class="tab-pill" data-studio-tab="capture">🐛 Capture Error / Log</button>
      </div>

      <div class="provider-card">
        <div class="provider-head">
          <label class="field-label" style="margin:0;">Installed Local Models on This Machine</label>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn btn-sm hidden" id="btnAiLoadLocal">⚡ Load in LM Studio</button>
            <button type="button" class="btn btn-sm" id="btnAiRefreshLocal">↻ Scan Local Models</button>
          </div>
        </div>
        <select id="aiStudioLocalModelSelect" class="select-control">
          <option value="">Scanning local models...</option>
        </select>
        <div id="aiLocalStatus" style="font-size:12px;color:var(--text-secondary);"></div>
      </div>

      <div class="form-grid-2">
        <div>
          <label class="field-label">AI Provider</label>
          <select id="aiStudioProvider" class="select-control">${providerOptionsHtml(activeProv)}</select>
        </div>
        <div>
          <label class="field-label">Model (auto-filled or custom)</label>
          <input id="aiStudioModel" class="input-control" placeholder="Leave blank to use provider default" />
        </div>
      </div>

      <div class="form-grid-2">
        <div>
          <label class="field-label">Project Space</label>
          <select id="aiStudioProject" class="select-control">${projOptions}</select>
        </div>
        <div>
          <label class="field-label">Article Template</label>
          <select id="aiStudioTemplate" class="select-control">${tplOptions}</select>
        </div>
      </div>

      <div class="form-grid-2">
        <div>
          <label class="field-label">Target Folder Path (optional)</label>
          <input id="aiStudioFolder" class="input-control" placeholder="e.g. Version control / Git" />
        </div>
        <div>
          <label class="field-label">API Key Override (optional)</label>
          <input id="aiStudioKey" type="password" class="input-control" placeholder="sk-... (not needed for Local AI)" />
        </div>
      </div>

      <!-- Tab 1: Markdown / Prompt / Vision -->
      <div id="studioTabDoc" style="display:flex;flex-direction:column;gap:12px;">
        <div class="form-grid-2">
          <div id="aiMdDropzone" class="dropzone-lg">
            <input type="file" id="aiMdFileInput" accept=".md,.mdx,.txt,.py,.ts,.js,.go,.json,.yaml,.yml,.rst" class="hidden" />
            <div id="aiFileStatus">📄 Drop <strong>.md / doc / code</strong></div>
          </div>
          <div id="aiImgDropzone" class="dropzone-lg">
            <input type="file" id="aiImgFileInput" accept="image/*" class="hidden" />
            <div id="aiImgStatus">🖼 Attach <strong>screenshot / diagram</strong> (Vision)</div>
          </div>
        </div>
        <div>
          <label class="field-label">Description / Context / Error Log / Instructions</label>
          <textarea id="aiStudioDesc" class="textarea-control" rows="3" placeholder="Describe what this KB entry should cover, paste terminal errors, or ask to document the attached screenshot..."></textarea>
        </div>
        <div>
          <label class="field-label">Source Markdown / Documentation Content</label>
          <textarea id="aiStudioSource" class="textarea-control" rows="5" placeholder="Paste raw README.md, docs, or code here..."></textarea>
        </div>
      </div>

      <!-- Tab 2: From Git Diff -->
      <div id="studioTabGit" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div class="form-grid-2">
          <div>
            <label class="field-label">Local Git Repository Path</label>
            <input id="aiGitRepo" class="input-control" placeholder="Leave blank for current workspace" />
          </div>
          <div>
            <label class="field-label">Commit / Revision Range</label>
            <input id="aiGitRange" class="input-control" value="HEAD~5..HEAD" />
          </div>
        </div>
        <p style="margin:0;font-size:12.5px;color:var(--text-secondary);">
          Reads recent commit logs and diffs to generate an Architecture Decision Record (ADR), changelog, or troubleshooting guide.
        </p>
      </div>

      <!-- Tab 3: Capture Error / Log -->
      <div id="studioTabCapture" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <label class="field-label">Command Executed (optional)</label>
          <input id="aiCapCmd" class="input-control" placeholder="e.g. pytest tests/ or docker compose up" />
        </div>
        <div>
          <label class="field-label">Terminal Error / Stack Trace / Log Output</label>
          <textarea id="aiCapLog" class="textarea-control" rows="6" placeholder="Paste failing stderr or stack trace here — DevKB will check existing runbooks and draft a Troubleshooting article..."></textarea>
        </div>
        <div id="aiCapMatches" style="font-size:12px;color:var(--text-secondary);"></div>
      </div>

      <div id="aiStreamWrap" class="hidden">
        <label class="field-label">Live AI Output Stream</label>
        <div id="aiStreamBox" class="stream-box"></div>
      </div>
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Cancel</button>
      <button type="button" class="btn btn-primary" id="btnRunAiGenerate">✨ Generate & Save Article</button>
    </div>
  `);

  let activeTab = "doc";
  let sourceName = "";
  let imageDataUrls = [];

  document.querySelectorAll("[data-studio-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.studioTab;
      document.querySelectorAll("[data-studio-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      document.getElementById("studioTabDoc").classList.toggle("hidden", activeTab !== "doc");
      document.getElementById("studioTabGit").classList.toggle("hidden", activeTab !== "git");
      document.getElementById("studioTabCapture").classList.toggle("hidden", activeTab !== "capture");
    });
  });

  setupLocalModelPicker({
    selectId: "aiStudioLocalModelSelect",
    refreshBtnId: "btnAiRefreshLocal",
    loadBtnId: "btnAiLoadLocal",
    statusId: "aiLocalStatus",
    providerSelectId: "aiStudioProvider",
    modelInputId: "aiStudioModel",
  });

  const fileInput = document.getElementById("aiMdFileInput");
  const drop = document.getElementById("aiMdDropzone");
  const loadFile = async (f) => {
    sourceName = f.name;
    document.getElementById("aiStudioSource").value = await f.text();
    document.getElementById("aiFileStatus").innerHTML = `✅ Loaded <strong>${escapeHtml(f.name)}</strong> (${formatBytes(f.size)})`;
  };
  drop.addEventListener("click", () => fileInput.click());
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("drag-over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("drag-over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("drag-over");
    if (e.dataTransfer?.files?.[0]) loadFile(e.dataTransfer.files[0]);
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files?.[0]) loadFile(fileInput.files[0]);
  });

  const imgInput = document.getElementById("aiImgFileInput");
  const imgDrop = document.getElementById("aiImgDropzone");
  const loadImg = (f) => {
    const reader = new FileReader();
    reader.onload = () => {
      imageDataUrls = [String(reader.result)];
      document.getElementById("aiImgStatus").innerHTML = `🖼 Attached <strong>${escapeHtml(f.name)}</strong>`;
    };
    reader.readAsDataURL(f);
  };
  imgDrop.addEventListener("click", () => imgInput.click());
  imgDrop.addEventListener("dragover", (e) => { e.preventDefault(); imgDrop.classList.add("drag-over"); });
  imgDrop.addEventListener("dragleave", () => imgDrop.classList.remove("drag-over"));
  imgDrop.addEventListener("drop", (e) => {
    e.preventDefault();
    imgDrop.classList.remove("drag-over");
    if (e.dataTransfer?.files?.[0]) loadImg(e.dataTransfer.files[0]);
  });
  imgInput.addEventListener("change", () => {
    if (imgInput.files?.[0]) loadImg(imgInput.files[0]);
  });

  document.getElementById("btnRunAiGenerate").addEventListener("click", async () => {
    const btn = document.getElementById("btnRunAiGenerate");
    const common = {
      provider: document.getElementById("aiStudioProvider").value,
      model: document.getElementById("aiStudioModel").value.trim() || undefined,
      api_key: document.getElementById("aiStudioKey").value.trim() || undefined,
      project: document.getElementById("aiStudioProject").value,
      template: document.getElementById("aiStudioTemplate").value,
      folder: document.getElementById("aiStudioFolder").value.trim(),
      save: true,
    };

    if (activeTab === "git") {
      btn.disabled = true;
      btn.textContent = "Analyzing Git Diff...";
      try {
        const { article, generated } = await api("/api/ai/from-git", {
          method: "POST",
          body: {
            ...common,
            directory: document.getElementById("aiGitRepo").value.trim() || undefined,
            rev_range: document.getElementById("aiGitRange").value.trim() || "HEAD~5..HEAD",
          },
        });
        closeModal();
        toast(`Created [${article.id}] from Git (${generated.provider_used}/${generated.model_used})`, "success");
        await loadBootstrap(article.id);
      } catch (err) {
        toast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "✨ Generate & Save Article";
      }
      return;
    }

    if (activeTab === "capture") {
      const logText = document.getElementById("aiCapLog").value.trim();
      if (!logText) {
        toast("Paste terminal error or log output first.", "error");
        return;
      }
      btn.disabled = true;
      btn.textContent = "Diagnosing...";
      try {
        const res = await api("/api/ai/capture", {
          method: "POST",
          body: {
            ...common,
            log_text: logText,
            command: document.getElementById("aiCapCmd").value.trim(),
            folder: common.folder || "Troubleshooting",
          },
        });
        closeModal();
        toast(`Captured [${res.article.id}] Troubleshooting entry`, "success");
        await loadBootstrap(res.article.id);
      } catch (err) {
        toast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "✨ Generate & Save Article";
      }
      return;
    }

    const desc = document.getElementById("aiStudioDesc").value;
    const src = document.getElementById("aiStudioSource").value;
    if (!desc.trim() && !src.trim() && !imageDataUrls.length) {
      toast("Provide a description, markdown file, or screenshot.", "error");
      return;
    }
    btn.disabled = true;
    btn.textContent = "Streaming...";
    const streamWrap = document.getElementById("aiStreamWrap");
    const streamBox = document.getElementById("aiStreamBox");
    streamWrap.classList.remove("hidden");
    streamBox.textContent = "";

    try {
      let finalPayload = null;
      await streamPost(
        "/api/ai/generate/stream",
        {
          ...common,
          description: desc,
          source_markdown: src,
          source_name: sourceName,
          image_data_urls: imageDataUrls.length ? imageDataUrls : undefined,
        },
        {
          onDelta: (chunk) => {
            streamBox.textContent += chunk;
            streamBox.scrollTop = streamBox.scrollHeight;
          },
          onDone: (payload) => {
            finalPayload = payload;
          },
        }
      );
      if (finalPayload?.article) {
        closeModal();
        toast(
          `Created [${finalPayload.article.id}] via ${finalPayload.generated.provider_used}/${finalPayload.generated.model_used}`,
          "success"
        );
        await loadBootstrap(finalPayload.article.id);
      }
    } catch (err) {
      toast(err.message, "error");
      btn.disabled = false;
      btn.textContent = "✨ Generate & Save Article";
    }
  });
}

function openAskKbModal() {
  const activeProv = state.providers?.active_provider || "ollama";
  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">💬 Ask Your Knowledge Base</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div class="provider-card">
        <div class="provider-head">
          <label class="field-label" style="margin:0;">Installed Local Model (optional)</label>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn btn-sm hidden" id="btnAskLoadLocal">⚡ Load in LM Studio</button>
            <button type="button" class="btn btn-sm" id="btnAskRefreshLocal">↻ Scan</button>
            ${state.readonly ? "" : `<button type="button" class="btn btn-sm" id="btnReindexEmb" title="Build semantic embeddings index">🧠 Reindex</button>`}
          </div>
        </div>
        <select id="askLocalModelSelect" class="select-control">
          <option value="">Scanning local models...</option>
        </select>
        <div id="askLocalStatus" style="font-size:12px;color:var(--text-secondary);"></div>
      </div>
      <div class="form-grid-2">
        <div>
          <label class="field-label">AI Provider</label>
          <select id="askProvider" class="select-control">${providerOptionsHtml(activeProv)}</select>
        </div>
        <div>
          <label class="field-label">Project Scope</label>
          <select id="askProject" class="select-control">
            <option value="">All Projects</option>
            ${state.projects.map((p) => `<option value="${escapeHtml(p.slug)}">${escapeHtml(p.name)}</option>`).join("")}
          </select>
        </div>
      </div>
      <div>
        <label class="field-label">Model Override (optional)</label>
        <input id="askModelInput" class="input-control" placeholder="Leave blank for provider default" />
      </div>
      <div style="display:flex;gap:8px;">
        <input id="askInput" class="input-control" placeholder="e.g. How do I configure non-modal commit to behave like modal?" />
        <button type="button" class="btn btn-primary" id="btnAskRun">Ask</button>
      </div>
      <div id="askResult" class="markdown-body" style="background:var(--bg-surface);padding:14px;border-radius:8px;min-height:110px;">
        <span style="color:var(--text-muted)">Ask any question and DevKB will retrieve matching articles via hybrid keyword + semantic search and stream a cited answer.</span>
      </div>
    </div>
  `);

  setupLocalModelPicker({
    selectId: "askLocalModelSelect",
    refreshBtnId: "btnAskRefreshLocal",
    loadBtnId: "btnAskLoadLocal",
    statusId: "askLocalStatus",
    providerSelectId: "askProvider",
    modelInputId: "askModelInput",
  });

  document.getElementById("btnReindexEmb")?.addEventListener("click", async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    try {
      const res = await api("/api/search/reindex", { method: "POST", body: {} });
      toast(`Indexed ${res.count} article(s) using ${res.backend}`, "success");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      b.disabled = false;
    }
  });

  const run = async () => {
    const q = document.getElementById("askInput").value.trim();
    if (!q) return;
    const out = document.getElementById("askResult");
    out.innerHTML = `<span style="color:var(--text-secondary)">Searching KB & streaming answer...</span>`;
    let streamedText = "";
    try {
      await streamPost(
        "/api/ai/ask/stream",
        {
          question: q,
          provider: document.getElementById("askProvider").value,
          model: document.getElementById("askModelInput").value.trim() || undefined,
          project_slug: document.getElementById("askProject").value || undefined,
        },
        {
          onDelta: (chunk) => {
            streamedText += chunk;
            out.innerHTML = renderMarkdown(streamedText).html;
          },
          onDone: (res) => {
            const cites = (res.citations || [])
              .map((c) => `<button type="button" class="wiki-link" data-cite-id="${escapeHtml(c.id)}">${escapeHtml(c.id)} — ${escapeHtml(c.title)}</button>`)
              .join(" ");
            out.innerHTML = `
              ${renderMarkdown(res.answer || streamedText).html}
              <div style="margin-top:12px;padding-top:10px;border-top:1px solid var(--border-subtle);font-size:12px;">
                <strong>Cited Articles:</strong> ${cites || "None"}
              </div>
            `;
            out.querySelectorAll("[data-cite-id]").forEach((b) => {
              b.addEventListener("click", () => {
                closeModal();
                selectArticle(b.dataset.citeId);
              });
            });
          },
        }
      );
    } catch (err) {
      out.innerHTML = `<span style="color:var(--red)">${escapeHtml(err.message)}</span>`;
    }
  };
  document.getElementById("btnAskRun").addEventListener("click", run);
  document.getElementById("askInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") run();
  });
}

function openImportModal() {
  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">📂 Auto-Scan Project Docs (PRD/ARD/API), Graphify & Importers</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div class="modal-tabs">
        <button type="button" class="tab-pill active" data-imp-tab="smart">⚡ Smart Project Sync</button>
        <button type="button" class="tab-pill" data-imp-tab="dir">📁 Local Docs</button>
        <button type="button" class="tab-pill" data-imp-tab="graphify">🕸 Graphify / AST</button>
        <button type="button" class="tab-pill" data-imp-tab="pack">📦 Repo Pack</button>
        <button type="button" class="tab-pill" data-imp-tab="doc">📓 Notebook / PDF</button>
        <button type="button" class="tab-pill" data-imp-tab="openapi">📜 OpenAPI</button>
        <button type="button" class="tab-pill" data-imp-tab="url">🌐 Web URL</button>
      </div>

      <div id="impTabSmart" style="display:flex;flex-direction:column;gap:12px;">
        <div class="form-grid-2">
          <div>
            <label class="field-label">Project or Workspace Directory</label>
            <input id="syncProjDir" class="input-control" value="." placeholder="/path/to/repo or /path/to/workspace" />
          </div>
          <div>
            <label class="field-label">Target Project Space (blank = repo name)</label>
            <input id="syncProjName" class="input-control" placeholder="Auto-detected from folder" />
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">
          <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
            <input type="checkbox" id="syncWorkspaceMode" /> Scan child folders as separate projects
          </label>
          <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
            <input type="checkbox" id="syncUseAi" /> Adapt / synthesize with AI
          </label>
          <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
            <input type="checkbox" id="syncBootstrapMissing" /> Auto-create missing docs from code
          </label>
          <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
            <input type="checkbox" id="syncWriteRepoDocs" /> Write missing .md files into repo
          </label>
          <button type="button" class="btn btn-sm" id="btnScanSmartProj">🔍 Scan Project Docs</button>
        </div>
        <div id="smartScanSummary" class="muted" style="font-size:12px;">
          Detects existing <strong>PRD</strong>, <strong>ARD</strong>, <strong>ADR</strong>, <strong>API.md</strong>, <strong>OpenAPI specs</strong>, <strong>Runbooks</strong> & <strong>Notebooks</strong> — and detects missing docs that can be auto-generated from your codebase.
        </div>
        <div id="smartFilesList" style="max-height:180px;overflow-y:auto;border:1px solid var(--border-subtle);border-radius:8px;padding:10px;background:var(--bg-input);font-size:12.5px;color:var(--text-muted);">
          Click <strong>🔍 Scan Project Docs</strong> to inspect detected documentation, missing gaps, and folder mapping.
        </div>
        <div id="smartMissingWrap" class="hidden" style="border:1px solid var(--accent-border);border-radius:8px;padding:10px;background:var(--bg-surface);">
          <div style="font-size:12px;font-weight:600;color:var(--text-strong);margin-bottom:6px;">✨ Missing Docs Detected (Auto-Generate from Codebase Signals)</div>
          <div id="smartMissingList" style="max-height:140px;overflow-y:auto;font-size:12px;"></div>
        </div>
      </div>

      <div id="impTabDir" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div class="form-grid-2">
          <div>
            <label class="field-label">Local Project / Docs Directory</label>
            <input id="impDir" class="input-control" placeholder="/path/to/my-repo or ./docs" />
          </div>
          <div>
            <label class="field-label">Target Project Space</label>
            <input id="impProj" class="input-control" value="Imported Docs" />
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">
          <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
            <input type="checkbox" id="impIncludeCode" /> Include code/config files (.py, .ts, .go, .yaml)
          </label>
          <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
            <input type="checkbox" id="impUseAi" /> Synthesize KB articles with AI
          </label>
          <button type="button" class="btn btn-sm" id="btnScanDir">Scan Directory</button>
        </div>
        <div id="impFilesList" style="max-height:240px;overflow-y:auto;border:1px solid var(--border-subtle);border-radius:8px;padding:10px;background:var(--bg-input);font-size:12.5px;color:var(--text-muted);">
          Enter a directory path and click <strong>Scan Directory</strong>.
        </div>
      </div>

      <div id="impTabGraphify" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <label class="field-label">Workspace Directory or graphify-out/graph.json Path</label>
          <input id="gfPath" class="input-control" value="." placeholder="/path/to/repo or /path/to/graphify-out/graph.json" />
        </div>
        <div class="form-grid-2">
          <div>
            <label class="field-label">Target Project Space</label>
            <input id="gfProj" class="input-control" value="Architecture" />
          </div>
          <div>
            <label class="field-label">Folder Path</label>
            <input id="gfFolder" class="input-control" value="Codebase Graph" />
          </div>
        </div>
        <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
          <input type="checkbox" id="gfUseAi" /> Enhance architecture overview with AI
        </label>
        <div class="muted" style="font-size:12px;">
          Auto-loads <code>graphify-out/graph.json</code> if present, or runs DevKB's built-in Python/JS/TS/Go AST graph scanner.
        </div>
      </div>

      <div id="impTabPack" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <label class="field-label">Repository Directory (Repomix / Gitingest-style Pack)</label>
          <input id="packDir" class="input-control" value="." placeholder="/path/to/repo" />
        </div>
        <div class="form-grid-2">
          <div>
            <label class="field-label">Target Project Space (blank = folder name)</label>
            <input id="packProj" class="input-control" placeholder="My Service" />
          </div>
          <div>
            <label class="field-label">Folder Path</label>
            <input id="packFolder" class="input-control" value="Onboarding" />
          </div>
        </div>
        <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
          <input type="checkbox" id="packUseAi" checked /> Generate AI-synthesized Onboarding Guide (uncheck for raw digest)
        </label>
      </div>

      <div id="impTabDoc" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <label class="field-label">Select Document (.ipynb, .pdf, .docx, .pptx, .xlsx)</label>
          <input id="docImpFile" type="file" class="input-control" accept=".ipynb,.pdf,.docx,.pptx,.xlsx" />
        </div>
        <div class="form-grid-2">
          <div>
            <label class="field-label">Target Project Space</label>
            <input id="docImpProj" class="input-control" value="Imported Docs" />
          </div>
          <div>
            <label class="field-label">Folder Path</label>
            <input id="docImpFolder" class="input-control" value="Documents" />
          </div>
        </div>
        <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
          <input type="checkbox" id="docImpAi" /> Structure extracted content into a polished KB guide with AI
        </label>
        <div class="muted" style="font-size:12px;">
          Jupyter <code>.ipynb</code> notebooks convert natively with zero dependencies; Office/PDF files use optional <code>markitdown</code> CLI if installed.
        </div>
      </div>

      <div id="impTabOpenapi" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div class="form-grid-2">
          <div>
            <label class="field-label">Target Project Space</label>
            <input id="oapiProj" class="input-control" value="API Reference" />
          </div>
          <div>
            <label class="field-label">Folder Path</label>
            <input id="oapiFolder" class="input-control" value="API Reference" />
          </div>
        </div>
        <div>
          <label class="field-label">OpenAPI / Swagger File Path OR Paste JSON / YAML</label>
          <textarea id="oapiSpec" class="textarea-control" rows="6" placeholder="/path/to/openapi.json OR paste OpenAPI JSON/YAML here..."></textarea>
        </div>
        <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
          <input type="checkbox" id="oapiUseAi" /> Enhance descriptions & examples with AI
        </label>
      </div>

      <div id="impTabUrl" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <label class="field-label">GitHub Issue / PR, Raw File, or Web Docs URL</label>
          <input id="urlImpHref" class="input-control" placeholder="https://github.com/owner/repo/issues/123 or https://..." />
        </div>
        <div class="form-grid-2">
          <div>
            <label class="field-label">Target Project Space</label>
            <input id="urlImpProj" class="input-control" value="Imported Docs" />
          </div>
          <div>
            <label class="field-label">Folder Path</label>
            <input id="urlImpFolder" class="input-control" value="External References" />
          </div>
        </div>
        <label style="display:flex;align-items:center;gap:6px;font-size:13px;">
          <input type="checkbox" id="urlImpAi" checked /> Structure into clean KB article with AI
        </label>
      </div>
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Cancel</button>
      <button type="button" class="btn btn-primary" id="btnRunImport">Sync & Adapt Project</button>
    </div>
  `);

  let impMode = "smart";
  const runBtn = document.getElementById("btnRunImport");
  const tabMap = {
    smart: "impTabSmart",
    dir: "impTabDir",
    graphify: "impTabGraphify",
    pack: "impTabPack",
    doc: "impTabDoc",
    openapi: "impTabOpenapi",
    url: "impTabUrl",
  };
  const labelMap = {
    smart: "Sync & Adapt Project",
    dir: "Import Selected",
    graphify: "Import Code Graph",
    pack: "Generate Onboarding Pack",
    doc: "Convert & Import Document",
    openapi: "Import OpenAPI Spec",
    url: "Import URL",
  };
  document.querySelectorAll("[data-imp-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      impMode = btn.dataset.impTab;
      document.querySelectorAll("[data-imp-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      Object.entries(tabMap).forEach(([k, id]) => {
        document.getElementById(id)?.classList.toggle("hidden", impMode !== k);
      });
      runBtn.disabled = impMode === "dir" && !document.querySelectorAll(".imp-file-cb:checked").length;
      runBtn.textContent = labelMap[impMode] || "Import";
    });
  });

  document.getElementById("btnScanSmartProj")?.addEventListener("click", async () => {
    const dir = document.getElementById("syncProjDir").value.trim() || ".";
    const proj = document.getElementById("syncProjName").value.trim();
    const wsMode = document.getElementById("syncWorkspaceMode").checked;
    const summaryEl = document.getElementById("smartScanSummary");
    const box = document.getElementById("smartFilesList");
    const missWrap = document.getElementById("smartMissingWrap");
    const missBox = document.getElementById("smartMissingList");
    box.textContent = "Scanning...";
    missWrap?.classList.add("hidden");
    try {
      const res = await api("/api/import/scan", {
        method: "POST",
        body: { directory: dir, project: proj, smart_docs: true, workspace_scan: wsMode },
      });
      if (wsMode) {
        const subs = res.subprojects || [];
        summaryEl.textContent = `Discovered ${subs.length} project(s) under ${dir}.`;
        if (!subs.length) {
          box.textContent = "No documented or code-bearing child projects found.";
          return;
        }
        box.innerHTML = subs
          .map(
            (p) => `
            <div style="display:flex;align-items:center;justify-content:space-between;padding:6px 4px;border-bottom:1px solid var(--border-subtle);color:var(--text-primary);">
              <div><strong>${escapeHtml(p.name)}</strong> <span class="muted">(${escapeHtml(p.dir_name)})</span></div>
              <div class="muted" style="font-size:11.5px;">${p.doc_count} docs${p.missing_count ? ` • ${p.missing_count} missing` : ""} • ${escapeHtml(Object.entries(p.counts_by_type || {}).map(([k, v]) => `${k}:${v}`).join(", "))}</div>
            </div>`
          )
          .join("");
        return;
      }

      const files = res.files || [];
      const missing = res.missing_docs || [];
      const syn = res.sync_summary || {};
      if (!proj && res.project_suggestion) {
        document.getElementById("syncProjName").placeholder = res.project_suggestion;
      }
      summaryEl.innerHTML = `Project: <strong>${escapeHtml(res.project_suggestion || "Project")}</strong> • ${files.length} docs found (${syn.new || 0} new, ${syn.updated || 0} updated, ${syn.unchanged || 0} up-to-date) • ${missing.length} missing gap(s)`;
      if (!files.length) {
        box.textContent = missing.length
          ? "No existing doc files found — ready to auto-generate missing docs from code below!"
          : "No documentation or source files found in this directory.";
      } else {
        box.innerHTML = files
          .map(
            (f) => `
            <label style="display:flex;align-items:center;gap:8px;padding:5px 2px;border-bottom:1px solid var(--border-subtle);color:var(--text-primary);cursor:pointer;">
              <input type="checkbox" class="smart-file-cb" value="${escapeHtml(f.rel_path)}" ${f.sync_status !== "unchanged" ? "checked" : ""} />
              <span class="doc-type-badge ${escapeHtml(f.doc_type)}">${escapeHtml(f.doc_type_label)}</span>
              <code style="font-size:11.5px;">${escapeHtml(f.rel_path)}</code>
              <span class="muted" style="font-size:11px;">→ ${escapeHtml(f.suggested_folder)}</span>
              <span class="sync-status-pill ${escapeHtml(f.sync_status)}" style="margin-left:auto;">${escapeHtml(f.sync_status)}</span>
            </label>`
          )
          .join("");
      }

      if (missing.length && missWrap && missBox) {
        missWrap.classList.remove("hidden");
        const bootCb = document.getElementById("syncBootstrapMissing");
        if (bootCb && !files.length) bootCb.checked = true;
        missBox.innerHTML = missing
          .map(
            (m) => `
            <label style="display:flex;align-items:center;gap:8px;padding:5px 2px;border-bottom:1px solid var(--border-subtle);color:var(--text-primary);cursor:pointer;">
              <input type="checkbox" class="missing-doc-cb" value="${escapeHtml(m.doc_type)}" ${m.recommended ? "checked" : ""} />
              <span class="doc-type-badge ${escapeHtml(m.doc_type)}">${escapeHtml(m.doc_type_label)}</span>
              <code style="font-size:11.5px;">${escapeHtml(m.target_repo_file)}</code>
              <span class="muted" style="font-size:11px;">→ ${escapeHtml(m.suggested_folder)}</span>
              <span class="muted" style="margin-left:auto;font-size:11px;">${escapeHtml(m.reason)}</span>
            </label>`
          )
          .join("");
      }
    } catch (err) {
      box.textContent = err.message;
      toast(err.message, "error");
    }
  });

  document.getElementById("btnScanDir").addEventListener("click", async () => {
    const dir = document.getElementById("impDir").value.trim();
    if (!dir) return;
    try {
      const { files } = await api("/api/import/scan", {
        method: "POST",
        body: { directory: dir, include_code: document.getElementById("impIncludeCode").checked },
      });
      const box = document.getElementById("impFilesList");
      if (!files.length) {
        box.textContent = "No matching documentation files found.";
        return;
      }
      box.innerHTML = files
        .map(
          (f) => `
          <label style="display:flex;align-items:center;gap:8px;padding:4px 0;color:var(--text-primary);cursor:pointer;">
            <input type="checkbox" class="imp-file-cb" value="${escapeHtml(f.path)}" checked />
            <code>${escapeHtml(f.rel_path)}</code>
            <span style="margin-left:auto;color:var(--text-muted);">${formatBytes(f.size)}</span>
          </label>`
        )
        .join("");
      runBtn.disabled = false;
    } catch (err) {
      toast(err.message, "error");
    }
  });

  runBtn.addEventListener("click", async () => {
    runBtn.disabled = true;
    runBtn.textContent = "Importing...";
    try {
      if (impMode === "smart") {
        const wsMode = document.getElementById("syncWorkspaceMode").checked;
        const checked = [...document.querySelectorAll(".smart-file-cb:checked")].map((c) => c.value);
        const missingChecked = [...document.querySelectorAll(".missing-doc-cb:checked")].map((c) => c.value);
        const bootstrapChecked = document.getElementById("syncBootstrapMissing")?.checked;
        const writeRepo = document.getElementById("syncWriteRepoDocs")?.checked || false;
        const res = await api("/api/import/sync-project", {
          method: "POST",
          body: {
            directory: document.getElementById("syncProjDir").value.trim() || ".",
            project: document.getElementById("syncProjName").value.trim(),
            workspace_scan: wsMode,
            use_ai: document.getElementById("syncUseAi").checked,
            selected_paths: !wsMode && checked.length ? checked : undefined,
            bootstrap_missing: bootstrapChecked || missingChecked.length > 0 ? true : undefined,
            selected_missing: !wsMode && missingChecked.length ? missingChecked : undefined,
            write_repo_docs: writeRepo,
          },
        });
        closeModal();
        if (wsMode) {
          toast(`Synced ${res.projects_synced} project(s): +${res.total_created} (bootstrapped ${res.total_bootstrapped || 0})`, "success");
          const firstId = res.results?.[0]?.index_article?.id || res.results?.[0]?.created?.[0]?.id;
          await loadBootstrap(firstId);
        } else {
          const bootCount = (res.bootstrapped || []).length;
          toast(`Adapted '${res.project}': +${res.created.length} created (${bootCount} bootstrapped), ~${res.updated.length} updated`, "success");
          const openId = res.index_article?.id || res.created?.[0]?.id || res.updated?.[0]?.id;
          await loadBootstrap(openId);
        }
        return;
      }
      if (impMode === "graphify") {
        const res = await api("/api/import/graphify", {
          method: "POST",
          body: {
            path: document.getElementById("gfPath").value.trim() || ".",
            project: document.getElementById("gfProj").value.trim() || "Architecture",
            folder: document.getElementById("gfFolder").value.trim() || "Codebase Graph",
            use_ai: document.getElementById("gfUseAi").checked,
          },
        });
        closeModal();
        toast(`Imported ${res.nodes} nodes (${res.source}) into [${res.article.id}]`, "success");
        await loadBootstrap(res.article.id);
        return;
      }
      if (impMode === "pack") {
        const res = await api("/api/import/repo-pack", {
          method: "POST",
          body: {
            directory: document.getElementById("packDir").value.trim() || ".",
            project: document.getElementById("packProj").value.trim(),
            folder: document.getElementById("packFolder").value.trim() || "Onboarding",
            use_ai: document.getElementById("packUseAi").checked,
          },
        });
        closeModal();
        toast(`Packed ${res.files_packed} files into [${res.article.id}]`, "success");
        await loadBootstrap(res.article.id);
        return;
      }
      if (impMode === "doc") {
        const fileEl = document.getElementById("docImpFile");
        const f = fileEl?.files?.[0];
        if (!f) throw new Error("Please select a file first");
        const buf = await f.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let binary = "";
        for (let idx = 0; idx < bytes.length; idx++) binary += String.fromCharCode(bytes[idx]);
        const res = await api("/api/import/rich", {
          method: "POST",
          body: {
            filename: f.name,
            content_base64: btoa(binary),
            project: document.getElementById("docImpProj").value.trim() || "Imported Docs",
            folder: document.getElementById("docImpFolder").value.trim() || "Documents",
            use_ai: document.getElementById("docImpAi").checked,
          },
        });
        closeModal();
        toast(`Converted ${f.name} (${res.converter}) -> [${res.article.id}]`, "success");
        await loadBootstrap(res.article.id);
        return;
      }
      if (impMode === "openapi") {
        const res = await api("/api/import/openapi", {
          method: "POST",
          body: {
            spec: document.getElementById("oapiSpec").value,
            project: document.getElementById("oapiProj").value.trim() || "API Reference",
            folder: document.getElementById("oapiFolder").value.trim() || "API Reference",
            use_ai: document.getElementById("oapiUseAi").checked,
          },
        });
        closeModal();
        toast(`Imported ${res.count} API Reference article(s)`, "success");
        await loadBootstrap(res.created[0]?.id);
        return;
      }
      if (impMode === "url") {
        const res = await api("/api/import/url", {
          method: "POST",
          body: {
            url: document.getElementById("urlImpHref").value.trim(),
            project: document.getElementById("urlImpProj").value.trim() || "Imported Docs",
            folder: document.getElementById("urlImpFolder").value.trim() || "External References",
            use_ai: document.getElementById("urlImpAi").checked,
          },
        });
        closeModal();
        toast(`Imported [${res.article.id}]`, "success");
        await loadBootstrap(res.article.id);
        return;
      }
      const selected = [...document.querySelectorAll(".imp-file-cb:checked")].map((c) => c.value);
      if (!selected.length) return;
      const res = await api("/api/import/run", {
        method: "POST",
        body: {
          directory: document.getElementById("impDir").value.trim(),
          project: document.getElementById("impProj").value.trim() || "Imported Docs",
          use_ai: document.getElementById("impUseAi").checked,
          selected_paths: selected,
        },
      });
      closeModal();
      toast(`Imported ${res.count} article(s)`, "success");
      await loadBootstrap(res.created[0]?.id);
    } catch (err) {
      toast(err.message, "error");
      runBtn.disabled = false;
      runBtn.textContent = "Import";
    }
  });
}

async function openProvidersModal() {
  const [status, localRes] = await Promise.all([api("/api/providers"), refreshLocalModels()]);
  state.providers = status;
  const p = status.providers || {};
  const localModels = localRes.models || [];

  const localModelsHtml = localModels.length
    ? localModels
        .map(
          (m, idx) => `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 8px;border:1px solid var(--border-subtle);border-radius:6px;background:var(--bg-input);">
            <div>
              <strong style="font-size:12.5px;">${escapeHtml(m.display_name || m.id)}</strong>
              <div style="font-size:11.5px;color:var(--text-secondary);">${escapeHtml(m.id)} • ${escapeHtml(m.runtime)} • ${escapeHtml(m.status)}${m.size_gb ? ` • ${m.size_gb} GB` : ""}</div>
            </div>
            <div style="display:flex;gap:6px;">
              ${m.can_auto_load && m.status !== "loaded" ? `<button type="button" class="btn btn-sm" data-load-local="${idx}">⚡ Load</button>` : ""}
              <button type="button" class="btn btn-sm btn-primary" data-use-local="${idx}">Use</button>
            </div>
          </div>`
        )
        .join("")
    : `<div style="font-size:12.5px;color:var(--text-muted);">No local models detected in LM Studio or Ollama on this machine.</div>`;

  const card = (key, title, desc, needsKey) => {
    const info = p[key] || {};
    const isActive = status.active_provider === key;
    return `
      <div class="provider-card ${isActive ? "active" : ""}">
        <div class="provider-head">
          <div>
            <strong>${title}</strong>
            <div style="font-size:12px;color:var(--text-secondary)">${desc}</div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;">
            ${needsKey ? `<span style="font-size:11.5px;color:${info.has_key ? "var(--green)" : "var(--text-muted)"}">${info.has_key ? `Key: ${escapeHtml(info.masked_key)} (${info.key_source})` : "No key"}</span>` : ""}
            <button type="button" class="btn btn-sm" data-probe="${key}">Test / Models</button>
          </div>
        </div>
        <div class="form-grid-2">
          <div>
            <label class="field-label">Base URL</label>
            <input class="input-control prov-url" data-prov="${key}" value="${escapeHtml(info.base_url || "")}" />
          </div>
          <div>
            <label class="field-label">Model</label>
            <input class="input-control prov-model" data-prov="${key}" value="${escapeHtml(info.model || "")}" />
          </div>
        </div>
        ${needsKey ? `
          <div>
            <label class="field-label">API Key (leave blank to keep existing)</label>
            <input type="password" class="input-control prov-key" data-prov="${key}" placeholder="Enter API key..." />
          </div>` : ""}
        <div class="prov-probe-out" data-probe-out="${key}" style="font-size:12px;color:var(--text-secondary)"></div>
      </div>
    `;
  };

  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">⚙ AI Providers & API Keys</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div class="form-grid-2">
        <div>
          <label class="field-label">Default Active AI Provider</label>
          <select id="cfgActiveProvider" class="select-control">${providerOptionsHtml(status.active_provider)}</select>
        </div>
        <div>
          <label class="field-label">Default Author Name</label>
          <input id="cfgAuthor" class="input-control" value="${escapeHtml(state.config?.default_author || "Developer")}" />
        </div>
      </div>
      <div>
        <label class="field-label">Kroki Diagram Server URL (D2, PlantUML, Graphviz, Excalidraw, BPMN)</label>
        <input id="cfgKrokiUrl" class="input-control" placeholder="https://kroki.io" value="${escapeHtml(state.config?.kroki_url || "https://kroki.io")}" />
      </div>
      <div class="provider-card">
        <div class="provider-head">
          <div>
            <strong>Detected Local Models (${localModels.length})</strong>
            <div style="font-size:12px;color:var(--text-secondary)">Auto-discovered from LM Studio & Ollama on your machine.</div>
          </div>
        </div>
        <div style="display:flex;flex-direction:column;gap:6px;">${localModelsHtml}</div>
      </div>
      ${card("ollama", "Ollama (Local AI)", "Run Llama, Qwen, Mistral, DeepSeek locally with zero API keys.", false)}
      ${card("local_openai", "LM Studio / llama.cpp / vLLM (Local AI)", "Any OpenAI-compatible local inference server.", false)}
      ${card("openai", "OpenAI", "GPT-4o, GPT-4o-mini, GPT-4.1, o3-mini (or OPENAI_API_KEY env).", true)}
      ${card("anthropic", "Anthropic Claude", "Claude Sonnet / Haiku (or ANTHROPIC_API_KEY env).", true)}
      ${card("gemini", "Google Gemini", "Gemini 2.5 Flash / Pro (or GEMINI_API_KEY env).", true)}
      ${card("openrouter", "OpenRouter", "Access 100+ models via OpenRouter API key.", true)}
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Cancel</button>
      <button type="button" class="btn btn-primary" id="btnSaveProviders">Save Configuration</button>
    </div>
  `);

  document.querySelectorAll("[data-use-local]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const m = localModels[Number(btn.dataset.useLocal)];
      if (!m) return;
      document.getElementById("cfgActiveProvider").value = m.provider;
      const modelInput = document.querySelector(`.prov-model[data-prov="${m.provider}"]`);
      if (modelInput) modelInput.value = m.id;
      toast(`Selected ${m.display_name || m.id} (${m.provider}). Click Save Configuration to persist.`, "success");
    });
  });

  document.querySelectorAll("[data-load-local]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const m = localModels[Number(btn.dataset.loadLocal)];
      if (!m) return;
      btn.disabled = true;
      btn.textContent = "Loading...";
      try {
        await api("/api/providers/local-load", {
          method: "POST",
          body: { model: m.id, runtime: m.runtime },
        });
        toast(`Loaded ${m.display_name || m.id} in LM Studio`, "success");
        await openProvidersModal();
      } catch (err) {
        toast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "⚡ Load";
      }
    });
  });

  document.querySelectorAll("[data-probe]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const key = btn.dataset.probe;
      const out = document.querySelector(`[data-probe-out="${key}"]`);
      out.textContent = "Probing endpoint...";
      try {
        const res = await api("/api/providers/probe", {
          method: "POST",
          body: {
            provider: key,
            base_url: document.querySelector(`.prov-url[data-prov="${key}"]`).value.trim(),
            api_key: document.querySelector(`.prov-key[data-prov="${key}"]`)?.value.trim() || undefined,
          },
        });
        out.innerHTML = `<span style="color:var(--green)">✓ Connected!</span> Models: ${res.models.slice(0, 8).map((m) => `<code style="cursor:pointer" data-pick-model="${key}" data-val="${escapeHtml(m)}">${escapeHtml(m)}</code>`).join(", ") || "none"}`;
        out.querySelectorAll("[data-pick-model]").forEach((c) => {
          c.addEventListener("click", () => {
            document.querySelector(`.prov-model[data-prov="${key}"]`).value = c.dataset.val;
          });
        });
      } catch (err) {
        out.innerHTML = `<span style="color:var(--red)">✗ ${escapeHtml(err.message)}</span>`;
      }
    });
  });

  document.getElementById("btnSaveProviders").addEventListener("click", async () => {
    const providers = {};
    for (const key of ["ollama", "local_openai", "openai", "anthropic", "gemini", "openrouter"]) {
      providers[key] = {
        base_url: document.querySelector(`.prov-url[data-prov="${key}"]`).value.trim(),
        model: document.querySelector(`.prov-model[data-prov="${key}"]`).value.trim(),
      };
      const kInput = document.querySelector(`.prov-key[data-prov="${key}"]`);
      if (kInput && kInput.value.trim()) {
        providers[key].api_key = kInput.value.trim();
      }
    }
    const updated = await api("/api/providers", {
      method: "POST",
      body: {
        active_provider: document.getElementById("cfgActiveProvider").value,
        default_author: document.getElementById("cfgAuthor").value.trim(),
        kroki_url: document.getElementById("cfgKrokiUrl")?.value.trim() || "https://kroki.io",
        providers,
      },
    });
    state.providers = updated;
    closeModal();
    toast("AI provider settings saved securely", "success");
    await loadBootstrap(state.activeArticle?.id);
  });
}

function openNewArticleModal(presetProjectSlug = "", presetFolder = "") {
  const projOptions = state.projects
    .map((p) => `<option value="${escapeHtml(p.name)}" ${p.slug === presetProjectSlug ? "selected" : ""}>${escapeHtml(p.name)}</option>`)
    .join("");
  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">+ Create Knowledge Base Article</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div>
        <label class="field-label">Article Title</label>
        <input id="newArtTitle" class="input-control" placeholder="e.g. How to configure zero-downtime deployments" />
      </div>
      <div class="form-grid-2">
        <div>
          <label class="field-label">Project Space</label>
          <select id="newArtProject" class="select-control">${projOptions}</select>
        </div>
        <div>
          <label class="field-label">Folder Path</label>
          <input id="newArtFolder" class="input-control" value="${escapeHtml(presetFolder)}" placeholder="e.g. Architecture/Backend" />
        </div>
      </div>
      <div>
        <label class="field-label">Tags (comma separated)</label>
        <input id="newArtTags" class="input-control" placeholder="how-to, docker, deployment" />
      </div>
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Cancel</button>
      <button type="button" class="btn btn-primary" id="btnCreateArtConfirm">Create & Edit</button>
    </div>
  `);

  document.getElementById("btnCreateArtConfirm").addEventListener("click", async () => {
    const title = document.getElementById("newArtTitle").value.trim();
    if (!title) {
      toast("Title is required", "error");
      return;
    }
    const { article } = await api("/api/articles", {
      method: "POST",
      body: {
        title,
        project: document.getElementById("newArtProject").value,
        folder: document.getElementById("newArtFolder").value.trim(),
        tags: document.getElementById("newArtTags").value.split(",").map((s) => s.trim()).filter(Boolean),
      },
    });
    closeModal();
    await loadBootstrap(article.id);
    startEditing();
  });
}

function openNewProjectModal() {
  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">Create Project Space</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div>
        <label class="field-label">Project Name</label>
        <input id="newProjName" class="input-control" placeholder="e.g. Backend Services" />
      </div>
      <div>
        <label class="field-label">Article ID Prefix (optional)</label>
        <input id="newProjPrefix" class="input-control" placeholder="e.g. BE (articles become BE-A-101)" />
      </div>
      <div>
        <label class="field-label">Description</label>
        <input id="newProjDesc" class="input-control" placeholder="Short summary of this Knowledge Base space" />
      </div>
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Cancel</button>
      <button type="button" class="btn btn-primary" id="btnCreateProjConfirm">Create Project</button>
    </div>
  `);
  document.getElementById("btnCreateProjConfirm").addEventListener("click", async () => {
    const name = document.getElementById("newProjName").value.trim();
    if (!name) return;
    await api("/api/projects", {
      method: "POST",
      body: {
        name,
        prefix: document.getElementById("newProjPrefix").value.trim() || undefined,
        description: document.getElementById("newProjDesc").value.trim(),
      },
    });
    closeModal();
    toast(`Created project "${name}"`, "success");
    await loadBootstrap();
  });
}

async function openAttachmentModal(art, filename) {
  const att = (art.attachments || []).find((a) => a.name === filename);
  if (!att) return;
  const isTextPreview = !att.is_image && /\.(txt|md|json|ya?ml|log|py|js|ts|sh|toml|csv|xml|sql)$/i.test(att.name);
  let bodyContent = `<div style="padding:30px;color:var(--text-secondary);">File size: ${formatBytes(att.size)} (${escapeHtml(att.mime)})</div>`;
  if (att.is_image) {
    bodyContent = `<img src="${escapeHtml(att.url)}" style="max-width:100%;max-height:58vh;border-radius:8px;border:1px solid var(--border-subtle);" />`;
  } else if (isTextPreview) {
    try {
      const resp = await fetch(att.url);
      const txt = (await resp.text()).slice(0, 24000);
      bodyContent = `<pre class="stream-box" style="width:100%;max-height:55vh;margin:0;">${escapeHtml(txt)}</pre>`;
    } catch (_) {}
  }

  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">📎 ${escapeHtml(att.name)}</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body" style="align-items:center;">
      ${bodyContent}
    </div>
    <div class="modal-footer">
      ${state.readonly ? "" : `<button type="button" class="btn btn-danger" id="attDeleteBtn">Delete</button>`}
      <button type="button" class="btn" id="attCopyMdBtn">Copy Markdown Embed</button>
      <a class="btn btn-primary" href="${escapeHtml(att.url)}" download="${escapeHtml(att.name)}">Download</a>
    </div>
  `);
  document.getElementById("attCopyMdBtn").addEventListener("click", () => {
    const md = att.is_image ? `![${att.name}](${att.url})` : `[${att.name}](${att.url})`;
    navigator.clipboard?.writeText(md);
    toast("Copied Markdown embed snippet", "success");
  });
  document.getElementById("attDeleteBtn")?.addEventListener("click", async () => {
    await api(`/api/articles/${encodeURIComponent(art.id)}/attachments/${encodeURIComponent(att.name)}`, { method: "DELETE" });
    closeModal();
    toast(`Deleted ${att.name}`, "success");
    await selectArticle(art.id);
  });
}

async function openGitSyncModal() {
  const st = await api("/api/git/status");
  state.git = st;
  applyReadonlyAndGit();
  const changesHtml = (st.changes || []).length
    ? `<pre class="stream-box" style="max-height:180px;">${escapeHtml(st.changes.join("\n"))}</pre>`
    : `<div style="color:var(--text-secondary);font-size:13px;">${st.is_git ? "Working tree for Knowledge Base is clean." : "Not initialized as a Git repository yet."}</div>`;

  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">🔀 Git Sync, Commit & Push</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div style="font-size:12.5px;color:var(--text-secondary);">
        Repository: <code>${escapeHtml(st.repo_root || "Not initialized")}</code>
        ${st.branch ? ` • Branch: <code>${escapeHtml(st.branch)}</code>` : ""}
        ${st.remote_url ? ` • Origin: <code>${escapeHtml(st.remote_url)}</code>` : ""}
      </div>
      ${changesHtml}
      ${!st.is_git || !st.remote_url ? `
        <div class="form-grid-2">
          <div>
            <label class="field-label">Origin Remote URL (optional)</label>
            <input id="gitRemoteUrl" class="input-control" placeholder="https://github.com/user/repo.git" value="${escapeHtml(st.remote_url || "")}" />
          </div>
          <div>
            <label class="field-label">Default Branch</label>
            <input id="gitBranchName" class="input-control" value="${escapeHtml(st.branch || "main")}" />
          </div>
        </div>
      ` : ""}
      ${st.is_git && st.dirty ? `
        <div>
          <label class="field-label">Commit Message</label>
          <input id="gitCommitMsg" class="input-control" value="docs(kb): update knowledge base entries" />
        </div>
      ` : ""}
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Close</button>
      ${st.is_git && !state.readonly ? `<button type="button" class="btn" id="btnInstallGitHook" title="Install Git pre-commit hook to check KB drift">🛡 Install Drift Hook</button>` : ""}
      ${!st.is_git || !st.remote_url ? `<button type="button" class="btn" id="btnGitInitRun">${st.is_git ? "Save Remote" : "Initialize Git"}</button>` : ""}
      ${st.is_git && st.dirty ? `<button type="button" class="btn btn-primary" id="btnGitCommitRun">Commit KB Changes</button>` : ""}
      ${st.is_git && st.remote_url ? `<button type="button" class="btn btn-ai" id="btnGitPushRun">⬆ Push to Origin</button>` : ""}
    </div>
  `);

  document.getElementById("btnInstallGitHook")?.addEventListener("click", async () => {
    try {
      const res = await api("/api/git/install-hook", { method: "POST", body: { strict: false } });
      toast(`Installed pre-commit drift hook at ${res.hook_path}`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("btnGitInitRun")?.addEventListener("click", async () => {
    try {
      await api("/api/git/init", {
        method: "POST",
        body: {
          remote_url: document.getElementById("gitRemoteUrl")?.value.trim() || "",
          branch: document.getElementById("gitBranchName")?.value.trim() || "main",
        },
      });
      toast("Git repository configured", "success");
      await openGitSyncModal();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("btnGitCommitRun")?.addEventListener("click", async () => {
    const msg = document.getElementById("gitCommitMsg").value.trim();
    try {
      const res = await api("/api/git/commit", { method: "POST", body: { message: msg } });
      toast(res.committed ? `Committed: ${res.message}` : res.message, "success");
      await openGitSyncModal();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("btnGitPushRun")?.addEventListener("click", async () => {
    try {
      const res = await api("/api/git/push", { method: "POST", body: {} });
      closeModal();
      toast(`Pushed ${res.branch} to ${res.remote}`, "success");
      await loadBootstrap(state.activeArticle?.id);
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

async function openKnowledgeGraphModal(includeCode = false) {
  const params = new URLSearchParams();
  if (state.selectedProject) params.set("project", state.selectedProject);
  if (includeCode) params.set("include_code", "1");
  const q = params.toString() ? `?${params.toString()}` : "";
  const graph = await api(`/api/graph${q}`);
  const allNodes = (graph.nodes || []).slice(0, 120);
  const nodeIds = new Set(allNodes.map((n) => n.id));
  const allEdges = (graph.edges || []).filter((e) => nodeIds.has(e.source) && nodeIds.has(e.target));

  const counts = { article: 0, tag: 0, code: 0 };
  allNodes.forEach((n) => {
    counts[n.type] = (counts[n.type] || 0) + 1;
  });

  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">🕸 Interactive Knowledge Graph (${counts.article} Articles • ${counts.tag} Tags${counts.code ? ` • ${counts.code} Code Nodes` : ""})</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div class="graph-toolbar">
        <input id="graphFilterInput" class="input-control" style="max-width:240px;" placeholder="Filter nodes (title, tag, module)..." />
        <label style="display:flex;align-items:center;gap:6px;font-size:12.5px;cursor:pointer;">
          <input type="checkbox" id="graphIncludeCode" ${includeCode ? "checked" : ""} />
          Include Code Modules & Symbols (${escapeHtml(graph.code_source || "AST / Graphify")})
        </label>
        <div style="margin-left:auto;display:flex;gap:6px;">
          <button type="button" class="btn btn-sm" id="graphZoomOut" title="Zoom out">－</button>
          <button type="button" class="btn btn-sm" id="graphZoomIn" title="Zoom in">＋</button>
          <button type="button" class="btn btn-sm" id="graphResetBtn">Reset View</button>
        </div>
      </div>
      <div class="graph-legend">
        <span><span class="graph-legend-dot" style="background:var(--accent)"></span>Article (click to open, drag to move)</span>
        <span><span class="graph-legend-dot" style="background:var(--green)"></span>Tag</span>
        <span><span class="graph-legend-dot" style="background:#a78bfa"></span>Code Module / Symbol</span>
        <span><span class="graph-legend-dot" style="background:var(--amber)"></span>Wiki Link</span>
        <span><span class="graph-legend-dot" style="background:#38bdf8"></span>Documents Code</span>
      </div>
      <div class="graph-canvas-wrap">
        <svg id="graphSvgCanvas" viewBox="0 0 820 460" width="100%" height="460" style="display:block;touch-action:none;user-select:none;">
          <g id="graphViewport"></g>
        </svg>
      </div>
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Close</button>
    </div>
  `);

  document.getElementById("graphIncludeCode")?.addEventListener("change", (e) => {
    openKnowledgeGraphModal(e.target.checked);
  });

  const svgEl = document.getElementById("graphSvgCanvas");
  const viewport = document.getElementById("graphViewport");
  if (!svgEl || !viewport) return;

  const W = 820;
  const H = 460;
  // Deterministic initial placement + force simulation
  const simNodes = allNodes.map((n, i) => {
    const angle = (i / Math.max(1, allNodes.length)) * Math.PI * 2;
    const radius = n.type === "article" ? 110 : n.type === "tag" ? 185 : 210;
    return {
      ...n,
      x: W / 2 + Math.cos(angle) * radius,
      y: H / 2 + Math.sin(angle) * radius,
      vx: 0,
      vy: 0,
    };
  });
  const byId = new Map(simNodes.map((n) => [n.id, n]));

  // Run synchronous force ticks for instant crisp layout
  for (let tick = 0; tick < 110; tick++) {
    for (let i = 0; i < simNodes.length; i++) {
      for (let j = i + 1; j < simNodes.length; j++) {
        const a = simNodes[i];
        const b = simNodes[j];
        const dx = b.x - a.x || 0.5;
        const dy = b.y - a.y || 0.5;
        const d2 = Math.max(140, dx * dx + dy * dy);
        const f = 1400 / d2;
        const invD = 1 / Math.sqrt(d2);
        a.vx -= dx * invD * f;
        a.vy -= dy * invD * f;
        b.vx += dx * invD * f;
        b.vy += dy * invD * f;
      }
    }
    for (const e of allEdges) {
      const s = byId.get(e.source);
      const t = byId.get(e.target);
      if (!s || !t) continue;
      const dx = t.x - s.x;
      const dy = t.y - s.y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const targetLen = e.type === "tag" ? 95 : 125;
      const f = (d - targetLen) * 0.04;
      s.vx += (dx / d) * f;
      s.vy += (dy / d) * f;
      t.vx -= (dx / d) * f;
      t.vy -= (dy / d) * f;
    }
    for (const n of simNodes) {
      n.vx += (W / 2 - n.x) * 0.012;
      n.vy += (H / 2 - n.y) * 0.012;
      n.vx *= 0.82;
      n.vy *= 0.82;
      n.x = Math.max(55, Math.min(W - 55, n.x + n.vx));
      n.y = Math.max(35, Math.min(H - 35, n.y + n.vy));
    }
  }

  let panX = 0;
  let panY = 0;
  let scale = 1;
  let hoveredId = null;
  let filterText = "";

  const adj = new Map();
  for (const n of simNodes) adj.set(n.id, new Set([n.id]));
  for (const e of allEdges) {
    adj.get(e.source)?.add(e.target);
    adj.get(e.target)?.add(e.source);
  }

  function renderGraph() {
    viewport.setAttribute("transform", `translate(${panX.toFixed(1)}, ${panY.toFixed(1)}) scale(${scale.toFixed(3)})`);
    const qLower = filterText.trim().toLowerCase();
    const matchSet = new Set();
    if (qLower) {
      for (const n of simNodes) {
        if (`${n.id} ${n.label}`.toLowerCase().includes(qLower)) matchSet.add(n.id);
      }
    }
    const activeSet = hoveredId ? adj.get(hoveredId) : qLower ? matchSet : null;

    const edgesHtml = allEdges.map((e) => {
      const s = byId.get(e.source);
      const t = byId.get(e.target);
      if (!s || !t) return "";
      const dimmed = activeSet && !(activeSet.has(s.id) && activeSet.has(t.id));
      const stroke =
        e.type === "wiki" ? "var(--amber)"
          : e.type === "documents" ? "#38bdf8"
          : e.type === "imports" || e.type === "calls" ? "#a78bfa"
          : "var(--border-strong)";
      const dash = e.type === "tag" ? `stroke-dasharray="3,3"` : "";
      const widthAttr = e.type === "wiki" || e.type === "documents" ? "2" : "1.2";
      return `<line class="graph-edge${dimmed ? " dimmed" : ""}" x1="${s.x.toFixed(1)}" y1="${s.y.toFixed(1)}" x2="${t.x.toFixed(1)}" y2="${t.y.toFixed(1)}" stroke="${stroke}" stroke-width="${widthAttr}" ${dash} />`;
    }).join("");

    const nodesHtml = simNodes.map((n) => {
      const dimmed = activeSet && !activeSet.has(n.id);
      const lbl = n.label.length > 20 ? `${n.label.slice(0, 18)}…` : n.label;
      if (n.type === "article") {
        return `<g class="graph-node${dimmed ? " dimmed" : ""}" data-node-id="${escapeHtml(n.id)}" data-node-type="article" transform="translate(${n.x.toFixed(1)}, ${n.y.toFixed(1)})">
          <rect x="-66" y="-17" width="132" height="34" rx="8" fill="var(--bg-surface)" stroke="var(--accent)" stroke-width="1.6"/>
          <text x="0" y="-2" text-anchor="middle" fill="var(--accent)" font-size="9.5" font-family="var(--font-mono)">${escapeHtml(n.id)}</text>
          <text x="0" y="10" text-anchor="middle" fill="var(--text-strong)" font-size="10.5" font-weight="600">${escapeHtml(lbl)}</text>
        </g>`;
      }
      if (n.type === "code") {
        return `<g class="graph-node${dimmed ? " dimmed" : ""}" data-node-id="${escapeHtml(n.id)}" data-node-type="code" transform="translate(${n.x.toFixed(1)}, ${n.y.toFixed(1)})">
          <rect x="-58" y="-13" width="116" height="26" rx="6" fill="var(--bg-elevated)" stroke="#a78bfa" stroke-width="1.3"/>
          <text x="0" y="4" text-anchor="middle" fill="#c4b5fd" font-size="10" font-family="var(--font-mono)">${escapeHtml(lbl)}</text>
        </g>`;
      }
      return `<g class="graph-node${dimmed ? " dimmed" : ""}" data-node-id="${escapeHtml(n.id)}" data-node-type="tag" transform="translate(${n.x.toFixed(1)}, ${n.y.toFixed(1)})">
        <rect x="-46" y="-12" width="92" height="24" rx="12" fill="var(--bg-elevated)" stroke="var(--green)" stroke-width="1.2"/>
        <text x="0" y="4" text-anchor="middle" fill="var(--green)" font-size="10.5">${escapeHtml(lbl)}</text>
      </g>`;
    }).join("");

    viewport.innerHTML = `${edgesHtml}${nodesHtml}`;
    viewport.querySelectorAll(".graph-node").forEach((el) => {
      el.addEventListener("mouseenter", () => {
        if (draggingNode) return;
        hoveredId = el.dataset.nodeId;
        renderGraph();
      });
      el.addEventListener("mouseleave", () => {
        if (draggingNode) return;
        hoveredId = null;
        renderGraph();
      });
      el.addEventListener("mousedown", (e) => {
        e.stopPropagation();
        draggingNode = byId.get(el.dataset.nodeId);
        dragStart = { x: e.clientX, y: e.clientY, moved: false };
      });
    });
  }

  let draggingNode = null;
  let panning = false;
  let dragStart = { x: 0, y: 0, moved: false };

  const onMouseMove = (e) => {
    if (draggingNode) {
      const dx = (e.clientX - dragStart.x) / scale;
      const dy = (e.clientY - dragStart.y) / scale;
      if (Math.abs(e.clientX - dragStart.x) > 3 || Math.abs(e.clientY - dragStart.y) > 3) dragStart.moved = true;
      draggingNode.x += dx;
      draggingNode.y += dy;
      dragStart.x = e.clientX;
      dragStart.y = e.clientY;
      renderGraph();
    } else if (panning) {
      panX += e.clientX - dragStart.x;
      panY += e.clientY - dragStart.y;
      dragStart.x = e.clientX;
      dragStart.y = e.clientY;
      viewport.setAttribute("transform", `translate(${panX.toFixed(1)}, ${panY.toFixed(1)}) scale(${scale.toFixed(3)})`);
    }
  };
  const onMouseUp = () => {
    if (draggingNode && !dragStart.moved && draggingNode.type === "article") {
      const artId = draggingNode.id;
      draggingNode = null;
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
      closeModal();
      selectArticle(artId);
      return;
    }
    draggingNode = null;
    panning = false;
  };

  svgEl.addEventListener("mousedown", (e) => {
    panning = true;
    dragStart = { x: e.clientX, y: e.clientY, moved: false };
  });
  svgEl.addEventListener("wheel", (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    scale = Math.max(0.35, Math.min(2.6, scale * factor));
    viewport.setAttribute("transform", `translate(${panX.toFixed(1)}, ${panY.toFixed(1)}) scale(${scale.toFixed(3)})`);
  }, { passive: false });

  window.addEventListener("mousemove", onMouseMove);
  window.addEventListener("mouseup", onMouseUp);

  document.getElementById("graphFilterInput")?.addEventListener("input", (e) => {
    filterText = e.target.value;
    renderGraph();
  });
  document.getElementById("graphZoomIn")?.addEventListener("click", () => {
    scale = Math.min(2.6, scale * 1.2);
    viewport.setAttribute("transform", `translate(${panX.toFixed(1)}, ${panY.toFixed(1)}) scale(${scale.toFixed(3)})`);
  });
  document.getElementById("graphZoomOut")?.addEventListener("click", () => {
    scale = Math.max(0.35, scale / 1.2);
    viewport.setAttribute("transform", `translate(${panX.toFixed(1)}, ${panY.toFixed(1)}) scale(${scale.toFixed(3)})`);
  });
  document.getElementById("graphResetBtn")?.addEventListener("click", () => {
    panX = 0;
    panY = 0;
    scale = 1;
    hoveredId = null;
    filterText = "";
    const inp = document.getElementById("graphFilterInput");
    if (inp) inp.value = "";
    renderGraph();
  });

  renderGraph();
}

async function openDriftAuditModal() {
  const q = state.selectedProject ? `?project=${encodeURIComponent(state.selectedProject)}` : "";
  const rep = await api(`/api/drift${q}`);
  const rowsHtml = (rep.reports || []).map((r) => `
    <div class="drift-row">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
        <div>
          <span class="drift-badge ${escapeHtml(r.status)}">${escapeHtml(r.status)}</span>
          <strong style="margin-left:8px;">[${escapeHtml(r.id)}] ${escapeHtml(r.title)}</strong>
        </div>
        <div style="display:flex;gap:6px;">
          <button type="button" class="btn btn-sm" data-drift-open="${escapeHtml(r.id)}">Open</button>
          ${!state.readonly && r.status !== "ok" ? `<button type="button" class="btn btn-sm btn-primary" data-drift-verify="${escapeHtml(r.id)}">✓ Verify</button>` : ""}
        </div>
      </div>
      ${r.reasons.length ? `<ul style="margin:0;padding-left:18px;font-size:12px;color:var(--text-secondary);">${r.reasons.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>` : `<div style="font-size:12px;color:var(--text-muted);">Referenced files & verification look healthy.</div>`}
    </div>
  `).join("");

  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">🛡 Code-to-Docs Drift Audit (${rep.flagged_count}/${rep.total_articles} Flagged)</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div style="font-size:12px;color:var(--text-secondary);">Workspace checked: <code>${escapeHtml(rep.workspace)}</code></div>
      ${rowsHtml || `<div style="color:var(--text-muted);">No articles to audit.</div>`}
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Close</button>
    </div>
  `);

  document.querySelectorAll("[data-drift-open]").forEach((b) => {
    b.addEventListener("click", () => {
      closeModal();
      selectArticle(b.dataset.driftOpen);
    });
  });
  document.querySelectorAll("[data-drift-verify]").forEach((b) => {
    b.addEventListener("click", async () => {
      await api(`/api/articles/${encodeURIComponent(b.dataset.driftVerify)}/verify`, { method: "POST", body: {} });
      toast(`Verified ${b.dataset.driftVerify}`, "success");
      await openDriftAuditModal();
    });
  });
}

function openTemplatesModal() {
  const tplEntries = Object.entries(state.templates || {});
  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">📑 Knowledge Base Article Templates</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      ${tplEntries.map(([key, tpl]) => `
        <div class="provider-card">
          <div class="provider-head">
            <div>
              <strong>${escapeHtml(tpl.name)}</strong>
              <div style="font-size:12px;color:var(--text-secondary);">${escapeHtml(tpl.description)}</div>
            </div>
            <button type="button" class="btn btn-sm btn-primary" data-use-tpl="${escapeHtml(key)}">Use Template</button>
          </div>
          <div style="font-size:11.5px;color:var(--text-muted);">Sections: ${escapeHtml(tpl.outline)}</div>
        </div>
      `).join("")}
    </div>
  `);
  document.querySelectorAll("[data-use-tpl]").forEach((b) => {
    b.addEventListener("click", () => {
      const key = b.dataset.useTpl;
      openAiStudioModal();
      const sel = document.getElementById("aiStudioTemplate");
      if (sel) sel.value = key;
    });
  });
}

function openMcpSetupModal() {
  const kbRoot = state.config?.kb_root || "./kb";
  const snippet = JSON.stringify(
    {
      mcpServers: {
        "dev-kb": {
          command: "dev-kb",
          args: ["mcp", "--kb", kbRoot],
        },
      },
    },
    null,
    2
  );
  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">⚡ MCP Agent Setup (Antigravity / Claude Code / Cursor)</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <p style="margin:0;font-size:13px;color:var(--text-secondary);">
        Add this snippet to your coding agent's MCP configuration to expose <code>search_kb</code>, <code>read_article</code>, <code>create_article</code>, <code>update_article</code>, <code>ask_kb</code>, <code>check_drift</code>, <code>verify_article</code>, and <code>capture_error</code>.
      </p>
      <pre class="stream-box" style="max-height:240px;">${escapeHtml(snippet)}</pre>
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Close</button>
      <button type="button" class="btn btn-primary" id="btnCopyMcpSnippet">📋 Copy MCP JSON</button>
    </div>
  `);
  document.getElementById("btnCopyMcpSnippet").addEventListener("click", () => {
    navigator.clipboard?.writeText(snippet);
    toast("Copied MCP JSON configuration", "success");
  });
}

function openBuildSiteModal() {
  openModal(`
    <div class="modal-header">
      <h3 class="modal-title">🌐 Build Multi-Page Static Documentation Site</h3>
      <button type="button" class="icon-btn" data-close-modal>✕</button>
    </div>
    <div class="modal-body">
      <div>
        <label class="field-label">Output Directory</label>
        <input id="siteOutDir" class="input-control" value="./dist-docs" />
      </div>
      <p style="margin:0;font-size:12.5px;color:var(--text-secondary);">
        Generates <code>index.html</code>, individual rendered article HTML pages (tables, callouts, checklists, wiki-links), <code>search-index.json</code>, and copied attachments ready for GitHub Pages, Netlify, or Cloudflare Pages.
      </p>
    </div>
    <div class="modal-footer">
      <button type="button" class="btn" data-close-modal>Cancel</button>
      <button type="button" class="btn btn-primary" id="btnRunBuildSite">Build Static Site</button>
    </div>
  `);
  document.getElementById("btnRunBuildSite").addEventListener("click", async () => {
    const outDir = document.getElementById("siteOutDir").value.trim() || "./dist-docs";
    const res = await api("/api/build-site", {
      method: "POST",
      body: { out_dir: outDir, project_slug: state.selectedProject || undefined },
    });
    closeModal();
    toast(`Built static site (${res.articles} articles) at ${res.out_dir}`, "success");
  });
}

// ---------------------------------------------------------------------------
// Global Event Wiring
// ---------------------------------------------------------------------------
function initEvents() {
  // Tree delegation, Drag-and-Drop & Keyboard Navigation
  const treeEl = document.getElementById("treeContainer");
  let draggedArticleId = null;

  treeEl.addEventListener("dragstart", (e) => {
    const row = e.target.closest("[data-select-article]");
    if (!row) return;
    draggedArticleId = row.dataset.selectArticle;
    e.dataTransfer?.setData("text/plain", draggedArticleId);
  });

  treeEl.addEventListener("dragover", (e) => {
    const target = e.target.closest("[data-drop-project]");
    if (!target || !draggedArticleId) return;
    e.preventDefault();
    target.classList.add("drag-target");
  });

  treeEl.addEventListener("dragleave", (e) => {
    e.target.closest("[data-drop-project]")?.classList.remove("drag-target");
  });

  treeEl.addEventListener("drop", async (e) => {
    const target = e.target.closest("[data-drop-project]");
    if (!target || !draggedArticleId) return;
    e.preventDefault();
    target.classList.remove("drag-target");
    const artId = draggedArticleId;
    draggedArticleId = null;
    await api(`/api/articles/${encodeURIComponent(artId)}`, {
      method: "PUT",
      body: {
        project_slug: target.dataset.dropProject,
        folder: target.dataset.dropFolder || "",
      },
    });
    toast(`Moved ${artId}`, "success");
    await loadBootstrap(artId);
  });

  treeEl.addEventListener("keydown", (e) => {
    const rows = [...treeEl.querySelectorAll("[data-select-article]")];
    const idx = rows.indexOf(document.activeElement);
    if (idx === -1) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      rows[(idx + 1) % rows.length]?.focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      rows[(idx - 1 + rows.length) % rows.length]?.focus();
    } else if (e.key === "Enter") {
      e.preventDefault();
      selectArticle(rows[idx].dataset.selectArticle);
    }
  });

  treeEl.addEventListener("click", (e) => {
    const quick = e.target.closest("[data-quick-create]");
    if (quick) {
      e.stopPropagation();
      openNewArticleModal(quick.dataset.quickCreate, quick.dataset.quickFolder);
      return;
    }
    const toggle = e.target.closest("[data-toggle-node]");
    if (toggle) {
      const id = toggle.dataset.toggleNode;
      if (state.expandedNodes.has(id)) state.expandedNodes.delete(id);
      else state.expandedNodes.add(id);
      renderTree();
      return;
    }
    const artRow = e.target.closest("[data-select-article]");
    if (artRow) {
      selectArticle(artRow.dataset.selectArticle);
    }
  });

  document.getElementById("projectFilterSelect").addEventListener("change", (e) => {
    state.selectedProject = e.target.value;
    loadBootstrap();
  });

  document.getElementById("treeFilterInput").addEventListener("input", (e) => {
    state.treeFilter = e.target.value;
    renderTree();
  });

  // Topbar & Rail Navigation
  document.getElementById("btnNewArticle").addEventListener("click", () => openNewArticleModal());
  document.getElementById("btnOpenAiStudio").addEventListener("click", openAiStudioModal);
  document.getElementById("btnToggleTree").addEventListener("click", () => {
    document.getElementById("appShell").classList.toggle("tree-collapsed");
  });
  document.getElementById("btnCollapseRail").addEventListener("click", () => {
    document.getElementById("appShell").classList.toggle("rail-collapsed");
  });
  document.getElementById("btnThemeToggle").addEventListener("click", () => {
    document.body.classList.toggle("theme-light");
  });

  document.querySelectorAll("[data-nav]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nav = btn.dataset.nav;
      if (nav === "ai-studio") openAiStudioModal();
      else if (nav === "ask-kb") openAskKbModal();
      else if (nav === "graph") openKnowledgeGraphModal();
      else if (nav === "drift") openDriftAuditModal();
      else if (nav === "import-project") openImportModal();
      else if (nav === "templates") openTemplatesModal();
      else if (nav === "providers") openProvidersModal();
      else if (nav === "new-project") openNewProjectModal();
      else if (nav === "mcp-setup") openMcpSetupModal();
      else if (nav === "build-site") openBuildSiteModal();
      else if (nav === "export-html") {
        const q = state.selectedProject ? `?project=${encodeURIComponent(state.selectedProject)}` : "";
        window.open(`/api/export${q}`, "_blank");
      } else if (nav === "git-sync") {
        openGitSyncModal();
      }
    });
  });

  // Global search & Cmd+K Command Palette
  const searchInput = document.getElementById("globalSearchInput");
  const searchDropdown = document.getElementById("searchDropdown");
  let searchTimer = null;
  let paletteIdx = -1;

  const getPaletteCommands = () => {
    const cmds = [
      { id: "cmd:ask", title: "> Ask Knowledge Base (RAG Q&A)", sub: "Query articles with Local or Cloud AI", run: openAskKbModal },
      { id: "cmd:graph", title: "> Open Knowledge Graph", sub: "Visualize articles, tags, and wiki links", run: openKnowledgeGraphModal },
      { id: "cmd:drift", title: "> Run Code-to-Docs Drift Audit", sub: "Detect missing paths and overdue reviews", run: openDriftAuditModal },
      { id: "cmd:mcp", title: "> Copy MCP Agent Setup JSON", sub: "Connect Antigravity, Claude Code, or Cursor", run: openMcpSetupModal },
      { id: "cmd:theme", title: "> Toggle Dark / Light Theme", sub: "Switch UI color scheme", run: () => document.body.classList.toggle("theme-light") },
      { id: "cmd:export", title: "> Export HTML Bundle", sub: "Download standalone documentation", run: () => window.open("/api/export", "_blank") },
    ];
    if (!state.readonly) {
      cmds.unshift(
        { id: "cmd:ai", title: "> Open AI Studio", sub: "Generate KB article from .md, vision, git diff, or error log", run: openAiStudioModal },
        { id: "cmd:new", title: "> New Article", sub: "Create a blank Knowledge Base article", run: () => openNewArticleModal() },
        { id: "cmd:site", title: "> Build Static Documentation Site", sub: "Export multi-page HTML site with search index", run: openBuildSiteModal },
        { id: "cmd:prov", title: "> Configure AI Providers & Local Models", sub: "Select LM Studio / Ollama / API keys", run: openProvidersModal },
        {
          id: "cmd:reindex",
          title: "> Reindex Semantic Search Embeddings",
          sub: "Refresh .devkb/embeddings.json",
          run: async () => {
            const r = await api("/api/search/reindex", { method: "POST", body: {} });
            toast(`Reindexed ${r.count} articles (${r.backend})`, "success");
          },
        }
      );
    }
    return cmds;
  };

  const renderCommandList = (filterText = "") => {
    const f = filterText.replace(/^>/, "").trim().toLowerCase();
    const cmds = getPaletteCommands().filter((c) => !f || c.title.toLowerCase().includes(f) || c.sub.toLowerCase().includes(f));
    paletteIdx = cmds.length ? 0 : -1;
    searchDropdown.innerHTML = cmds
      .map(
        (c, i) => `
        <button type="button" class="search-hit ${i === 0 ? "selected" : ""}" data-cmd-id="${escapeHtml(c.id)}">
          <div class="search-hit-title"><span>${escapeHtml(c.title)}</span></div>
          <div class="search-hit-excerpt">${escapeHtml(c.sub)}</div>
        </button>`
      )
      .join("");
    searchDropdown.classList.remove("hidden");
    searchDropdown.querySelectorAll("[data-cmd-id]").forEach((b) => {
      b.addEventListener("click", () => {
        const hit = cmds.find((c) => c.id === b.dataset.cmdId);
        searchDropdown.classList.add("hidden");
        searchInput.value = "";
        hit?.run();
      });
    });
  };

  searchInput.addEventListener("focus", () => {
    if (!searchInput.value.trim()) renderCommandList(">");
  });

  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    const q = searchInput.value.trim();
    if (!q || q.startsWith(">")) {
      renderCommandList(q || ">");
      return;
    }
    searchTimer = setTimeout(async () => {
      const { results } = await api(`/api/search?q=${encodeURIComponent(q)}&mode=hybrid`);
      paletteIdx = results.length ? 0 : -1;
      searchDropdown.innerHTML = results.length
        ? results
            .map(
              (r, i) => `
              <button type="button" class="search-hit ${i === 0 ? "selected" : ""}" data-hit-id="${escapeHtml(r.id)}">
                <div class="search-hit-title">
                  <span class="search-hit-id">${escapeHtml(r.id)}</span>
                  <span>${escapeHtml(r.title)}</span>
                </div>
                <div class="search-hit-excerpt">${escapeHtml(r.excerpt || "")}</div>
              </button>`
            )
            .join("")
        : `<div style="padding:10px;color:var(--text-muted);font-size:12.5px;">No articles found for "${escapeHtml(q)}"</div>`;
      searchDropdown.classList.remove("hidden");
      searchDropdown.querySelectorAll("[data-hit-id]").forEach((b) => {
        b.addEventListener("click", () => {
          searchDropdown.classList.add("hidden");
          selectArticle(b.dataset.hitId);
        });
      });
    }, 150);
  });

  searchInput.addEventListener("keydown", (e) => {
    const items = [...searchDropdown.querySelectorAll(".search-hit")];
    if (!items.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      paletteIdx = (paletteIdx + 1) % items.length;
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      paletteIdx = (paletteIdx - 1 + items.length) % items.length;
    } else if (e.key === "Enter" && paletteIdx >= 0) {
      e.preventDefault();
      items[paletteIdx]?.click();
      return;
    } else {
      return;
    }
    items.forEach((el, idx) => el.classList.toggle("selected", idx === paletteIdx));
    items[paletteIdx]?.scrollIntoView({ block: "nearest" });
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".search-box")) searchDropdown.classList.add("hidden");
    if (!e.target.closest(".dropdown-wrap")) {
      document.querySelectorAll(".dropdown-menu").forEach((m) => m.classList.add("hidden"));
    }
  });

  document.addEventListener("keydown", (e) => {
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || tag === "select";
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      searchInput.focus();
      searchInput.select();
    } else if (!typing && !state.editing && !state.readonly && e.key.toLowerCase() === "e" && state.activeArticle) {
      e.preventDefault();
      startEditing();
    } else if (e.key === "Escape") {
      closeModal();
      searchDropdown.classList.add("hidden");
    }
  });

  document.getElementById("modalBackdrop").addEventListener("click", (e) => {
    if (e.target.id === "modalBackdrop") closeModal();
  });
}

initEvents();
const hashId = window.location.hash ? window.location.hash.slice(1) : null;
loadBootstrap(hashId);
