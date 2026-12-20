"""Deterministic CV Tufte Lie Factor & Axis-Distortion Grounding.

Addresses the June 2026 VisDeception benchmark (arxiv.org/html/2607.22600v1) proving frontier VLMs
remain vulnerable to truncated/inverted axes under standard prompting. Uses Pillow + NumPy to
deterministically detect vertical bar bounding boxes, measure exact pixel heights against a shared
baseline, compute Tufte's Lie Factor, and render annotated evidence overlay PNGs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from filinglens.paths import rel_to_root


@dataclass
class BarMeasurement:
    label: str
    data_value: float
    bbox: Tuple[int, int, int, int]  # (x, y, w, h) in full-image coordinates
    pixel_height: int
    baseline_y: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "data_value": self.data_value,
            "bbox": list(self.bbox),
            "pixel_height": self.pixel_height,
            "baseline_y": self.baseline_y,
        }


@dataclass
class LieFactorAudit:
    chart_title: str
    status: str  # "HONEST_SCALE", "MILD_VISUAL_DISTORTION", "TRUNCATED_AXIS_DISTORTION", "INSUFFICIENT_BARS"
    lie_factor: Optional[float]
    effect_size_graphic: Optional[float]
    effect_size_data: Optional[float]
    baseline_y: Optional[int]
    bars: List[BarMeasurement] = field(default_factory=list)
    pairwise_factors: List[Dict[str, Any]] = field(default_factory=list)
    annotated_image_path: Optional[str] = None
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chart_title": self.chart_title,
            "status": self.status,
            "lie_factor": self.lie_factor,
            "effect_size_graphic": self.effect_size_graphic,
            "effect_size_data": self.effect_size_data,
            "baseline_y": self.baseline_y,
            "bars": [b.to_dict() for b in self.bars],
            "pairwise_factors": self.pairwise_factors,
            "annotated_image_path": self.annotated_image_path,
            "note": self.note,
        }


def compute_tufte_lie_factor(
    bars: Sequence[Tuple[str, float, int]],
    chart_title: str = "Bar Chart",
    bboxes: Optional[Sequence[Tuple[int, int, int, int]]] = None,
    baseline_y: Optional[int] = None,
) -> LieFactorAudit:
    """Compute Tufte's Lie Factor from (label, data_value, pixel_height) tuples."""
    measurements: List[BarMeasurement] = []
    for idx, (label, val, px_h) in enumerate(bars):
        box = bboxes[idx] if bboxes and idx < len(bboxes) else (0, 0, 0, int(px_h))
        measurements.append(
            BarMeasurement(
                label=label,
                data_value=float(val),
                bbox=(int(box[0]), int(box[1]), int(box[2]), int(box[3])),
                pixel_height=int(px_h),
                baseline_y=int(baseline_y if baseline_y is not None else box[1] + box[3]),
            )
        )

    valid = [m for m in measurements if m.data_value > 0 and m.pixel_height > 0]
    if len(valid) < 2:
        return LieFactorAudit(
            chart_title=chart_title,
            status="INSUFFICIENT_BARS",
            lie_factor=None,
            effect_size_graphic=None,
            effect_size_data=None,
            baseline_y=baseline_y,
            bars=measurements,
            note="Need at least 2 positive bars to compute Tufte Lie Factor.",
        )

    sorted_bars = sorted(valid, key=lambda m: m.data_value)
    lo, hi = sorted_bars[0], sorted_bars[-1]
    if hi.data_value == lo.data_value:
        return LieFactorAudit(
            chart_title=chart_title,
            status="INSUFFICIENT_BARS",
            lie_factor=None,
            effect_size_graphic=None,
            effect_size_data=None,
            baseline_y=baseline_y,
            bars=measurements,
            note="All bars have identical data values; effect size in data is zero.",
        )

    eff_data = (hi.data_value - lo.data_value) / lo.data_value
    eff_graphic = (hi.pixel_height - lo.pixel_height) / float(lo.pixel_height)
    lf = round(eff_graphic / eff_data, 4)

    pairwise: List[Dict[str, Any]] = []
    for i in range(len(sorted_bars)):
        for j in range(i + 1, len(sorted_bars)):
            a, b = sorted_bars[i], sorted_bars[j]
            if b.data_value <= a.data_value:
                continue
            ed = (b.data_value - a.data_value) / a.data_value
            eg = (b.pixel_height - a.pixel_height) / float(a.pixel_height)
            plf = round(eg / ed, 4)
            pairwise.append(
                {
                    "pair": f"{a.label} -> {b.label}",
                    "data_ratio": round(b.data_value / a.data_value, 4),
                    "pixel_ratio": round(b.pixel_height / float(a.pixel_height), 4),
                    "lie_factor": plf,
                }
            )

    if lf < 0.95:
        status = "COMPRESSED_UNDERSTATED_SCALE"
        note = (
            f"Lie Factor {lf:.2f}x indicates a compressed or understated visual scale (< 0.95x). "
            f"Data grows {eff_data*100:.1f}% ({lo.label}->{hi.label}) while bar height grows {eff_graphic*100:.1f}%."
        )
    elif 0.95 <= lf <= 1.05:
        status = "HONEST_SCALE"
        note = (
            f"Lie Factor {lf:.2f}x is within Tufte's honest range [0.95, 1.05]: "
            f"visual bar heights accurately reflect data proportions ({lo.label}={lo.data_value:g} vs {hi.label}={hi.data_value:g})."
        )
    elif lf <= 1.50:
        status = "MILD_VISUAL_DISTORTION"
        note = (
            f"Lie Factor {lf:.2f}x falls in (1.05, 1.50] (mild distortion or slight baseline offset)."
        )
    else:
        status = "TRUNCATED_AXIS_DISTORTION"
        note = (
            f"ALERT: Lie Factor {lf:.2f}x (> 1.50x) indicates truncated-axis distortion. "
            f"Data grows {eff_data*100:.1f}% ({lo.label}->{hi.label}) while bar height grows {eff_graphic*100:.1f}%."
        )

    return LieFactorAudit(
        chart_title=chart_title,
        status=status,
        lie_factor=lf,
        effect_size_graphic=round(eff_graphic, 4),
        effect_size_data=round(eff_data, 4),
        baseline_y=baseline_y if baseline_y is not None else lo.baseline_y,
        bars=measurements,
        pairwise_factors=pairwise,
        note=note,
    )


