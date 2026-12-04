#!/usr/bin/env python3
"""Playwright (Sync & Async) smart red-box screenshot helper.

Zero DOM mutation: queries exact sub-pixel bounding boxes from the live page
(including open Shadow DOM, Playwright pseudo-selectors like `:visible` / `:has-text()`,
`xpath=` / `role=` locators, and visible child iframes) for errors, prompts/toasts/modals,
form fields, sections, table rows, union groups, or explicit box coordinates, captures
a clean viewport screenshot, and renders crisp anti-aliased red boxes via Pillow.

Usage in Python test scripts:
    import sys
    sys.path.append("path/to/annotated-screenshot/scripts")
    from pw_annotate import capture_annotated, capture_annotated_async

    meta = capture_annotated(
        page,
        "screenshots/step_01.png",
        auto_detect=True,
        targets=["row=SRV-1024", "field=联系邮箱", "button:has-text('提交')"],
        fallback_targets=[".ant-modal-content:visible", ".ant-table-wrapper"],
    )
"""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from PIL import Image

from annotate_image import (
    compute_image_metrics,
    detect_visual_errors_cv2,
    draw_red_boxes,
    find_ocr_boxes,
    run_ocr,
    _split_spec_label,
)

SCRIPT_DIR = Path(__file__).resolve().parent
DOM_MJS_PATH = SCRIPT_DIR / "dom_highlight.mjs"


def _load_browser_js_fn() -> str:
    """Extract BROWSER_HIGHLIGHT_FN_SOURCE from dom_highlight.mjs."""
    src = DOM_MJS_PATH.read_text(encoding="utf-8")
    m = re.search(
        r"export const BROWSER_HIGHLIGHT_FN_SOURCE = `([\s\S]*?)`;\s*\n\s*/\*\*",
        src,
    )
    if not m:
        raise RuntimeError(f"Could not parse BROWSER_HIGHLIGHT_FN_SOURCE from {DOM_MJS_PATH}")
    body = m.group(1).replace(r"\`", "`").replace(r"\${", "${").replace(r"\\", "\\")
    return body


_CACHED_JS_FN: Optional[str] = None


def get_browser_collect_js() -> str:
    global _CACHED_JS_FN
    if _CACHED_JS_FN is None:
        _CACHED_JS_FN = _load_browser_js_fn()
    return _CACHED_JS_FN


TargetSpec = Union[str, Dict[str, Any]]


def _build_eval_options(
    targets: Optional[Sequence[TargetSpec]],
    fallback_targets: Optional[Sequence[TargetSpec]],
    auto_detect: bool,
    presets: Optional[Sequence[str]],
    padding: int,
    max_boxes: int,
    show_labels: bool,
    scroll_into_view: bool,
) -> Dict[str, Any]:
    resolved_presets = list(presets) if presets is not None else (["errors", "prompts"] if auto_detect else [])
    return {
        "boxesOnly": True,
        "autoDetect": auto_detect,
        "presets": resolved_presets,
        "targets": list(targets or []),
        "fallbackTargets": list(fallback_targets or []),
        "padding": padding,
        "maxBoxes": max_boxes,
        "showLabels": show_labels,
        "scrollIntoView": scroll_into_view,
    }


def launch_chromium(playwright_obj: Any, headless: bool = True, **kwargs: Any) -> Any:
    """Launch Chromium preferring installed Chrome/Edge before bundled headless shell."""
    for ch in ("chrome", "msedge", None):
        try:
            opts = dict(headless=headless, **kwargs)
            if ch and "channel" not in opts:
                opts["channel"] = ch
            return playwright_obj.chromium.launch(**opts)
        except Exception:
            if ch is None:
                raise
    raise RuntimeError("Unable to launch Chromium")


def _scale_boxes_for_dpr(
    boxes: List[Dict[str, Any]],
    viewport_meta: Dict[str, Any],
    img_w: int,
    img_h: int,
) -> List[Dict[str, Any]]:
    vw = float(viewport_meta.get("width") or img_w)
    vh = float(viewport_meta.get("height") or img_h)
    sx = img_w / max(1.0, vw)
    sy = img_h / max(1.0, vh)
    if abs(sx - 1.0) < 0.02 and abs(sy - 1.0) < 0.02:
        return boxes
    scaled: List[Dict[str, Any]] = []
    for b in boxes:
        nb = dict(b)
        nb["x"] = round(nb["x"] * sx)
        nb["y"] = round(nb["y"] * sy)
        nb["w"] = round(nb["w"] * sx)
        nb["h"] = round(nb["h"] * sy)
        scaled.append(nb)
    return scaled


