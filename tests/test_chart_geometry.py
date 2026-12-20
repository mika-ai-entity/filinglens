"""Tests for deterministic CV Tufte Lie Factor & Axis-Distortion Grounding."""

from __future__ import annotations

from pathlib import Path
from PIL import Image

from filinglens.paths import data_path
from filinglens.chart_geometry import audit_bar_chart_image, generate_test_bar_chart


def test_honest_zero_baseline_chart_lie_factor(tmp_path: Path) -> None:
    chart_png = generate_test_bar_chart(
        tmp_path / "honest.png",
        "Honest Zero-Baseline Chart",
        [("FY23", 60.9), ("FY24", 130.5), ("FY25", 215.9)],
        y_min=0.0,
    )
    ann_png = tmp_path / "honest_annotated.png"
    audit = audit_bar_chart_image(
        chart_png,
        [("FY23", 60.9), ("FY24", 130.5), ("FY25", 215.9)],
        "Honest Zero-Baseline Chart",
        output_annotated_path=ann_png,
    )
    assert audit.status == "HONEST_SCALE"
    assert audit.lie_factor is not None
    assert 0.95 <= audit.lie_factor <= 1.05
    assert ann_png.exists() and ann_png.stat().st_size > 5_000
    assert Image.open(ann_png).size == (840, 500)


def test_truncated_axis_chart_triggers_distortion_alert(tmp_path: Path) -> None:
    chart_png = generate_test_bar_chart(
        tmp_path / "truncated.png",
        "Truncated Axis Chart (Starts at 88)",
        [("Q1", 92.0), ("Q2", 95.0), ("Q3", 99.0), ("Q4", 103.0)],
        y_min=88.0,
        y_max=106.0,
        bar_color=(220, 38, 38),
    )
    ann_png = tmp_path / "truncated_annotated.png"
    audit = audit_bar_chart_image(
        chart_png,
        [("Q1", 92.0), ("Q2", 95.0), ("Q3", 99.0), ("Q4", 103.0)],
        "Truncated Axis Chart",
        output_annotated_path=ann_png,
    )
    assert audit.status == "TRUNCATED_AXIS_DISTORTION"
    assert audit.lie_factor is not None and audit.lie_factor > 2.0
    assert ann_png.exists() and ann_png.stat().st_size > 5_000


def test_real_nvda_slide6_bar_chart_honest_scale(tmp_path: Path) -> None:
    slide6 = data_path("slides/nvda_ndr_p06_1080p.png")
    assert slide6.exists()
    audit = audit_bar_chart_image(
        slide6,
        [("FY24", 10.0), ("FY25", 34.0), ("FY26", 40.0), ("FY27 YTD", 53.0)],
        "NVIDIA Slide 6 Stock Repurchases",
        roi=(1060, 410, 560, 440),
        output_annotated_path=tmp_path / "nvda_s6_ann.png",
        sat_threshold=0.15,
    )
    assert audit.status == "HONEST_SCALE"
    assert len(audit.bars) == 4
    assert audit.lie_factor is not None and 0.95 <= audit.lie_factor <= 1.05
