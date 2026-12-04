/**
 * Universal DOM Red-Box Highlight Helper for ego-browser, agent-browser, CDP & Playwright.
 *
 * Capabilities:
 * - Deep Shadow DOM traversal (pierces open shadowRoot automatically)
 * - Smart selector engine supporting Playwright-style `:visible` and `:has-text('...')` chains
 * - CJK inter-character whitespace normalization (matches Ant Design "保 存" via "text=保存")
 * - Shorthands: `field=<Label>`, `row=<RowKey>`, `text=<Snippet>`, `section=<Title>`,
 *   `box=x,y,w,h[:label]`, and `{"union": [...], "label": "..."}`
 * - Topmost active overlay selection for stacked Modals / Drawers / Popovers
 * - Single-pass `fallbackTargets`, full-viewport `body` box rejection, and `maxBoxes` cap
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
  const maxBoxes = typeof options.maxBoxes === "number" && options.maxBoxes > 0 ? options.maxBoxes : 5;
  const color = options.color || "#FF1E1E";
  const showLabels = Boolean(options.showLabels);
  const presets = Array.isArray(options.presets) ? options.presets : (options.autoDetect ? ["errors", "prompts"] : []);
  const targets = Array.isArray(options.targets) ? options.targets : [];
  const fallbackTargets = Array.isArray(options.fallbackTargets) ? options.fallbackTargets : [];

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
    ".ant-popover:not(.ant-popover-hidden) .ant-popover-inner",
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

  const OVERLAY_CONTAINER_RE = /modal-content|drawer-content|pro-drawer|popover-inner|popover-content|select-dropdown|cascader-dropdown|picker-dropdown|el-dialog|el-message-box|el-drawer/i;

  function isVisible(el) {
    if (!el || !(el instanceof Element) || el.id === OVERLAY_ID) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity || "1") < 0.05) {
      return false;
    }
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    if (r.bottom < 0 || r.right < 0 || r.top > vh || r.left > vw) return false;
    return true;
  }

  function isFullPageContainer(rect) {
    return rect.width >= vw * 0.94 && rect.height >= vh * 0.90;
  }

  function normText(s) {
    return (s || "").replace(/\\s+/g, " ").trim();
  }

  // Collapse spaces between CJK characters so "保存" matches Ant Design's "保 存"
  function normMatch(s) {
    let out = normText(s);
    const cjkSpace = /([\\u3400-\\u9fff\\uf900-\\ufaff])\\s+([\\u3400-\\u9fff\\uf900-\\ufaff])/g;
    out = out.replace(cjkSpace, "$1$2").replace(cjkSpace, "$1$2");
    return out.toLowerCase();
  }

  // Collect all elements including open Shadow DOM subtrees
  function collectAllElements(root) {
    const out = [];
    const stack = [root || document.body || document.documentElement];
    while (stack.length) {
      const cur = stack.pop();
      if (!cur) continue;
      if (cur instanceof Element && cur.id === OVERLAY_ID) continue;
      if (cur instanceof Element) out.push(cur);
      if (cur instanceof Element && cur.shadowRoot) {
        stack.push(cur.shadowRoot);
      }
      const children = cur.children;
      if (children && children.length) {
        for (let i = children.length - 1; i >= 0; i--) {
          stack.push(children[i]);
        }
      }
    }
    return out;
  }

  let cachedAllEls = null;
  function getAllEls() {
    if (!cachedAllEls) cachedAllEls = collectAllElements(document.body || document.documentElement);
    return cachedAllEls;
  }

  function queryDeep(root, css) {
    const res = [];
    const trimmed = css.trim();
    if (!trimmed) return res;
    const roots = [root || document];
    const seenRoots = new Set();
    while (roots.length) {
      const r = roots.shift();
      if (!r || seenRoots.has(r)) continue;
      seenRoots.add(r);
      try {
        for (const el of r.querySelectorAll(trimmed)) {
          if (el.id !== OVERLAY_ID) res.push(el);
        }
      } catch (e) {}
      const walkerRoot = r instanceof Document ? r.documentElement : r;
      if (walkerRoot) {
        const stack = [walkerRoot];
        while (stack.length) {
          const n = stack.pop();
          if (!n) continue;
          if (n.shadowRoot && !seenRoots.has(n.shadowRoot)) {
            roots.push(n.shadowRoot);
          }
          if (n.children) {
            for (let i = 0; i < n.children.length; i++) stack.push(n.children[i]);
          }
        }
      }
    }
    return res;
  }

  // Parse Playwright-like selector chains containing :visible or :has-text('...')
  function querySmart(selector) {
    // Handle comma-separated selector unions outside quotes/parens
    const topParts = [];
    let depth = 0, quote = "", buf = "";
    for (let i = 0; i < selector.length; i++) {
      const ch = selector[i];
      if (quote) {
        buf += ch;
        if (ch === quote && selector[i - 1] !== "\\\\") quote = "";
      } else if (ch === "'" || ch === '"') {
        quote = ch;
        buf += ch;
      } else if (ch === "(" || ch === "[") {
        depth++;
        buf += ch;
      } else if (ch === ")" || ch === "]") {
        depth = Math.max(0, depth - 1);
        buf += ch;
      } else if (ch === "," && depth === 0) {
        if (buf.trim()) topParts.push(buf.trim());
        buf = "";
      } else {
        buf += ch;
      }
    }
    if (buf.trim()) topParts.push(buf.trim());
    if (topParts.length > 1) {
      const seen = new Set();
      const merged = [];
      for (const p of topParts) {
        for (const el of querySmart(p)) {
          if (!seen.has(el)) {
            seen.add(el);
            merged.push(el);
          }
        }
      }
      return merged;
    }

    const single = topParts[0] || "";
    if (!single) return [];

    // Fast path: standard CSS without Playwright extensions
    if (!single.includes(":visible") && !single.includes(":has-text(") && !single.includes(">>")) {
      return queryDeep(document, single).filter(isVisible);
    }

    // Split on Playwright '>>' combinator or whitespace after :visible / :has-text(...)
    const normalized = single.replace(/\\s*>>\\s*/g, " >> ");
    const steps = [];
    let sDepth = 0, sQuote = "", sBuf = "";
    for (let i = 0; i < normalized.length; i++) {
      const ch = normalized[i];
      if (sQuote) {
        sBuf += ch;
        if (ch === sQuote && normalized[i - 1] !== "\\\\") sQuote = "";
      } else if (ch === "'" || ch === '"') {
        sQuote = ch;
        sBuf += ch;
      } else if (ch === "(" || ch === "[") {
        sDepth++;
        sBuf += ch;
      } else if (ch === ")" || ch === "]") {
        sDepth = Math.max(0, sDepth - 1);
        sBuf += ch;
      } else if (sDepth === 0 && normalized.slice(i, i + 4) === " >> ") {
        if (sBuf.trim()) steps.push(sBuf.trim());
        sBuf = "";
        i += 3;
      } else if (sDepth === 0 && ch === " " && (sBuf.endsWith(":visible") || sBuf.endsWith(")"))) {
        if (sBuf.trim()) steps.push(sBuf.trim());
        sBuf = "";
      } else {
        sBuf += ch;
      }
    }
    if (sBuf.trim()) steps.push(sBuf.trim());

    let currentScopes = [document];
    for (const step of steps) {
      if (step.startsWith("text=")) {
        const needle = normMatch(step.slice(5).replace(/^['"]|['"]$/g, ""));
        const next = [];
        for (const sc of currentScopes) {
          for (const el of collectAllElements(sc === document ? document.body : sc)) {
            if (isVisible(el) && normMatch(el.innerText || el.textContent || "").includes(needle)) {
              next.push(el);
            }
          }
        }
        currentScopes = next;
        continue;
      }

      const needVisible = step.includes(":visible");
      const hasTextMatches = [];
      let baseCss = step.replace(/:visible/g, "");
      baseCss = baseCss.replace(/:has-text\\(\\s*(['"]?)([\\s\\S]*?)\\1\\s*\\)/g, (_, _q, txt) => {
        hasTextMatches.push(normMatch(txt));
        return "";
      });
      // Also handle :has(label:has-text('...'))
      baseCss = baseCss.replace(/:has\\(\\s*([a-zA-Z0-9_.*#-]+)?\\s*:has-text\\(\\s*(['"]?)([\\s\\S]*?)\\2\\s*\\)\\s*\\)/g, (_, childSel, _q, txt) => {
        hasTextMatches.push({ childSel: childSel || "*", text: normMatch(txt) });
        return "";
      });
      baseCss = baseCss.trim() || "*";

      const stepHits = [];
      const seenStep = new Set();
      for (const sc of currentScopes) {
        for (const el of queryDeep(sc, baseCss)) {
          if (seenStep.has(el)) continue;
          if ((needVisible || true) && !isVisible(el)) continue;
          let ok = true;
          for (const cond of hasTextMatches) {
            if (typeof cond === "string") {
              const elTxt = normMatch(el.innerText || el.value || el.textContent || "");
              if (!elTxt.includes(cond)) { ok = false; break; }
            } else if (cond && cond.text) {
              const subs = queryDeep(el, cond.childSel);
              if (!subs.some((s) => normMatch(s.innerText || s.textContent || "").includes(cond.text))) {
                ok = false;
                break;
              }
            }
          }
          if (ok) {
            seenStep.add(el);
            stepHits.push(el);
          }
        }
      }
      currentScopes = stepHits;
      if (!currentScopes.length) break;
    }
    return currentScopes.filter((el) => el instanceof Element && isVisible(el));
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

  function findByText(needle) {
    const clean = normMatch(needle);
    if (!clean) return [];
    const candidates = [];
    for (const node of getAllEls()) {
      if (!isVisible(node)) continue;
      const tag = node.tagName.toLowerCase();
      if (["html", "body", "script", "style", "svg", "main"].includes(tag)) continue;
      const rawTxt = normText(node.innerText || node.textContent || "");
      const val = (node instanceof HTMLInputElement || node instanceof HTMLTextAreaElement) ? normText(node.value) : "";
      const mTxt = normMatch(rawTxt);
      const mVal = normMatch(val);
      if ((mTxt && mTxt.includes(clean)) || (mVal && mVal.includes(clean))) {
        const r = node.getBoundingClientRect();
        if (!isFullPageContainer(r) && r.width <= vw * 0.92 && r.height <= vh * 0.65) {
          const exactBonus = (mTxt === clean || mVal === clean) ? 0 : 1;
          candidates.push({ el: node, exactBonus, area: r.width * r.height, txtLen: (rawTxt || val).length });
        }
      }
    }
    candidates.sort((a, b) => a.exactBonus - b.exactBonus || a.txtLen - b.txtLen || a.area - b.area);
    if (!candidates.length) return [];
    const best = candidates[0].el;
    const interactive = best.closest(
      ".ant-message-notice-content, .ant-notification-notice, .el-message, .ant-btn, button, .el-button, .ant-tag, .el-tag, td, th, .ant-form-item-control-input, .el-input, .ant-select, .ant-tabs-tab"
    );
    if (interactive && isVisible(interactive)) {
      const ir = interactive.getBoundingClientRect();
      if (ir.width < vw * 0.85 && ir.height < 160) return [interactive];
    }
    return [best];
  }

  function findByFieldLabel(labelName) {
    const clean = normMatch(labelName.replace(/^\\*\\s*/, "").replace(/[:：\\s]+$/, ""));
    if (!clean) return [];
    const labels = queryDeep(
      document,
      ".ant-form-item-label, .el-form-item__label, label, .form-label, th, .ant-descriptions-item-label"
    );
    const hits = [];
    for (const lb of labels) {
      if (!isVisible(lb)) continue;
      const t = normMatch((lb.textContent || "").replace(/^\\*\\s*/, "").replace(/[:：\\s]+$/, ""));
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

  function findBySectionTitle(titleText) {
    const clean = normMatch(titleText);
    if (!clean) return [];
    const candidates = [];
    for (const el of getAllEls()) {
      if (!isVisible(el)) continue;
      const r = el.getBoundingClientRect();
      if (isFullPageContainer(r) || r.height < 28 || r.height > vh * 0.75) continue;
      const txt = normMatch(el.innerText || "");
      if (txt.startsWith(clean) || (el.querySelector("h1,h2,h3,h4,.ant-card-head-title,.el-card__header") && normMatch(el.querySelector("h1,h2,h3,h4,.ant-card-head-title,.el-card__header").textContent || "").includes(clean))) {
        candidates.push({ el, area: r.width * r.height, len: txt.length });
      }
    }
    candidates.sort((a, b) => a.area - b.area);
    return candidates.length ? [candidates[0].el] : [];
  }

  function findByTableRow(rowText) {
    const clean = normMatch(rowText);
    if (!clean) return [];
    const rows = queryDeep(document, "tr.ant-table-row, .el-table__row, tbody tr").filter(
      (r) => !String(r.className || "").includes("measure") && isVisible(r)
    );
    const matched = rows.filter((r) => normMatch(r.innerText || "").includes(clean));
    if (matched.length <= 1) return matched;
    const firstKey = matched[0].getAttribute("data-row-key");
    if (firstKey) {
      const sameKey = matched.filter((r) => r.getAttribute("data-row-key") === firstKey);
      return [{ union: sameKey }];
    }
    return [matched[0]];
  }

  function parseBoxShorthand(specStr, defaultLabel) {
    // "box=x,y,w,h[:label]" or "x,y,w,h[:label]"
    const body = specStr.startsWith("box=") ? specStr.slice(4).trim() : specStr.trim();
    let coordPart = body;
    let lbl = defaultLabel || "";
    const colonIdx = body.indexOf(":");
    if (colonIdx > 0) {
      coordPart = body.slice(0, colonIdx).trim();
      lbl = lbl || body.slice(colonIdx + 1).replace(/^:/, "").trim();
    }
    const nums = coordPart.split(",").map((n) => parseFloat(n.trim()));
    if (nums.length !== 4 || nums.some((n) => Number.isNaN(n))) return null;
    let [bx, by, bw, bh] = nums;
    if (bx >= 0 && bx <= 1 && by >= 0 && by <= 1 && bw > 0 && bw <= 1 && bh > 0 && bh <= 1) {
      bx *= vw; by *= vh; bw *= vw; bh *= vh;
    }
    return {
      x: Math.max(2, Math.round(bx)),
      y: Math.max(2, Math.round(by)),
      w: Math.min(vw - 4, Math.round(bw)),
      h: Math.min(vh - 4, Math.round(bh)),
      category: "manual",
      priority: 0,
      label: lbl,
      source: "box=" + coordPart,
      text: ""
    };
  }

  function resolveSingleSpecToElements(q) {
    if (q.startsWith("text=")) return findByText(q.slice(5));
    if (q.startsWith("field=")) return findByFieldLabel(q.slice(6));
    if (q.startsWith("row=")) return findByTableRow(q.slice(4));
    if (q.startsWith("section=")) return findBySectionTitle(q.slice(8));
    const els = querySmart(q);
    if (els.length > 1 && OVERLAY_CONTAINER_RE.test(q)) {
      // Prefer topmost / last mounted active overlay (e.g. child Modal over parent Modal)
      return [els[els.length - 1]];
    }
    return els;
  }

  const rawBoxes = [];
  const unresolvedTargets = [];

  function pushElement(item, category, priority, label, source, allowFullPage = false) {
    let rect;
    let textSample = "";
    if (item && item.union && Array.isArray(item.union)) {
      const rects = item.union.filter(isVisible).map((e) => e.getBoundingClientRect());
      if (!rects.length) return false;
      const left = Math.min(...rects.map((r) => r.left));
      const top = Math.min(...rects.map((r) => r.top));
      const right = Math.max(...rects.map((r) => r.right));
      const bottom = Math.max(...rects.map((r) => r.bottom));
      rect = { left, top, right, bottom, width: right - left, height: bottom - top };
      textSample = normText(item.union.map((e) => e.innerText || "").join(" ")).slice(0, 80);
    } else if (item instanceof Element) {
      if (!isVisible(item)) return false;
      const tag = item.tagName.toLowerCase();
      if (!allowFullPage && (tag === "body" || tag === "html")) return false;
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
      return false;
    }

    if (!allowFullPage && isFullPageContainer(rect)) return false;

    const x1 = Math.max(2, Math.round(rect.left - pad));
    const y1 = Math.max(2, Math.round(rect.top - pad));
    const x2 = Math.min(vw - 2, Math.round(rect.right + pad));
    const y2 = Math.min(vh - 2, Math.round(rect.bottom + pad));
    if (x2 - x1 < 8 || y2 - y1 < 8) return false;

    rawBoxes.push({
      x: x1,
      y: y1,
      w: x2 - x1,
      h: y2 - y1,
      category: category || "key",
      priority: typeof priority === "number" ? priority : 1,
      label: label || "",
      source: source || "",
      text: textSample
    });
    return true;
  }

  function processTargetList(list, basePriority) {
    for (const t of list) {
      const spec = typeof t === "string" ? { target: t } : (t || {});
      const label = spec.label || "";
      const cat = spec.category || "key";

      if (spec.bbox && Array.isArray(spec.bbox) && spec.bbox.length === 4) {
        const [bx, by, bw, bh] = spec.bbox.map(Number);
        rawBoxes.push({ x: bx, y: by, w: bw, h: bh, category: "manual", priority: 0, label, source: "bbox", text: "" });
        continue;
      }

      if (Array.isArray(spec.union) && spec.union.length > 0) {
        const unionEls = [];
        for (const sub of spec.union) {
          const sq = String(sub || "").trim();
          if (!sq) continue;
          for (const hit of resolveSingleSpecToElements(sq)) {
            if (hit instanceof Element) unionEls.push(hit);
            else if (hit && Array.isArray(hit.union)) unionEls.push(...hit.union);
          }
        }
        if (unionEls.length > 0) {
          pushElement({ union: unionEls }, cat, basePriority, label, "union", true);
        }
        continue;
      }

      const q = String(spec.target || spec.selector || "").trim();
      if (!q) continue;

      if (q.startsWith("box=")) {
        const parsed = parseBoxShorthand(q, label);
        if (parsed) rawBoxes.push(parsed);
        continue;
      }

      const els = resolveSingleSpecToElements(q);
      if (!els.length) {
        unresolvedTargets.push({ target: q, label, category: cat });
        continue;
      }
      const limit = spec.all ? els.length : Math.min(els.length, 3);
      let pushedAny = false;
      for (let i = 0; i < limit; i++) {
        if (pushElement(els[i], cat, basePriority, label, q, false)) {
          pushedAny = true;
        }
      }
      if (!pushedAny) {
        unresolvedTargets.push({ target: q, label, category: cat });
      }
    }
  }

  // 1. Explicit targets
  processTargetList(targets, 1);

  // 2. Presets (errors / prompts)
  if (presets.includes("errors")) {
    for (const sel of ERROR_SELECTORS) {
      const isInlineField = sel.includes("form-item");
      const prio = isInlineField ? 3 : 2;
      const hits = querySmart(sel);
      const ordered = OVERLAY_CONTAINER_RE.test(sel) ? hits.slice(-2) : hits;
      for (const el of ordered) {
        pushElement(promoteToastOrField(el, "error"), "error", prio, showLabels ? "报错" : "", sel, false);
      }
    }
  }
  if (presets.includes("prompts")) {
    for (const sel of PROMPT_SELECTORS) {
      const hits = querySmart(sel);
      const ordered = OVERLAY_CONTAINER_RE.test(sel) ? hits.slice(-2) : hits;
      for (const el of ordered) {
        pushElement(promoteToastOrField(el, "prompt"), "prompt", 2, showLabels ? "提示" : "", sel, false);
      }
    }
  }

  // 3. Single-pass fallbackTargets when nothing matched yet
  if (rawBoxes.length === 0 && fallbackTargets.length > 0) {
    for (const ft of fallbackTargets) {
      const before = rawBoxes.length;
      processTargetList([ft], 4);
      if (rawBoxes.length > before) break;
    }
  }

  // 4. Deduplicate & merge heavily overlapping / nested boxes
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

  const dedupedBoxes = [];
  for (const cand of rawBoxes) {
    let merged = false;
    for (let i = 0; i < dedupedBoxes.length; i++) {
      const ex = dedupedBoxes[i];
      const rel = iouOrContained(cand, ex);
      if (rel.iou > 0.65) {
        if (cand.label && !ex.label) ex.label = cand.label;
        merged = true;
        break;
      }
      if (cand.category !== "manual" && ex.category !== "manual" && cand.category === ex.category) {
        if (rel.aInB > 0.85 && ex.w * ex.h < vw * vh * 0.25) {
          merged = true;
          break;
        }
        if (rel.bInA > 0.85 && cand.w * cand.h < vw * vh * 0.25) {
          dedupedBoxes[i] = cand;
          merged = true;
          break;
        }
      }
    }
    if (!merged) dedupedBoxes.push(cand);
  }

  // Cap to maxBoxes ordered by priority (explicit targets -> toasts/modals -> inline form errors)
  dedupedBoxes.sort((a, b) => (a.priority - b.priority) || (a.y - b.y) || (a.x - b.x));
  const finalBoxes = dedupedBoxes.slice(0, maxBoxes).map(({ priority, ...rest }) => rest);

  if (options.boxesOnly || finalBoxes.length === 0) {
    return {
      count: finalBoxes.length,
      viewport: { width: vw, height: vh },
      boxes: finalBoxes,
      unresolved: unresolvedTargets
    };
  }

  // 5. Render crisp fixed SVG overlay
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
  return {
    count: finalBoxes.length,
    viewport: { width: vw, height: vh },
    boxes: finalBoxes,
    unresolved: unresolvedTargets
  };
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
