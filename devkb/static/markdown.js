/* Zero-dependency Markdown + GFM + Callouts + Syntax Highlighting + TOC + Diff Renderer */

export function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function highlightCode(code, lang) {
  let out = escapeHtml(code);
  const language = (lang || "").toLowerCase();
  if (!language || language === "text" || language === "txt") {
    return out;
  }

  // Protect strings and comments via placeholders
  const tokens = [];
  const hold = (cls, text) => {
    const id = `@@TOK_${tokens.length}@@`;
    tokens.push(`<span class="${cls}">${text}</span>`);
    return id;
  };

  out = out.replace(/(&quot;.*?&quot;|&#39;.*?&#39;|'.*?'|`.*?`)/g, (m) => hold("tok-str", m));
  out = out.replace(/(\/\/.*$|#.*$)/gm, (m) => hold("tok-cmt", m));
  out = out.replace(
    /\b(const|let|var|function|return|if|else|for|while|import|from|export|default|async|await|def|class|try|except|raise|with|as|pass|true|false|null|None|True|False|SELECT|FROM|WHERE|INSERT|UPDATE|CREATE|TABLE)\b/g,
    '<span class="tok-kw">$1</span>'
  );
  out = out.replace(/\b(\d+(?:\.\d+)?)\b/g, '<span class="tok-num">$1</span>');
  out = out.replace(/\b([a-zA-Z_][a-zA-Z0-9_]*)(?=\()/g, '<span class="tok-fn">$1</span>');

  tokens.forEach((html, idx) => {
    out = out.replace(`@@TOK_${idx}@@`, html);
  });
  return out;
}

function renderInline(text) {
  let s = escapeHtml(text);

  // Inline code first
  const codeSlots = [];
  s = s.replace(/`([^`]+)`/g, (_, code) => {
    const idx = codeSlots.length;
    codeSlots.push(`<code class="inline-code">${code}</code>`);
    return `@@CODE_${idx}@@`;
  });

  // Images ![alt](url)
  s = s.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, alt, url) => {
    return `<img src="${url}" alt="${alt}" loading="lazy" />`;
  });

  // Links [label](url)
  s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, url) => {
    return `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  });

  // Wiki links [[ID]] or [[ID|Label]]
  s = s.replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (_, target, label) => {
    const cleanTarget = target.trim();
    const display = (label || cleanTarget).trim();
    return `<button type="button" class="wiki-link" data-wiki-id="${cleanTarget}">${display}</button>`;
  });

  // Bold, italic, strikethrough
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  s = s.replace(/~~([^~]+)~~/g, "<del>$1</del>");

  codeSlots.forEach((html, idx) => {
    s = s.replace(`@@CODE_${idx}@@`, html);
  });
  return s;
}

export function slugifyHeading(text) {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9\s-]/g, "")
    .trim()
    .replace(/\s+/g, "-") || "section";
}

function parseMermaidNode(token) {
  const m = token.trim().match(/^([a-zA-Z0-9_-]+)(?:\[\s*"?([^"\]]+)"?\s*\]|\(\s*"?([^")]+)"?\s*\)|\{\s*"?([^"}]+)"?\s*\})?/);
  if (!m) return { id: token.trim(), label: token.trim() };
  return { id: m[1], label: (m[2] || m[3] || m[4] || m[1]).trim() };
}

