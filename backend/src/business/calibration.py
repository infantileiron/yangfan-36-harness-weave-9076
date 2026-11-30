import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score

from .features import WeaveFeatures

SPLITS = ("训练", "校准", "留出", "待处理")
MIN_SPLIT = 20
MIN_PER_CLASS = 5


def split_rows(rows):
    """Split a batch into train/calibrate/holdout/pending and enforce the contract."""
    train, calibrate, holdout, pending = (
        [row for row in rows if row["split"] == split] for split in SPLITS
    )
    for data in (train, calibrate, holdout):
        labels = [row["fault"] for row in data]
        if len(data) < MIN_SPLIT or any(value not in (0, 1) for value in labels) or min(labels.count(0), labels.count(1)) < MIN_PER_CLASS:
            raise ValueError("训练、校准和留出批各需至少 20 条有真值的记录，两类各至少 5 条。")
    if not pending or any(row["fault"] is not None for row in pending):
        raise ValueError("需要至少一条无真值的待复穿样。")
    return train, calibrate, holdout, pending


def prepare(rows):
    """Fit the crossed classifier plus the independent global calibrator.

    Returns the fitted pieces so callers can score other rows (pending, or an
    audit subset of returned labels) on the same logit scale.
    """
    train, calibrate, holdout, pending = split_rows(rows)
    encoder = WeaveFeatures(train)
    y_train = [int(row["fault"]) for row in train]
    y_cal = [int(row["fault"]) for row in calibrate]
    y_hold = [int(row["fault"]) for row in holdout]

    def logits(model, crossed, data):
        return model.decision_function(encoder.transform(data, crossed)).reshape(-1, 1)

    baseline = LogisticRegression(C=2, max_iter=300).fit(encoder.transform(train, False), y_train)
    crossed = LogisticRegression(C=2, max_iter=300).fit(encoder.transform(train, True), y_train)
    baseline_calibrator = LogisticRegression(C=5).fit(logits(baseline, False, calibrate), y_cal)
    crossed_calibrator = LogisticRegression(C=5).fit(logits(crossed, True, calibrate), y_cal)

    baseline_hold = baseline_calibrator.predict_proba(logits(baseline, False, holdout))[:, 1]
    crossed_hold = crossed_calibrator.predict_proba(logits(crossed, True, holdout))[:, 1]
    scores = {
        "主项基线留出 Brier": brier_score_loss(y_hold, baseline_hold),
        "主项基线留出 AUC": roc_auc_score(y_hold, baseline_hold),
        "含交叉留出 Brier": brier_score_loss(y_hold, crossed_hold),
        "含交叉留出 AUC": roc_auc_score(y_hold, crossed_hold),
    }

    pending_logits = logits(crossed, True, pending).ravel()
    old_probability = crossed_calibrator.predict_proba(pending_logits.reshape(-1, 1))[:, 1]
    return {
        "pending": pending,
        "logits": pending_logits,
        "old_probability": np.asarray(old_probability),
        "scores": scores,
        "logit_of": lambda data: logits(crossed, True, data).ravel(),
    }


def train(rows):
    prepared = prepare(rows)
    return prepared["pending"], prepared["old_probability"], prepared["scores"]