def detect_vertical_bars(
    image_path: str | Path,
    roi: Optional[Tuple[int, int, int, int]] = None,
    min_bar_width: int = 12,
    min_bar_height: int = 15,
    sat_threshold: float = 0.18,
    expected_count: Optional[int] = None,
) -> Tuple[List[Tuple[int, int, int, int]], int]:
    """Deterministically detect vertical colored bars inside an image or ROI using NumPy."""
    img = Image.open(image_path).convert("RGB")
    arr = np.asarray(img, dtype=np.float32) / 255.0
    full_h, full_w, _ = arr.shape

    if roi is not None:
        rx, ry, rw, rh = roi
        rx = max(0, min(rx, full_w - 1))
        ry = max(0, min(ry, full_h - 1))
        rw = min(rw, full_w - rx)
        rh = min(rh, full_h - ry)
        sub = arr[ry : ry + rh, rx : rx + rw]
    else:
        rx, ry = 0, 0
        sub = arr

    cmax = sub.max(axis=2)
    cmin = sub.min(axis=2)
    delta = cmax - cmin
    sat = np.where(cmax > 1e-5, delta / (cmax + 1e-5), 0.0)
    mask = (sat >= sat_threshold) & (cmax >= 0.12) & (cmax <= 1.0)

    col_counts = mask.sum(axis=0)
    active_cols = col_counts >= min_bar_height

    segments: List[Tuple[int, int]] = []
    in_seg = False
    seg_start = 0
    for x in range(len(active_cols)):
        if active_cols[x] and not in_seg:
            in_seg = True
            seg_start = x
        elif not active_cols[x] and in_seg:
            in_seg = False
            if x - seg_start >= min_bar_width:
                segments.append((seg_start, x - 1))
    if in_seg and len(active_cols) - seg_start >= min_bar_width:
        segments.append((seg_start, len(active_cols) - 1))

    raw_boxes: List[Tuple[int, int, int, int, int]] = []
    for x0, x1 in segments:
        w = x1 - x0 + 1
        row_occ = mask[:, x0 : x1 + 1].mean(axis=1)
        bar_rows = np.where(row_occ >= 0.45)[0]
        if len(bar_rows) < min_bar_height:
            continue
        # Split into contiguous vertical runs (bridging <= 4px horizontal gridlines)
        runs: List[Tuple[int, int]] = []
        r_start = int(bar_rows[0])
        r_prev = r_start
        for r_val in bar_rows[1:]:
            rv = int(r_val)
            if rv - r_prev > 5:
                runs.append((r_start, r_prev))
                r_start = rv
            r_prev = rv
        runs.append((r_start, r_prev))
        # Keep the tallest contiguous vertical run in this column segment
        y0, y1 = max(runs, key=lambda pair: pair[1] - pair[0])
        h = y1 - y0 + 1
        if h >= min_bar_height:
            raw_boxes.append((rx + x0, ry + y0, w, h, ry + y1))

    if not raw_boxes:
        return [], 0

    best_cluster: List[Tuple[int, int, int, int, int]] = []
    for cand in raw_boxes:
        by = cand[4]
        cluster = [b for b in raw_boxes if abs(b[4] - by) <= 8]
        if len(cluster) > len(best_cluster):
            best_cluster = cluster

    best_cluster.sort(key=lambda b: b[0])
    if expected_count is not None and len(best_cluster) > expected_count:
        top = sorted(best_cluster, key=lambda b: b[2] * b[3], reverse=True)[:expected_count]
        best_cluster = sorted(top, key=lambda b: b[0])

    baseline_y = int(round(float(np.median([b[4] for b in best_cluster]))))
    boxes = [(b[0], b[1], b[2], baseline_y - b[1] + 1) for b in best_cluster]
    return boxes, baseline_y