def _resolve_via_playwright_locator(
    page: Any,
    unresolved: Sequence[Dict[str, Any]],
    vp_w: float,
    vp_h: float,
    padding: int,
) -> List[Dict[str, Any]]:
    """Fallback using Playwright's native C++/CDP locator engine (supports xpath=, role=, nth=, deep shadow)."""
    out: List[Dict[str, Any]] = []
    for item in unresolved:
        q = str(item.get("target") or "").strip()
        if not q or q.lower() in ("body", "html") or q.startswith(("field=", "row=", "section=", "box=")):
            continue
        try:
            loc = page.locator(q)
            cnt = loc.count()
            if cnt <= 0:
                continue
            # Scan from last to first for overlays, else first to last
            indices = list(range(cnt - 1, -1, -1)) if re.search(r"modal|drawer|popover|dropdown|dialog", q, re.I) else list(range(cnt))
            for idx in indices:
                cand = loc.nth(idx)
                if not cand.is_visible():
                    continue
                bb = cand.bounding_box()
                if not bb or bb["width"] < 4 or bb["height"] < 4:
                    continue
                if bb["width"] >= vp_w * 0.94 and bb["height"] >= vp_h * 0.90:
                    continue
                txt = ""
                try:
                    txt = (cand.inner_text(timeout=500) or "").strip()[:80]
                except Exception:
                    pass
                out.append(
                    {
                        "x": max(2, round(bb["x"] - padding)),
                        "y": max(2, round(bb["y"] - padding)),
                        "w": min(round(vp_w) - 4, round(bb["width"] + padding * 2)),
                        "h": min(round(vp_h) - 4, round(bb["height"] + padding * 2)),
                        "category": item.get("category") or "key",
                        "label": item.get("label") or "",
                        "source": q,
                        "text": re.sub(r"\s+", " ", txt),
                    }
                )
                break
        except Exception:
            continue
    return out


