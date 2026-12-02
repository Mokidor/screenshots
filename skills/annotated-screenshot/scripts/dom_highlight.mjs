/**
 * Universal DOM Red-Box Highlight Helper for ego-browser, agent-browser, CDP & Playwright.
 *
 * Works with:
 * - Ant Design v3 / v4 / v5 (.ant-message, .ant-notification, .ant-modal, .ant-form-item, .ant-popover)
 * - Element UI / Element Plus (.el-message, .el-notification, .el-message-box, .el-form-item, .el-popconfirm)
 * - Custom CSS selectors, text=... matchers, field=<表单项名>, row=<表格行关键字>
 *
 * Renders a top-level position:fixed SVG overlay (#__qa_redbox_overlay__) at z-index 2147483647
 * so parent overflow:hidden NEVER clips red boxes, and cleans up cleanly after screenshot.
 */

export const BROWSER_HIGHLIGHT_FN_SOURCE = `(options = {}) => {
  const OVERLAY_ID = "__qa_redbox_overlay__";
  const prev = document.getElementById(OVERLAY_ID);
  if (prev) prev.remove();
  if (options && options.action === "clear") {
    return { cleared: true };
  }

  const vw = window.innerWidth || document.documentElement.clientWidth || 1920;
  const vh = window.innerHeight || document.documentElement.clientHeight || 1080;
  const pad = typeof options.padding === "number" ? options.padding : 6;
  const strokeWidth = typeof options.strokeWidth === "number" ? options.strokeWidth : 3.5;
  const color = options.color || "#FF1E1E";
  const showLabels = Boolean(options.showLabels);
  const presets = Array.isArray(options.presets) ? options.presets : (options.autoDetect ? ["errors", "prompts"] : []);
  const targets = Array.isArray(options.targets) ? options.targets : [];

  const ERROR_SELECTORS = [
    ".ant-message-notice .ant-message-error",
    ".ant-message-error",
    ".ant-notification-notice-error",
    ".ant-notification-notice:has(.anticon-close-circle)",
    ".ant-modal-confirm-error .ant-modal-content",
    ".ant-modal-confirm-warning .ant-modal-content",
    ".ant-form-item-has-error",
    ".ant-form-item:has(.ant-form-item-explain-error)",
    ".ant-form-item-explain-error",
    ".ant-alert-error",
    ".el-message--error",
    ".el-notification:has(.el-icon-error)",
    ".el-notification:has(.el-notification__icon.el-icon-error)",
    ".el-message-box:has(.el-message-box__status.el-icon-error)",
    ".el-form-item.is-error",
    ".el-form-item__error",
    ".el-alert--error",
    "[role='alert']"
  ];

  const PROMPT_SELECTORS = [
    ".ant-message-notice-content",
    ".ant-notification-notice",
    ".ant-popover:not(.ant-popover-hidden) .ant-popover-content",
    ".ant-popconfirm .ant-popover-content",
    ".ant-modal-confirm .ant-modal-content",
    ".ant-alert-warning",
    ".ant-alert-info",
    ".ant-alert-success",
    ".el-message",
    ".el-notification",
    ".el-message-box",
    ".el-popover[aria-hidden='false']",
    ".el-popconfirm",
    ".el-alert--warning",
    ".el-alert--info"
  ];

  function isVisible(el) {
    if (!el || !(el instanceof Element)) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity || "1") < 0.05) {
      return false;
    }
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    if (r.bottom < 0 || r.right < 0 || r.top > vh || r.left > vw) return false;
    return true;
  }

  function promoteToastOrField(el, category) {
    if (!el) return el;
    if (category === "error" || category === "prompt") {
      const notice = el.closest(".ant-message-notice-content, .ant-notification-notice, .el-message, .el-notification");
      if (notice && isVisible(notice)) return notice;
      const formItem = el.closest(".ant-form-item, .el-form-item");
      if (formItem && isVisible(formItem) && formItem.getBoundingClientRect().height < vh * 0.35) {
        return formItem;
      }
    }
    return el;
  }

  function normText(s) {
    return (s || "").replace(/\\s+/g, " ").trim();
  }

  function findByText(needle) {
    const clean = needle.trim();
    if (!clean) return [];
    const candidates = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
    let node = walker.currentNode;
    while (node) {
      if (node.id !== OVERLAY_ID && isVisible(node)) {
        const tag = node.tagName.toLowerCase();
        if (!["html", "body", "script", "style", "svg", "main", "section"].includes(tag)) {
          const txt = normText(node.innerText || node.textContent || "");
          const val = (node instanceof HTMLInputElement || node instanceof HTMLTextAreaElement) ? normText(node.value) : "";
          if ((txt && txt.includes(clean)) || (val && val.includes(clean))) {
            const r = node.getBoundingClientRect();
            if (r.width <= vw * 0.92 && r.height <= vh * 0.65) {
              candidates.push({ el: node, area: r.width * r.height, txtLen: (txt || val).length });
            }
          }
        }
      }
      node = walker.nextNode();
    }
    candidates.sort((a, b) => a.txtLen - b.txtLen || a.area - b.area);
    if (!candidates.length) return [];
    const best = candidates[0].el;
    const interactive = best.closest(
      ".ant-message-notice-content, .ant-notification-notice, .el-message, .ant-btn, .el-button, .ant-tag, .el-tag, td, th, .ant-form-item-control-input, .el-input, .ant-select"
    );
    if (interactive && isVisible(interactive)) {
      const ir = interactive.getBoundingClientRect();
      if (ir.width < vw * 0.85 && ir.height < 160) return [interactive];
    }
    return [best];
  }

  function findByFieldLabel(labelName) {
    const clean = labelName.trim().replace(/[:：\\s]+$/, "");
    if (!clean) return [];
    const labels = Array.from(document.querySelectorAll(
      ".ant-form-item-label, .el-form-item__label, label, .form-label, th, .ant-descriptions-item-label"
    ));
    const hits = [];
    for (const lb of labels) {
      if (!isVisible(lb)) continue;
      const t = normText(lb.textContent || "").replace(/^\\*\\s*/, "").replace(/[:：\\s]+$/, "");
      if (t === clean || t.includes(clean)) {
        const item = lb.closest(".ant-form-item, .el-form-item, .ant-descriptions-item");
        if (item && isVisible(item)) {
          hits.push(item);
        } else if (lb.nextElementSibling && isVisible(lb.nextElementSibling)) {
          hits.push({ union: [lb, lb.nextElementSibling] });
        } else {
          hits.push(lb);
        }
      }
    }
    return hits;
  }

  function findByTableRow(rowText) {
    const clean = rowText.trim();
    if (!clean) return [];
    const rows = Array.from(document.querySelectorAll("tr.ant-table-row, .el-table__row, tbody tr"));
    const matched = rows.filter((r) => isVisible(r) && normText(r.innerText || "").includes(clean));
    if (matched.length <= 1) return matched;
    // Handle AntD / ElementUI fixed-left + scroll + fixed-right split rows with same row index or key
    return [ { union: matched.slice(0, 3) } ];
  }

  const rawBoxes = [];

  function pushElement(item, category, label, source) {
    let rect;
    let textSample = "";
    if (item && item.union && Array.isArray(item.union)) {
      const rects = item.union.filter(isVisible).map((e) => e.getBoundingClientRect());
      if (!rects.length) return;
      const left = Math.min(...rects.map((r) => r.left));
      const top = Math.min(...rects.map((r) => r.top));
      const right = Math.max(...rects.map((r) => r.right));
      const bottom = Math.max(...rects.map((r) => r.bottom));
      rect = { left, top, right, bottom, width: right - left, height: bottom - top };
      textSample = normText(item.union.map((e) => e.innerText || "").join(" ")).slice(0, 80);
    } else if (item instanceof Element) {
      if (!isVisible(item)) return;
      if (options.scrollIntoView) {
        const r0 = item.getBoundingClientRect();
        if (r0.top < 0 || r0.bottom > vh) {
          item.scrollIntoView({ block: "center", inline: "nearest" });
        }
      }
      const r = item.getBoundingClientRect();
      rect = { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
      const val = (item instanceof HTMLInputElement || item instanceof HTMLTextAreaElement) ? item.value : "";
      textSample = normText(item.innerText || val || item.textContent || "").slice(0, 80);
    } else {
      return;
    }

    const x1 = Math.max(2, Math.round(rect.left - pad));
    const y1 = Math.max(2, Math.round(rect.top - pad));
    const x2 = Math.min(vw - 2, Math.round(rect.right + pad));
    const y2 = Math.min(vh - 2, Math.round(rect.bottom + pad));
    if (x2 - x1 < 8 || y2 - y1 < 8) return;

    rawBoxes.push({
      x: x1,
      y: y1,
      w: x2 - x1,
      h: y2 - y1,
      category: category || "key",
      label: label || "",
      source: source || "",
      text: textSample
    });
  }

  // 1. Explicit targets
  for (const t of targets) {
    const spec = typeof t === "string" ? { target: t } : (t || {});
    const q = String(spec.target || spec.selector || "").trim();
    const label = spec.label || "";
    const cat = spec.category || "key";
    if (!q) continue;

    if (spec.bbox && Array.isArray(spec.bbox) && spec.bbox.length === 4) {
      const [bx, by, bw, bh] = spec.bbox.map(Number);
      rawBoxes.push({ x: bx, y: by, w: bw, h: bh, category: cat, label, source: "bbox", text: "" });
      continue;
    }

    if (q.startsWith("text=")) {
      for (const el of findByText(q.slice(5))) pushElement(el, cat, label, q);
    } else if (q.startsWith("field=")) {
      for (const el of findByFieldLabel(q.slice(6))) pushElement(el, cat, label, q);
    } else if (q.startsWith("row=")) {
      for (const el of findByTableRow(q.slice(4))) pushElement(el, cat, label, q);
    } else {
      try {
        const els = Array.from(document.querySelectorAll(q)).filter(isVisible);
        const limit = spec.all ? els.length : Math.min(els.length, 3);
        for (let i = 0; i < limit; i++) {
          pushElement(els[i], cat, label, q);
        }
      } catch (e) {
        for (const el of findByText(q)) pushElement(el, cat, label, "fallback-text:" + q);
      }
    }
  }

  // 2. Presets (errors / prompts)
  if (presets.includes("errors")) {
    for (const sel of ERROR_SELECTORS) {
      try {
        for (const el of document.querySelectorAll(sel)) {
          if (!isVisible(el)) continue;
          pushElement(promoteToastOrField(el, "error"), "error", showLabels ? "报错" : "", sel);
        }
      } catch (e) {}
    }
  }
  if (presets.includes("prompts")) {
    for (const sel of PROMPT_SELECTORS) {
      try {
        for (const el of document.querySelectorAll(sel)) {
          if (!isVisible(el)) continue;
          pushElement(promoteToastOrField(el, "prompt"), "prompt", showLabels ? "提示" : "", sel);
        }
      } catch (e) {}
    }
  }

  // 3. Deduplicate & merge heavily overlapping / nested boxes
  function iouOrContained(a, b) {
    const ix1 = Math.max(a.x, b.x);
    const iy1 = Math.max(a.y, b.y);
    const ix2 = Math.min(a.x + a.w, b.x + b.w);
    const iy2 = Math.min(a.y + a.h, b.y + b.h);
    const iw = Math.max(0, ix2 - ix1);
    const ih = Math.max(0, iy2 - iy1);
    const inter = iw * ih;
    if (inter <= 0) return { iou: 0, aInB: 0, bInA: 0 };
    const areaA = a.w * a.h;
    const areaB = b.w * b.h;
    return {
      iou: inter / (areaA + areaB - inter),
      aInB: inter / areaA,
      bInA: inter / areaB
    };
  }

  const finalBoxes = [];
  for (const cand of rawBoxes) {
    let merged = false;
    for (let i = 0; i < finalBoxes.length; i++) {
      const ex = finalBoxes[i];
      const rel = iouOrContained(cand, ex);
      if (rel.iou > 0.65) {
        merged = true;
        break;
      }
      // If one is a child error text inside a form-item or toast box of the same preset, keep outer container
      if (cand.source !== "bbox" && ex.source !== "bbox" && cand.category === ex.category) {
        if (rel.aInB > 0.85 && ex.w * ex.h < vw * vh * 0.25) {
          merged = true;
          break;
        }
        if (rel.bInA > 0.85 && cand.w * cand.h < vw * vh * 0.25) {
          finalBoxes[i] = cand;
          merged = true;
          break;
        }
      }
    }
    if (!merged) finalBoxes.push(cand);
  }

  if (options.boxesOnly || finalBoxes.length === 0) {
    return { count: finalBoxes.length, viewport: { width: vw, height: vh }, boxes: finalBoxes };
  }

  // 4. Render crisp fixed SVG overlay
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("id", OVERLAY_ID);
  svg.setAttribute("width", String(vw));
  svg.setAttribute("height", String(vh));
  svg.setAttribute("viewBox", \`0 0 \${vw} \${vh}\`);
  svg.style.cssText = [
    "position:fixed",
    "top:0",
    "left:0",
    \`width:\${vw}px\`,
    \`height:\${vh}px\`,
    "pointer-events:none",
    "z-index:2147483647",
    "margin:0",
    "padding:0",
    "overflow:visible"
  ].join(";");

  const placedPills = [];
  const allBoxRects = finalBoxes.map((bx) => [bx.x, bx.y, bx.x + bx.w, bx.y + bx.h]);
  function rectsOverlap(a, b, m = 2) {
    return !(a[2] + m <= b[0] || a[0] - m >= b[2] || a[3] + m <= b[1] || a[1] - m >= b[3]);
  }

  finalBoxes.forEach((b, idx) => {
    // Contrast outer halo so red box pops on dark/red UI as well as white backgrounds
    const halo = document.createElementNS(svgNS, "rect");
    halo.setAttribute("x", String(b.x));
    halo.setAttribute("y", String(b.y));
    halo.setAttribute("width", String(b.w));
    halo.setAttribute("height", String(b.h));
    halo.setAttribute("rx", "4");
    halo.setAttribute("ry", "4");
    halo.setAttribute("fill", "rgba(255, 30, 30, 0.04)");
    halo.setAttribute("stroke", "rgba(255, 255, 255, 0.9)");
    halo.setAttribute("stroke-width", String(strokeWidth + 2.5));
    svg.appendChild(halo);

    const rect = document.createElementNS(svgNS, "rect");
    rect.setAttribute("x", String(b.x));
    rect.setAttribute("y", String(b.y));
    rect.setAttribute("width", String(b.w));
    rect.setAttribute("height", String(b.h));
    rect.setAttribute("rx", "4");
    rect.setAttribute("ry", "4");
    rect.setAttribute("fill", "none");
    rect.setAttribute("stroke", color);
    rect.setAttribute("stroke-width", String(strokeWidth));
    svg.appendChild(rect);

    const tagText = b.label || (options.numbered && finalBoxes.length > 1 ? String(idx + 1) : "");
    if (tagText) {
      const fontSize = 13;
      const charUnits = Array.from(tagText).reduce((acc, ch) => acc + (ch.charCodeAt(0) > 127 ? 1 : 0.62), 0);
      const pillW = Math.max(22, Math.round(charUnits * fontSize + 14));
      const pillH = 22;
      const x1 = b.x, y1 = b.y, x2 = b.x + b.w, y2 = b.y + b.h;
      const cands = [
        [x2 + 6, y1],
        [x2 - pillW, y1 - pillH - 4],
        [x2 - pillW, y2 + 4],
        [x1, y1 - pillH - 4],
        [x1, y2 + 4]
      ];
      let chosen = null;
      for (const [cx, cy] of cands) {
        if (cx < 2 || cy < 2 || cx + pillW > vw - 2 || cy + pillH > vh - 2) continue;
        const cr = [cx, cy, cx + pillW, cy + pillH];
        if (allBoxRects.some((br) => rectsOverlap(cr, br))) continue;
        if (placedPills.some((pr) => rectsOverlap(cr, pr))) continue;
        chosen = [cx, cy];
        break;
      }
      const [pillX, pillY] = chosen || [
        Math.min(Math.max(2, x2 - pillW), vw - pillW - 2),
        y1 >= pillH + 4 ? y1 - pillH - 3 : Math.min(vh - pillH - 2, y2 + 3)
      ];
      placedPills.push([pillX, pillY, pillX + pillW, pillY + pillH]);

      const pill = document.createElementNS(svgNS, "rect");
      pill.setAttribute("x", String(pillX));
      pill.setAttribute("y", String(pillY));
      pill.setAttribute("width", String(pillW));
      pill.setAttribute("height", String(pillH));
      pill.setAttribute("rx", "4");
      pill.setAttribute("ry", "4");
      pill.setAttribute("fill", color);
      svg.appendChild(pill);

      const txt = document.createElementNS(svgNS, "text");
      txt.setAttribute("x", String(pillX + pillW / 2));
      txt.setAttribute("y", String(pillY + pillH / 2 + 4.5));
      txt.setAttribute("text-anchor", "middle");
      txt.setAttribute("fill", "#FFFFFF");
      txt.setAttribute("font-size", String(fontSize));
      txt.setAttribute("font-weight", "bold");
      txt.setAttribute("font-family", "Microsoft YaHei, PingFang SC, sans-serif");
      txt.textContent = tagText;
      svg.appendChild(txt);
    }
  });

  document.documentElement.appendChild(svg);
  return { count: finalBoxes.length, viewport: { width: vw, height: vh }, boxes: finalBoxes };
}`;

/**
 * High-level helper for ego-browser Page or Playwright JS Page:
 * Injects red-box SVG overlay, captures screenshot, and removes the overlay cleanly.
 */
export async function screenshotWithRedBoxes(page, screenshotPathOrOpts, highlightOptions = {}) {
  const fn = new Function("options", `return (${BROWSER_HIGHLIGHT_FN_SOURCE})(options);`);
  const opts = { autoDetect: true, ...highlightOptions };
  let meta = { count: 0, boxes: [] };
  try {
    meta = await page.evaluate(fn, opts);
    if (typeof page.waitForTimeout === "function") {
      await page.waitForTimeout(60);
    }
    const shotOpts =
      typeof screenshotPathOrOpts === "string"
        ? { path: screenshotPathOrOpts }
        : screenshotPathOrOpts || {};
    await page.screenshot(shotOpts);
    return meta;
  } finally {
    try {
      await page.evaluate(fn, { action: "clear" });
    } catch (_) {}
  }
}