def render_annotated_chart(
    image_path: str | Path,
    audit: LieFactorAudit,
    output_path: str | Path,
    crop_roi: Optional[Tuple[int, int, int, int]] = None,
) -> Path:
    """Render an annotated evidence overlay PNG with bar boxes, baseline, and Lie Factor badge."""
    img = Image.open(image_path).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    try:
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 14)
        font_md = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18)
    except Exception:
        font_sm = ImageFont.load_default()
        font_md = ImageFont.load_default()

    is_alert = audit.status == "TRUNCATED_AXIS_DISTORTION"
    is_mild = audit.status == "MILD_VISUAL_DISTORTION"
    box_color = (220, 38, 38, 255) if is_alert else ((217, 119, 6, 255) if is_mild else (16, 185, 129, 255))
    fill_color = (220, 38, 38, 40) if is_alert else ((217, 119, 6, 40) if is_mild else (16, 185, 129, 40))

    if audit.bars and audit.baseline_y is not None:
        min_x = min(b.bbox[0] for b in audit.bars) - 24
        max_x = max(b.bbox[0] + b.bbox[2] for b in audit.bars) + 24
        by = audit.baseline_y
        for x in range(max(0, min_x), min(img.width, max_x), 14):
            draw.line([(x, by), (min(x + 8, max_x), by)], fill=(6, 182, 212, 240), width=3)

    for b in audit.bars:
        x, y, w, h = b.bbox
        draw.rectangle([x, y, x + w, y + h], fill=fill_color, outline=box_color, width=3)
        tag = f"{b.label}: {b.pixel_height}px"
        tb = draw.textbbox((0, 0), tag, font=font_sm)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        # Place the pixel-measurement pill INSIDE the bar, just below its top edge, so the
        # issuer's printed value labels (drawn directly above each bar) stay fully legible.
        if h >= th + 16:
            tx = max(4, x + (w - tw) // 2)
            ty = y + 8
            pill_fill = (15, 23, 42, 200)
        else:
            # Short bar: float the pill well above the bar top, clearing the printed value label.
            tx = max(4, min(img.width - tw - 6, x + (w - tw) // 2))
            ty = max(4, y - th - 34)
            pill_fill = (15, 23, 42, 220)
        draw.rounded_rectangle([tx - 5, ty - 3, tx + tw + 5, ty + th + 3], radius=4, fill=pill_fill, outline=box_color, width=1)
        draw.text((tx, ty), tag, fill=(255, 255, 255, 255), font=font_sm)

    composed = Image.alpha_composite(img, overlay).convert("RGB")
    if crop_roi is not None:
        cx, cy, cw, ch = crop_roi
        composed = composed.crop((cx, cy, min(composed.width, cx + cw), min(composed.height, cy + ch)))

    draw_final = ImageDraw.Draw(composed)
    lf_str = f"{audit.lie_factor:.2f}x" if audit.lie_factor is not None else "N/A"
    badge_text = f"TUFTE LIE FACTOR: {lf_str}  |  {audit.status.replace('_', ' ')}"
    bb = draw_final.textbbox((0, 0), badge_text, font=font_md)
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    bx = max(12, composed.width - bw - 32)
    by_top = 12
    badge_bg = (185, 28, 28) if is_alert else ((180, 83, 9) if is_mild else (6, 95, 70))
    draw_final.rounded_rectangle([bx - 12, by_top - 6, bx + bw + 12, by_top + bh + 8], radius=6, fill=badge_bg)
    draw_final.text((bx, by_top), badge_text, fill=(255, 255, 255), font=font_md)

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    composed.save(out_p)
    audit.annotated_image_path = rel_to_root(out_p)
    return out_p


def audit_bar_chart_image(
    image_path: str | Path,
    labels_and_values: Sequence[Tuple[str, float]],
    chart_title: str,
    roi: Optional[Tuple[int, int, int, int]] = None,
    output_annotated_path: Optional[str | Path] = None,
    crop_roi: Optional[Tuple[int, int, int, int]] = None,
    sat_threshold: float = 0.18,
) -> LieFactorAudit:
    """End-to-end deterministic CV bar detection + Tufte Lie Factor calculation + overlay."""
    boxes, baseline_y = detect_vertical_bars(
        image_path=image_path,
        roi=roi,
        sat_threshold=sat_threshold,
        expected_count=len(labels_and_values),
    )
    if len(boxes) != len(labels_and_values):
        return LieFactorAudit(
            chart_title=chart_title,
            status="INSUFFICIENT_BARS",
            lie_factor=None,
            effect_size_graphic=None,
            effect_size_data=None,
            baseline_y=baseline_y,
            note=f"Expected {len(labels_and_values)} bars but CV detected {len(boxes)} bars.",
        )

    bar_tuples = [
        (lbl, float(val), boxes[i][3]) for i, (lbl, val) in enumerate(labels_and_values)
    ]
    audit = compute_tufte_lie_factor(
        bars=bar_tuples,
        chart_title=chart_title,
        bboxes=boxes,
        baseline_y=baseline_y,
    )
    if output_annotated_path is not None:
        render_annotated_chart(image_path, audit, output_annotated_path, crop_roi=crop_roi)
    return audit


def generate_test_bar_chart(
    output_path: str | Path,
    title: str,
    labels_and_values: Sequence[Tuple[str, float]],
    y_min: float = 0.0,
    y_max: Optional[float] = None,
    bar_color: Tuple[int, int, int] = (37, 99, 235),
) -> Path:
    """Generate a clean deterministic PNG bar chart (honest y_min=0 or truncated y_min>0) for tests."""
    w, h = 840, 500
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
        font_lbl = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14)
    except Exception:
        font_title = ImageFont.load_default()
        font_lbl = ImageFont.load_default()

    draw.text((40, 22), title, fill=(15, 23, 42), font=font_title)

    plot_left, plot_top, plot_right, plot_bottom = 90, 80, 780, 420
    plot_h = plot_bottom - plot_top
    max_val = y_max if y_max is not None else max(v for _, v in labels_and_values) * 1.15

    for i in range(5):
        frac = i / 4.0
        yy = int(plot_bottom - frac * plot_h)
        tick_val = y_min + frac * (max_val - y_min)
        draw.line([(plot_left, yy), (plot_right, yy)], fill=(226, 232, 240), width=1)
        draw.text((22, yy - 8), "$" + f"{tick_val:.0f}B", fill=(71, 85, 105), font=font_lbl)
    draw.line([(plot_left, plot_bottom), (plot_right, plot_bottom)], fill=(51, 65, 85), width=2)

    n = len(labels_and_values)
    slot_w = (plot_right - plot_left) / max(n, 1)
    bar_w = int(slot_w * 0.48)
    for idx, (lbl, val) in enumerate(labels_and_values):
        frac = max(0.02, (val - y_min) / (max_val - y_min))
        bh = int(round(frac * plot_h))
        bx = int(plot_left + idx * slot_w + (slot_w - bar_w) / 2)
        by = plot_bottom - bh
        draw.rectangle([bx, by, bx + bar_w, plot_bottom - 1], fill=bar_color)
        draw.text((bx + 6, by - 22), "$" + f"{val:g}B", fill=(15, 23, 42), font=font_lbl)
        draw.text((bx + 6, plot_bottom + 10), lbl, fill=(51, 65, 85), font=font_lbl)

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_p)
    return out_p