function renderMermaidSvg(rawCode) {
  const lines = rawCode.split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("%%"));
  const head = (lines[0] || "").toLowerCase();

  // Sequence diagram renderer
  if (head.startsWith("sequencediagram")) {
    const actors = [];
    const ensureActor = (name) => {
      if (!actors.includes(name)) actors.push(name);
      return actors.indexOf(name);
    };
    const msgs = [];
    for (const ln of lines.slice(1)) {
      const p = ln.match(/^participant\s+([^\s]+)(?:\s+as\s+(.+))?$/i);
      if (p) { ensureActor(p[1]); continue; }
      const m = ln.match(/^([a-zA-Z0-9_-]+)\s*(--?>>?)\s*([a-zA-Z0-9_-]+)\s*:\s*(.+)$/);
      if (m) {
        ensureActor(m[1]);
        ensureActor(m[3]);
        msgs.push({ from: m[1], dashed: m[2].startsWith("--"), to: m[3], text: m[4].trim() });
      }
    }
    if (!actors.length || !msgs.length) return null;
    const colW = 180;
    const width = Math.max(420, actors.length * colW + 40);
    const height = 90 + msgs.length * 46;
    const xOf = (name) => 100 + actors.indexOf(name) * colW;
    const actorBoxes = actors.map((a) => {
      const x = xOf(a);
      return `<rect x="${x - 60}" y="14" width="120" height="32" rx="6" fill="var(--bg-surface)" stroke="var(--accent)" stroke-width="1.5"/>` +
        `<text x="${x}" y="35" text-anchor="middle" fill="var(--text-strong)" font-size="12" font-family="var(--font-mono)">${escapeHtml(a)}</text>` +
        `<line x1="${x}" y1="46" x2="${x}" y2="${height - 14}" stroke="var(--border-strong)" stroke-dasharray="4,4"/>`;
    }).join("");
    const msgLines = msgs.map((m, idx) => {
      const y = 78 + idx * 46;
      const x1 = xOf(m.from);
      const x2 = xOf(m.to);
      const mid = (x1 + x2) / 2;
      const dash = m.dashed ? `stroke-dasharray="5,4"` : "";
      return `<line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" stroke="var(--accent)" stroke-width="1.6" marker-end="url(#m-arrow)" ${dash}/>` +
        `<text x="${mid}" y="${y - 7}" text-anchor="middle" fill="var(--text-primary)" font-size="11.5">${escapeHtml(m.text)}</text>`;
    }).join("");
    return `<svg class="mermaid-svg" viewBox="0 0 ${width} ${height}" width="100%" style="max-width:${width}px">` +
      `<defs><marker id="m-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)"/></marker></defs>` +
      `${actorBoxes}${msgLines}</svg>`;
  }

  // Flowchart / Graph LR or TD / stateDiagram renderer
  if (head.startsWith("flowchart") || head.startsWith("graph") || head.startsWith("statediagram")) {
    const isState = head.startsWith("statediagram");
    const isHorizontal = /\b(LR|RL)\b/i.test(head);
    const nodes = new Map();
    const edges = [];
    for (const ln of lines.slice(1)) {
      if (isState) {
        const sm = ln.match(/^(\[\*\]|[a-zA-Z0-9_-]+)\s*-->\s*(\[\*\]|[a-zA-Z0-9_-]+)(?:\s*:\s*(.+))?$/);
        if (sm) {
          const fromId = sm[1] === "[*]" ? "Start" : sm[1];
          const toId = sm[2] === "[*]" ? "End" : sm[2];
          if (!nodes.has(fromId)) nodes.set(fromId, fromId);
          if (!nodes.has(toId)) nodes.set(toId, toId);
          edges.push({ from: fromId, to: toId, label: (sm[3] || "").trim() });
        }
        continue;
      }
      const edgeMatch = ln.match(/^(.+?)\s*(?:-->|--\s*"?([^"-]+)"?\s*-->|---)\s*(.+)$/);
      if (edgeMatch) {
        const left = parseMermaidNode(edgeMatch[1]);
        const right = parseMermaidNode(edgeMatch[3]);
        if (!nodes.has(left.id) || left.label !== left.id) nodes.set(left.id, left.label);
        if (!nodes.has(right.id) || right.label !== right.id) nodes.set(right.id, right.label);
        edges.push({ from: left.id, to: right.id, label: (edgeMatch[2] || "").trim() });
      }
    }
    const ids = [...nodes.keys()];
    if (!ids.length) return null;
    const step = isHorizontal ? 200 : 88;
    const boxW = 168;
    const boxH = 44;
    const width = isHorizontal ? Math.max(520, ids.length * step + 40) : 460;
    const height = isHorizontal ? 150 : Math.max(180, ids.length * step + 40);
    const pos = new Map();
    ids.forEach((id, idx) => {
      const x = isHorizontal ? 24 + idx * step : 146;
      const y = isHorizontal ? 54 : 24 + idx * step;
      pos.set(id, { x, y });
    });

    const edgesSvg = edges.map((e) => {
      const a = pos.get(e.from);
      const b = pos.get(e.to);
      if (!a || !b) return "";
      const x1 = isHorizontal ? a.x + boxW : a.x + boxW / 2;
      const y1 = isHorizontal ? a.y + boxH / 2 : a.y + boxH;
      const x2 = isHorizontal ? b.x : b.x + boxW / 2;
      const y2 = isHorizontal ? b.y + boxH / 2 : b.y;
      const mx = (x1 + x2) / 2;
      const my = (y1 + y2) / 2;
      return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="var(--accent)" stroke-width="1.6" marker-end="url(#mf-arrow)"/>` +
        (e.label ? `<text x="${mx}" y="${my - 6}" text-anchor="middle" fill="var(--text-secondary)" font-size="11">${escapeHtml(e.label)}</text>` : "");
    }).join("");

    const nodesSvg = ids.map((id) => {
      const p = pos.get(id);
      const rawLabel = nodes.get(id) || id;
      const label = rawLabel.length > 24 ? `${rawLabel.slice(0, 22)}…` : rawLabel;
      const rx = isState ? 20 : 8;
      return `<rect x="${p.x}" y="${p.y}" width="${boxW}" height="${boxH}" rx="${rx}" fill="var(--bg-surface)" stroke="var(--accent)" stroke-width="1.5"/>` +
        `<text x="${p.x + boxW / 2}" y="${p.y + 26}" text-anchor="middle" fill="var(--text-strong)" font-size="11" font-weight="600">${escapeHtml(label)}</text>`;
    }).join("");

    return `<svg class="mermaid-svg" viewBox="0 0 ${width} ${height}" width="100%" style="max-width:${width}px">` +
      `<defs><marker id="mf-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)"/></marker></defs>` +
      `${edgesSvg}${nodesSvg}</svg>`;
  }

  // ClassDiagram / ERDiagram renderer
  if (head.startsWith("classdiagram") || head.startsWith("erdiagram")) {
    const isEr = head.startsWith("erdiagram");
    const entities = new Map();
    const relations = [];
    let currentBlock = null;

    for (const ln of lines.slice(1)) {
      if (ln === "}") { currentBlock = null; continue; }
      const blk = ln.match(/^(?:class\s+)?([a-zA-Z0-9_-]+)\s*\{$/);
      if (blk) {
        currentBlock = blk[1];
        if (!entities.has(currentBlock)) entities.set(currentBlock, []);
        continue;
      }
      if (currentBlock) {
        entities.get(currentBlock).push(ln);
        continue;
      }
      const rel = ln.match(/^([a-zA-Z0-9_-]+)\s+([|.o}{<>*\-]+)\s+([a-zA-Z0-9_-]+)(?:\s*:\s*(.+))?$/);
      if (rel) {
        if (!entities.has(rel[1])) entities.set(rel[1], []);
        if (!entities.has(rel[3])) entities.set(rel[3], []);
        relations.push({ from: rel[1], to: rel[3], label: (rel[4] || "").trim() });
      }
    }
    const names = [...entities.keys()];
    if (!names.length) return null;
    const boxW = 190;
    const stepX = 230;
    const width = Math.max(460, names.length * stepX + 30);
    const maxFields = Math.max(1, ...names.map((n) => entities.get(n).length));
    const boxH = 40 + maxFields * 18;
    const height = boxH + 70;

    const boxesSvg = names.map((name, idx) => {
      const x = 20 + idx * stepX;
      const y = 20;
      const fields = entities.get(name);
      const fieldText = fields.slice(0, 6).map((f, fi) =>
        `<text x="${x + 10}" y="${y + 44 + fi * 17}" fill="var(--text-secondary)" font-size="11" font-family="var(--font-mono)">${escapeHtml(f.slice(0, 24))}</text>`
      ).join("");
      return `<rect x="${x}" y="${y}" width="${boxW}" height="${boxH}" rx="8" fill="var(--bg-surface)" stroke="${isEr ? "var(--green)" : "var(--accent)"}" stroke-width="1.5"/>` +
        `<text x="${x + boxW / 2}" y="${y + 22}" text-anchor="middle" fill="var(--text-strong)" font-size="12" font-weight="700">${escapeHtml(name)}</text>` +
        `<line x1="${x}" y1="${y + 30}" x2="${x + boxW}" y2="${y + 30}" stroke="var(--border-strong)"/>${fieldText}`;
    }).join("");

    const relSvg = relations.map((r) => {
      const i1 = names.indexOf(r.from);
      const i2 = names.indexOf(r.to);
      if (i1 < 0 || i2 < 0) return "";
      const x1 = 20 + i1 * stepX + boxW / 2;
      const x2 = 20 + i2 * stepX + boxW / 2;
      const y = boxH + 40;
      return `<path d="M ${x1} ${boxH + 20} L ${x1} ${y} L ${x2} ${y} L ${x2} ${boxH + 20}" fill="none" stroke="var(--accent)" stroke-width="1.5"/>` +
        (r.label ? `<text x="${(x1 + x2) / 2}" y="${y - 6}" text-anchor="middle" fill="var(--text-secondary)" font-size="11">${escapeHtml(r.label)}</text>` : "");
    }).join("");

    return `<svg class="mermaid-svg" viewBox="0 0 ${width} ${height}" width="100%" style="max-width:${width}px">${boxesSvg}${relSvg}</svg>`;
  }

  return null;
}

export function renderMarkdown(markdown) {
  const lines = String(markdown || "").replace(/\r\n/g, "\n").split("\n");
  const htmlParts = [];
  const toc = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Fenced code block (including indented blocks inside list items)
    const fence = line.trim().match(/^```([a-zA-Z0-9_+-]*)\s*$/);
    if (fence) {
      const lang = fence[1] || "text";
      const codeLines = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i].replace(/^\s{1,4}/, ""));
        i++;
      }
      i++;
      const rawCode = codeLines.join("\n");
      const lowerLang = lang.toLowerCase();
      if (lowerLang === "mermaid") {
        const svg = renderMermaidSvg(rawCode);
        htmlParts.push(
          `<div class="mermaid-box mermaid-live" data-mermaid-src="${escapeHtml(rawCode)}">${
            svg || `<pre class="mermaid-fallback">${escapeHtml(rawCode)}</pre>`
          }</div>`
        );
        continue;
      }
      const krokiMap = {
        d2: "d2",
        plantuml: "plantuml",
        puml: "plantuml",
        graphviz: "graphviz",
        dot: "graphviz",
        excalidraw: "excalidraw",
        bpmn: "bpmn",
        c4plantuml: "c4plantuml",
        structurizr: "structurizr",
        svgbob: "svgbob",
        pikchr: "pikchr",
      };
      if (krokiMap[lowerLang]) {
        const kType = krokiMap[lowerLang];
        htmlParts.push(
          `<div class="mermaid-box kroki-diagram" data-kroki-type="${escapeHtml(kType)}" data-kroki-src="${escapeHtml(rawCode)}">` +
            `<div class="kroki-status muted">Rendering ${escapeHtml(kType)} diagram via Kroki...</div>` +
            `<pre class="kroki-fallback" style="display:none">${escapeHtml(rawCode)}</pre>` +
          `</div>`
        );
        continue;
      }
      const encoded = escapeHtml(rawCode);
      htmlParts.push(
        `<div class="code-block-wrap">` +
          `<div class="code-block-head"><span>${escapeHtml(lang)}</span>` +
          `<button type="button" class="code-copy-btn" data-copy-code="${encoded}">Copy</button></div>` +
          `<pre><code>${highlightCode(rawCode, lang)}</code></pre>` +
        `</div>`
      );
      continue;
    }

    // Blank line
    if (!line.trim()) {
      i++;
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(line.trim())) {
      htmlParts.push("<hr />");
      i++;
      continue;
    }

    // Headings
    const heading = line.match(/^(#{1,4})\s+(.+)$/);
    if (heading) {
      const level = heading[1].length;
      const rawText = heading[2].trim();
      const id = slugifyHeading(rawText);
      if (level === 2 || level === 3) {
        toc.push({ level, id, text: rawText });
      }
      htmlParts.push(`<h${level} id="${id}">${renderInline(rawText)}</h${level}>`);
      i++;
      continue;
    }

    // Callout / Blockquote
    if (line.startsWith(">")) {
      const quoteLines = [];
      while (i < lines.length && lines[i].startsWith(">")) {
        quoteLines.push(lines[i].replace(/^>\s?/, ""));
        i++;
      }
      const first = quoteLines[0] || "";
      const alertMatch = first.match(/^\[!(NOTE|TIP|WARNING|IMPORTANT|CAUTION|INFO|DEPRECATED)\]\s*(.*)$/i);
      if (alertMatch) {
        const kind = alertMatch[1].toLowerCase();
        const cls = kind === "warning" || kind === "caution" ? "warning" : kind === "tip" ? "tip" : kind === "deprecated" ? "deprecated" : "";
        const rest = [alertMatch[2], ...quoteLines.slice(1)].filter(Boolean).join(" ");
        htmlParts.push(`<div class="yt-callout ${cls}"><strong>${alertMatch[1].toUpperCase()}:</strong> ${renderInline(rest)}</div>`);
      } else {
        htmlParts.push(`<blockquote>${quoteLines.map(renderInline).join("<br />")}</blockquote>`);
      }
      continue;
    }

    // GFM Table
    if (line.includes("|") && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
      const parseRow = (row) =>
        row
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
      const headers = parseRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(parseRow(lines[i]));
        i++;
      }
      const thead = `<thead><tr>${headers.map((h) => `<th>${renderInline(h)}</th>`).join("")}</tr></thead>`;
      const tbody = `<tbody>${rows
        .map((r) => `<tr>${headers.map((_, idx) => `<td>${renderInline(r[idx] || "")}</td>`).join("")}</tr>`)
        .join("")}</tbody>`;
      htmlParts.push(`<table>${thead}${tbody}</table>`);
      continue;
    }

    // Unordered / Task List
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        const itemText = lines[i].replace(/^\s*[-*+]\s+/, "");
        const task = itemText.match(/^\[([ xX])\]\s+(.+)$/);
        if (task) {
          const checked = task[1].toLowerCase() === "x" ? "checked" : "";
          items.push(`<li class="task-item"><input type="checkbox" disabled ${checked} /><span>${renderInline(task[2])}</span></li>`);
        } else {
          items.push(`<li>${renderInline(itemText)}</li>`);
        }
        i++;
      }
      htmlParts.push(`<ul>${items.join("")}</ul>`);
      continue;
    }

    // Ordered List
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(`<li>${renderInline(lines[i].replace(/^\s*\d+\.\s+/, ""))}</li>`);
        i++;
      }
      htmlParts.push(`<ol>${items.join("")}</ol>`);
      continue;
    }

    // Paragraph
    const para = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].startsWith("#") &&
      !lines[i].startsWith(">") &&
      !lines[i].startsWith("```") &&
      !/^\s*[-*+]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i])
    ) {
      para.push(lines[i]);
      i++;
    }
    htmlParts.push(`<p>${renderInline(para.join(" "))}</p>`);
  }

  return { html: htmlParts.join("\n"), toc };
}

