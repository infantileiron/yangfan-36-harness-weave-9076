"""Per-loom recalibration from late-arriving teardown labels.

The global model from :mod:`calibration` stays the fallback. For every loom that
received enough returned teardown labels we fit a loom-local calibrator on the
model logit and only adopt it when it beats the old calibration on a held-out
audit slice of those same labels. Samples that were never torn down carry no
label and are never treated as normal.
"""
import hashlib
from collections import defaultdict

from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss

SEATS_PER_LOOM = 2
MIN_LOOM_LABELS = 12
MIN_LOOM_CLASS = 3
AUDIT_SHARE = 0.4


def _audit_split(labels):
    """Deterministically hold out the audit slice; the rest is used for fitting."""
    ordered = sorted(labels, key=lambda item: hashlib.sha256(item["sample_id"].encode()).hexdigest())
    size = len(ordered)
    audit_size = max(1, min(size - 2, round(size * AUDIT_SHARE)))
    return ordered[audit_size:], ordered[:audit_size]


def _class_counts(labels):
    counts = defaultdict(int)
    for item in labels:
        counts[int(item["fault"])] += 1
    return counts


def _fit(points):
    model = LogisticRegression(C=5, max_iter=300)
    model.fit([[point["logit"]] for point in points], [int(point["fault"]) for point in points])
    return model


def _probability(model, logit):
    return float(model.predict_proba([[logit]])[0][1])


def _calibrate_loom(entries):
    """Return ``(adopted, model, detail)`` for one loom's labeled samples."""
    detail = {
        "labels": len(entries),
        "audit": 0,
        "old_brier": None,
        "new_brier": None,
        "version": "old",
        "reason": "标签不足",
    }
    counts = _class_counts(entries)
    if len(entries) < MIN_LOOM_LABELS or len(counts) < 2 or min(counts.values()) < MIN_LOOM_CLASS:
        detail["reason"] = "标签不足"
        return False, None, detail
    fit, audit = _audit_split(entries)
    detail["audit"] = len(audit)
    fit_counts = _class_counts(fit)
    if len(fit_counts) < 2 or min(fit_counts.values()) < 2 or not audit:
        detail["reason"] = "标签不足"
        return False, None, detail
    model = _fit(fit)
    y_audit = [int(item["fault"]) for item in audit]
    old_probability = [item["old_probability"] for item in audit]
    new_probability = [_probability(model, item["logit"]) for item in audit]
    old_brier = brier_score_loss(y_audit, old_probability)
    new_brier = brier_score_loss(y_audit, new_probability)
    detail["old_brier"] = round(float(old_brier), 5)
    detail["new_brier"] = round(float(new_brier), 5)
    if new_brier < old_brier:
        detail["version"] = "new"
        detail["reason"] = "抽检概率误差下降"
        return True, model, detail
    detail["reason"] = "抽检概率误差未下降，保留旧版"
    return False, None, detail


def recalibrate(pending, logits, old_probability, labels, frozen, threshold):
    """Blend a per-loom recalibration with the preserved signed handoff.

    ``pending``/``logits``/``old_probability`` are aligned lists for the batch's
    pending samples. ``labels`` are returned teardown truths for those pending
    samples (``{"sample_id", "loom", "fault"}``). ``frozen`` are already-signed
    samples to carry forward unchanged (``{"sample_id", "loom", "risk",
    "decision"}``); they keep their original risk and their seat.
    """
    by_id = {row["sample_id"]: (row, logit, probability)
             for row, logit, probability in zip(pending, logits, old_probability)}
    resolved = {item["sample_id"] for item in labels}
    frozen_ids = {item["sample_id"] for item in frozen}
    entries = defaultdict(list)
    for item in labels:
        found = by_id.get(item["sample_id"])
        if found is None:
            continue
        row, logit, probability = found
        entries[row["loom"]].append({
            "sample_id": item["sample_id"],
            "loom": row["loom"],
            "fault": int(item["fault"]),
            "logit": float(logit),
            "old_probability": float(probability),
        })

    calibrated, details = {}, {}
    for loom in sorted({row["loom"] for row in pending}):
        if loom not in entries:
            details[loom] = {"labels": 0, "audit": 0, "old_brier": None, "new_brier": None,
                             "version": "old", "reason": "无回传标签"}
            continue
        adopted, model, detail = _calibrate_loom(entries[loom])
        details[loom] = detail
        if adopted:
            calibrated[loom] = model

    occupied = defaultdict(int)
    rows = []
    for item in frozen:
        rows.append(dict(sample_id=item["sample_id"], loom=item["loom"],
                         risk=round(float(item["risk"]), 5), decision=item["decision"]))
        if item["decision"] == "当班复穿":
            occupied[item["loom"]] += 1
    candidates = []
    for row, logit, probability in zip(pending, logits, old_probability):
        sample = row["sample_id"]
        if sample in resolved or sample in frozen_ids:
            continue
        loom = row["loom"]
        if loom in calibrated:
            risk = _probability(calibrated[loom], float(logit))
        else:
            risk = float(probability)
        candidates.append((row, risk))
    for row, risk in sorted(candidates, key=lambda item: (-item[1], item[0]["sample_id"])):
        loom = row["loom"]
        if risk < threshold:
            decision = "保留织样"
        elif occupied[loom] >= SEATS_PER_LOOM:
            decision = "候补复穿"
        else:
            occupied[loom] += 1
            decision = "当班复穿"
        rows.append(dict(sample_id=row["sample_id"], loom=loom,
                         risk=round(float(risk), 5), decision=decision))
    rows.sort(key=lambda row: (-row["risk"], row["sample_id"]))
    return rows, details, resolved