async def _resolve_via_playwright_locator_async(
    page: Any,
    unresolved: Sequence[Dict[str, Any]],
    vp_w: float,
    vp_h: float,
    padding: int,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in unresolved:
        q = str(item.get("target") or "").strip()
        if not q or q.lower() in ("body", "html") or q.startswith(("field=", "row=", "section=", "box=")):
            continue
        try:
            loc = page.locator(q)
            cnt = await loc.count()
            if cnt <= 0:
                continue
            indices = list(range(cnt - 1, -1, -1)) if re.search(r"modal|drawer|popover|dropdown|dialog", q, re.I) else list(range(cnt))
            for idx in indices:
                cand = loc.nth(idx)
                if not await cand.is_visible():
                    continue
                bb = await cand.bounding_box()
                if not bb or bb["width"] < 4 or bb["height"] < 4:
                    continue
                if bb["width"] >= vp_w * 0.94 and bb["height"] >= vp_h * 0.90:
                    continue
                txt = ""
                try:
                    txt = ((await cand.inner_text(timeout=500)) or "").strip()[:80]
                except Exception:
                    pass
                out.append(
                    {
                        "x": max(2, round(bb["x"] - padding)),
                        "y": max(2, round(bb["y"] - padding)),
                        "w": min(round(vp_w) - 4, round(bb["width"] + padding * 2)),
                        "h": min(round(vp_h) - 4, round(bb["height"] + padding * 2)),
                        "category": item.get("category") or "key",
                        "label": item.get("label") or "",
                        "source": q,
                        "text": re.sub(r"\s+", " ", txt),
                    }
                )
                break
        except Exception:
            continue
    return out


def capture_annotated(
    page: Any,
    output_path: Union[str, Path],
    targets: Optional[Sequence[TargetSpec]] = None,
    auto_detect: bool = True,
    presets: Optional[Sequence[str]] = None,
    padding: int = 6,
    stroke_width: int = 4,
    max_boxes: int = 5,
    show_labels: bool = False,
    numbered: bool = False,
    scroll_into_view: bool = False,
    full_page: bool = False,
    save_raw_path: Optional[Union[str, Path]] = None,
    fallback_targets: Optional[Sequence[TargetSpec]] = None,
    fallback_ocr_texts: Optional[Sequence[str]] = None,
    fallback_auto_error: bool = False,
) -> Dict[str, Any]:
    """Capture a synchronous Playwright Page screenshot and draw crisp red boxes around key areas."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    js_fn = get_browser_collect_js()
    eval_opts = _build_eval_options(
        targets, fallback_targets, auto_detect, presets, padding, max_boxes, show_labels, scroll_into_view
    )

    dom_res = page.evaluate(js_fn, eval_opts) or {}
    boxes: List[Dict[str, Any]] = list(dom_res.get("boxes") or [])
    vp_meta = dom_res.get("viewport") or {"width": 1920, "height": 1080}
    unresolved = list(dom_res.get("unresolved") or [])

    if unresolved:
        boxes.extend(
            _resolve_via_playwright_locator(
                page,
                unresolved,
                float(vp_meta.get("width") or 1920),
                float(vp_meta.get("height") or 1080),
                padding,
            )
        )

    # Also scan visible child iframes (e.g., embedded sub-forms or upload widgets)
    for frame in page.frames:
        if frame == page.main_frame or frame.is_detached():
            continue
        try:
            frame_el = frame.frame_element()
            fbox = frame_el.bounding_box()
            if not fbox or fbox["width"] < 20 or fbox["height"] < 20:
                continue
            sub_res = frame.evaluate(js_fn, eval_opts) or {}
            for sb in sub_res.get("boxes") or []:
                shifted = dict(sb)
                shifted["x"] = round(sb["x"] + fbox["x"])
                shifted["y"] = round(sb["y"] + fbox["y"])
                boxes.append(shifted)
        except Exception:
            continue

    raw_png = page.screenshot(full_page=full_page, type="png")
    if save_raw_path:
        rp = Path(save_raw_path)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_bytes(raw_png)

    out.write_bytes(raw_png)
    with Image.open(io.BytesIO(raw_png)) as im:
        img_w, img_h = im.size

    boxes = _scale_boxes_for_dpr(boxes, vp_meta, img_w, img_h)

    if not boxes and fallback_ocr_texts:
        ocr_data = run_ocr(out)
        boxes.extend(
            find_ocr_boxes(
                ocr_data,
                texts=[_split_spec_label(t) for t in fallback_ocr_texts],
                regexes=[],
                padding=padding + 2,
            )
        )
    if not boxes and fallback_auto_error:
        boxes.extend(detect_visual_errors_cv2(out, padding=padding + 2))

    drawn = draw_red_boxes(
        image_path=out,
        output_path=out,
        boxes=boxes[:max_boxes],
        stroke_width=stroke_width,
        numbered=numbered,
    )
    metrics = compute_image_metrics(out)
    return {
        "output": str(out),
        "count": len(drawn),
        "boxes": drawn,
        **metrics,
    }


async def capture_annotated_async(
    page: Any,
    output_path: Union[str, Path],
    targets: Optional[Sequence[TargetSpec]] = None,
    auto_detect: bool = True,
    presets: Optional[Sequence[str]] = None,
    padding: int = 6,
    stroke_width: int = 4,
    max_boxes: int = 5,
    show_labels: bool = False,
    numbered: bool = False,
    scroll_into_view: bool = False,
    full_page: bool = False,
    save_raw_path: Optional[Union[str, Path]] = None,
    fallback_targets: Optional[Sequence[TargetSpec]] = None,
    fallback_ocr_texts: Optional[Sequence[str]] = None,
    fallback_auto_error: bool = False,
) -> Dict[str, Any]:
    """Async counterpart of capture_annotated for playwright.async_api Page."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    js_fn = get_browser_collect_js()
    eval_opts = _build_eval_options(
        targets, fallback_targets, auto_detect, presets, padding, max_boxes, show_labels, scroll_into_view
    )

    dom_res = (await page.evaluate(js_fn, eval_opts)) or {}
    boxes: List[Dict[str, Any]] = list(dom_res.get("boxes") or [])
    vp_meta = dom_res.get("viewport") or {"width": 1920, "height": 1080}
    unresolved = list(dom_res.get("unresolved") or [])

    if unresolved:
        boxes.extend(
            await _resolve_via_playwright_locator_async(
                page,
                unresolved,
                float(vp_meta.get("width") or 1920),
                float(vp_meta.get("height") or 1080),
                padding,
            )
        )

    for frame in page.frames:
        if frame == page.main_frame or frame.is_detached():
            continue
        try:
            frame_el = await frame.frame_element()
            fbox = await frame_el.bounding_box()
            if not fbox or fbox["width"] < 20 or fbox["height"] < 20:
                continue
            sub_res = (await frame.evaluate(js_fn, eval_opts)) or {}
            for sb in sub_res.get("boxes") or []:
                shifted = dict(sb)
                shifted["x"] = round(sb["x"] + fbox["x"])
                shifted["y"] = round(sb["y"] + fbox["y"])
                boxes.append(shifted)
        except Exception:
            continue

    raw_png = await page.screenshot(full_page=full_page, type="png")
    if save_raw_path:
        rp = Path(save_raw_path)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_bytes(raw_png)

    out.write_bytes(raw_png)
    with Image.open(io.BytesIO(raw_png)) as im:
        img_w, img_h = im.size

    boxes = _scale_boxes_for_dpr(boxes, vp_meta, img_w, img_h)

    if not boxes and fallback_ocr_texts:
        ocr_data = run_ocr(out)
        boxes.extend(
            find_ocr_boxes(
                ocr_data,
                texts=[_split_spec_label(t) for t in fallback_ocr_texts],
                regexes=[],
                padding=padding + 2,
            )
        )
    if not boxes and fallback_auto_error:
        boxes.extend(detect_visual_errors_cv2(out, padding=padding + 2))

    drawn = draw_red_boxes(
        image_path=out,
        output_path=out,
        boxes=boxes[:max_boxes],
        stroke_width=stroke_width,
        numbered=numbered,
    )
    metrics = compute_image_metrics(out)
    return {
        "output": str(out),
        "count": len(drawn),
        "boxes": drawn,
        **metrics,
    }
