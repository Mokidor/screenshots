#!/usr/bin/env python3
r"""Post-capture / static screenshot red-box annotation tool.

Supports:
1. Pixel or normalized (0..1) coordinates: --box "x,y,w,h[:label]" / --rect "x1,y1,x2,y2[:label]"
2. Offline Chinese/English OCR keyword & regex matching (via Windows.Media.Ocr):
   --text "Connection timeout" --text "SRV-1024::目标节点" --regex "SRV-\d{4}"
3. Visual UI red-error / validation / toast auto-detection (via OpenCV HSV + morphology):
   --auto-error
4. Batch JSON manifest mode: --batch manifest.json (annotate dozens of images in 1 call)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

SCRIPT_DIR = Path(__file__).resolve().parent
WIN_OCR_PS1 = SCRIPT_DIR / "win_ocr.ps1"

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]


def _load_font(size: int = 15) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fp in FONT_CANDIDATES:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _is_cjk(ch: str) -> bool:
    if not ch:
        return False
    cp = ord(ch)
    return (
        0x4E00 <= cp <= 0x9FFF
        or 0x3400 <= cp <= 0x4DBF
        or 0x3000 <= cp <= 0x303F
        or 0xFF00 <= cp <= 0xFFEF
    )


def run_ocr(image_path: Path, lang: str = "zh-Hans-CN") -> Dict[str, Any]:
    """Run offline OCR (Windows.Media.Ocr on Windows; RapidOCR fallback on macOS/Linux)."""
    if sys.platform == "win32" and WIN_OCR_PS1.exists():
        cmd = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(WIN_OCR_PS1),
            "-ImagePath",
            str(image_path.resolve()),
            "-Lang",
            lang,
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Windows OCR failed (exit {proc.returncode}): {proc.stderr.strip()}")
        out = proc.stdout.strip()
        idx = out.find("{")
        if idx > 0:
            out = out[idx:]
        return json.loads(out)

    # Cross-platform fallback via rapidocr_onnxruntime if installed
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore

        engine = RapidOCR()
        result, _ = engine(str(image_path))
        lines_out = []
        for item in result or []:
            pts, txt, _score = item
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
            x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
            bbox = [round(x1, 1), round(y1, 1), round(x2 - x1, 1), round(y2 - y1, 1)]
            lines_out.append({"text": str(txt), "bbox": bbox, "words": [{"text": str(txt), "bbox": bbox}]})
        with Image.open(image_path) as im:
            w, h = im.size
        return {"width": w, "height": h, "scale": 1.0, "lines": lines_out}
    except ImportError as exc:
        raise RuntimeError(
            "OCR requires Windows (built-in Windows.Media.Ocr) or 'pip install rapidocr_onnxruntime' on macOS/Linux."
        ) from exc


# Backwards-compatible alias
run_windows_ocr = run_ocr


def _build_compact_line(words: List[Dict[str, Any]]) -> Tuple[str, List[Tuple[int, int, List[float]]]]:
    """Join OCR words while removing artificial spaces between CJK chars.

    Returns:
      compact_text: normalized string
      spans: list of (start_char_idx, end_char_idx, [x, y, w, h]) per word
    """
    parts: List[str] = []
    spans: List[Tuple[int, int, List[float]]] = []
    cursor = 0
    prev_last_char = ""

    for w in words:
        wtxt = str(w.get("text", "")).strip()
        if not wtxt:
            continue
        bbox = w["bbox"]
        if parts:
            # Insert a single ASCII space only when both neighbors are non-CJK (e.g. "Array" + "index")
            if not _is_cjk(prev_last_char) and not _is_cjk(wtxt[0]):
                parts.append(" ")
                cursor += 1
        start = cursor
        parts.append(wtxt)
        cursor += len(wtxt)
        spans.append((start, cursor, bbox))
        prev_last_char = wtxt[-1]

    return "".join(parts), spans


def _span_bbox_for_match(
    m_start: int,
    m_end: int,
    spans: List[Tuple[int, int, List[float]]],
) -> Optional[Tuple[float, float, float, float]]:
    xs1: List[float] = []
    ys1: List[float] = []
    xs2: List[float] = []
    ys2: List[float] = []

    for s_start, s_end, bbox in spans:
        if s_end <= m_start or s_start >= m_end:
            continue
        bx, by, bw, bh = bbox
        w_len = max(1, s_end - s_start)
        # Sub-word horizontal interpolation for multi-char tokens
        ov_start = max(m_start, s_start) - s_start
        ov_end = min(m_end, s_end) - s_start
        sub_x1 = bx + bw * (ov_start / w_len)
        sub_x2 = bx + bw * (ov_end / w_len)
        xs1.append(sub_x1)
        ys1.append(by)
        xs2.append(sub_x2)
        ys2.append(by + bh)

    if not xs1:
        return None
    x1, y1, x2, y2 = min(xs1), min(ys1), max(xs2), max(ys2)
    return (x1, y1, x2 - x1, y2 - y1)


def find_ocr_boxes(
    ocr_data: Dict[str, Any],
    texts: Sequence[Tuple[str, str]],
    regexes: Sequence[Tuple[str, str]],
    padding: int = 8,
    case_sensitive: bool = False,
    first_only: bool = False,
) -> List[Dict[str, Any]]:
    """Match text / regex queries against Windows OCR output and return boxes."""
    found: List[Dict[str, Any]] = []
    flags = 0 if case_sensitive else re.IGNORECASE

    compiled: List[Tuple[re.Pattern[str], str, str]] = []
    for needle, label in texts:
        clean = re.sub(r"\s+", " ", needle.strip())
        if not clean:
            continue
        # Allow whitespace & common OCR 0<->O / _<->space tolerance
        escaped_chars: List[str] = []
        for ch in clean:
            if ch == " ":
                escaped_chars.append(r"[\s_]*")
            elif ch in ("0", "O", "o"):
                escaped_chars.append(r"[0Oo]")
            elif ch == "_":
                escaped_chars.append(r"[_\s-]*")
            else:
                escaped_chars.append(re.escape(ch))
        pat_str = "".join(escaped_chars)
        compiled.append((re.compile(pat_str, flags), label, f"text:{clean}"))
    for rx, label in regexes:
        if rx.strip():
            compiled.append((re.compile(rx.strip(), flags), label, f"regex:{rx.strip()}"))

    matched_queries: set[int] = set()
    for line in ocr_data.get("lines", []):
        words = line.get("words") or []
        if not words:
            continue
        compact, spans = _build_compact_line(words)
        if not compact:
            continue
        for q_idx, (pat, label, src) in enumerate(compiled):
            if first_only and q_idx in matched_queries:
                continue
            for m in pat.finditer(compact):
                sb = _span_bbox_for_match(m.start(), m.end(), spans)
                if not sb:
                    continue
                bx, by, bw, bh = sb
                found.append(
                    {
                        "x": round(bx - padding),
                        "y": round(by - padding),
                        "w": round(bw + padding * 2),
                        "h": round(bh + padding * 2),
                        "category": "ocr",
                        "label": label,
                        "source": src,
                        "text": m.group(0),
                    }
                )
                matched_queries.add(q_idx)
                if first_only:
                    break
    return found


def detect_visual_errors_cv2(image_path: Path, padding: int = 8) -> List[Dict[str, Any]]:
    """Detect red inline validation errors, error badges/icons, and red-highlighted UI via OpenCV."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return []

    raw_bytes = np.fromfile(str(image_path), dtype=np.uint8)
    bgr = cv2.imdecode(raw_bytes, cv2.IMREAD_COLOR)
    if bgr is None:
        return []

    ih, iw = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)

    # Vivid UI red in HSV (covers AntD #ff4d4f / #f5222d and Element #f56c6c)
    m1 = cv2.inRange(hsv, np.array([0, 95, 120]), np.array([8, 255, 255]))
    m2 = cv2.inRange(hsv, np.array([171, 95, 120]), np.array([180, 255, 255]))
    red_mask = cv2.bitwise_or(m1, m2)

    # 1) Detect floating white Toast/Alert cards containing a red error circle icon (e.g. .ant-message-error / .el-message--error)
    icon_contours, _ = cv2.findContours(red_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    white_card_mask = cv2.inRange(bgr, np.array([242, 242, 242]), np.array([255, 255, 255]))
    card_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (12, 6))
    white_cards = cv2.morphologyEx(white_card_mask, cv2.MORPH_CLOSE, card_kernel)
    card_contours, _ = cv2.findContours(white_cards, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    toast_rects: List[Tuple[int, int, int, int]] = []
    for cc in card_contours:
        cx, cy, cw, ch = cv2.boundingRect(cc)
        if 120 <= cw <= iw * 0.65 and 28 <= ch <= 110 and cy < ih * 0.35:
            toast_rects.append((cx, cy, cw, ch))

    boxes: List[Dict[str, Any]] = []
    for ic in icon_contours:
        ix, iy, iw_c, ih_c = cv2.boundingRect(ic)
        if 11 <= iw_c <= 28 and 11 <= ih_c <= 28 and 0.7 <= (iw_c / max(1.0, float(ih_c))) <= 1.4:
            for cx, cy, cw, ch in toast_rects:
                if cx <= ix and iy >= cy and (ix + iw_c) <= (cx + cw) and (iy + ih_c) <= (cy + ch):
                    boxes.append(
                        {
                            "x": max(2, cx - 4),
                            "y": max(2, cy - 4),
                            "w": min(iw - 4, cw + 8),
                            "h": min(ih - 4, ch + 8),
                            "category": "auto-error",
                            "label": "",
                            "source": "cv2-error-toast",
                            "text": "",
                        }
                    )
                    break

    # 2) Connect characters on the same inline red validation text line
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (26, 6))
    closed = cv2.morphologyEx(red_mask, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        # Filter out tiny required-asterisk '*' (usually <14x14) and huge banners/buttons
        if w < 28 or h < 10:
            continue
        if w > iw * 0.75 or h > ih * 0.25:
            continue
        # Reject solid red primary buttons (very high red fill ratio inside rect)
        roi = red_mask[y : y + h, x : x + w]
        fill_ratio = float(np.count_nonzero(roi)) / float(max(1, w * h))
        if fill_ratio > 0.62 and h > 22:
            continue
        # Ignore browser tab bar / extreme edges if any
        if y < 4:
            continue

        # If a red error icon sits at the top center (Toast like .ant-message-error), expand horizontally to include message text
        boxes.append(
            {
                "x": max(2, x - padding),
                "y": max(2, y - padding),
                "w": min(iw - 4, w + padding * 2),
                "h": min(ih - 4, h + padding * 2),
                "category": "auto-error",
                "label": "",
                "source": "cv2-red-error",
                "text": "",
            }
        )

    boxes.sort(key=lambda b: (b["y"], b["x"]))
    return boxes[:8]


def deduplicate_boxes(boxes: List[Dict[str, Any]], img_w: int, img_h: int) -> List[Dict[str, Any]]:
    """Clamp boxes to image bounds and deduplicate heavily overlapping rectangles."""
    cleaned: List[Dict[str, Any]] = []
    for b in boxes:
        x = float(b["x"])
        y = float(b["y"])
        w = float(b["w"])
        h = float(b["h"])
        # Support normalized [0..1] coordinates automatically
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 and 0.0 < w <= 1.0 and 0.0 < h <= 1.0:
            x, y, w, h = x * img_w, y * img_h, w * img_w, h * img_h
        x1 = max(2, int(round(x)))
        y1 = max(2, int(round(y)))
        x2 = min(img_w - 2, int(round(x + w)))
        y2 = min(img_h - 2, int(round(y + h)))
        if x2 - x1 < 8 or y2 - y1 < 8:
            continue
        nb = dict(b)
        nb.update({"x": x1, "y": y1, "w": x2 - x1, "h": y2 - y1})

        dup = False
        for idx, ex in enumerate(cleaned):
            ix1 = max(nb["x"], ex["x"])
            iy1 = max(nb["y"], ex["y"])
            ix2 = min(nb["x"] + nb["w"], ex["x"] + ex["w"])
            iy2 = min(nb["y"] + nb["h"], ex["y"] + ex["h"])
            inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
            if inter <= 0:
                continue
            a1 = nb["w"] * nb["h"]
            a2 = ex["w"] * ex["h"]
            iou = inter / float(a1 + a2 - inter)
            if iou > 0.65:
                if nb.get("label") and not ex.get("label"):
                    cleaned[idx]["label"] = nb["label"]
                dup = True
                break
        if not dup:
            cleaned.append(nb)
    return cleaned


def draw_red_boxes(
    image_path: Path,
    output_path: Path,
    boxes: List[Dict[str, Any]],
    stroke_width: int = 4,
    color_rgb: Tuple[int, int, int] = (255, 30, 30),
    numbered: bool = False,
    tint_alpha: int = 12,
) -> List[Dict[str, Any]]:
    """Render crisp, high-contrast red rounded boxes + optional labels onto PNG/JPG."""
    with Image.open(image_path) as src_im:
        base = src_im.convert("RGBA")

    img_w, img_h = base.size
    final_boxes = deduplicate_boxes(boxes, img_w, img_h)
    if not final_boxes:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if image_path.resolve() != output_path.resolve():
            base.convert("RGB" if output_path.suffix.lower() in (".jpg", ".jpeg") else "RGBA").save(output_path)
        return []

    overlay = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = _load_font(size=max(13, int(round(stroke_width * 3.6))))
    r, g, b_col = color_rgb

    placed_pills: List[Tuple[int, int, int, int]] = []

    def _rects_overlap(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int], margin: int = 3) -> bool:
        return not (
            a[2] + margin <= b[0]
            or a[0] - margin >= b[2]
            or a[3] + margin <= b[1]
            or a[1] - margin >= b[3]
        )

    all_box_rects: List[Tuple[int, int, int, int]] = [
        (bx["x"], bx["y"], bx["x"] + bx["w"], bx["y"] + bx["h"]) for bx in final_boxes
    ]

    for idx, b in enumerate(final_boxes):
        x1, y1 = b["x"], b["y"]
        x2, y2 = x1 + b["w"], y1 + b["h"]

        # 1. Outer white contrast halo so red border stands out on dark headers, grey modals & Excel thumbnails
        halo_w = stroke_width + 2
        draw.rounded_rectangle(
            [x1 - 1, y1 - 1, x2 + 1, y2 + 1],
            radius=5,
            fill=(r, g, b_col, tint_alpha) if tint_alpha > 0 else None,
            outline=(255, 255, 255, 225),
            width=halo_w,
        )

        # 2. Primary vivid QA red rectangle
        draw.rounded_rectangle(
            [x1, y1, x2, y2],
            radius=4,
            fill=None,
            outline=(r, g, b_col, 255),
            width=stroke_width,
        )

        # 3. Optional outside callout label / number badge with smart collision-free placement
        tag = str(b.get("label") or "").strip()
        if not tag and numbered and len(final_boxes) > 1:
            tag = str(idx + 1)
        if tag:
            tb = draw.textbbox((0, 0), tag, font=font)
            tw = tb[2] - tb[0]
            th = tb[3] - tb[1]
            pad_x, pad_y = 8, 4
            pill_w = tw + pad_x * 2
            pill_h = th + pad_y * 2 + 2

            # Candidate outside positions: Right-side -> Top-right -> Bottom-right -> Top-left -> Bottom-left
            candidates = [
                (x2 + 6, y1),
                (x2 - pill_w, y1 - pill_h - 4),
                (x2 - pill_w, y2 + 4),
                (x1, y1 - pill_h - 4),
                (x1, y2 + 4),
            ]
            chosen: Optional[Tuple[int, int]] = None
            for cx, cy in candidates:
                if cx < 2 or cy < 2 or cx + pill_w > img_w - 2 or cy + pill_h > img_h - 2:
                    continue
                cand_rect = (cx, cy, cx + pill_w, cy + pill_h)
                if any(_rects_overlap(cand_rect, br, margin=2) for br in all_box_rects):
                    continue
                if any(_rects_overlap(cand_rect, pr, margin=2) for pr in placed_pills):
                    continue
                chosen = (cx, cy)
                break

            if chosen is None:
                px = min(max(2, x2 - pill_w), max(2, img_w - pill_w - 2))
                py = y1 - pill_h - 3 if y1 >= pill_h + 5 else min(img_h - pill_h - 2, y2 + 3)
            else:
                px, py = chosen

            placed_pills.append((px, py, px + pill_w, py + pill_h))

            draw.rounded_rectangle(
                [px - 1, py - 1, px + pill_w + 1, py + pill_h + 1],
                radius=4,
                fill=(255, 255, 255, 235),
            )
            draw.rounded_rectangle(
                [px, py, px + pill_w, py + pill_h],
                radius=4,
                fill=(r, g, b_col, 255),
            )
            draw.text(
                (px + pad_x - tb[0], py + pad_y - tb[1] + 1),
                tag,
                font=font,
                fill=(255, 255, 255, 255),
            )

    merged = Image.alpha_composite(base, overlay)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.suffix.lower() in (".jpg", ".jpeg"):
        merged.convert("RGB").save(output_path, quality=95)
    else:
        merged.save(output_path, format="PNG", optimize=True)
    return final_boxes


