import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.business.algorithm import analyze, analyze_prepared, recalibrate_labels
from src.business.calibration import prepare
from src.business.demo import demo_rows
from src.business.recalibrate import MIN_LOOM_LABELS, recalibrate


def _pending_arrays(prepared):
    return prepared["pending"], prepared["logits"], prepared["old_probability"]


def _truth(row):
    tension, opening = row["tension"], row["opening"]
    interaction = ((tension - 6) / 2.8) * ((12 - opening) / 5)
    logit = -1 + 2.8 * interaction + 0.25 * (row["repeat"] - 15) / 4
    return int(1 / (1 + math.exp(-logit)) >= 0.5)


def test_no_labels_keeps_old_board():
    prepared = prepare(demo_rows())
    pending, logits, prob = _pending_arrays(prepared)
    rows, details, resolved = recalibrate(pending, logits, prob, [], [], 0.7)
    assert resolved == set()
    assert {row["sample_id"]: row["risk"] for row in rows} == {
        row["sample_id"]: round(float(p), 5) for row, p in zip(pending, prob)
    }
    assert all(detail["version"] == "old" for detail in details.values())


def test_insufficient_labels_stay_old():
    prepared = prepare(demo_rows())
    pending, logits, prob = _pending_arrays(prepared)
    labels = [{"sample_id": row["sample_id"], "fault": 1} for row in pending[:2]]
    rows, details, resolved = recalibrate(pending, logits, prob, labels, [], 0.7)
    assert resolved == {item["sample_id"] for item in labels}
    assert all(detail["version"] == "old" for detail in details.values())
    # Looms with no returned labels have nothing to calibrate; the one loom with
    # too few labels is reported as insufficient rather than switching.
    reasons = {loom: detail["reason"] for loom, detail in details.items()}
    assert reasons["ZS-1"] == "标签不足"
    assert reasons["ZS-2"] == reasons["ZS-3"] == "无回传标签"
    # Resolved samples drop off the board entirely.
    assert resolved.isdisjoint({row["sample_id"] for row in rows})


def test_untorn_samples_are_not_normal():
    prepared = prepare(demo_rows())
    pending, logits, prob = _pending_arrays(prepared)
    labels = [{"sample_id": row["sample_id"], "fault": 1} for row in pending[:3]]
    rows, _, resolved = recalibrate(pending, logits, prob, labels, [], 0.7)
    # Untorn pending samples keep a real risk and are not silently marked normal.
    remaining = {row["sample_id"]: row for row in rows}
    assert resolved.isdisjoint(remaining)
    assert all(row["decision"] in ("当班复穿", "候补复穿", "保留织样") for row in rows)


def test_frozen_samples_keep_risk_and_seat():
    prepared = prepare(demo_rows())
    pending, logits, prob = _pending_arrays(prepared)
    base = {row["sample_id"]: dict(row, risk=p) for row, p in zip(pending, prob)}
    p1 = base[pending[0]["sample_id"]]
    frozen = [{"sample_id": p1["sample_id"], "loom": p1["loom"], "risk": 0.123, "decision": "当班复穿"}]
    rows, _, _ = recalibrate(pending, logits, prob, [], frozen, 0.7)
    carried = [row for row in rows if row["sample_id"] == p1["sample_id"]][0]
    assert carried["risk"] == 0.123
    assert carried["decision"] == "当班复穿"
    # The frozen seat consumes one of the loom's two seats.
    others = [row for row in rows if row["loom"] == p1["loom"] and row["decision"] == "当班复穿"]
    assert len(others) <= 2


def test_refit_with_enough_synthetic_labels():
    # Build a batch whose calibration is deliberately miscalibrated, then feed
    # enough returned labels to recover it on an audit slice.
    rows = []
    for i in range(80):
        rows.append(dict(sample_id=f"ZS-T{i:03d}", split="训练", loom="ZS-1",
                         tension=float(i % 10) + 1, opening=float((i * 7) % 10) + 3,
                         repeat=float((i * 3) % 20) + 5, fault=i % 2))
    rows += [dict(row) for row in rows[:40]]
    for i, row in enumerate(rows[80:120]):
        row["sample_id"] = f"ZS-C{i:03d}"; row["split"] = "校准"
    rows += [dict(r, sample_id=f"ZS-H{i:03d}", split="留出") for i, r in enumerate(rows[:40])]
    pending = [dict(sample_id=f"ZS-P{i:02d}", split="待处理", loom="ZS-1",
                    tension=float(i % 10) + 1, opening=float((i * 5) % 10) + 2,
                    repeat=float((i * 2) % 18) + 4, fault=None)
               for i in range(24)]
    rows += pending
    prepared = prepare(rows)
    labels = [{"sample_id": row["sample_id"], "fault": _truth(row)} for row in prepared["pending"][:MIN_LOOM_LABELS + 4]]
    _rows, details, resolved = recalibrate(*_pending_arrays(prepared), labels, [], 0.7)
    detail = details["ZS-1"]
    assert detail["labels"] >= MIN_LOOM_LABELS
    assert detail["audit"] >= 1
    assert detail["old_brier"] is not None and detail["new_brier"] is not None
    assert resolved == {item["sample_id"] for item in labels}


def test_recalibration_notes_and_metrics():
    prepared = analyze_prepared(demo_rows(), 0.7)
    labels = [{"sample_id": row["sample_id"], "fault": 1} for row in prepared["pending"][:3]]
    result = recalibrate_labels(prepared, 0.7, labels, [])
    assert result["summary"].startswith("按回传标签")
    assert any("旧版校准" in note for note in result["notes"])
    assert all("label" in metric and "value" in metric for metric in result["metrics"])


def test_plain_analysis_untouched():
    result = analyze(demo_rows(), 0.7)
    assert result["calibration"] == {}
    assert len(result["rows"]) == 7