export function renderMindMapSvg(toc, rootTitle = "Article") {
  const items = Array.isArray(toc) ? toc : [];
  if (!items.length) {
    return `<div class="muted" style="padding:16px;font-size:12.5px">Add Markdown headings (#, ##, ###) to visualize an interactive Mind Map.</div>`;
  }
  const branches = [];
  let currentL2 = null;
  for (const h of items) {
    if (h.level <= 2 || !currentL2) {
      currentL2 = { text: h.text, id: h.id, children: [] };
      branches.push(currentL2);
    } else {
      currentL2.children.push({ text: h.text, id: h.id });
    }
  }
  const rowH = 34;
  let totalRows = 0;
  for (const b of branches) {
    b.rows = Math.max(1, b.children.length);
    b.startRow = totalRows;
    totalRows += b.rows;
  }
  const height = Math.max(200, totalRows * rowH + 40);
  const width = 760;
  const rootX = 24;
  const rootW = 160;
  const rootY = height / 2;
  const l2X = 260;
  const l2W = 185;
  const l3X = 520;
  const l3W = 215;
  const palette = ["#4c8dff", "#34d399", "#f59e0b", "#a78bfa", "#f472b6", "#38bdf8"];

  const paths = [];
  const nodes = [];
  const trunc = (t, n) => (t.length > n ? `${t.slice(0, n - 1)}…` : t);

  nodes.push(
    `<g class="mindmap-node" data-toc-id="">` +
      `<rect x="${rootX}" y="${rootY - 18}" width="${rootW}" height="36" rx="18" fill="var(--accent-bg)" stroke="var(--accent)" stroke-width="2"/>` +
      `<text x="${rootX + rootW / 2}" y="${rootY + 4}" text-anchor="middle" fill="var(--text-strong)" font-size="12.5" font-weight="700">${escapeHtml(trunc(rootTitle, 20))}</text>` +
    `</g>`
  );

  branches.forEach((b, idx) => {
    const color = palette[idx % palette.length];
    const bCenterRow = b.startRow + (b.rows - 1) / 2;
    const bY = 20 + bCenterRow * rowH + rowH / 2;
    const mx = (rootX + rootW + l2X) / 2;
    paths.push(
      `<path d="M ${rootX + rootW} ${rootY} C ${mx} ${rootY}, ${mx} ${bY}, ${l2X} ${bY}" fill="none" stroke="${color}" stroke-width="2" opacity="0.85"/>`
    );
    nodes.push(
      `<g class="mindmap-node" data-toc-id="${escapeHtml(b.id)}">` +
        `<rect x="${l2X}" y="${bY - 13}" width="${l2W}" height="26" rx="7" fill="var(--bg-surface)" stroke="${color}" stroke-width="1.5"/>` +
        `<text x="${l2X + 10}" y="${bY + 4}" fill="var(--text-strong)" font-size="11.5" font-weight="600">${escapeHtml(trunc(b.text, 24))}</text>` +
      `</g>`
    );
    b.children.forEach((c, cIdx) => {
      const cY = 20 + (b.startRow + cIdx) * rowH + rowH / 2;
      const cmx = (l2X + l2W + l3X) / 2;
      paths.push(
        `<path d="M ${l2X + l2W} ${bY} C ${cmx} ${bY}, ${cmx} ${cY}, ${l3X} ${cY}" fill="none" stroke="${color}" stroke-width="1.4" opacity="0.65"/>`
      );
      nodes.push(
        `<g class="mindmap-node" data-toc-id="${escapeHtml(c.id)}">` +
          `<rect x="${l3X}" y="${cY - 11}" width="${l3W}" height="22" rx="6" fill="var(--bg-code)" stroke="var(--border-strong)" stroke-width="1"/>` +
          `<text x="${l3X + 8}" y="${cY + 4}" fill="var(--text-secondary)" font-size="11">${escapeHtml(trunc(c.text, 29))}</text>` +
        `</g>`
      );
    });
  });

  return `<svg class="mindmap-svg" viewBox="0 0 ${width} ${height}" width="100%" style="max-width:${width}px">${paths.join("")}${nodes.join("")}</svg>`;
}

export function renderDiff(diffText) {
  return String(diffText || "")
    .split("\n")
    .map((line) => {
      const esc = escapeHtml(line);
      if (line.startsWith("+") && !line.startsWith("+++")) return `<div class="diff-add">${esc}</div>`;
      if (line.startsWith("-") && !line.startsWith("---")) return `<div class="diff-del">${esc}</div>`;
      if (line.startsWith("@@")) return `<div class="diff-hunk">${esc}</div>`;
      return `<div>${esc}</div>`;
    })
    .join("");
}