def _split_spec_label(raw: str) -> Tuple[str, str]:
    """Split 'expr:label' safely while allowing colons inside expr if escaped or URL-like."""
    if "::" in raw:
        left, right = raw.rsplit("::", 1)
        return left.strip(), right.strip()
    if ":" in raw:
        left, right = raw.rsplit(":", 1)
        # Heuristic: if left looks like 4 comma-separated numbers, ':' is definitely label separator
        if re.fullmatch(r"\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*", left):
            return left.strip(), right.strip()
    return raw.strip(), ""


def _parse_coord_box(spec: str, is_rect: bool = False) -> Dict[str, Any]:
    coords_part, label = _split_spec_label(spec)
    nums = [float(v.strip()) for v in coords_part.split(",")]
    if len(nums) != 4:
        raise ValueError(f"Expected 4 numbers in {spec!r}")
    if is_rect:
        x1, y1, x2, y2 = nums
        return {"x": x1, "y": y1, "w": x2 - x1, "h": y2 - y1, "category": "manual", "label": label, "source": "rect"}
    x, y, w, h = nums
    return {"x": x, "y": y, "w": w, "h": h, "category": "manual", "label": label, "source": "box"}


def annotate_single_file(
    input_path: Path,
    output_path: Path,
    boxes: Optional[List[Dict[str, Any]]] = None,
    texts: Optional[List[str]] = None,
    regexes: Optional[List[str]] = None,
    auto_error: bool = False,
    padding: int = 8,
    stroke_width: int = 4,
    numbered: bool = False,
    case_sensitive: bool = False,
    first_only: bool = False,
) -> Dict[str, Any]:
    all_boxes: List[Dict[str, Any]] = list(boxes or [])

    parsed_texts = [_split_spec_label(t) for t in (texts or []) if t.strip()]
    parsed_regexes = [_split_spec_label(r) for r in (regexes or []) if r.strip()]

    if parsed_texts or parsed_regexes:
        ocr_data = run_windows_ocr(input_path)
        all_boxes.extend(
            find_ocr_boxes(
                ocr_data,
                texts=parsed_texts,
                regexes=parsed_regexes,
                padding=padding,
                case_sensitive=case_sensitive,
                first_only=first_only,
            )
        )

    if auto_error:
        all_boxes.extend(detect_visual_errors_cv2(input_path, padding=padding))

    drawn = draw_red_boxes(
        image_path=input_path,
        output_path=output_path,
        boxes=all_boxes,
        stroke_width=stroke_width,
        numbered=numbered,
    )
    metrics = compute_image_metrics(output_path)
    return {
        "input": str(input_path),
        "output": str(output_path),
        "count": len(drawn),
        "boxes": drawn,
        **metrics,
    }


