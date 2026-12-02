#!/usr/bin/env python3
"""Playwright (Sync & Async) smart red-box screenshot helper.

Zero DOM mutation: queries exact sub-pixel bounding boxes from the live page
(including visible child iframes!) for errors, prompts/toasts/modals, form fields,
table rows, text snippets, or CSS selectors, captures a clean viewport screenshot,
and renders crisp anti-aliased red boxes via Pillow.

Usage in Python test scripts:
    import sys
    sys.path.append(r"C:/Users/PC/.gemini/config/skills/annotated-screenshot/scripts")
    from pw_annotate import capture_annotated, capture_annotated_async

    # Auto-detect any error/toast + highlight key field & row:
    meta = capture_annotated(
        page,
        "screenshots/step_01.png",
        auto_detect=True,
        targets=["row=SRV-1024", "field=联系邮箱", "text=提交"],
    )
"""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from PIL import Image

from annotate_image import (
    detect_visual_errors_cv2,
    draw_red_boxes,
    find_ocr_boxes,
    run_windows_ocr,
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
    # Unescape template-literal backticks/interpolations escaped for JS wrapper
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
    auto_detect: bool,
    presets: Optional[Sequence[str]],
    padding: int,
    show_labels: bool,
    scroll_into_view: bool,
) -> Dict[str, Any]:
    resolved_presets = list(presets) if presets is not None else (["errors", "prompts"] if auto_detect else [])
    return {
        "boxesOnly": True,
        "autoDetect": auto_detect,
        "presets": resolved_presets,
        "targets": list(targets or []),
        "padding": padding,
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
        nb["x"] = round(b["x"] * sx)
        nb["y"] = round(b["y"] * sy)
        nb["w"] = round(b["w"] * sx)
        nb["h"] = round(b["h"] * sy)
        scaled.append(nb)
    return scaled


def capture_annotated(
    page: Any,
    output_path: Union[str, Path],
    targets: Optional[Sequence[TargetSpec]] = None,
    auto_detect: bool = True,
    presets: Optional[Sequence[str]] = None,
    padding: int = 6,
    stroke_width: int = 4,
    show_labels: bool = False,
    numbered: bool = False,
    scroll_into_view: bool = False,
    full_page: bool = False,
    save_raw_path: Optional[Union[str, Path]] = None,
    fallback_ocr_texts: Optional[Sequence[str]] = None,
    fallback_auto_error: bool = False,
) -> Dict[str, Any]:
    """Capture a synchronous Playwright Page screenshot and draw crisp red boxes around key areas."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    js_fn = get_browser_collect_js()
    eval_opts = _build_eval_options(targets, auto_detect, presets, padding, show_labels, scroll_into_view)

    dom_res = page.evaluate(js_fn, eval_opts) or {}
    boxes: List[Dict[str, Any]] = list(dom_res.get("boxes") or [])
    vp_meta = dom_res.get("viewport") or {}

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

    # Write clean screenshot temporarily to out so Pillow/OCR can read it
    out.write_bytes(raw_png)
    with Image.open(io.BytesIO(raw_png)) as im:
        img_w, img_h = im.size

    boxes = _scale_boxes_for_dpr(boxes, vp_meta, img_w, img_h)

    if not boxes and fallback_ocr_texts:
        ocr_data = run_windows_ocr(out)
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
        boxes=boxes,
        stroke_width=stroke_width,
        numbered=numbered,
    )
    return {
        "output": str(out),
        "count": len(drawn),
        "boxes": drawn,
    }


async def capture_annotated_async(
    page: Any,
    output_path: Union[str, Path],
    targets: Optional[Sequence[TargetSpec]] = None,
    auto_detect: bool = True,
    presets: Optional[Sequence[str]] = None,
    padding: int = 6,
    stroke_width: int = 4,
    show_labels: bool = False,
    numbered: bool = False,
    scroll_into_view: bool = False,
    full_page: bool = False,
    save_raw_path: Optional[Union[str, Path]] = None,
    fallback_ocr_texts: Optional[Sequence[str]] = None,
    fallback_auto_error: bool = False,
) -> Dict[str, Any]:
    """Async counterpart of capture_annotated for playwright.async_api Page."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    js_fn = get_browser_collect_js()
    eval_opts = _build_eval_options(targets, auto_detect, presets, padding, show_labels, scroll_into_view)

    dom_res = (await page.evaluate(js_fn, eval_opts)) or {}
    boxes: List[Dict[str, Any]] = list(dom_res.get("boxes") or [])
    vp_meta = dom_res.get("viewport") or {}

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
        ocr_data = run_windows_ocr(out)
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
        boxes=boxes,
        stroke_width=stroke_width,
        numbered=numbered,
    )
    return {
        "output": str(out),
        "count": len(drawn),
        "boxes": drawn,
    }