def compute_image_metrics(image_path: Path) -> Dict[str, Any]:
    """Compute zero-LLM-token quality metrics: dimensions, blank check, red pixels & box components."""
    file_bytes = image_path.stat().st_size if image_path.exists() else 0
    try:
        import cv2
        import numpy as np

        raw = np.fromfile(str(image_path), dtype=np.uint8)
        bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if bgr is not None:
            h, w = bgr.shape[:2]
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            std_val = round(float(np.std(gray)), 2)
            # Vivid red border mask (BGR: R>=210, G<=65, B<=65)
            red_mask = ((bgr[:, :, 2] >= 210) & (bgr[:, :, 1] <= 65) & (bgr[:, :, 0] <= 65)).astype(np.uint8)
            red_px = int(np.count_nonzero(red_mask))
            num_labels, _, stats, _ = cv2.connectedComponentsWithStats(red_mask, connectivity=8)
            box_comps = 0
            for lbl_idx in range(1, num_labels):
                cw = int(stats[lbl_idx, cv2.CC_STAT_WIDTH])
                ch = int(stats[lbl_idx, cv2.CC_STAT_HEIGHT])
                area = int(stats[lbl_idx, cv2.CC_STAT_AREA])
                if cw >= 18 and ch >= 14 and area >= 80:
                    box_comps += 1
            return {
                "image_size": [w, h],
                "file_bytes": file_bytes,
                "pixel_std": std_val,
                "is_blank": std_val < 6.0,
                "red_pixels": red_px,
                "red_box_components": box_comps,
            }
    except Exception:
        pass

    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        px = rgb.load()
        vals: List[int] = []
        red_cnt = 0
        for y in range(0, h, 2):
            for x in range(0, w, 2):
                r, g, b = px[x, y]
                vals.append((r + g + b) // 3)
                if r >= 210 and g <= 65 and b <= 65:
                    red_cnt += 4
        mean = sum(vals) / max(1, len(vals))
        var = sum((v - mean) ** 2 for v in vals) / max(1, len(vals))
        std_val = round(var ** 0.5, 2)
        return {
            "image_size": [w, h],
            "file_bytes": file_bytes,
            "pixel_std": std_val,
            "is_blank": std_val < 6.0,
            "red_pixels": red_cnt,
            "red_box_components": 1 if red_cnt >= 200 else 0,
        }


def verify_screenshots(
    target_path: Path,
    pattern: str = "*.png",
    expect_size: Optional[Tuple[int, int]] = None,
    require_red_box: bool = True,
) -> Dict[str, Any]:
    """Batch audit screenshot files for resolution, non-blank content, and red-box presence."""
    if target_path.is_file():
        files = [target_path]
    elif target_path.is_dir():
        files = sorted(target_path.glob(pattern))
    else:
        raise FileNotFoundError(f"Verify target not found: {target_path}")

    items: List[Dict[str, Any]] = []
    failures: List[Dict[str, Any]] = []
    for fp in files:
        m = compute_image_metrics(fp)
        issues: List[str] = []
        if m["file_bytes"] < 3000:
            issues.append(f"file_too_small({m['file_bytes']}B)")
        if expect_size and (m["image_size"][0] != expect_size[0] or m["image_size"][1] != expect_size[1]):
            issues.append(f"size_mismatch({m['image_size'][0]}x{m['image_size'][1]}!={expect_size[0]}x{expect_size[1]})")
        if m["is_blank"]:
            issues.append(f"blank_or_uniform(std={m['pixel_std']})")
        if require_red_box and (m["red_box_components"] < 1 or m["red_pixels"] < 150):
            issues.append(f"missing_red_box(red_px={m['red_pixels']},comps={m['red_box_components']})")
        rec = {"file": fp.name, "path": str(fp), "ok": len(issues) == 0, "issues": issues, **m}
        items.append(rec)
        if issues:
            failures.append(rec)

    return {
        "total": len(items),
        "passed": len(items) - len(failures),
        "failed": len(failures),
        "all_ok": len(failures) == 0 and len(items) > 0,
        "failures": failures,
        "items": items,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Annotate screenshots with crisp QA red boxes.")
    parser.add_argument("--input", "-i", help="Input PNG/JPG path")
    parser.add_argument("--output", "-o", help="Output PNG/JPG path (use --in-place to overwrite input)")
    parser.add_argument("--in-place", action="store_true", help="Overwrite input file in place")
    parser.add_argument("--box", action="append", default=[], help="Box 'x,y,w,h[:label]' (px or 0..1)")
    parser.add_argument("--rect", action="append", default=[], help="Rect 'x1,y1,x2,y2[:label]' (px or 0..1)")
    parser.add_argument("--text", "-t", action="append", default=[], help="OCR substring to frame (use '关键字::标签' to add label)")
    parser.add_argument("--regex", "-r", action="append", default=[], help="OCR regex to frame (use '正则::标签' to add label)")
    parser.add_argument("--auto-error", action="store_true", help="Auto-detect red error texts / inline validations via OpenCV")
    parser.add_argument("--padding", type=int, default=8, help="Outward padding in pixels (default: 8)")
    parser.add_argument("--stroke-width", type=int, default=4, help="Red border thickness in pixels (default: 4)")
    parser.add_argument("--numbered", action="store_true", help="Add 1, 2, 3... badges when multiple boxes exist")
    parser.add_argument("--case-sensitive", action="store_true", help="Case-sensitive OCR matching")
    parser.add_argument("--first-only", action="store_true", help="Only frame first match per --text/--regex query")
    parser.add_argument("--batch", help="Path to JSON batch manifest [{'input':..., 'output':..., 'texts':[...], 'boxes':[...], 'auto_error':bool}]")
    parser.add_argument("--verify", help="Verify a screenshot file or directory (resolution, non-blank std, red-box presence)")
    parser.add_argument("--pattern", default="*.png", help="Glob pattern when --verify points to a directory (default: *.png)")
    parser.add_argument("--expect-size", default="1920x1080", help="Expected WxH for --verify (pass 'any' to skip size check)")
    parser.add_argument("--allow-unboxed", action="store_true", help="Do not fail --verify when no red box is present")

    args = parser.parse_args(argv)

    if args.verify:
        exp_sz: Optional[Tuple[int, int]] = None
        if args.expect_size and args.expect_size.lower() != "any":
            w_s, h_s = args.expect_size.lower().split("x", 1)
            exp_sz = (int(w_s), int(h_s))
        report = verify_screenshots(
            target_path=Path(args.verify),
            pattern=args.pattern,
            expect_size=exp_sz,
            require_red_box=not args.allow_unboxed,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["all_ok"] else 1

    if args.batch:
        manifest_path = Path(args.batch)
        items = json.loads(manifest_path.read_text(encoding="utf-8"))
        results = []
        for item in items:
            inp = Path(item["input"])
            out = Path(item.get("output") or item["input"])
            manual = [_parse_coord_box(b, False) if isinstance(b, str) else b for b in item.get("boxes", [])]
            manual.extend(_parse_coord_box(r, True) for r in item.get("rects", []))
            res = annotate_single_file(
                input_path=inp,
                output_path=out,
                boxes=manual,
                texts=item.get("texts", []),
                regexes=item.get("regexes", []),
                auto_error=bool(item.get("auto_error", False)),
                padding=int(item.get("padding", args.padding)),
                stroke_width=int(item.get("stroke_width", args.stroke_width)),
                numbered=bool(item.get("numbered", args.numbered)),
                case_sensitive=bool(item.get("case_sensitive", args.case_sensitive)),
                first_only=bool(item.get("first_only", args.first_only)),
            )
            results.append(res)
        print(json.dumps({"total_files": len(results), "results": results}, ensure_ascii=False, indent=2))
        return 0

    if not args.input:
        parser.error("Provide --input <image> or --batch <manifest.json>")

    inp_path = Path(args.input)
    if args.in_place:
        out_path = inp_path
    elif args.output:
        out_path = Path(args.output)
    else:
        out_path = inp_path.with_name(f"{inp_path.stem}_boxed{inp_path.suffix}")

    manual_boxes = [_parse_coord_box(b, is_rect=False) for b in args.box]
    manual_boxes.extend(_parse_coord_box(r, is_rect=True) for r in args.rect)

    res = annotate_single_file(
        input_path=inp_path,
        output_path=out_path,
        boxes=manual_boxes,
        texts=args.text,
        regexes=args.regex,
        auto_error=args.auto_error,
        padding=args.padding,
        stroke_width=args.stroke_width,
        numbered=args.numbered,
        case_sensitive=args.case_sensitive,
        first_only=args.first_only,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
